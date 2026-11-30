"""settings-and-models: what /api/models and /api/settings expose for the configured providers."""

# isort: skip_file
from app import _ENV_EXAMPLE, run_in_process, run_script

from providers.registry import PROVIDERS, clamp_effort


# SET-1
def test_models_lists_only_configured_providers():
    cases = [
        (
            "provider with no key hidden",
            {"ANTHROPIC_API_KEY": "", "OPENAI_API_KEY": "sk-openai-test"},
            lambda models: (
                not any(m["provider"] == "anthropic" for m in models) and any(m["provider"] == "openai" for m in models)
            ),
        ),
        (
            "compatible key without base URL hidden",
            {
                "OPENAI_COMPATIBLE_API_KEY": "sk-compatible-test",
                "OPENAI_COMPATIBLE_BASE_URL": "",
                "MODELS": "compatible/probe-model:Probe Model",
            },
            lambda models: not any(m["id"] == "compatible/probe-model" for m in models),
        ),
        (
            "compatible with no MODELS entry offers nothing",
            {
                "OPENAI_COMPATIBLE_API_KEY": "sk-compatible-test",
                "OPENAI_COMPATIBLE_BASE_URL": "http://127.0.0.1:1",
                "MODELS": "",
            },
            lambda models: not any(m["provider"] == "compatible" for m in models),
        ),
    ]
    for case, overrides, holds in cases:
        result = run_in_process("/api/models", overrides=overrides)
        assert result["status"] == 200, f"case {case}: expected 200, got {result}"
        models = result["body"]
        assert holds(models), f"case {case}: unexpected model list {models}"

        ids = [model["id"] for model in models]
        assert len(ids) == len(set(ids)), f"case {case}: duplicate model ids in {ids}"
        for model in models:
            missing = [
                field
                for field in ("id", "label", "provider", "supports_cache", "effort_levels", "vision", "tools")
                if field not in model
            ]
            assert not missing, f"case {case}: model {model.get('id')} is missing {missing}"


# SET-6
def test_every_provider_env_var_appears_in_env_example():
    example = _ENV_EXAMPLE.read_text(encoding="utf-8")
    for name, entry in PROVIDERS.items():
        keys = [entry["key_env"]]
        if entry.get("base_url_env"):
            keys.append(entry["base_url_env"])
        for key in keys:
            assert f"{key}=" in example, f"provider {name} reads {key}, missing from backend/.env.example"


# SET-3
def test_settings_uses_configured_default_models():
    overrides = {"DEFAULT_MODEL": "claude-opus-4-8", "DEFAULT_UTILITY_MODEL": "claude-sonnet-4-6"}
    result = run_in_process("/api/settings", overrides)
    assert result["status"] == 200, f"case settings: {result}"
    for field, variable in (("model", "DEFAULT_MODEL"), ("utility_model", "DEFAULT_UTILITY_MODEL")):
        assert result["body"][field] == overrides[variable], f"case {variable}: {result}"


# SET-5
def test_effort_clamps_to_supported_level():
    cases = [
        ("nearest at or below", ["low", "medium", "high"], "max", "high"),
        ("nearest lower", ["low", "medium"], "high", "medium"),
        ("candidates on both sides", ["low", "max"], "high", "low"),
        ("lowest fallback", ["medium", "high", "max"], "low", "medium"),
        ("off only", [""], "high", ""),
        ("requested off available", ["", "low"], "", ""),
        ("requested off unavailable", ["low", "high"], "", "low"),
    ]
    for case, levels, requested, expected in cases:
        actual = clamp_effort(levels, requested)
        assert actual == expected, f"case {case}: {actual!r}, expected {expected!r}"


# SET-2
def test_models_entries_and_configuration_errors():
    import json

    script = """
import json
from fastapi.testclient import TestClient
from main import app
from providers.registry import capabilities, cost
client = TestClient(app)
token = client.post('/api/login', json={'password': 'test-password'}).json()['token']
headers = {'Authorization': 'Bearer ' + token}
try:
    copied_price = cost('deepseek', 'copy-probe', 1000000, 1000000)
except KeyError:
    copied_price = None
print(json.dumps({'models': client.get('/api/models', headers=headers).json(),
                  'settings': client.get('/api/settings', headers=headers).json(),
                  'copied_caps': capabilities('deepseek', 'copy-probe'),
                  'source_caps': capabilities('anthropic', 'claude-sonnet-5'),
                  'profile_caps': capabilities('deepseek', 'profile-probe'),
                  'base_caps': capabilities('deepseek', 'base-probe'),
                  'copied_price': copied_price,
                  'source_price': cost('anthropic', 'claude-sonnet-5', 1000000, 1000000)}))
"""
    env = {
        "DEEPSEEK_API_KEY": "test-deepseek",
        "MODELS": "bare-probe:Bare Probe,deepseek/base-probe:Base Probe,"
        "deepseek/copy-probe@claude-sonnet-5,deepseek/profile-probe@vision,"
        "unknown-target@no_such_target,unknown-profile@tools+no_such_profile,no_such_provider/probe",
    }
    data = json.loads(run_script(script, env).strip().splitlines()[-1])
    models = {model["id"]: model for model in data["models"]}
    for case, mid, provider, label in [
        ("bare", "bare-probe", "anthropic", "Bare Probe"),
        ("prefixed", "deepseek/base-probe", "deepseek", "Base Probe"),
    ]:
        assert mid in models, f"case {case}: missing {mid}"
        assert models[mid]["provider"] == provider, f"case {case} provider: {models[mid]}"
        assert models[mid]["label"] == label, f"case {case} label: {models[mid]}"
    for key in ("reasoning", "temperature", "tools", "vision", "cache"):
        assert data["copied_caps"][key] == data["source_caps"][key], f"case known capability {key}: {data}"
    assert data["copied_price"] is not None, "case known price: model has no price"
    assert data["copied_price"][0] == data["source_price"][0], f"case known price: {data}"
    assert data["copied_price"][1] and data["source_price"][1], f"case known priced: {data}"
    assert data["profile_caps"]["vision"] is True, f"case profile vision: {data}"
    for key in ("reasoning", "temperature", "tools", "cache"):
        assert data["profile_caps"][key] == data["base_caps"][key], f"case profile inherited {key}: {data}"
    errors = data["settings"]["config_errors"]
    for case, marker in [
        ("target", "no_such_target"),
        ("profile", "no_such_profile"),
        ("provider", "no_such_provider"),
    ]:
        assert any(marker in error for error in errors), f"case {case}: {errors}"
