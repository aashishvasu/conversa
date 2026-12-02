"""Shared test app: a known environment, a TestClient, and a login() helper.

Every HTTP test imports `client` and `login` from here. `set_test_env()` runs at import time, before
`main` is imported, so it sets every key named in `backend/.env.example` (and in backend/.env, if present)
to a known value or an empty string. `load_dotenv()` (called by `main` and the modules it imports) leaves
an already-set variable alone, including one set to an empty string, so the real `backend/.env` never
reaches this process. Child processes get the same environment through `child_env()`.
"""

import json
import os
import re
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

from dotenv import dotenv_values

BACKEND_DIR = Path(__file__).resolve().parent.parent
_ENV_EXAMPLE = BACKEND_DIR / ".env.example"

TEST_PASSWORD = "test-password"

# One known value per .env.example key; a key not listed here (there should be none) gets "".
TEST_VALUES = {
    "ANTHROPIC_API_KEY": "sk-ant-test-key",
    "OPENAI_API_KEY": "",
    "DEEPSEEK_API_KEY": "",
    "HYPER_API_KEY": "",
    "OPENAI_COMPATIBLE_API_KEY": "",
    "OPENAI_COMPATIBLE_BASE_URL": "",
    "APP_PASSWORD": TEST_PASSWORD,
    "JWT_SECRET": "test-jwt-secret-at-least-32-bytes-long",
    "TOKEN_TTL_SECONDS": "604800",
    "LOGIN_RATE_LIMIT": "10000/minute",
    "DEFAULT_MODEL": "claude-sonnet-5",
    "DEFAULT_UTILITY_MODEL": "claude-haiku-4-5",
    "EXA_API_KEY": "",
    "BRAVE_API_KEY": "",
    "SEARXNG_URL": "",
    "MODELS": "",
    "CORS_ORIGINS": "http://localhost:5173",
}


# Read by the provider SDKs and provider modules; AWS_BEARER_TOKEN_BEDROCK guards a provider not yet
# registered. An inherited variable under a listed prefix is dropped, so a developer's shell cannot
# supply a credential or a non-local endpoint to the tests.
PROVIDER_ENV_PREFIXES = (
    "ANTHROPIC_",
    "AWS_BEARER_TOKEN_BEDROCK",
    "AZURE_OPENAI_",
    "OPENAI_",
    "DEEPSEEK_",
    "HYPER_",
    "EXA_",
    "BRAVE_",
)

# Read by the provider SDKs, not by conversa. The test keys are fake, so a request that passes validation
# must fail at a closed local port instead of reaching the provider.
SDK_BASE_URLS = {
    "ANTHROPIC_BASE_URL": "http://127.0.0.1:9",
    "OPENAI_BASE_URL": "http://127.0.0.1:9",
}

# The HTTP clients read these proxies. Pointing them at a closed local port makes every non-loopback
# request fail locally; NO_PROXY keeps the loopback fakes reachable.
NETWORK_FALLBACK = {
    "HTTP_PROXY": "http://127.0.0.1:9",
    "HTTPS_PROXY": "http://127.0.0.1:9",
    "ALL_PROXY": "http://127.0.0.1:9",
    "NO_PROXY": "127.0.0.1,localhost",
    "http_proxy": "http://127.0.0.1:9",
    "https_proxy": "http://127.0.0.1:9",
    "all_proxy": "http://127.0.0.1:9",
    "no_proxy": "127.0.0.1,localhost",
}


def _env_example_keys() -> set[str]:
    """Every key named in backend/.env.example."""
    keys = set()
    for line in _ENV_EXAMPLE.read_text().splitlines():
        match = re.match(r"([A-Z][A-Z0-9_]*)=", line)
        if match:
            keys.add(match.group(1))
    return keys


def _dotenv_keys() -> set[str]:
    """Every key in backend/.env, which load_dotenv() would fill into any variable left unset."""
    return set(dotenv_values(BACKEND_DIR / ".env"))


def test_env(overrides: dict[str, str] | None = None) -> dict[str, str]:
    """Every .env.example and backend/.env key set to its known test value, or an empty string, with overrides applied."""
    values = {**TEST_VALUES, **(overrides or {})}
    return {key: values.get(key, "") for key in _env_example_keys() | _dotenv_keys()}


def _overlay(overrides: dict[str, str] | None) -> dict[str, str]:
    """The values every backend process under test runs with. Explicit overrides win."""
    return {**test_env(overrides), **NETWORK_FALLBACK, **SDK_BASE_URLS, **(overrides or {})}


def child_env(overrides: dict[str, str] | None = None) -> dict[str, str]:
    """This process's environment, minus inherited provider settings, with the test values applied."""
    inherited = {key: value for key, value in os.environ.items() if not key.startswith(PROVIDER_ENV_PREFIXES)}
    return {**inherited, **_overlay(overrides)}


def set_test_env(overrides: dict[str, str] | None = None) -> None:
    """Set the test values in this process's environment. Call before importing `main`."""
    for key in [key for key in os.environ if key.startswith(PROVIDER_ENV_PREFIXES)]:
        del os.environ[key]
    os.environ.update(_overlay(overrides))


