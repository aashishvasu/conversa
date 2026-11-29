"""The three provider wire protocols, normalized to conversa event dictionaries."""

from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any

from config.constants import DEFAULT_MAX_TOKENS
from public_error import error_frame
from tools import ConversaTool

from .anthropic import LEGACY_EFFORT_BUDGETS
from .registry import CLIENTS, PROVIDERS, capabilities, clamp_effort, resolve_model
from .tool_use import (
    _anthropic_request_tools,
    _AnthropicToolDeltas,
    _ChatCompletionsToolDeltas,
    _prefer_streamed_arguments,
    _ResponsesToolDeltas,
    anthropic_tool_calls,
    chat_completions_tools,
    field,
    responses_request_tools,
    responses_tool_calls,
)

REASONING_OUTPUT_FLOOR = 32000
# Terminal Responses events. Incomplete and failed still carry usage for tokens already billed.
RESPONSE_END_EVENTS = ("response.completed", "response.incomplete", "response.failed")


def apply_thinking(kwargs: dict, effort: str, max_tokens: int) -> dict:
    """Attach Anthropic thinking config to a request kwargs dict."""
    record = capabilities("anthropic", kwargs["model"])
    # The SDK stream() has no temperature parameter. Models that accept it take it via extra_body when
    # not thinking; thinking rejects it, so it is dropped there.
    if (temperature := kwargs.pop("temperature", None)) is not None and record["temperature"] and not effort:
        kwargs["extra_body"] = {**(kwargs.get("extra_body") or {}), "temperature": temperature}
    if not effort:
        return kwargs
    if record["reasoning"]["format"] == "budget":
        budget = LEGACY_EFFORT_BUDGETS[effort]
        kwargs["max_tokens"] = max(max_tokens, budget + DEFAULT_MAX_TOKENS)
        kwargs["thinking"] = {"type": "enabled", "budget_tokens": budget}
    else:
        kwargs["thinking"] = {"type": "adaptive", "display": "summarized"}
        kwargs["output_config"] = {"effort": effort}
        kwargs["max_tokens"] = max(max_tokens, REASONING_OUTPUT_FLOOR)
    return kwargs


def takes_reasoning(provider: str, model: str) -> bool:
    return capabilities(provider, model)["reasoning"]["format"] != "none"


def join_system(system: str | list[str] | None) -> str | None:
    return "\n\n".join(part for part in system if part) if isinstance(system, list) else system


def responses_input(system: str | list[str] | None, items: list[dict]) -> list[dict]:
    # The system prompt is a `system` input item because Hyper's Responses endpoint drops the `instructions` parameter, while OpenAI, DeepSeek, and Hyper all read the item.
    text = join_system(system)
    return [{"role": "system", "content": text}, *items] if text else items


def anthropic_system(system: str | list[str] | None) -> str | list[dict] | None:
    """Convert [stable, volatile] into Anthropic blocks, caching the stable half."""
    if not isinstance(system, list):
        return system
    return [
        {"type": "text", "text": text, **({"cache_control": {"type": "ephemeral"}} if index == 0 else {})}
        for index, text in enumerate(system)
        if text
    ]


def chat_completions_kwargs(
    model: str,
    messages: list[dict],
    system: str | list[str] | None,
    max_tokens: int,
    temperature: float | None = None,
    app_tools: list[ConversaTool] | None = None,
) -> dict:
    if system:
        messages = [{"role": "system", "content": join_system(system)}, *messages]
    kwargs = {"model": model, "messages": messages, "max_tokens": max_tokens}
    if temperature is not None:
        kwargs["temperature"] = temperature
    if app_tools:
        kwargs["tools"] = chat_completions_tools(app_tools)
    return kwargs


def anthropic_frame(event: Any) -> dict | None:
    if event.type == "content_block_delta":
        if event.delta.type == "text_delta":
            return {"text": event.delta.text}
        if event.delta.type == "thinking_delta":
            return {"think": event.delta.thinking}
    if event.type != "content_block_stop":
        return None
    block = event.content_block
    if field(block, "type") == "server_tool_use":
        key = "fetch" if field(block, "name") == "web_fetch" else "search"
        value = field(block, "input").get("url" if key == "fetch" else "query")
        return {key: value}
    if field(block, "type") == "web_search_tool_result" and isinstance(field(block, "content"), list):
        links = [
            {"title": field(result, "title"), "url": field(result, "url")}
            for result in block.content
            if field(result, "type") == "web_search_result"
        ]
        return {"results": links} if links else None
    return None


def anthropic_usage(usage: object) -> dict:
    tool = field(usage, "server_tool_use")
    return {
        "input": field(usage, "input_tokens") or 0,
        "output": field(usage, "output_tokens") or 0,
        "cache_read": field(usage, "cache_read_input_tokens") or 0,
        "cache_write": field(usage, "cache_creation_input_tokens") or 0,
        "search_requests": (field(tool, "web_search_requests") or 0) if tool else 0,
    }


