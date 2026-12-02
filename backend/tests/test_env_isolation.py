"""The test app's environment, not the real backend/.env, decides which providers are configured.

backend/.env carries a real OPENAI_API_KEY; app.py overrides it to "" before main is imported. If the
override were skipped, load_dotenv() would fill the unset variable from backend/.env and the real key
would reach this process.
"""

import json
import os

from app import client, fake_services, login, run_script


# TEST-1
def test_app_under_test_reports_overridden_provider_as_not_configured():
    token = login()
    response = client.get("/api/models", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200, f"expected 200, got {response.status_code}"

    models = response.json()
    assert not any(model["provider"] == "openai" for model in models), (
        "a model from the openai provider is listed, so OPENAI_API_KEY was not overridden to empty "
        "and the real backend/.env key may have reached the app under test"
    )


# TEST-2
def test_child_process_drops_inherited_provider_settings():
    inherited = {
        "DEEPSEEK_API_KEY": "sk-inherited-deepseek",
        "ANTHROPIC_AUTH_TOKEN": "inherited-anthropic-token",
        "OPENAI_ORG_ID": "org-inherited",
    }
    os.environ.update(inherited)
    try:
        output = run_script(
            "import json, os\n"
            "from providers.registry import CONFIGURED\n"
            f"names = {sorted(inherited)!r}\n"
            "print(json.dumps({'configured': sorted(CONFIGURED), 'values': {name: os.environ.get(name, '') for name in names}}))\n"
        )
    finally:
        for key in inherited:
            del os.environ[key]

    result = json.loads(output.strip().splitlines()[-1])
    assert "deepseek" not in result["configured"], f"deepseek is configured from an inherited key: {result}"
    leaked = sorted(name for name, value in result["values"].items() if value)
    assert not leaked, f"inherited provider settings reached the child process: {leaked}"


# TEST-3
def test_child_process_reaches_local_fakes_and_not_other_hosts():
    with fake_services() as env:
        output = run_script(
            "import json, os\n"
            "import httpx2 as httpx\n"
            "assert os.environ.get('HTTP_PROXY') == 'http://127.0.0.1:9', 'proxy block not in effect: ' + repr(os.environ.get('HTTP_PROXY'))\n"
            "local = httpx.get(os.environ['LOCAL_FAKE_URL'] + '/__requests', timeout=10).status_code\n"
            "try:\n"
            "    httpx.get('http://8.8.8.8/', timeout=5)\n"
            "    outside = 'reached'\n"
            "except httpx.ConnectError:\n"
            "    outside = 'refused'\n"
            "print(json.dumps({'local': local, 'outside': outside}))\n",
            overrides={"LOCAL_FAKE_URL": env["ANTHROPIC_BASE_URL"]},
        )
    result = json.loads(output.strip().splitlines()[-1])
    assert result == {"local": 200, "outside": "refused"}, (
        f"expected the local fake to answer 200 and a non-loopback host to be refused, got {result}"
    )