set_test_env()

from fastapi.testclient import TestClient
from main import app

client = TestClient(app)


def login(password: str = TEST_PASSWORD) -> str:
    """Trade the test password for a token."""
    response = client.post("/api/login", json={"password": password})
    response.raise_for_status()
    return response.json()["token"]


@contextmanager
def fake_services(sequence: str = ""):
    processes = []
    try:
        ports = {}
        for name in ("anthropic_messages", "openai_responses", "chat_completions", "search", "web"):
            process = subprocess.Popen(
                [
                    sys.executable,
                    str(BACKEND_DIR / "tests" / "fakes" / f"{name}.py"),
                    "--port",
                    "0",
                    "--sequence",
                    sequence,
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            processes.append(process)
            assert process.stdout is not None
            line = process.stdout.readline().strip()
            if not line.isdigit():
                raise RuntimeError(f"{name} did not start: {line}")
            ports[name] = int(line)

        def url(name):
            return f"http://127.0.0.1:{ports[name]}"

        yield {
            "ANTHROPIC_BASE_URL": url("anthropic_messages"),
            "OPENAI_BASE_URL": url("openai_responses") + "/v1",
            "OPENAI_API_KEY": "test-openai-key",
            "OPENAI_COMPATIBLE_BASE_URL": url("chat_completions") + "/v1",
            "OPENAI_COMPATIBLE_API_KEY": "test-compatible-key",
            "SEARXNG_URL": url("search"),
            "HTTP_PROXY": url("web"),
            "HTTPS_PROXY": "http://127.0.0.1:9",
            "ALL_PROXY": "http://127.0.0.1:9",
            "NO_PROXY": "127.0.0.1,localhost",
            "http_proxy": url("web"),
            "https_proxy": "http://127.0.0.1:9",
            "all_proxy": "http://127.0.0.1:9",
            "no_proxy": "127.0.0.1,localhost",
        }
    finally:
        for process in processes:
            process.terminate()
            process.wait(timeout=5)
            if process.stdout:
                process.stdout.close()
            if process.stderr:
                process.stderr.close()


@contextmanager
def live_server(overrides: dict[str, str]):
    import httpx2 as httpx

    env = child_env(overrides)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=BACKEND_DIR,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + 20
        with httpx.Client(trust_env=False) as client:
            while True:
                if process.poll() is not None:
                    raise RuntimeError("uvicorn exited before becoming ready")
                try:
                    client.get(base + "/api/models", timeout=1)
                    break
                except (httpx.ConnectError, httpx.ConnectTimeout):
                    if time.monotonic() >= deadline:
                        raise RuntimeError("uvicorn did not become ready") from None
                    time.sleep(0.05)
        yield base
    finally:
        process.terminate()
        process.wait(timeout=10)


def run_script(script: str, overrides: dict[str, str] | None = None) -> str:
    """Run a Python snippet against the real app in a fresh process with its own environment."""
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=BACKEND_DIR,
        env=child_env(overrides),
        capture_output=True,
        text=True,
        check=False,
        timeout=90,
    )
    if result.returncode != 0:
        raise RuntimeError(f"subprocess failed (exit {result.returncode}): {result.stderr}")
    return result.stdout


def run_in_process(
    path: str, overrides: dict[str, str] | None = None, method: str = "GET", json_body: object = None
) -> dict:
    """Run one authenticated HTTP request against the app in a fresh process with its own environment.

    Provider configuration (CONFIGURED, MODELS) is computed once at import, so a scenario that needs a
    different environment can only be observed in a separate process.
    """
    script = (
        "import json\n"
        "from fastapi.testclient import TestClient\n"
        "from main import app\n"
        "client = TestClient(app)\n"
        f"token = client.post('/api/login', json={{'password': {TEST_PASSWORD!r}}}).json()['token']\n"
        f"response = client.request({method!r}, {path!r}, headers={{'Authorization': 'Bearer ' + token}}, json={json_body!r})\n"
        "print(json.dumps({'status': response.status_code, 'body': response.json()}))\n"
    )
    return json.loads(run_script(script, overrides).strip().splitlines()[-1])


def login_statuses(count: int, overrides: dict[str, str] | None = None) -> list[int]:
    """Run `count` /api/login attempts with the correct password in a fresh process; return their statuses.

    The login rate limiter keeps state across requests in a process, so an assertion about that limiter
    needs its own process and must not disturb, or be disturbed by, the shared client's earlier logins.
    """
    script = (
        "import json\n"
        "from fastapi.testclient import TestClient\n"
        "from main import app\n"
        "client = TestClient(app)\n"
        f"statuses = [client.post('/api/login', json={{'password': {TEST_PASSWORD!r}}}).status_code for _ in range({count})]\n"
        "print(json.dumps(statuses))\n"
    )
    return json.loads(run_script(script, overrides).strip().splitlines()[-1])
