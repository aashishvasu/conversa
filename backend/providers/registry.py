"""Provider configuration, model ids, clients, and defaults."""

import logging
import os
from datetime import UTC, datetime
from typing import Any

from anthropic import AsyncAnthropic
from dotenv import load_dotenv
from openai import AsyncOpenAI

# Provider modules read env values at import time, so load .env first.
load_dotenv()

logger = logging.getLogger(__name__)

from .anthropic import PROVIDER as ANTHROPIC
from .compatible import PROVIDER as COMPATIBLE
from .deepseek import PROVIDER as DEEPSEEK
from .hyper import PROVIDER as HYPER
from .openai import PROVIDER as OPENAI

DEFAULT_MODEL = os.environ.get("DEFAULT_MODEL", "claude-sonnet-5")
DEFAULT_TEMPERATURE = float(os.environ.get("DEFAULT_TEMPERATURE", "1.0"))
DEFAULT_MAX_TOKENS = int(os.environ.get("DEFAULT_MAX_TOKENS", "4096"))
DEFAULT_EFFORT = os.environ.get("DEFAULT_EFFORT", "")
DEFAULT_UTILITY_MODEL = os.environ.get("DEFAULT_UTILITY_MODEL", "claude-haiku-4-5")
API_MAX_RETRIES = int(os.environ.get("API_MAX_RETRIES", "5"))
EFFORT_VALUES = ("low", "medium", "high", "max")
DIALECTS = ("anthropic", "responses", "chat_completions")

# Explicit imports make registration visible.
PROVIDERS = {
    "anthropic": ANTHROPIC,
    "compatible": COMPATIBLE,
    "deepseek": DEEPSEEK,
    "hyper": HYPER,
    "openai": OPENAI,
}


def split_model(mid: str) -> tuple[str, str]:
    """Split `openai/gpt-5.6` into (`openai`, `gpt-5.6`); a bare id belongs to Anthropic.

    Bare ids identify Anthropic models in saved conversations and environment settings.
    The last slash separates providers from model ids that contain slashes.
    """
    provider, _, name = mid.rpartition("/")
    return (provider or "anthropic"), name


# Capability shape every record resolves to; the fallback for a provider with no entry.
_DEFAULT_CAPS = {
    "reasoning": {"format": "none"},
    "temperature": True,
    "tools": False,
    "vision": False,
    "cache": False,
}


def _merge_caps(base: dict, override: dict) -> dict:
    out = {**base}
    for key, value in override.items():
        out[key] = {**out[key], **value} if isinstance(value, dict) and isinstance(out.get(key), dict) else value
    return out


def capabilities(provider: str, model: str) -> dict:
    """Resolve a model's capability record: provider defaults, then the longest family prefix, then the exact id."""
    entry = PROVIDERS.get(provider)
    caps = entry.get("capabilities", {}) if entry else {}
    record = _merge_caps(_DEFAULT_CAPS, caps.get("default", {}))
    families = caps.get("families", {})
    prefix = max((p for p in families if model.startswith(p)), key=len, default=None)
    if prefix is not None:
        record = _merge_caps(record, families[prefix])
    record = _merge_caps(record, caps.get("models", {}).get(model, {}))
    record = _merge_caps(record, _TARGET_OVERRIDES.get((provider, model), {}))
    record.setdefault("hosted_search", entry.get("search_tool") if entry else None)
    record.setdefault("hosted_fetch", entry.get("fetch_tool") if entry else None)
    reasoning = record["reasoning"]
    if "levels" not in reasoning:
        # The off '' value rides the levels list only when a model can be turned off.
        record["reasoning"] = {
            **reasoning,
            "levels": ("", *EFFORT_VALUES) if reasoning.get("format") != "none" else ("",),
        }
    return record


def clamp_effort(levels, effort: str) -> str:
    """Coerce a requested effort to a level a model supports; the off '' resolves only when listed.

    An off request ("" ) becomes "" when the model lists it, else the lowest non-off level, else "" when
    there are none. A non-off request becomes the highest supported level at or below it in low<medium<high
    <max order, or the lowest supported level if none is at or below; it never becomes off unless the
    model has no non-off levels. Mirrors the frontend clampEffort.
    """
    if not effort:
        if "" in levels:
            return ""
        non_off = [level for level in levels if level in EFFORT_VALUES]
        return non_off[0] if non_off else ""
    supported = [level for level in levels if level in EFFORT_VALUES]
    if not supported:
        return ""
    if effort in supported:
        return effort
    target = EFFORT_VALUES.index(effort)
    ordered = sorted(supported, key=EFFORT_VALUES.index)
    return next(
        (level for level in reversed(ordered) if EFFORT_VALUES.index(level) <= target),
        ordered[0],
    )


