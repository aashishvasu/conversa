"""Anthropic: the messages dialect, server-side search and fetch tools, and two thinking formats."""

import os

# The model invokes hosted search when a message warrants it; an empty value disables Anthropic hosted search.
SEARCH_TOOL = os.environ.get("WEB_SEARCH_TOOL_VERSION", "web_search_20250305")
# Server-side page opening uses this tool and beta header.
FETCH_TOOL = os.environ.get("WEB_FETCH_TOOL_VERSION", "web_fetch_20250910")
FETCH_BETA = os.environ.get("WEB_FETCH_BETA", "web-fetch-2025-09-10")

# Fixed-budget thinking models; they also accept temperature when not thinking. Every other id, including
# unknown ones, uses adaptive thinking and rejects temperature.
_LEGACY_IDS = (
    "claude-haiku-4-5",
    "claude-sonnet-4-5",
    "claude-opus-4-5",
    "claude-opus-4-1",
    "claude-sonnet-4-0",
    "claude-opus-4-0",
    "claude-3-haiku-20240307",
)

# Legacy effort levels map to fixed budgets. Adaptive models size thinking from the qualitative effort value.
LEGACY_EFFORT_BUDGETS = {"low": 4000, "medium": 10000, "high": 24000}

# USD per million tokens, input then output, bare model id -> rate. Update when published rates change.
PRICES = {
    "claude-sonnet-5-5": (2, 10),
    "claude-opus-5-5": (4, 20),
    "claude-fable-5-2": (8, 40),
    "claude-fable-5-1": (10, 50),
    "claude-mythos-5-1": (10, 50),
    "claude-fable-5": (10, 50),
    "claude-mythos-5": (10, 50),
    "claude-opus-5": (5, 25),
    "claude-opus-4-8": (5, 25),
    "claude-opus-4-7": (5, 25),
    "claude-opus-4-6": (5, 25),
    "claude-sonnet-5": (2, 10),
    "claude-sonnet-4-6": (3, 15),
    "claude-haiku-5-5": (0.1, 0.5),  # Haiku 5.5 prices by prompt size, investigate later
    "claude-haiku-4-5": (1, 5),
}

# Multipliers for ids whose cache read costs less than the 0.1x default.
CACHE_READ_MULTIPLIERS = {
    "claude-sonnet-5-5": 0.05,
    "claude-opus-5-5": 0.05,
    "claude-fable-5-2": 0.025,
    "claude-fable-5-1": 0.025,
    "claude-mythos-5-1": 0.025,
}

CAPABILITIES = {
    "default": {
        "reasoning": {"format": "adaptive"},
        "temperature": False,
        "tools": True,
        "vision": True,
        "cache": True,
    },
    "models": {
        **{
            mid: {"reasoning": {"format": "budget", "levels": ("", "low", "medium", "high")}, "temperature": True}
            for mid in _LEGACY_IDS
        },
    },
}

PROVIDER = {
    "dialect": "anthropic",
    "key_env": "ANTHROPIC_API_KEY",
    "capabilities": CAPABILITIES,
    "search_tool": SEARCH_TOOL,
    "fetch_tool": FETCH_TOOL,
    "fetch_beta": FETCH_BETA,
    "prices": PRICES,
    "cache_read_multipliers": CACHE_READ_MULTIPLIERS,
    # Bare model ids belong to Anthropic (see split_model).
    "models": (
        "claude-sonnet-5-5:Sonnet 5.5,claude-opus-5-5:Opus 5.5,"
        "claude-fable-5-2:Fable 5.2,claude-fable-5-1:Fable 5.1,claude-fable-5:Fable 5,"
        "claude-opus-5:Opus 5,claude-sonnet-5:Sonnet 5,claude-opus-4-8:Opus 4.8,"
        "claude-sonnet-4-6:Sonnet 4.6,claude-haiku-5-5:Haiku 5.5,claude-haiku-4-5:Haiku 4.5"
    ),
}
