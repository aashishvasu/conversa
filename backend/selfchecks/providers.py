"""Selfcheck: python -m selfchecks.providers"""

import re
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace as Obj

from providers import (
    EFFORT_VALUES,
    PROVIDERS,
    Spend,
    anthropic_frame,
    anthropic_system,
    anthropic_usage,
    apply_thinking,
    capabilities,
    chat_completion_frames,
    chat_completion_usage,
    chat_completions_kwargs,
    complete_messages_kwargs,
    cost,
    field,
    join_model,
    join_system,
    openai_messages,
    parse_models,
    resolve_model,
    response_frame,
    responses_kwargs,
    responses_usage,
    split_model,
    takes_reasoning,
)
from providers.anthropic import LEGACY_EFFORT_BUDGETS
from providers.dialects import (
    REASONING_OUTPUT_FLOOR,
    _anthropic_request_tools,
    responses_request_tools,
)
from providers.registry import (
    CACHE_READ_MULTIPLIER,
    CACHE_WRITE_MULTIPLIER,
    CONFIG_ERRORS,
    DIALECTS,
    HOSTED_SEARCH_FEE_PER_1000,
    UNKNOWN_PRICE,
    clamp_effort,
)
from tools import DATETIME_TOOL, TOOL_REGISTRY

# DeepSeek off-peak fixtures (UTC): a Wednesday inside a peak window, one outside it, and a Saturday.
DS_PEAK = datetime(2026, 11, 25, 2, 0, tzinfo=UTC)
DS_OFFPEAK = datetime(2026, 11, 25, 12, 0, tzinfo=UTC)
DS_WEEKEND = datetime(2026, 11, 28, 2, 0, tzinfo=UTC)


def request(model: str, temperature: float = 1.0) -> dict:
    return {"model": model, "max_tokens": 4096, "temperature": temperature}


modern = apply_thinking(request("claude-opus-4-8"), "high", 4096)
assert modern["thinking"] == {"type": "adaptive", "display": "summarized"}, modern
assert modern["output_config"] == {"effort": "high"} and modern["max_tokens"] == max(4096, REASONING_OUTPUT_FLOOR), (
    modern
)
assert "temperature" not in modern, modern

modern = apply_thinking(request("claude-opus-4-8"), "", 4096)
assert "temperature" not in modern and "thinking" not in modern, modern

legacy = apply_thinking(request("claude-haiku-4-5"), "medium", 4096)
assert legacy["thinking"] == {"type": "enabled", "budget_tokens": 10000}, legacy
assert legacy["max_tokens"] > legacy["thinking"]["budget_tokens"], legacy
assert "output_config" not in legacy and "temperature" not in legacy, legacy
# stream() in SDK 1.3.0 takes no temperature parameter, so a legacy model's temperature rides in extra_body
legacy_cold = apply_thinking(request("claude-haiku-4-5", 0.3), "", 4096)
assert legacy_cold["extra_body"] == {"temperature": 0.3} and "temperature" not in legacy_cold, legacy_cold
assert "extra_body" not in apply_thinking(request("claude-haiku-4-5", 0.3), "medium", 4096)
assert "output_config" in apply_thinking(request("claude-future-9"), "low", 4096)
assert set(capabilities("anthropic", "claude-haiku-4-5")["reasoning"]["levels"]) == {""} | set(LEGACY_EFFORT_BUDGETS)

assert split_model("claude-opus-5") == ("anthropic", "claude-opus-5")
assert split_model("openai/gpt-5.6") == ("openai", "gpt-5.6")
assert split_model("openai/ft:org/gpt-5.6") == ("openai/ft:org", "gpt-5.6")
models = parse_models("claude-opus-5:Opus 5,openai/gpt-5.6:GPT,openai/gpt-5.6:dupe,bare-id")
assert [model["id"] for model in models] == ["claude-opus-5", "openai/gpt-5.6", "bare-id"], models
assert [model["provider"] for model in models] == ["anthropic", "openai", "anthropic"], models
assert models[1]["label"] == "GPT" and models[2]["label"] == "bare-id", models
assert models[0]["supports_cache"] and models[2]["supports_cache"], "anthropic (named or bare) supports cache"
assert not models[1]["supports_cache"], "openai does not"
assert not parse_models("nosuch/model")[0]["supports_cache"], "an unknown provider defaults to unsupported"

