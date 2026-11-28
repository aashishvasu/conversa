"""Hyper: Charm's inference gateway on the Responses dialect."""

# USD per million tokens, input then output, from the live catalog.
# cache_read_multipliers are published cache-hit rates, rounded to 6 decimals.
PRICES = {
    "prism": (2.2, 11),
    "prism-core": (1.52432, 4.79072),
    "prism-flash": (0.33, 1.31),
    "deepseek-v4.1-flash-1017": (0.33, 1.31),
    "deepseek-v4.1-flash-1017-economy": (0.2, 0.6),
    "deepseek-v4-pro-0813": (1.437216, 4.311648),
    "kimi-k3.1-pro": (2.2, 11),
    "kimi-k3": (3.2664, 16.332),
    "glm-5.3": (1.52432, 4.79072),
    "glm-5.3-flash": (0.16332, 0.5444),
    "minimax-m3": (0.32664, 1.30656),
    "qwen4-max": (1.5, 4.5),
    "qwen3.8-max": (2, 6),
    "qwen3.8-flash": (0.15, 0.47),
    "qwen3.8-27b": (0.5, 3),
    "qwen3.8-2.4t-a95b": (2, 6),
    "gpt-oss-120b": (0.178, 0.68),
    "gemma-4-26b-a4b-it": (0.098, 0.334),
    "muse-spark-open": (1.4, 4.65),
}

CACHE_READ_MULTIPLIERS = {
    "prism": 0.1,
    "prism-core": 0.185714,
    "prism-flash": 0.090909,
    "deepseek-v4.1-flash-1017": 0.090909,
    "deepseek-v4.1-flash-1017-economy": 0.05,
    "deepseek-v4-pro-0813": 0.033333,
    "kimi-k3.1-pro": 0.1,
    "kimi-k3": 0.1,
    "glm-5.3": 0.185714,
    "glm-5.3-flash": 0.193332,
    "minimax-m3": 0.196666,
    "qwen4-max": 0.05,
    "qwen3.8-max": 0.125,
    "qwen3.8-flash": 0.106667,
    "qwen3.8-27b": 0.2,
    "qwen3.8-2.4t-a95b": 0.125,
    "gpt-oss-120b": 0.5,
    "gemma-4-26b-a4b-it": 0.5,
    "muse-spark-open": 0.121429,
}

CAPABILITIES = {
    "default": {
        "reasoning": {"format": "none"},
        "temperature": True,
        "tools": True,
        "vision": False,
        "cache": True,
    },
    "families": {
        "deepseek-": {
            "reasoning": {"format": "effort", "levels": ("low", "high", "max")},
            "temperature": False,
        },
        "kimi-": {
            "reasoning": {"format": "effort", "levels": ("low", "high", "max")},
            "temperature": False,
        },
        "glm-": {
            "reasoning": {"format": "effort", "levels": ("low", "high", "max")},
            "temperature": False,
        },
        "qwen": {
            "reasoning": {"format": "effort", "levels": ("low", "medium", "high")},
            "reasoning_off": {"effort": "none"},
            "temperature": False,
        },
        "minimax-": {
            "reasoning": {"format": "effort", "levels": ("low", "medium", "high")},
            "temperature": False,
        },
        "gpt-oss-": {
            "reasoning": {"format": "effort", "levels": ("low", "medium", "high")},
            "temperature": False,
        },
        "muse-": {
            "reasoning": {"format": "effort", "levels": ("low", "medium", "high")},
            "temperature": False,
        },
    },
    "models": {
        "prism": {"vision": True},
        "prism-core": {"vision": True},
        "prism-flash": {"vision": True},
        "deepseek-v4.1-flash-1017": {"vision": True},
        "deepseek-v4.1-flash-1017-economy": {"vision": True},
        "kimi-k3.1-pro": {"vision": True},
        "kimi-k3": {"vision": True},
        "glm-5.3-flash": {"vision": True},
        "minimax-m3": {"vision": True},
        "qwen4-max": {"vision": True},
        "qwen3.8-max": {"vision": True},
        "qwen3.8-flash": {"vision": True},
        "qwen3.8-27b": {"vision": True},
        "muse-spark-open": {"vision": True},
        "qwen3.8-2.4t-a95b": {"reasoning_off": None},
    },
}

PROVIDER = {
    "dialect": "responses",
    "key_env": "HYPER_API_KEY",
    "capabilities": CAPABILITIES,
    "base_url": "https://hyper.charm.land/v1",
    "prices": PRICES,
    "cache_read_multipliers": CACHE_READ_MULTIPLIERS,
    "models": (
        "hyper/prism:Prism,"
        "hyper/prism-core:Prism Core,"
        "hyper/prism-flash:Prism Flash,"
        "hyper/deepseek-v4.1-flash-1017:DeepSeek V4.1 Flash 1017,"
        "hyper/deepseek-v4.1-flash-1017-economy:DeepSeek V4.1 Flash 1017 (Economy),"
        "hyper/deepseek-v4-pro-0813:DeepSeek V4 Pro 0813,"
        "hyper/kimi-k3.1-pro:Kimi K3.1 Pro,"
        "hyper/kimi-k3:Kimi K3,"
        "hyper/glm-5.3:GLM 5.3,"
        "hyper/glm-5.3-flash:GLM 5.3 Flash,"
        "hyper/minimax-m3:MiniMax M3,"
        "hyper/qwen4-max:Qwen4-Max,"
        "hyper/qwen3.8-max:Qwen3.8-Max,"
        "hyper/qwen3.8-flash:Qwen3.8-Flash,"
        "hyper/qwen3.8-27b:Qwen3.8-27B,"
        "hyper/qwen3.8-2.4t-a95b:Qwen3.8-2.4T-A95B,"
        "hyper/gpt-oss-120b:gpt-oss-120b,"
        "hyper/gemma-4-26b-a4b-it:Gemma 4 26B A4B,"
        "hyper/muse-spark-open:Muse Spark Open"
    ),
}
