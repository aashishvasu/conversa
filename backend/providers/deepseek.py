"""DeepSeek through its Responses API, with reasoning on every listed model and image input on flash."""

# USD per million tokens, input then output, peak-hours cache-miss rate. Update when published rates change.
# DeepSeek discounts cache-hit input to roughly 3-5% of this rate and halves both rates off-peak; cost()
# has no per-provider cache multiplier or time-of-day rate yet, so both discounts currently read as spend.
PRICES = {
    "deepseek-v4-pro": (1.32, 3.96),
    "deepseek-flash": (0.30, 1.20),
}

CAPABILITIES = {
    "default": {
        "reasoning": {"format": "effort"},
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

PROVIDER = {
    "dialect": "responses",
    "key_env": "DEEPSEEK_API_KEY",
    "capabilities": CAPABILITIES,
    "base_url": "https://api.deepseek.com",
    "prices": PRICES,
    "models": "deepseek/deepseek-v4-pro:DeepSeek V4 Pro,deepseek/deepseek-flash:DeepSeek V4.1 Flash",
}