# Every env var a provider reads is documented in backend/.env.example, so a provider cannot silently
# read a key the user was never told to set. CLAUDE.md's provider checklist requires the pairing.
env_example = (Path(__file__).resolve().parents[1] / ".env.example").read_text(encoding="utf-8")
env_documented = set(re.findall(r"^([A-Z0-9_]+)=", env_example, re.MULTILINE))
assert set(PROVIDERS) >= {"anthropic", "compatible", "deepseek", "openai", "hyper"}, PROVIDERS
for name, entry in PROVIDERS.items():
    assert entry["dialect"] in DIALECTS and entry["key_env"] and "models" in entry, name
    assert entry.get("base_url") or name in ("anthropic", "compatible", "openai"), name
    assert entry["key_env"] in env_documented, (name, entry["key_env"])
    if entry.get("base_url_env"):
        assert entry["base_url_env"] in env_documented, (name, entry["base_url_env"])
    for model in parse_models(entry["models"]):
        assert model["provider"] == name, (name, model)
# compatible ships no built-in catalog; its models come from MODELS under the compatible/ prefix.
assert parse_models(PROVIDERS["compatible"]["models"]) == [], PROVIDERS["compatible"]["models"]
deepseek_models = {model["id"] for model in parse_models(PROVIDERS["deepseek"]["models"])}
assert deepseek_models, "deepseek provider has models"
assert cost("deepseek", "deepseek-flash", 1_000_000, 0, when=DS_PEAK) == (
    PROVIDERS["deepseek"]["prices"]["deepseek-flash"][0],
    True,
)
# DeepSeek's Responses web_search tool is v4-pro-only; flash ignores it. The record carries it per model.
assert capabilities("deepseek", "deepseek-v4-pro")["hosted_search"], "v4-pro has hosted search"
assert not capabilities("deepseek", "deepseek-flash")["hosted_search"], "flash has no hosted search"
assert capabilities("deepseek", "deepseek-flash")["vision"], "flash takes images"
assert not capabilities("deepseek", "deepseek-v4-pro")["vision"], "v4-pro does not"

assert takes_reasoning("openai", "gpt-5.6-sol") and not takes_reasoning("openai", "gpt-4o")
assert takes_reasoning("deepseek", "deepseek-v4-pro") and takes_reasoning("deepseek", "deepseek-flash")

# Acceptance: the three capability one-offs resolve from per-model data, not id lists or provider branches.
haiku = capabilities("anthropic", "claude-haiku-4-5")
assert haiku["reasoning"]["format"] == "budget" and haiku["temperature"], haiku
future = capabilities("anthropic", "claude-future-9")
assert future["reasoning"]["format"] == "adaptive" and not future["temperature"], future
gpt4o = capabilities("openai", "gpt-4o")
assert gpt4o["reasoning"]["format"] == "none" and gpt4o["temperature"], gpt4o
sol = capabilities("openai", "gpt-5.6-sol")
assert sol["reasoning"]["format"] == "effort" and not sol["temperature"], sol
# gpt-6, gpt-5.6, and gpt-5.5 list the off '' (they can be turned off); the others below cannot.
assert set(sol["reasoning"]["levels"]) == {""} | set(EFFORT_VALUES), sol
# gpt-5.5 and gpt-5-mini reject max; gpt-6 accepts it. Anthropic adaptive models take max, legacy budget models do not.
assert set(capabilities("openai", "gpt-5.5")["reasoning"]["levels"]) == {"", "low", "medium", "high"}
assert set(capabilities("openai", "gpt-6-astra")["reasoning"]["levels"]) == set(EFFORT_VALUES)
assert set(capabilities("anthropic", "claude-opus-5")["reasoning"]["levels"]) == {""} | set(EFFORT_VALUES)
assert set(capabilities("anthropic", "claude-haiku-4-5")["reasoning"]["levels"]) == {"", "low", "medium", "high"}
assert capabilities("deepseek", "deepseek-v4-pro")["reasoning"]["levels"] == ("", "low", "high", "max")
assert gpt4o["reasoning"]["levels"] == ("",), gpt4o
gpt4o_resp = responses_kwargs("openai", "gpt-4o", [], None, 20, "", 0.7)
assert gpt4o_resp["temperature"] == 0.7 and "reasoning" not in gpt4o_resp, gpt4o_resp
v4pro_tools = responses_request_tools("deepseek", "deepseek-v4-pro", None, hosted_search=True)
assert v4pro_tools == [{"type": capabilities("deepseek", "deepseek-v4-pro")["hosted_search"]}], v4pro_tools
assert responses_request_tools("deepseek", "deepseek-flash", None, hosted_search=True) == [], (
    "flash emits no hosted tool"
)