def _cache_fields(details: object | None) -> tuple[int, int]:
    if not details:
        return 0, 0
    return field(details, "cached_tokens") or 0, field(details, "cache_write_tokens") or 0


def response_frame(event: object) -> dict | None:
    event_type = field(event, "type") or ""
    if event_type == "response.output_text.delta":
        return {"text": field(event, "delta")}
    if event_type in ("response.reasoning_summary_text.delta", "response.reasoning_text.delta"):
        return {"think": field(event, "delta")}
    if event_type == "response.output_item.done":
        item = field(event, "item")
        content = field(item, "content")
        if isinstance(content, list) and any(field(part, "type") == "refusal" for part in content):
            return error_frame("refusal", code="provider_error")
        action = field(item, "action") if field(item, "type") == "web_search_call" else None
        if action is not None:
            if field(action, "type") == "open_page":
                return {"fetch": field(action, "url")}
            if field(action, "query"):
                return {"search": field(action, "query")}
    if event_type == "response.output_text.annotation.added":
        annotation = field(event, "annotation")
        if field(annotation, "type") == "url_citation":
            link = {"title": field(annotation, "title"), "url": field(annotation, "url")}
            return {"results": [link]}
    if event_type == "response.incomplete":
        details = field(field(event, "response"), "incomplete_details")
        reason = field(details, "reason") or "unspecified"
        # output-cap truncation keeps the partial text, matching Anthropic's max_tokens stop, every other incomplete reason leaves no usable output and stays an error.
        return None if reason == "max_output_tokens" else {"error": f"incomplete response: {reason}"}
    if event_type == "response.failed":
        error = field(field(event, "response"), "error")
        return {"error": f"failed response: {field(error, 'message') or error or 'unspecified'}"}
    if event_type == "error":
        return {"error": str(field(event, "message") or event)}
    return None


def responses_usage_from(usage: object) -> dict:
    cache_read, cache_write = _cache_fields(field(usage, "input_tokens_details"))
    return {
        "input": field(usage, "input_tokens") or 0,
        "output": field(usage, "output_tokens") or 0,
        "cache_read": cache_read,
        "cache_write": cache_write,
        "search_requests": 0,
    }


def responses_usage(event: object) -> dict | None:
    if field(event, "type") not in RESPONSE_END_EVENTS:
        return None
    usage = field(field(event, "response"), "usage")
    return responses_usage_from(usage) if usage else None


def chat_completion_frames(chunk: Any) -> list[dict]:
    if not chunk.choices:
        return []
    delta = chunk.choices[0].delta
    frames = []
    if field(delta, "reasoning_content"):
        frames.append({"think": field(delta, "reasoning_content")})
    if field(delta, "content"):
        frames.append({"text": field(delta, "content")})
    return frames


def chat_completion_usage_from(usage: object) -> dict:
    cache_read, cache_write = _cache_fields(field(usage, "prompt_tokens_details"))
    return {
        "input": field(usage, "prompt_tokens") or 0,
        "output": field(usage, "completion_tokens") or 0,
        "cache_read": cache_read,
        "cache_write": cache_write,
        "search_requests": 0,
    }


def chat_completion_usage(chunk: object) -> dict | None:
    usage = field(chunk, "usage")
    return chat_completion_usage_from(usage) if usage else None


async def _anthropic_stream(
    provider: str,
    model: str,
    messages: list[dict],
    system: str | list[str] | None,
    max_tokens: int,
    effort: str,
    temperature: float,
    app_tools: list[ConversaTool] | None = None,
    hosted_search: bool = False,
    hosted_fetch: bool = False,
) -> AsyncIterator[dict]:
    entry = PROVIDERS[provider]
    kwargs = {"model": model, "max_tokens": max_tokens, "temperature": temperature, "messages": messages}
    apply_thinking(kwargs, effort, max_tokens)
    if system:
        kwargs["system"] = anthropic_system(system)
    if tools := _anthropic_request_tools(provider, model, app_tools, hosted_search, hosted_fetch):
        kwargs["tools"] = tools
        if any(t.get("name") == "web_fetch" for t in tools) and entry.get("fetch_beta"):
            kwargs["extra_headers"] = {"anthropic-beta": entry["fetch_beta"]}
    deltas = _AnthropicToolDeltas()
    async with CLIENTS[provider].messages.stream(**kwargs) as stream:
        async for event in stream:
            deltas.add(event)
            if frame := anthropic_frame(event):
                yield frame
        message = await stream.get_final_message()
    if message is None:
        yield error_frame("provider_error", code="provider_error")
        return
    yield {"_usage": anthropic_usage(message.usage)}
    parsed_calls = anthropic_tool_calls(message)
    yield {
        "_response": message,
        "_tool_calls": _prefer_streamed_arguments(parsed_calls, deltas.parsed()) if parsed_calls else deltas.parsed(),
    }


