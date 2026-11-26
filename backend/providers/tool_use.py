"""Provider tool schemas, calls, request selection, and continuations."""

import json
import time
from typing import Any

from tools import ConversaTool, ToolCall, ToolResult
from tools.web import ARTIFACT_FRESH_SECONDS

from .registry import capabilities


def field(obj: object, name: str) -> Any:
    return obj.get(name) if isinstance(obj, dict) else getattr(obj, name, None)


def tool_schema(tool: ConversaTool) -> dict:
    return tool.arguments.model_json_schema()


def anthropic_tools(tools: list[ConversaTool]) -> list[dict]:
    return [{"name": tool.name, "description": tool.description, "input_schema": tool_schema(tool)} for tool in tools]


def responses_tools(tools: list[ConversaTool]) -> list[dict]:
    return [
        {"type": "function", "name": tool.name, "description": tool.description, "parameters": tool_schema(tool)}
        for tool in tools
    ]


def chat_completions_tools(tools: list[ConversaTool]) -> list[dict]:
    return [
        {
            "type": "function",
            "function": {"name": tool.name, "description": tool.description, "parameters": tool_schema(tool)},
        }
        for tool in tools
    ]


def _arguments(value: object) -> dict[str, object]:
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _tool_call(value: object, fallback_id: str = "") -> ToolCall | None:
    call_id = field(value, "call_id") or field(value, "id") or fallback_id
    name = field(value, "name")
    if not isinstance(call_id, str) or not isinstance(name, str):
        return None
    arguments = field(value, "input") if field(value, "input") is not None else field(value, "arguments")
    return ToolCall(call_id, name, _arguments(arguments))


def anthropic_tool_calls(message: object) -> list[ToolCall]:
    return [
        call
        for block in field(message, "content") or []
        if field(block, "type") == "tool_use"
        if (call := _tool_call(block))
    ]


def responses_tool_calls(response: object) -> list[ToolCall]:
    return [
        call
        for item in field(response, "output") or []
        if field(item, "type") == "function_call"
        if (call := _tool_call(item))
    ]


def _prefer_streamed_arguments(calls: list[ToolCall], streamed: list[ToolCall]) -> list[ToolCall]:
    streamed_by_id = {call.id: call for call in streamed}
    return [streamed_by_id.get(call.id, call) if not call.arguments else call for call in calls]


class _AnthropicToolDeltas:
    def __init__(self):
        self.calls: dict[int, dict] = {}

    def add(self, event: object) -> None:
        if field(event, "type") == "content_block_start":
            block = field(event, "content_block")
            if field(block, "type") == "tool_use":
                self.calls[field(event, "index") or 0] = {
                    "id": field(block, "id"),
                    "name": field(block, "name"),
                    "input": field(block, "input") or {},
                    "partial": "",
                }
        if field(event, "type") == "content_block_delta" and field(field(event, "delta"), "type") == "input_json_delta":
            state = self.calls.get(field(event, "index") or 0)
            if state:
                state["partial"] += field(field(event, "delta"), "partial_json") or ""

    def parsed(self) -> list[ToolCall]:
        out = []
        for state in self.calls.values():
            value = {**state, "input": _arguments(state["partial"]) if state["partial"] else state["input"]}
            if call := _tool_call(value):
                out.append(call)
        return out


class _ResponsesToolDeltas:
    def __init__(self):
        self.calls: dict[str, dict] = {}
        self.order: list[str] = []

    def add(self, event: object) -> None:
        event_type = field(event, "type")
        if event_type in ("response.output_item.added", "response.output_item.done"):
            item = field(event, "item")
            if field(item, "type") == "function_call":
                key = field(item, "id") or field(event, "item_id") or field(item, "call_id")
                if isinstance(key, str):
                    if key not in self.calls:
                        self.order.append(key)
                    prior = self.calls.get(key, {})
                    self.calls[key] = {
                        "id": field(item, "call_id") or field(item, "id"),
                        "name": field(item, "name"),
                        "arguments": field(item, "arguments") or prior.get("arguments", ""),
                    }
        if event_type in ("response.function_call_arguments.delta", "response.function_call_arguments.done"):
            key = field(event, "item_id") or field(event, "output_index")
            state = self.calls.get(str(key)) if key is not None else None
            if state is not None:
                if event_type.endswith(".delta"):
                    state["arguments"] += field(event, "delta") or ""
                else:
                    state["arguments"] = field(event, "arguments") or state["arguments"]

    def parsed(self) -> list[ToolCall]:
        return [call for key in self.order if (call := _tool_call(self.calls[key]))]


class _ChatCompletionsToolDeltas:
    def __init__(self):
        self.calls: dict[int, dict] = {}
        self.content = ""

    def add(self, chunk: object) -> None:
        choices = field(chunk, "choices")
        if not isinstance(choices, list) or not choices:
            return
        delta = field(choices[0], "delta")
        if (content := field(delta, "content")) and isinstance(content, str):
            self.content += content
        calls = field(delta, "tool_calls")
        if not isinstance(calls, list):
            return
        for call in calls:
            raw_index = field(call, "index")
            index = raw_index if isinstance(raw_index, int) else 0
            state = self.calls.setdefault(index, {"id": "", "name": "", "arguments": ""})
            function = field(call, "function")
            if call_id := field(call, "id"):
                state["id"] = call_id
            if name := field(function, "name"):
                state["name"] = name
            if arguments := field(function, "arguments"):
                state["arguments"] += arguments

    def parsed(self) -> list[ToolCall]:
        return [call for state in self.calls.values() if (call := _tool_call(state))]

    def message(self) -> dict:
        message: dict[str, object] = {"role": "assistant", "content": self.content}
        if self.calls:
            message["tool_calls"] = [
                {
                    "id": state["id"],
                    "type": "function",
                    "function": {"name": state["name"], "arguments": state["arguments"]},
                }
                for state in self.calls.values()
            ]
        return message