# clamp_effort coerces a requested effort onto the model's levels; the frontend clampEffort mirrors it.
# The off '' resolves only when the model lists it; a non-off request never degrades to off unless the
# model has no non-off levels.
assert clamp_effort(EFFORT_VALUES, "") == "low", "off not listed degrades to the lowest non-off level"
assert clamp_effort(("", "low", "high"), "") == "", "off passes through when the model lists it"
assert clamp_effort(("",), "") == "", "a model offering only off stays off"
assert clamp_effort((), "high") == "", "a model with no levels degrades to off"
assert clamp_effort(("low", "high"), "high") == "high", "a supported level is unchanged"
assert clamp_effort(("low",), "high") == "low", "an unsupported level drops to the highest at or below it"
assert clamp_effort(("medium", "high"), "low") == "medium", "with none at or below, the lowest supported wins"
assert clamp_effort(("low", "high", "max"), "max") == "max", "max passes through when supported"
assert clamp_effort(("low", "high"), "max") == "high", "max drops to high when the model lacks it"
assert clamp_effort(("low", "high", "max"), "medium") == "low", "medium drops to low on a low/high/max model"

# Backend and frontend clamps agree on identical cases (the same list lives in
# frontend/src/selfchecks/settings.selfcheck.js under the shared-effort-cases comment; keep them in sync).
_FE_CASES = [
    (("", "low", "medium", "high"), "", ""),
    (("low", "medium", "high"), "", "low"),
    (("", "low", "high"), "medium", "low"),
    (("low", "medium", "high"), "high", "high"),
    (("",), "low", ""),
    (("medium", "high"), "low", "medium"),
    (("", "low", "high", "max"), "", ""),
    (("low", "high"), "", "low"),
]
for _levels, _effort, _wanted in _FE_CASES:
    assert clamp_effort(_levels, _effort) == _wanted, (_levels, _effort, clamp_effort(_levels, _effort))

# parse_models surfaces the off '' in effort_levels exactly when the model can be turned off.
assert "" in parse_models("openai/gpt-6-luna")[0]["effort_levels"], "a model that can turn off lists ''"
assert "" in parse_models("openai/gpt-4o")[0]["effort_levels"], "a format-none model lists only off"
assert "" not in parse_models("openai/gpt-6.2-sol")[0]["effort_levels"], "a model that cannot turn off omits ''"
assert "" not in parse_models("openai/gpt-5-mini")[0]["effort_levels"], "a gpt-5 family model cannot turn off"

# responses_kwargs: an off effort sends {"effort": "none"} only for a model listing the off ''; otherwise it
# sends the model's lowest non-off level and never "none"; a format-none model carries no reasoning key.
for _model in ("gpt-6-luna", "deepseek-flash"):
    _k = responses_kwargs(("openai" if _model == "gpt-6-luna" else "deepseek"), _model, [], None, 20, "", 0.7)
    assert _k["reasoning"] == {"effort": "none"}, (_model, _k)
_k = responses_kwargs("hyper", "glm-5.3", [], None, 20, "", 0.7)
assert _k["reasoning"] == {"effort": "none"}, _k
for _model in ("gpt-6.2-sol", "gpt-5-mini"):
    _k = responses_kwargs("openai", _model, [], None, 20, "", 0.7)
    assert _k["reasoning"] == {"effort": "low", "summary": "auto"} and _k["reasoning"]["effort"] != "none", _k
    assert _k["max_output_tokens"] == max(20, REASONING_OUTPUT_FLOOR), _k

blocks = anthropic_system(["stable", "volatile"])
assert blocks == [
    {"type": "text", "text": "stable", "cache_control": {"type": "ephemeral"}},
    {"type": "text", "text": "volatile"},
], blocks
assert anthropic_system("plain") == "plain"
assert anthropic_system(["stable", ""]) == [{"type": "text", "text": "stable", "cache_control": {"type": "ephemeral"}}]

