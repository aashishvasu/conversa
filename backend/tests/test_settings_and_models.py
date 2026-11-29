"""settings-and-models: what /api/models and /api/settings expose for the configured providers."""

from app import run_in_process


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