def openai_messages(messages: list[dict], responses: bool) -> list[dict]:
    text_type = "input_text" if responses else "text"
    image_type = "input_image" if responses else "image_url"
    out = []
    for message in messages:
        content = message["content"]
        if isinstance(content, str):
            out.append(message)
            continue
        parts = []
        for block in content:
            if block["type"] == "text":
                parts.append({"type": text_type, "text": block["text"]})
            else:
                source = block["source"]
                url = f"data:{source['media_type']};base64,{source['data']}"
                parts.append(
                    {"type": image_type, "image_url": url}
                    if responses
                    else {"type": image_type, "image_url": {"url": url}}
                )
        out.append({**message, "content": parts})
    return out


def responses_kwargs(
    provider: str,
    model: str,
    messages: list[dict],
    system: str | list[str] | None,
    max_tokens: int,
    effort: str,
    temperature: float,
    app_tools: list[ConversaTool] | None = None,
    hosted_search: bool = False,
    input_items: list[dict] | None = None,
) -> dict:
    kwargs = {
        "model": model,
        "input": responses_input(system, input_items if input_items is not None else openai_messages(messages, True)),
        "max_output_tokens": max_tokens,
        "stream": True,
    }
    _effort_reasoning(kwargs, provider, model, effort, max_tokens, summary=True, temperature=temperature)
    if tools := responses_request_tools(provider, model, app_tools, hosted_search):
        kwargs["tools"] = tools
    return kwargs


def _effort_reasoning(
    kwargs: dict,
    provider: str,
    model: str,
    effort: str,
    max_tokens: int,
    summary: bool = False,
    temperature: float | None = None,
) -> dict:
    """Resolve reasoning effort for a Responses request; a format-`none` id takes temperature when offered.

    An off effort ("") resolves through clamp_effort, so it becomes off only for a model that lists the
    off '' in its levels; a model that cannot be off instead sends its lowest non-off level. Non-off
    efforts pass through unclamped. Streaming (summary) requests carry the "summary": "auto" field.
    """
    record = capabilities(provider, model)
    if record["reasoning"]["format"] == "none":
        if temperature is not None:
            kwargs["temperature"] = temperature
        return kwargs
    resolved = effort or clamp_effort(record["reasoning"]["levels"], "")
    if resolved:
        kwargs["reasoning"] = {"effort": resolved, **({"summary": "auto"} if summary else {})}
        kwargs["max_output_tokens"] = max(max_tokens, REASONING_OUTPUT_FLOOR)
    else:
        kwargs["reasoning"] = {"effort": "none"}
    return kwargs


async def _responses_stream(
    provider: str,
    model: str,
    messages: list[dict],
    system: str | list[str] | None,
    max_tokens: int,
    effort: str,
    temperature: float,
    app_tools: list[ConversaTool] | None = None,
    hosted_search: bool = False,
    input_items: list[dict] | None = None,
) -> AsyncIterator[dict]:
    stream = await CLIENTS[provider].responses.create(
        **responses_kwargs(
            provider,
            model,
            messages,
            system,
            max_tokens,
            effort,
            temperature,
            app_tools=app_tools,
            hosted_search=hosted_search,
            input_items=input_items,
        )
    )
    deltas = _ResponsesToolDeltas()
    response = None
    completed = False
    terminal = False
    failure = None
    try:
        async for event in stream:
            event_type = field(event, "type")
            deltas.add(event)
            if event_type in RESPONSE_END_EVENTS:
                terminal = True
                if event_type in ("response.completed", "response.incomplete"):
                    response = field(event, "response")
                completed = event_type == "response.completed"
            if usage := responses_usage(event):
                yield {"_usage": usage}
            if frame := response_frame(event):
                if frame.get("error") is not None:
                    failure = frame
                elif failure is None:
                    yield frame
    finally:
        if close := getattr(stream, "close", None):
            await close()
    if failure:
        yield failure
        return
    if not terminal:
        yield error_frame("provider_error", code="provider_error")
        return
    parsed_calls = responses_tool_calls(response) if completed and response else []
    yield {
        "_response": response,
        "_tool_calls": _prefer_streamed_arguments(parsed_calls, deltas.parsed()) if parsed_calls else [],
    }