chat = chat_completions_kwargs(
    "some-model", [{"role": "user", "content": "hi"}], ["stable", "volatile"], 2048, temperature=0.3
)
assert chat["messages"][0] == {"role": "system", "content": "stable\n\nvolatile"}, chat
assert chat["messages"][1]["content"] == "hi" and chat["temperature"] == 0.3, chat
assert "temperature" not in chat_completions_kwargs("some-model", [], None, 2048)
responses = responses_kwargs("deepseek", "deepseek-v4-pro", [{"role": "user", "content": "hi"}], None, 20, "", 0.5)
assert responses["reasoning"] == {"effort": "none"} and "temperature" not in responses, responses
responses = responses_kwargs("deepseek", "deepseek-v4-pro", [], None, 20, "low", 0.5)
assert responses["reasoning"] == {"effort": "low", "summary": "auto"}, responses
assert responses["max_output_tokens"] == max(20, REASONING_OUTPUT_FLOOR), responses
assert join_system(["stable", ""]) == "stable" and join_system("plain") == "plain"
vision = [
    {
        "role": "user",
        "content": [
            {"type": "image", "source": {"type": "base64", "media_type": "image/webp", "data": "DATA"}},
            {"type": "text", "text": "look"},
        ],
    }
]
assert openai_messages(vision, True)[0]["content"] == [
    {"type": "input_image", "image_url": "data:image/webp;base64,DATA"},
    {"type": "input_text", "text": "look"},
]
assert openai_messages(vision, False)[0]["content"] == [
    {"type": "image_url", "image_url": {"url": "data:image/webp;base64,DATA"}},
    {"type": "text", "text": "look"},
]

# Preparation uses the same dialect conversion as chat, despite being a non-streaming call.
prepared_anthropic = complete_messages_kwargs("anthropic", "claude-opus-4-8", vision, ["stable", "volatile"], 1024, "")
assert prepared_anthropic["system"] == anthropic_system(["stable", "volatile"]), prepared_anthropic
assert prepared_anthropic["messages"] == vision, prepared_anthropic
prepared_responses = complete_messages_kwargs("deepseek", "deepseek-v4-pro", vision, ["stable", "volatile"], 1024, "")
assert prepared_responses["input"] == [
    {"role": "system", "content": "stable\n\nvolatile"},
    *openai_messages(vision, True),
], prepared_responses
assert "instructions" not in prepared_responses, prepared_responses
assert prepared_responses["reasoning"] == {"effort": "none"}, prepared_responses
prepared_chat = complete_messages_kwargs("compatible", "some-model", vision, ["stable", "volatile"], 1024, "")
assert prepared_chat["messages"] == [
    {"role": "system", "content": "stable\n\nvolatile"},
    *openai_messages(vision, False),
], prepared_chat

assert anthropic_frame(Obj(type="content_block_delta", delta=Obj(type="text_delta", text="hello"))) == {"text": "hello"}
assert anthropic_frame(Obj(type="content_block_delta", delta=Obj(type="thinking_delta", thinking="hmm"))) == {
    "think": "hmm"
}
assert anthropic_frame(
    Obj(
        type="content_block_stop",
        content_block={"type": "server_tool_use", "name": "web_fetch", "input": {"url": "https://example.com"}},
    )
) == {"fetch": "https://example.com"}

assert response_frame(Obj(type="response.output_text.delta", delta="hello")) == {"text": "hello"}
assert response_frame(Obj(type="response.reasoning_text.delta", delta="hmm")) == {"think": "hmm"}
assert response_frame(Obj(type="response.reasoning_summary_text.delta", delta="summary")) == {"think": "summary"}
assert response_frame(
    Obj(
        type="response.output_item.done",
        item={"type": "web_search_call", "action": {"type": "search", "query": "kettle"}},
    )
) == {"search": "kettle"}
assert response_frame(
    Obj(
        type="response.output_text.annotation.added",
        annotation={"type": "url_citation", "title": "Kettles", "url": "https://example.com/kettle"},
    )
) == {"results": [{"title": "Kettles", "url": "https://example.com/kettle"}]}
assert (
    response_frame(Obj(type="response.incomplete", response={"incomplete_details": {"reason": "max_output_tokens"}}))
    is None
)
assert response_frame(
    Obj(type="response.incomplete", response={"incomplete_details": {"reason": "content_filter"}})
) == {"error": "incomplete response: content_filter"}
assert response_frame(Obj(type="response.failed", response={"error": {"message": "Invalid schema"}})) == {
    "error": "failed response: Invalid schema"
}

