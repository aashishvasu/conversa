"""Bounded execution and browser-safe tracing for client tools."""

import asyncio
import json
import time
from collections.abc import Iterable
from dataclasses import InitVar, dataclass, field

from config.constants import DEFAULT_TOOL_MAX_CALLS as DEFAULT_MAX_CALLS
from config.constants import DEFAULT_TOOL_MAX_ROUNDS as DEFAULT_MAX_ROUNDS

from .conversa_tool import ConversaTool, ToolCall, ToolResult, execute_tool

_REDACTED_KEYS = {
    "arguments",
    "authorization",
    "content",
    "data",
    "input",
    "key",
    "output",
    "password",
    "result",
    "secret",
    "token",
    "value",
}


def error_result(call: ToolCall, code: str, message: str) -> ToolResult:
    return ToolResult(
        call.id,
        call.name,
        json.dumps({"error": {"code": code, "message": message}}, separators=(",", ":")),
        {"status": "error", "code": code, "message": message},
        code,
    )


def _redacted_key(key: object) -> bool:
    name = str(key).lower()
    return name in _REDACTED_KEYS or any(
        part in name for part in ("secret", "token", "password", "authorization", "api_key")
    )


def redact_trace(value: object, content: str | None = None) -> object:
    """Keep browser traces structural while removing model output and secrets."""
    if isinstance(value, dict):
        return {str(key): redact_trace(item, content) for key, item in value.items() if not _redacted_key(key)}
    if isinstance(value, (list, tuple)):
        return [redact_trace(item, content) for item in value]
    if isinstance(value, str) and value == content:
        return "[redacted]"
    if value is None or isinstance(value, bool | int | float | str):
        return value
    return str(value)


def tool_frame(result: ToolResult, status: str) -> dict:
    """Render a result without exposing its model-facing content."""
    return {
        "tool": {
            "id": result.call_id,
            "name": result.name,
            "status": status,
            "trace": redact_trace(result.trace, result.content),
        }
    }


def artifact_frame(result: ToolResult, fresh_for: int | None) -> dict | None:
    """Durable client-side provenance for a successful artifact-history call; errors keep no evidence."""
    if result.error is not None or result.artifact is None:
        return None
    recorded_at = int(time.time() * 1000)
    return {
        "artifact": {
            **result.artifact,
            "tool": result.name,
            "recordedAt": recorded_at,
            "freshUntil": recorded_at + fresh_for * 1000 if fresh_for else None,
        }
    }


@dataclass(slots=True)
class ToolRunner:
    """Run a request's app tools within fixed round and call budgets."""

    tools: InitVar[Iterable[ConversaTool]]
    max_rounds: int = DEFAULT_MAX_ROUNDS
    max_calls: int = DEFAULT_MAX_CALLS
    rounds: int = 0
    calls: int = 0
    _tools: dict[str, ConversaTool] = field(init=False)

    def __post_init__(self, tools: Iterable[ConversaTool]) -> None:
        if self.max_rounds < 1 or self.max_calls < 1:
            raise ValueError("tool budgets must be positive")
        self._tools = {tool.name: tool for tool in tools}

    def can_run_round(self) -> bool:
        return self.rounds < self.max_rounds

    def disable_tool(self, name: str) -> None:
        self._tools.pop(name, None)

    @property
    def active_definitions(self) -> list[ConversaTool]:
        return list(self._tools.values())

    async def run(self, calls: list[ToolCall]) -> tuple[list[ToolResult], list[dict]]:
        """Execute calls concurrently, retaining provider order in results and frames."""
        self.rounds += 1
        pending = []
        results = []
        running = []
        for call in calls:
            if self.calls >= self.max_calls:
                results.append(error_result(call, "tool_call_limit", "tool call limit reached"))
                continue
            self.calls += 1
            pending.append(call)
            results.append(None)
            running.append({"tool": {"id": call.id, "name": call.name, "status": "running", "trace": None}})
        completed = await asyncio.gather(*(self._execute(call) for call in pending))
        iterator = iter(completed)
        ordered = [result if result is not None else next(iterator) for result in results]
        frames = [*running, *(tool_frame(result, "error" if result.error else "completed") for result in ordered)]
        fresh_for = {name: tool.artifact_fresh_for for name, tool in self._tools.items()}
        frames.extend(
            frame for result in ordered if (frame := artifact_frame(result, fresh_for.get(result.name))) is not None
        )
        return ordered, frames

    async def _execute(self, call: ToolCall) -> ToolResult:
        tool = self._tools.get(call.name)
        if tool is None:
            return error_result(call, "tool_unavailable", "tool is unavailable")
        try:
            return await execute_tool(tool, call)
        except Exception:  # noqa: BLE001 - any tool failure becomes a tool_error result, never a crashed turn
            return error_result(call, "tool_error", "tool execution failed")
