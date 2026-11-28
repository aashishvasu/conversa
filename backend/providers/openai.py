"""OpenAI: the Responses dialect, one hosted tool covering both search and page opening."""

import os

# This tool covers search and page opening; an empty value disables OpenAI hosted search.
SEARCH_TOOL = os.environ.get("OPENAI_WEB_SEARCH_TOOL", "web_search")

# Reasoning families take reasoning.effort and reject temperature; every other id receives temperature.
# gpt-6 and gpt-5.6 accept max (live-verified); gpt-5.5, gpt-5-mini, and the o-series stop at high.
CAPABILITIES = {
    "default": {
        "reasoning": {"format": "none"},
        "temperature": True,
        "tools": True,
        "vision": True,
        "cache": False,
    },
    "families": {
        **{p: {"reasoning": {"format": "effort"}, "temperature": False} for p in ("gpt-5.6", "gpt-6")},
        **{
            p: {"reasoning": {"format": "effort", "levels": ("low", "medium", "high")}, "temperature": False}
            for p in ("gpt-5", "o1", "o3", "o4")
        },
    },
}

# USD per million tokens, input then output. Update when published rates change.
PRICES = {
    "gpt-6.2-astra": (8, 40),
    "gpt-6.2-sol": (2, 10),
    "gpt-6-astra": (10, 50),
    "gpt-6-sol": (2, 10),
    "gpt-6.1-sol": (2, 10),
    "gpt-6.1-terra": (1, 5),
    "gpt-6-luna": (0.10, 0.50),
    "gpt-5.6-sol": (4, 20),
    "gpt-5.6-terra": (2, 12),
    "gpt-5.6-luna": (0.20, 1.20),
    "gpt-5.5": (5, 30),
    "gpt-5-mini": (0.25, 2.0),
}

PROVIDER = {
    "dialect": "responses",
    "key_env": "OPENAI_API_KEY",
    "capabilities": CAPABILITIES,
    "search_tool": SEARCH_TOOL,
    "prices": PRICES,
    "models": (
        "openai/gpt-6.2-astra:GPT-6.2 Astra,openai/gpt-6.2-sol:GPT-6.2 Sol,"
        "openai/gpt-6.1-sol:GPT-6.1 Sol,openai/gpt-6.1-terra:GPT-6.1 Terra,openai/gpt-6-sol:GPT-6 Sol,"
        "openai/gpt-6-astra:GPT-6 Astra,openai/gpt-6-luna:GPT-6 Luna,"
        "openai/gpt-5.6-sol:GPT-5.6 Sol,openai/gpt-5.6-terra:GPT-5.6 Terra,"
        "openai/gpt-5.6-luna:GPT-5.6 Luna,openai/gpt-5.5:GPT-5.5,"
        "openai/gpt-5-mini:GPT-5 Mini"
    ),
}