frames = chat_completion_frames(Obj(choices=[Obj(delta={"reasoning_content": "hmm", "content": "answer"})]))
assert frames == [{"think": "hmm"}, {"text": "answer"}], frames
assert chat_completion_frames(Obj(choices=[])) == []
assert field({"type": "url_citation"}, "type") == "url_citation"
assert field(Obj(type="url_citation"), "type") == "url_citation"

try:
    resolve_model("missing/model")
    raise AssertionError("unknown provider accepted")
except LookupError:
    pass

# join_model is split_model's inverse.
assert join_model(*split_model("claude-opus-5")) == "claude-opus-5"
assert join_model(*split_model("openai/gpt-5.6")) == "openai/gpt-5.6"
assert join_model("anthropic", "claude-x") == "claude-x"
assert join_model("openai", "gpt-x") == "openai/gpt-x"

# cost(): base rate, then each of cache write, cache read, and hosted search priced independently.
#  expectations are computed from the provider's own rate table and multipliers, so a price edit
# moves both sides together while an edit to the cost() formula still fails.
usd, priced = cost("anthropic", "claude-sonnet-5", 2_000_000, 1_000_000)
rate_in, rate_out = PROVIDERS["anthropic"]["prices"]["claude-sonnet-5"]
assert priced and usd == 2 * rate_in + rate_out, usd  # unequal counts: a swapped in/out rate fails
usd, _ = cost("anthropic", "claude-sonnet-5", 0, 0, cache_write=1_000_000)
assert usd == rate_in * CACHE_WRITE_MULTIPLIER, usd
usd, _ = cost("anthropic", "claude-sonnet-5", 0, 0, cache_read=1_000_000)
assert usd == rate_in * CACHE_READ_MULTIPLIER, usd
# Every published per-model read override prices at its own multiplier instead of the default.
for model, multiplier in PROVIDERS["anthropic"]["cache_read_multipliers"].items():
    usd, _ = cost("anthropic", model, 0, 0, cache_read=1_000_000)
    assert usd == PROVIDERS["anthropic"]["prices"][model][0] * multiplier, (model, usd)
# A provider with no override table uses the default read multiplier.
usd, _ = cost("openai", "gpt-6-astra", 0, 0, cache_read=1_000_000)
assert usd == PROVIDERS["openai"]["prices"]["gpt-6-astra"][0] * CACHE_READ_MULTIPLIER, usd
usd, _ = cost("anthropic", "claude-sonnet-5", 0, 0, search_requests=1000)
assert usd == HOSTED_SEARCH_FEE_PER_1000, usd
usd, priced = cost("anthropic", "unknown-model-xyz", 1_000_000, 1_000_000)
assert not priced and usd == sum(UNKNOWN_PRICE), usd

# DeepSeek off-peak: peak windows price flat, everything else (weekends included) is half.
ds_in, ds_out = PROVIDERS["deepseek"]["prices"]["deepseek-v4-pro"]
ds_flat = (2_000_000 * ds_in + 1_000_000 * ds_out) / 1_000_000
peak_usd, _ = cost("deepseek", "deepseek-v4-pro", 2_000_000, 1_000_000, when=DS_PEAK)
off_usd, _ = cost("deepseek", "deepseek-v4-pro", 2_000_000, 1_000_000, when=DS_OFFPEAK)
weekend_usd, _ = cost("deepseek", "deepseek-v4-pro", 2_000_000, 1_000_000, when=DS_WEEKEND)
assert peak_usd == ds_flat, peak_usd
assert off_usd == peak_usd / 2, off_usd
assert weekend_usd == peak_usd / 2, weekend_usd

# @target in MODELS: a model copy takes its target's record and price; profiles union and inherit the rest.
parse_models("openai/slice4-copy:Copy@gpt-6.2-sol")
assert capabilities("openai", "slice4-copy") == capabilities("openai", "gpt-6.2-sol"), (
    "a model copy equals its target's record"
)
assert cost("openai", "slice4-copy", 1_000_000, 1_000_000) == cost("openai", "gpt-6.2-sol", 1_000_000, 1_000_000), (
    "a model copy prices like its target"
)