async def _chat_completions_stream(
    provider: str,
    model: str,
    messages: list[dict],
    system: str | list[str] | None,
    max_tokens: int,
    _effort: str,
    temperature: float,
    app_tools: list[ConversaTool] | None = None,
    **_kwargs,
) -> AsyncIterator[dict]:
    kwargs = chat_completions_kwargs(
        model, openai_messages(messages, False), system, max_tokens, temperature, app_tools
    )
    kwargs["stream_options"] = {"include_usage": True}
    stream = await CLIENTS[provider].chat.completions.create(stream=True, **kwargs)
    deltas = _ChatCompletionsToolDeltas()
    response = None
    failure = None
    try:
        async for chunk in stream:
            deltas.add(chunk)
            choices = field(chunk, "choices")
            reason = field(choices[0], "finish_reason") if isinstance(choices, list) and choices else None
            if reason is not None:
                response = SimpleNamespace(choices=[SimpleNamespace(finish_reason=reason, message=deltas.message())])
                if reason == "content_filter":
                    failure = error_frame("provider_error", code="provider_error")
            if usage := chat_completion_usage(chunk):
                yield {"_usage": usage}
            if failure is None:
                for frame in chat_completion_frames(chunk):
                    yield frame
    finally:
        if close := getattr(stream, "close", None):
            await close()
    if failure:
        yield failure
    elif response is None:
        yield error_frame("provider_error", code="provider_error")
    else:
        yield {"_response": response, "_tool_calls": deltas.parsed()}


def complete_messages_kwargs(
    provider: str, model: str, messages: list[dict], system: str | list[str] | None, max_tokens: int, effort: str
) -> dict:
    """Build one non-streaming completion request from assembled chat context."""
    dialect = PROVIDERS[provider]["dialect"]
    if dialect == "anthropic":
        kwargs = {"model": model, "max_tokens": max_tokens, "messages": messages}
        if system:
            kwargs["system"] = anthropic_system(system)
        return apply_thinking(kwargs, effort, max_tokens)
    if dialect == "responses":
        kwargs = {
            "model": model,
            "input": responses_input(system, openai_messages(messages, True)),
            "max_output_tokens": max_tokens,
        }
        _effort_reasoning(kwargs, provider, model, effort, max_tokens)
        return kwargs
    return chat_completions_kwargs(model, openai_messages(messages, False), system, max_tokens)


async def complete_messages(
    model_id: str, system: str | list[str] | None, messages: list[dict], max_tokens: int = 2048, effort: str = ""
) -> str:
    """Complete an already assembled conversation without flattening its context."""
    provider, model = resolve_model(model_id)
    api = CLIENTS[provider]
    kwargs = complete_messages_kwargs(provider, model, messages, system, max_tokens, effort)
    if PROVIDERS[provider]["dialect"] == "anthropic":
        async with api.messages.stream(**kwargs) as stream:
            message = await stream.get_final_message()
        return "".join(block.text for block in message.content if block.type == "text").strip()
    if PROVIDERS[provider]["dialect"] == "responses":
        response = await api.responses.create(**kwargs)
        return (response.output_text or "").strip()
    response = await api.chat.completions.create(**kwargs)
    return (response.choices[0].message.content or "").strip()


async def complete(
    model_id: str,
    system: str | list[str] | None,
    prompt: str,
    max_tokens: int = 2048,
    effort: str = "",
    spend: Any | None = None,
) -> str:
    provider, model = resolve_model(model_id)
    entry = PROVIDERS[provider]
    api = CLIENTS[provider]
    if entry["dialect"] == "anthropic":
        kwargs = {"model": model, "max_tokens": max_tokens, "messages": [{"role": "user", "content": prompt}]}
        if system:
            kwargs["system"] = system
        apply_thinking(kwargs, effort, max_tokens)
        async with api.messages.stream(**kwargs) as stream:
            message = await stream.get_final_message()
        if spend:
            usage = anthropic_usage(message.usage)
            spend.add(
                model_id,
                usage["input"],
                usage["output"],
                usage["cache_read"],
                usage["cache_write"],
                usage["search_requests"],
            )
        return "".join(block.text for block in message.content if block.type == "text").strip()
    if entry["dialect"] == "responses":
        kwargs = {
            "model": model,
            "input": responses_input(system, [{"role": "user", "content": prompt}]),
            "max_output_tokens": max_tokens,
        }
        _effort_reasoning(kwargs, provider, model, effort, max_tokens)
        response = await api.responses.create(**kwargs)
        if spend and response.usage:
            usage = responses_usage_from(response.usage)
            spend.add(model_id, usage["input"], usage["output"], usage["cache_read"], usage["cache_write"])
        return (response.output_text or "").strip()
    kwargs = chat_completions_kwargs(model, [{"role": "user", "content": prompt}], system, max_tokens)
    response = await api.chat.completions.create(**kwargs)
    if spend and response.usage:
        usage = chat_completion_usage_from(response.usage)
        spend.add(model_id, usage["input"], usage["output"], usage["cache_read"], usage["cache_write"])
    return (response.choices[0].message.content or "").strip()