def _anthropic_request_tools(
    provider: str,
    model: str,
    app_tools: list[ConversaTool] | None = None,
    hosted_search: bool = False,
    hosted_fetch: bool = False,
) -> list[dict]:
    record = capabilities(provider, model)
    tools = anthropic_tools(app_tools) if app_tools else []
    app_names = {tool.name for tool in app_tools} if app_tools else set()
    if hosted_search and "search_web" not in app_names and record["hosted_search"]:
        tools.append({"type": record["hosted_search"], "name": "web_search", "max_uses": 5})
    if hosted_fetch and "fetch_url" not in app_names and record["hosted_fetch"]:
        tools.append({"type": record["hosted_fetch"], "name": "web_fetch", "max_uses": 5})
    return tools


def responses_request_tools(
    provider: str,
    model: str,
    app_tools: list[ConversaTool] | None = None,
    hosted_search: bool = False,
) -> list[dict]:
    record = capabilities(provider, model)
    tools = responses_tools(app_tools) if app_tools else []
    app_names = {tool.name for tool in app_tools} if app_tools else set()
    search_tool = record["hosted_search"]
    if hosted_search and "search_web" not in app_names and search_tool:
        tools.append({"type": search_tool})
    return tools


def _as_dict(value: object) -> dict | None:
    if isinstance(value, dict):
        return value
    dump = getattr(value, "model_dump", None)
    return dump(exclude_none=True) if dump else None


def _response_items(response: object) -> list[dict]:
    return [_as_dict(item) or item for item in field(response, "output") or []]


def _anthropic_continuation(messages: list[dict], response: object, results: list[ToolResult]) -> list[dict]:
    return [
        *messages,
        {"role": "assistant", "content": field(response, "content")},
        {
            "role": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": result.call_id,
                    "content": result.content,
                    **({"is_error": True} if result.error else {}),
                }
                for result in results
            ],
        },
    ]


def _artifact_frame(artifact: dict) -> dict:
    recorded_at = int(time.time() * 1000)
    return {
        "artifact": {**artifact, "recordedAt": recorded_at, "freshUntil": recorded_at + ARTIFACT_FRESH_SECONDS * 1000}
    }


def hosted_artifacts(dialect: str, response: object) -> list[dict]:
    """Normalize hosted web tool usage into the same artifact frames the app tools emit.

    Only query/URL and result titles/URLs are kept: hosted fetch bodies can be base64 PDFs and
    search results carry opaque encrypted fields, neither of which belongs in durable client state.
    """
    artifacts = []
    if dialect == "anthropic":
        for block in field(response, "content") or []:
            if field(block, "type") == "server_tool_use":
                if field(block, "name") == "web_search":
                    artifacts.append(
                        {
                            "tool": "search_web",
                            "input": {"query": (field(block, "input") or {}).get("query")},
                            "output": {"results": []},
                        }
                    )
                elif field(block, "name") == "web_fetch":
                    artifacts.append(
                        {
                            "tool": "fetch_url",
                            "input": {"url": (field(block, "input") or {}).get("url")},
                            "output": {"url": (field(block, "input") or {}).get("url")},
                        }
                    )
            elif (
                field(block, "type") == "web_search_tool_result" and artifacts and artifacts[-1]["tool"] == "search_web"
            ):
                links = [
                    {"title": field(result, "title"), "url": field(result, "url")}
                    for result in field(block, "content") or []
                    if field(result, "type") == "web_search_result"
                ]
                artifacts[-1]["output"]["results"] = links
    else:
        for item in field(response, "output") or []:
            if field(item, "type") != "web_search_call":
                continue
            action = field(item, "action")
            if field(action, "type") == "open_page":
                artifacts.append(
                    {
                        "tool": "fetch_url",
                        "input": {"url": field(action, "url")},
                        "output": {"url": field(action, "url")},
                    }
                )
            elif field(action, "query"):
                artifacts.append(
                    {"tool": "search_web", "input": {"query": field(action, "query")}, "output": {"results": []}}
                )
        # Citations are the search results the report actually leaned on; attach each to the nearest earlier search.
        for item in field(response, "output") or []:
            if field(item, "type") == "message":
                for part in field(item, "content") or []:
                    for annotation in field(part, "annotations") or []:
                        if field(annotation, "type") == "url_citation":
                            link = {"title": field(annotation, "title"), "url": field(annotation, "url")}
                            for artifact in reversed(artifacts):
                                if artifact["tool"] == "search_web":
                                    if link not in artifact["output"]["results"]:
                                        artifact["output"]["results"].append(link)
                                    break
    return [_artifact_frame(artifact) for artifact in artifacts]


def _chat_completions_continuation(messages: list[dict], response: object, results: list[ToolResult]) -> list[dict]:
    choices = field(response, "choices") or []
    assistant = field(choices[0], "message")
    return [
        *messages,
        assistant,
        *[{"role": "tool", "tool_call_id": result.call_id, "content": result.content} for result in results],
    ]


def _responses_continuation(input_items: list[dict], response: object, results: list[ToolResult]) -> list[dict]:
    return [
        *input_items,
        *_response_items(response),
        *[{"type": "function_call_output", "call_id": result.call_id, "output": result.content} for result in results],
    ]