parse_models("openai/slice4-prof:Prof@tools+vision")
prof = capabilities("openai", "slice4-prof")
unset = capabilities("openai", "slice4-unset")
assert prof["tools"] and prof["vision"], "combined profiles enable both capabilities"
assert prof["reasoning"] == unset["reasoning"] and prof["cache"] == unset["cache"], "fields no profile names inherit"

parse_models("openai/slice4-reason:Reason@reasoning")
assert takes_reasoning("openai", "slice4-reason"), "the reasoning profile enables reasoning"
assert capabilities("openai", "slice4-reason")["reasoning"]["levels"] == EFFORT_VALUES, (
    "reasoning levels come from the exported constant"
)
assert not capabilities("openai", "slice4-reason")["temperature"], "the reasoning profile drops temperature"

parse_models("openai/slice4-bad:Bad@not-a-real-target")
assert any("not-a-real-target" in error for error in CONFIG_ERRORS), "an unknown target is a config error"

# Spend: totals plus a per-model breakdown, so as_dict() answers both the sidebar's total and a future per-model view.
spend = Spend()
spend.add("claude-haiku-4-5", 100, 50)
spend.add("claude-haiku-4-5", 200, 0, cache_read=500)
spend.add("openai/gpt-5.6-luna", 10, 10)
d = spend.as_dict()
assert d["calls"] == 3 and d["input"] == 310 and d["output"] == 60, d
assert d["cache_read"] == 500, d
assert set(d["models"]) == {"claude-haiku-4-5", "openai/gpt-5.6-luna"}, d
assert d["models"]["claude-haiku-4-5"]["calls"] == 2, d
spend.add("openai/some-unknown-model", 0, 100)
assert spend.as_dict()["models"]["openai/some-unknown-model"]["unpriced"] == 1, spend.as_dict()
assert spend.as_dict()["models"]["claude-haiku-4-5"]["unpriced"] == 0, "a priced model's row is not flagged"

# anthropic_usage: cache and hosted-search counts alongside tokens, from message.usage.
assert anthropic_usage(
    Obj(
        input_tokens=10,
        output_tokens=5,
        cache_read_input_tokens=3,
        cache_creation_input_tokens=2,
        server_tool_use=Obj(web_search_requests=1),
    )
) == {"input": 10, "output": 5, "cache_read": 3, "cache_write": 2, "search_requests": 1}
assert (
    anthropic_usage(
        Obj(
            input_tokens=10,
            output_tokens=5,
            cache_read_input_tokens=0,
            cache_creation_input_tokens=0,
            server_tool_use=None,
        )
    )["search_requests"]
    == 0
)

# responses_usage: terminal events carry usage, including a truncated one that already billed tokens.
assert responses_usage(Obj(type="response.output_text.delta", delta="x")) is None
assert responses_usage(
    Obj(type="response.incomplete", response={"usage": {"input_tokens": 8, "output_tokens": 0}})
) == {"input": 8, "output": 0, "cache_read": 0, "cache_write": 0, "search_requests": 0}
usage = responses_usage(
    Obj(
        type="response.completed",
        response={
            "usage": {
                "input_tokens": 8,
                "output_tokens": 4,
                "input_tokens_details": {"cached_tokens": 6, "cache_write_tokens": 1},
            }
        },
    )
)
assert usage == {"input": 8, "output": 4, "cache_read": 6, "cache_write": 1, "search_requests": 0}, usage

# chat_completion_usage: only the final chunk (stream_options include_usage) carries usage.
assert chat_completion_usage(Obj(choices=[], usage=None)) is None
usage = chat_completion_usage(
    Obj(
        choices=[],
        usage={
            "prompt_tokens": 8,
            "completion_tokens": 4,
            "prompt_tokens_details": {"cached_tokens": 6, "cache_write_tokens": 1},
        },
    )
)
assert usage == {"input": 8, "output": 4, "cache_read": 6, "cache_write": 1, "search_requests": 0}, usage

# Provider tool schema filtering and colliding capabilities prevention
anthropic_tools_filtered = _anthropic_request_tools(
    "anthropic", "claude-opus-4-8", [DATETIME_TOOL], hosted_search=True, hosted_fetch=False
)
assert [t["name"] for t in anthropic_tools_filtered] == ["datetime", "web_search"], anthropic_tools_filtered
assert not any(t.get("name") == "web_fetch" for t in anthropic_tools_filtered), anthropic_tools_filtered
assert not any(t.get("name") == "calculator" for t in anthropic_tools_filtered), "disabled tools are omitted"