# A MODELS entry may end in @target: a known model id whose record and price it copies, or built-in
# profiles joined with +. A profile is a partial override; everything it does not name inherits.
_PROFILES = {
    "tools": {"tools": True},
    "vision": {"vision": True},
    "reasoning": {"reasoning": {"format": "effort", "levels": EFFORT_VALUES}, "temperature": False},
}
_TARGET_OVERRIDES: dict[tuple[str, str], dict] = {}
_PRICE_SOURCE: dict[tuple[str, str], tuple[str, str]] = {}


def _model_index() -> dict[str, tuple[str, str]]:
    index = {}
    for entry in (BUILTIN_MODELS + "," + os.environ.get("MODELS", "")).split(","):
        mid = entry.split("@")[0].partition(":")[0].strip()
        if not mid:
            continue
        provider, name = split_model(mid)
        index[mid] = (provider, name)
        index[name] = (provider, name)
    return index


def _apply_target(provider: str, name: str, target: str) -> None:
    if target in _PROFILES or "+" in target:
        override: dict = {}
        for part in target.split("+"):
            if part not in _PROFILES:
                _config_error(f"Unknown profile '{part}' in MODELS target @{target}")
                return
            override = _merge_caps(override, _PROFILES[part])
        _TARGET_OVERRIDES[(provider, name)] = override
        return
    source = _model_index().get(target)
    if source is None:
        _config_error(f"Unknown MODELS target @{target} for {provider}/{name}")
        return
    _TARGET_OVERRIDES[(provider, name)] = capabilities(*source)
    _PRICE_SOURCE[(provider, name)] = source


def parse_models(raw: str) -> list[dict[str, Any]]:
    out, seen = [], set()
    for entry in raw.split(","):
        entry = entry.strip()
        if not entry:
            continue
        base, sep, target = entry.rpartition("@")
        if not sep:
            base, target = entry, ""
        mid, _, label = base.partition(":")
        mid = mid.strip()
        if not mid or mid in seen:
            continue
        seen.add(mid)
        provider, name = split_model(mid)
        if target.strip():
            _apply_target(provider, name, target.strip())
        caps = capabilities(provider, name)
        out.append(
            {
                "id": mid,
                "label": label.strip() or mid,
                "provider": provider,
                "supports_cache": caps["cache"],
                "effort_levels": list(caps["reasoning"]["levels"]),
                "vision": caps["vision"],
                "tools": caps["tools"],
            }
        )
    return out


def _missing(name: str) -> list[str]:
    entry = PROVIDERS[name]
    missing = []
    if not os.environ.get(entry["key_env"]):
        missing.append(entry["key_env"])
    if entry.get("base_url_env") and not entry.get("base_url"):
        missing.append(entry["base_url_env"])
    return missing


CONFIGURED = {name for name in PROVIDERS if not _missing(name)}
CONFIG_ERRORS = []


def _config_error(message: str) -> None:
    if message not in CONFIG_ERRORS:
        CONFIG_ERRORS.append(message)
        logger.warning("%s", message)


BUILTIN_MODELS = ",".join(entry["models"] for entry in PROVIDERS.values())
ALL_MODELS = parse_models(BUILTIN_MODELS + "," + os.environ.get("MODELS", ""))
MODELS = [model for model in ALL_MODELS if model["provider"] in CONFIGURED]
_requested = parse_models(os.environ.get("MODELS", ""))
for _provider in sorted({model["provider"] for model in _requested if model["provider"] not in CONFIGURED}):
    if _provider in PROVIDERS:
        _config_error(f"Provider {_provider} is not configured (set {', '.join(_missing(_provider))})")
    else:
        _config_error(f"Unknown provider {_provider}")
for _name, _model_id in (("DEFAULT_MODEL", DEFAULT_MODEL), ("DEFAULT_UTILITY_MODEL", DEFAULT_UTILITY_MODEL)):
    if not any(model["id"] == _model_id for model in MODELS):
        _config_error(f"{_name}={_model_id} is not selectable (provider not configured, or model not in MODELS)")


