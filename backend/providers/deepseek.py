"""DeepSeek through its Responses API, with reasoning on every listed model and image input on flash."""

from datetime import UTC, datetime

# USD per million tokens, input then output, peak-hours cache-miss rate. Update when published rates change.
# price() halves both rates off-peak. The cache-hit discount (roughly 3-5% of this rate) is still unmodelled.
PRICES = {
    "deepseek-v4-pro": (1.32, 3.96),
    "deepseek-flash": (0.30, 1.20),
}

CAPABILITIES = {
    "default": {
        # DeepSeek's effort values are none/low/high/max; medium maps to high, so it is not surfaced.
        "reasoning": {"format": "effort", "levels": ("low", "high", "max")},
        "reasoning_off": {"effort": "none"},
        "temperature": False,
        "tools": True,
        "vision": False,
        "cache": False,
    },
    "models": {
        # Hosted web_search is v4-pro-only; flash ignores it. Image input is flash-only.
        "deepseek-v4-pro": {"hosted_search": "web_search"},
        "deepseek-flash": {"vision": True},
    },
}


def _is_peak(when: datetime) -> bool:
    """Peak hours are 01:00-04:00 and 06:00-10:00 UTC on weekdays; Chinese public holidays are not modelled."""
    when = when.astimezone(UTC)
    if when.weekday() >= 5:
        return False
    return 1 <= when.hour < 4 or 6 <= when.hour < 10


def price(model: str, input_tokens: int, output_tokens: int, when: datetime) -> float:
    """USD for input and output tokens at the peak rate, halved off-peak."""
    rate_in, rate_out = PRICES[model]
    usd = (input_tokens * rate_in + output_tokens * rate_out) / 1_000_000
    return usd if _is_peak(when) else usd / 2


PROVIDER = {
    "dialect": "responses",
    "key_env": "DEEPSEEK_API_KEY",
    "capabilities": CAPABILITIES,
    "base_url": "https://api.deepseek.com",
    "prices": PRICES,
    "price": price,
    "models": "deepseek/deepseek-v4-pro:DeepSeek V4 Pro,deepseek/deepseek-flash:DeepSeek V4.1 Flash",
}
