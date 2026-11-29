"""Shared test app: a known environment, a TestClient, and a login() helper.

Every HTTP test imports `client` and `login` from here. `set_test_env()` runs at import time, before
`main` is imported, so it sets every key named in `backend/.env.example` to a known value or an empty
string. `load_dotenv()` (called by `main` and the modules it imports) leaves an already-set variable
alone, including one set to an empty string, so the real `backend/.env` never reaches this process.
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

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
    "LOGIN_RATE_LIMIT": "5/minute",
    "DEFAULT_MODEL": "claude-sonnet-5",
    "DEFAULT_UTILITY_MODEL": "claude-haiku-4-5",
    "EXA_API_KEY": "",
    "BRAVE_API_KEY": "",
    "SEARXNG_URL": "",
    "MODELS": "",
    "CORS_ORIGINS": "http://localhost:5173",
}


def _env_example_keys() -> set[str]:
    """Every key named in backend/.env.example."""
    keys = set()
    for line in _ENV_EXAMPLE.read_text().splitlines():
        match = re.match(r"([A-Z][A-Z0-9_]*)=", line)
        if match:
            keys.add(match.group(1))
    return keys


def test_env(overrides: dict[str, str] | None = None) -> dict[str, str]:
    """Every .env.example key set to its known test value, or an empty string, with overrides applied."""
    values = {**TEST_VALUES, **(overrides or {})}
    return {key: values.get(key, "") for key in _env_example_keys()}


def set_test_env(overrides: dict[str, str] | None = None) -> None:
    """Set every .env.example key in this process's environment. Call before importing `main`."""
    for key, value in test_env(overrides).items():
        os.environ[key] = value


set_test_env()

from fastapi.testclient import TestClient
from main import app

client = TestClient(app)


def login(password: str = TEST_PASSWORD) -> str:
    """Trade the test password for a token."""
    response = client.post("/api/login", json={"password": password})
    response.raise_for_status()
    return response.json()["token"]


def run_in_process(
    path: str, overrides: dict[str, str] | None = None, method: str = "GET", json_body: object = None
) -> dict:
    """Run one authenticated HTTP request against the app in a fresh process with its own environment.

    Provider configuration (CONFIGURED, MODELS) is computed once at import, so a scenario that needs a
    different environment can only be observed in a separate process.
    """
    env = os.environ.copy()
    env.update(test_env(overrides))
    script = (
        "import json\n"
        "from fastapi.testclient import TestClient\n"
        "from main import app\n"
        "client = TestClient(app)\n"
        f"token = client.post('/api/login', json={{'password': {TEST_PASSWORD!r}}}).json()['token']\n"
        f"response = client.request({method!r}, {path!r}, headers={{'Authorization': 'Bearer ' + token}}, json={json_body!r})\n"
        "print(json.dumps({'status': response.status_code, 'body': response.json()}))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"subprocess failed (exit {result.returncode}): {result.stderr}")
    return json.loads(result.stdout.strip().splitlines()[-1])