# Colliding capability: app search_web prevents hosted web_search
search_tool = TOOL_REGISTRY["search_web"]
colliding_anthropic = _anthropic_request_tools("anthropic", "claude-opus-4-8", [search_tool], hosted_search=True)
assert [t["name"] for t in colliding_anthropic] == ["search_web"], colliding_anthropic

responses_tools_filtered = responses_request_tools("openai", "gpt-5.6-sol", [DATETIME_TOOL], hosted_search=True)
assert len(responses_tools_filtered) == 2, responses_tools_filtered
assert any(t.get("name") == "datetime" for t in responses_tools_filtered)
assert any(t.get("type") == PROVIDERS["openai"]["search_tool"] for t in responses_tools_filtered)

colliding_responses = responses_request_tools("openai", "gpt-5.6-sol", [search_tool], hosted_search=True)
assert len(colliding_responses) == 1 and colliding_responses[0].get("name") == "search_web"

# Chat completions kwargs stays tool-free
chat_kwargs = chat_completions_kwargs("some-model", [], None, 1000)
assert "tools" not in chat_kwargs

# Hyper provider: registered with dialect "responses"; PRICES keys match model ids from the models string.
hyper_models = {split_model(model["id"])[1] for model in parse_models(PROVIDERS["hyper"]["models"])}
assert hyper_models, "hyper provider has models"
assert set(PROVIDERS["hyper"]["prices"].keys()) == hyper_models, "PRICES keys match model ids"

# Every hyper model's capability record: reasoning levels subset of EFFORT_VALUES plus the off ''; effort-format models have non-empty levels.
for model_id in hyper_models:
    caps = capabilities("hyper", model_id)
    assert set(caps["reasoning"]["levels"]).issubset({""} | set(EFFORT_VALUES)), (model_id, caps["reasoning"]["levels"])
    if caps["reasoning"]["format"] != "none":
        assert caps["reasoning"]["levels"], (model_id, "effort-format model has empty levels")

# responses_kwargs carries reasoning.effort "max" for deepseek-v4.1-flash-1017.
resp = responses_kwargs("hyper", "deepseek-v4.1-flash-1017", [], None, 100, "max", 0.7)
assert resp["reasoning"]["effort"] == "max", resp

# An off effort turns reasoning off only for a model that lists the off ''; qwen3.8-2.4t-a95b can turn off
# through its qwen family, and prism (format none) carries no reasoning key at any effort.
qwen_flash = responses_kwargs("hyper", "qwen3.8-flash", [], None, 20, "", 0.7)
assert qwen_flash["reasoning"]["effort"] == "none", qwen_flash
qwen_24t = responses_kwargs("hyper", "qwen3.8-2.4t-a95b", [], None, 20, "", 0.7)
assert qwen_24t["reasoning"]["effort"] == "none", qwen_24t
prism_none = responses_kwargs("hyper", "prism", [], None, 20, "", 0.7)
assert "reasoning" not in prism_none, prism_none
prism_max = responses_kwargs("hyper", "prism", [], None, 20, "max", 0.7)
assert "reasoning" not in prism_max, prism_max

# clamp_effort on deepseek-v4.1-flash-1017's levels maps "medium" to "low" (its levels are low/high/max).
deepseek_caps = capabilities("hyper", "deepseek-v4.1-flash-1017")
assert deepseek_caps["reasoning"]["levels"] == ("", "low", "high", "max"), deepseek_caps["reasoning"]["levels"]
assert clamp_effort(deepseek_caps["reasoning"]["levels"], "medium") == "low"

# cache_read_multipliers keys equal PRICES keys; every value in (0, 1].
hyper_prices = PROVIDERS["hyper"]["prices"]
hyper_multipliers = PROVIDERS["hyper"]["cache_read_multipliers"]
assert set(hyper_multipliers.keys()) == set(hyper_prices.keys()), "cache_read_multipliers keys match PRICES keys"
for model, mult in hyper_multipliers.items():
    assert 0 < mult <= 1, (model, mult)

print("providers selfcheck OK")
