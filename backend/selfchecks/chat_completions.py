"""Selfcheck: the chat.completions app-tool loop through providers.chat.stream_chat.

python -m selfchecks.chat_completions

Uses a mocked OpenAI-compatible client (no network). The compatible provider has no
tool-capable model by default, so this selfcheck registers one via parse_models with the
`tools` profile and drives it through the same stream_chat that serves chat turns.
"""

import asyncio
from typing import Any, cast

from providers import chat, dialects
from providers.registry import parse_models
from providers.tool_use import chat_completions_tools
from tools import ConversaTool, ToolArguments, ToolOutput


class Obj:
    def __init__(self, **values):
        self.__dict__.update(values)


class CountArguments(ToolArguments):
    count: int


executed = []


async def lookup(arguments: ToolArguments):
    # The SDK mock talks to the runner through Callable[[ToolArguments], ...], so narrow here.
    count = cast(CountArguments, arguments)
    executed.append(count.count)
    return ToolOutput(
        {"private": count.count},
        {
            "source": "lookup",
            "count": count.count,
            "content": "private",
            "echo": f'{{"private":{count.count}}}',
        },
    )


tool = ConversaTool("lookup", "Look up a count.", CountArguments, lookup, artifact_fresh_for=None)
MODEL = "selfcheck-tools"


class ChunkStream:
    def __init__(self, chunks):
        self.chunks = chunks

    def __aiter__(self):
        return self._iterate()

    async def _iterate(self):
        for chunk in self.chunks:
            yield chunk

    async def close(self):
        self.closed = True


class ChatCompletions:
    def __init__(self, chunk_lists):
        self.chunk_lists = iter(chunk_lists)
        self.requests = []

    async def create(self, **kwargs):
        self.requests.append(kwargs)
        return ChunkStream(next(self.chunk_lists))


async def collect(events):
    return [event async for event in events]


def clone(prefix: str, count: int) -> list[Obj]:
    """One stream whose fragmented delta.tool_calls parse to a single lookup(count) call."""
    return [
        Obj(
            choices=[
                Obj(
                    delta=Obj(
                        content=None,
                        tool_calls=[Obj(index=0, id=f"{prefix}-1", function=Obj(name=None, arguments=None))],
                    )
                )
            ],
            usage=None,
        ),
        Obj(
            choices=[
                Obj(
                    delta=Obj(
                        content=None, tool_calls=[Obj(index=0, id=None, function=Obj(name="lookup", arguments=None))]
                    )
                )
            ],
            usage=None,
        ),
        Obj(
            choices=[
                Obj(
                    delta=Obj(
                        content=None, tool_calls=[Obj(index=0, id=None, function=Obj(name=None, arguments='{"count":'))]
                    )
                )
            ],
            usage=None,
        ),
        Obj(
            choices=[
                Obj(
                    delta=Obj(
                        content=None,
                        tool_calls=[Obj(index=0, id=None, function=Obj(name=None, arguments=f"{count}}}"))],
                    )
                )
            ],
            usage=None,
        ),
        Obj(choices=[Obj(delta=Obj(content=None, tool_calls=None), finish_reason="tool_calls")], usage=None),
        Obj(choices=[], usage=Obj(prompt_tokens=7, completion_tokens=2, prompt_tokens_details=None)),
    ]


def text_stream(text: str, input_tokens: int, output_tokens: int) -> list[Obj]:
    """One final stream: an ordinary text chunk with usage=None, then a usage-only chunk with empty choices."""
    return [
        Obj(choices=[Obj(delta=Obj(content=text, tool_calls=None), finish_reason="stop")], usage=None),
        Obj(
            choices=[],
            usage=Obj(prompt_tokens=input_tokens, completion_tokens=output_tokens, prompt_tokens_details=None),
        ),
    ]


def register_tools_model() -> dict:
    models = parse_models("compatible/selfcheck-tools@tools")
    assert models and models[0]["id"] == "compatible/selfcheck-tools", models
    assert models[0]["tools"] is True, models
    return models[0]


