"""providers: offered models are priced, cost scales by kind, failures are retried by kind, and DeepSeek/Hyper resolve."""

# isort: skip_file
import app  # noqa: F401

from datetime import UTC, datetime

from providers.registry import PROVIDERS, split_model


# PROV-8
def test_deepseek_and_hyper_ids_resolve_to_the_responses_dialect():
    cases = [
        ("deepseek/deepseek-v4-pro", "deepseek", "deepseek-v4-pro"),
        ("deepseek/deepseek-flash", "deepseek", "deepseek-flash"),
        ("hyper/prism", "hyper", "prism"),
        ("hyper/deepseek-v4-pro-0813", "hyper", "deepseek-v4-pro-0813"),
    ]
    for mid, provider, name in cases:
        assert split_model(mid) == (provider, name), f"{mid} did not resolve to ({provider}, {name})"
        assert PROVIDERS[provider]["dialect"] == "responses", f"{provider} is not the responses dialect"


# PROV-5
def test_builtin_models_have_prices_and_valid_efforts():
    from providers.registry import BUILTIN_MODELS, EFFORT_VALUES, capabilities, cost, parse_models

    for model in parse_models(BUILTIN_MODELS):
        mid = model["id"]
        provider, name = split_model(mid)
        caps = capabilities(provider, name)
        price, priced = cost(provider, name, 1000000, 0)
        assert priced and price > 0, f"case {mid} price: {price}, {priced}"
        levels = caps["reasoning"]["levels"]
        assert set(levels) <= set(EFFORT_VALUES) | {""}, f"case {mid} effort scale: {levels}"
        if caps["reasoning"]["format"] != "none":
            assert any(level for level in levels), f"case {mid} reasoning levels: {levels}"
        if caps["cache"]:
            read, _ = cost(provider, name, 0, 0, cache_read=1000000)
            assert 0 < read < price, f"case {mid} cached read: {read}, input {price}"


# PROV-6
def test_cost_accounts_for_each_kind_and_unpriced_models():
    from providers.registry import cost

    provider, model = "anthropic", "claude-sonnet-5"
    zero, priced = cost(provider, model, 0, 0)
    assert priced and zero == 0, f"case zero: {zero}, {priced}"
    amounts = {}
    for case, counts in [
        ("input", (1000000, 0, 0, 0, 0)),
        ("output", (0, 1000000, 0, 0, 0)),
        ("cache read", (0, 0, 1000000, 0, 0)),
        ("cache write", (0, 0, 0, 1000000, 0)),
        ("hosted search", (0, 0, 0, 0, 1000)),
    ]:
        amount, is_priced = cost(provider, model, *counts)
        assert is_priced and amount > zero, f"case {case}: {amount}, {is_priced}"
        amounts[case] = amount
        double_amount, _ = cost(
            provider, model, counts[0] * 2, counts[1] * 2, counts[2] * 2, counts[3] * 2, counts[4] * 2
        )
        assert double_amount > amount, f"case {case} increase: {amount}, {double_amount}"
    combined, _ = cost(provider, model, 1000000, 1000000, cache_read=1000000, cache_write=1000000, search_requests=1000)
    assert abs(combined - sum(amounts.values())) < 1e-9, f"case independent costs: {combined}, {amounts}"
    unknown, known = cost(provider, "unpublished-test-model", 1000000, 1000000)
    assert unknown > 0 and not known, f"case unpriced estimate: {unknown}, {known}"
    peak, _ = cost("deepseek", "deepseek-v4-pro", 1000000, 1000000, when=datetime(2025, 1, 6, 2, tzinfo=UTC))
    off_peak, _ = cost("deepseek", "deepseek-v4-pro", 1000000, 1000000, when=datetime(2025, 1, 6, 5, tzinfo=UTC))
    assert 0 < off_peak < peak, f"case off-peak: {off_peak}, {peak}"