def _build_client(name: str) -> AsyncAnthropic | AsyncOpenAI | None:
    if name not in CONFIGURED:
        return None
    entry = PROVIDERS[name]
    key = os.environ[entry["key_env"]]
    if entry["dialect"] == "anthropic":
        return AsyncAnthropic(api_key=key, max_retries=API_MAX_RETRIES)
    kwargs = {"api_key": key, "max_retries": API_MAX_RETRIES}
    if entry.get("base_url"):
        kwargs["base_url"] = entry["base_url"]
    return AsyncOpenAI(**kwargs)


CLIENTS: dict[str, Any] = {name: _build_client(name) for name in PROVIDERS}


def resolve_model(model_id: str) -> tuple[str, str]:
    provider, model = split_model(model_id)
    entry = PROVIDERS.get(provider)
    if entry is None:
        raise LookupError(f"unknown provider: {provider}")
    if CLIENTS[provider] is None:
        raise RuntimeError(f"provider {provider} is not configured (set {', '.join(_missing(provider))})")
    return provider, model


def join_model(provider: str, model: str) -> str:
    """Inverse of split_model(): recombine a provider and bare model id for the client."""
    return model if provider == "anthropic" else f"{provider}/{model}"


# Fallback USD/million tokens for a model with no entry in its provider's `prices`, so an unpriced
# model never reads as cheaper than it is.
UNKNOWN_PRICE = (5, 25)
# A cache write is 1.25x the input rate everywhere; a cache read is 0.1x input unless the provider
# publishes a lower per-model multiplier.
CACHE_WRITE_MULTIPLIER = 1.25
CACHE_READ_MULTIPLIER = 0.1
# Anthropic's web_search tool, per 1,000 uses. No other dialect reports a hosted-search use count.
HOSTED_SEARCH_FEE_PER_1000 = 10.0


def cost(
    provider: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
    cache_read: int = 0,
    cache_write: int = 0,
    search_requests: int = 0,
    when: datetime | None = None,
) -> tuple[float, bool]:
    """USD estimate for one generation, and whether the model has a published rate."""
    price_provider, price_model = _PRICE_SOURCE.get((provider, model), (provider, model))
    entry = PROVIDERS.get(price_provider, {})
    prices = entry.get("prices", {})
    rate_in, rate_out = prices.get(price_model, UNKNOWN_PRICE)
    read_multiplier = entry.get("cache_read_multipliers", {}).get(price_model, CACHE_READ_MULTIPLIER)
    price_fn = entry.get("price")
    if price_fn is not None:
        usd = price_fn(price_model, input_tokens, output_tokens, when or datetime.now(UTC))
    else:
        usd = (input_tokens * rate_in + output_tokens * rate_out) / 1_000_000
    usd += cache_write * rate_in * CACHE_WRITE_MULTIPLIER / 1_000_000
    usd += cache_read * rate_in * read_multiplier / 1_000_000
    usd += search_requests * HOSTED_SEARCH_FEE_PER_1000 / 1000
    return usd, price_model in prices


class Spend:
    """Running token and cost total, broken down per model.

    Shared by research runs (one Spend per run) and chat (one usage frame per generation, priced
    through the same cost()).
    """

    def __init__(self):
        self.calls = self.input = self.output = self.unpriced = 0
        self.cache_read = self.cache_write = 0
        self.usd = 0.0
        self.models: dict[str, dict] = {}

    def add(self, model_id, input_tokens, output_tokens, cache_read=0, cache_write=0, search_requests=0):
        provider, model = split_model(model_id)
        usd, priced = cost(provider, model, input_tokens, output_tokens, cache_read, cache_write, search_requests)
        if not priced:
            self.unpriced += 1
        self.calls += 1
        self.input += input_tokens
        self.output += output_tokens
        self.cache_read += cache_read
        self.cache_write += cache_write
        self.usd += usd
        row = self.models.setdefault(
            model_id,
            {"calls": 0, "input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "usd": 0.0, "unpriced": 0},
        )
        row["calls"] += 1
        row["input"] += input_tokens
        row["output"] += output_tokens
        row["cache_read"] += cache_read
        row["cache_write"] += cache_write
        row["usd"] += usd
        row["unpriced"] += not priced

    def as_dict(self):
        return {
            "calls": self.calls,
            "input": self.input,
            "output": self.output,
            "cache_read": self.cache_read,
            "cache_write": self.cache_write,
            "usd": round(self.usd, 4),
            "unpriced": self.unpriced,
            "models": {k: {**v, "usd": round(v["usd"], 4)} for k, v in self.models.items()},
        }