async def check_tool_loop() -> None:
    global executed
    executed = []
    register_tools_model()
    client: Any = Obj(chat=Obj(completions=ChatCompletions([clone("cc", 3), text_stream("done", 10, 3)])))
    original = dialects.CLIENTS["compatible"]
    dialects.CLIENTS["compatible"] = client
    try:
        frames = await collect(
            chat.stream_chat("compatible", MODEL, [{"role": "user", "content": "go"}], None, 32, "", 1.0, [tool])
        )
    finally:
        dialects.CLIENTS["compatible"] = original

    assert executed == [3], executed
    request = client.chat.completions.requests
    assert len(request) == 2, request
    # First call opts in with the chat.completions function schema; the stream carries the usage flag.
    assert request[0]["tools"] == chat_completions_tools([tool]), request[0]
    assert request[0]["stream"] is True and request[0]["stream_options"] == {"include_usage": True}, request[0]
    assert request[0]["messages"] == [{"role": "user", "content": "go"}], request[0]

    # The follow-up grows the conversation with the assistant tool_calls and per-call role=tool output.
    followup = request[1]["messages"]
    assert len(followup) == len(request[0]["messages"]) + 2, followup
    assert followup[-1] == {"role": "tool", "tool_call_id": "cc-1", "content": '{"private":3}'}, followup
    assistant = next(message for message in followup if message.get("role") == "assistant" and "tool_calls" in message)
    assert assistant["tool_calls"][0]["function"]["name"] == "lookup", assistant
    assert "private" not in str(request[1]["tools"]), request[1]

    tool_frames = [frame["tool"] for frame in frames if "tool" in frame]
    assert [frame["status"] for frame in tool_frames] == ["running", "completed"], tool_frames
    assert tool_frames[-1] == {
        "id": "cc-1",
        "name": "lookup",
        "status": "completed",
        "trace": {"source": "lookup", "count": 3, "echo": "[redacted]"},
    }, tool_frames
    assert "private" not in str(tool_frames), tool_frames
    assert {"text": "done"} in frames, frames
    # The two usage chunks (only the choices=[] ones carry usage) aggregate into one frame before done.
    usage = frames[-2]["usage"]
    assert usage["model"] == "compatible/selfcheck-tools" and usage["calls"] == 2, usage
    assert usage["input"] == 17 and usage["output"] == 5 and usage["unpriced"] == 2, usage
    assert frames[-1] == {"done": True}, frames[-1]


async def check_max_round_bound() -> None:
    global executed
    executed = []
    register_tools_model()
    streams = [clone("r1", 1), clone("r2", 2), text_stream("bounded", 9, 3)]
    client: Any = Obj(chat=Obj(completions=ChatCompletions(streams)))
    original = dialects.CLIENTS["compatible"]
    dialects.CLIENTS["compatible"] = client
    try:
        frames = await collect(
            chat.stream_chat(
                "compatible", MODEL, [{"role": "user", "content": "go"}], None, 32, "", 1.0, [tool], max_tool_rounds=1
            )
        )
    finally:
        dialects.CLIENTS["compatible"] = original

    request = client.chat.completions.requests
    assert len(request) == 3, request
    # Two responses request lookup; the third, after the budget is spent, omits tools.
    assert request[0]["tools"] and request[1]["tools"], [r.get("tools") for r in request]
    assert "tools" not in request[2], request[2]
    # Only the first round's call runs; the second round rounds up as a limit error in the message pass.
    assert executed == [1], executed
    assert "tool_round_limit" in request[2]["messages"][-1].get("content", ""), request[2]["messages"][-1]
    assert any((frame.get("tool", {}).get("status")) == "error" for frame in frames), frames
    assert {"text": "bounded"} in frames, frames
    assert frames[-1]["done"] is True, frames[-1]


async def check_unregistered_model_omits_tools() -> None:
    global executed
    executed = []
    client: Any = Obj(chat=Obj(completions=ChatCompletions([text_stream("plain", 3, 1)])))
    original = dialects.CLIENTS["compatible"]
    dialects.CLIENTS["compatible"] = client
    try:
        frames = await collect(
            chat.stream_chat(
                "compatible", "operator-model", [{"role": "user", "content": "go"}], None, 32, "", 1.0, [tool]
            )
        )
    finally:
        dialects.CLIENTS["compatible"] = original

    assert "tools" not in client.chat.completions.requests[0], client.chat.completions.requests[0]
    assert executed == [], executed
    assert {"text": "plain"} in frames, frames


async def main() -> None:
    await check_tool_loop()
    await check_max_round_bound()
    await check_unregistered_model_omits_tools()


asyncio.run(main())
print("chat.completions selfcheck OK")
