"""Selfcheck: python -m selfchecks.api"""

import asyncio
import json
from collections.abc import AsyncGenerator
from types import SimpleNamespace
from typing import cast
from unittest.mock import patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError

import api.chat as chat_api
import api.research as research_api
from api.auth import mint_token
from api.chat import ChatRequest, ImageBlock, Msg, SystemParts, render_system
from api.research import (
    PREPARE_SYSTEM,
    PrepareRequest,
    ResearchRequest,
    parse_prepare_response,
)
from api.sse import sse

assert sse(text="a\nb") == 'data: {"text": "a\\nb"}\n\n'
image = Msg.model_validate(
    {
        "role": "user",
        "content": [{"type": "image", "source": {"type": "base64", "media_type": "image/webp", "data": "x"}}],
    }
)
image_block = image.content[0]
assert isinstance(image_block, ImageBlock) and image_block.source.media_type == "image/webp"
assert not ChatRequest(messages=[]).allow_tools
try:
    Msg.model_validate(
        {
            "role": "user",
            "content": [{"type": "image", "source": {"type": "base64", "media_type": "image/avif", "data": "x"}}],
        }
    )
except ValidationError:
    pass
else:
    raise AssertionError("unsupported image formats are rejected")

assert "objective" in PREPARE_SYSTEM and "at most three" in PREPARE_SYSTEM
answer = parse_prepare_response('preface ```json {"action":"answer","brief":null} ```')
assert answer.action == "answer" and answer.brief is None
research = parse_prepare_response(
    '{"action":"research","brief":{"objective":"Compare Project Orion databases","deliverable":"A recommendation","scope":["regulated launch"],"constraints":["cite current sources"],"questions":[{"question":"Which region?","reason":"changes compliance","default":"US"}]}}'
)
assert research.brief is not None
assert research.brief.objective == "Compare Project Orion databases"
assert research.brief.scope == ["regulated launch"]
request = ResearchRequest.model_validate(
    {
        "id": "r1",
        "brief": {"objective": "x", "deliverable": "d", "scope": ["s"], "constraints": ["c"], "questions": []},
        "answers": {"Which region?": "US"},
        "models": {"search": "m", "note": "m", "report": "m"},
    }
)
assert request.answers == {"Which region?": "US"}
try:
    ResearchRequest.model_validate({"id": "r1", "goal": "x", "models": {"search": "m", "note": "m", "report": "m"}})
except ValidationError:
    pass
else:
    raise AssertionError("missing answers accepted")
try:
    ResearchRequest.model_validate(
        {"id": "r1", "goal": "x", "answers": {}, "settings": {}, "models": {"search": "m", "note": "m", "report": "m"}}
    )
except ValidationError:
    pass
else:
    raise AssertionError("redundant settings accepted")
for bad_models in (
    {"search": "m", "report": "m"},
    {"search": "m", "note": "m", "report": ""},
    {"search": "m", "note": "m", "report": "m", "extra": "m"},
):
    try:
        ResearchRequest.model_validate({"id": "r1", "goal": "x", "answers": {}, "models": bad_models})
    except ValidationError:
        pass
    else:
        raise AssertionError("invalid research models accepted")
for bad_answers in ({"": "US"}, {"region": ""}, {"region": 1}):
    try:
        ResearchRequest.model_validate(
            {"id": "r1", "goal": "x", "answers": bad_answers, "models": {"search": "m", "note": "m", "report": "m"}}
        )
    except ValidationError:
        pass
    else:
        raise AssertionError("invalid answers accepted")
for bad_brief in (
    '{"action":"research","brief":{"objective":"x","deliverable":"x","scope":"launch","constraints":["x"],"questions":[]}}',
    '{"action":"research","brief":{"objective":"x","deliverable":"x","scope":["launch"],"constraints":[],"questions":[]}}',
):
    try:
        parse_prepare_response(bad_brief)
    except ValueError:
        pass
    else:
        raise AssertionError("string or empty brief lists accepted")
for malformed in (
    "not json",
    '{"action":"research","brief":null}',
    '{"action":"answer","brief":null,"extra":true}',
    '{"action":"research","brief":{"objective":"x","deliverable":"x","scope":"x","constraints":"x","questions":[{"question":"1","reason":"2","default":"3"},{"question":"4","reason":"5","default":"6"},{"question":"7","reason":"8","default":"9"},{"question":"10","reason":"11","default":"12"}]}}',
):
    try:
        parse_prepare_response(malformed)
    except ValueError:
        pass
    else:
        raise AssertionError(f"invalid preparation response accepted: {malformed}")

# Checkpoint v1 to v2 migration asserts
from research.state import validate_checkpoint

v1_checkpoint = {
    "version": 1,
    "revision": 3,
    "brief": {
        "objective": "x",
        "deliverable": "d",
        "scope": ["scope 1", "scope 2"],
        "constraints": ["c"],
        "questions": [],
        "answers": {},
    },
    "frontier": [{"id": "T1", "question": "q", "status": "pending", "attempts": 0}],
    "sources": {},
    "evidence": [],
    "gaps": [],
    "decisions": [],
    "breakers": [],
    "budgets": {"calls": 0, "sources": 0, "elapsed": 0.0, "no_progress": 0},
    "operations": {"queries": {}, "fetch_failures": {}, "completed": {}, "reformulations": {}},
}
migrated = validate_checkpoint(v1_checkpoint)
assert migrated["version"] == 2
assert migrated["theory"] == {
    "hypothesis": "",
    "confidence": "low",
    "supporting": [],
    "contradicting": [],
    "revised_at_wave": 0,
}
assert migrated["coverage"] == {"scope 1": [], "scope 2": []}

# Structured system prompt: object form validates and renders into tagged text.
structured = ChatRequest.model_validate(
    {
        "messages": [],
        "system": {
            "instructions": "Be brief.",
            "docs": [{"name": "lore.md", "text": "Dragons."}],
            "summary": "Earlier.",
            "evidence": True,
            "runtime": {
                "timezone": "Asia/Kolkata",
                "locale": "en-GB",
                "use_memory": True,
                "use_recall": False,
                "use_cache": True,
                "enabled_tools": ["search_web"],
            },
        },
    }
)
assert isinstance(structured.system, SystemParts)
rendered = render_system(structured.system, "claude-sonnet-5", ["search_web", "fetch_url"])
assert isinstance(rendered, list) and len(rendered) == 2
stable, volatile = rendered
assert stable.startswith("<runtime>") and stable.endswith("</docs>")
assert "model: claude-sonnet-5" in stable and "date: " in stable
assert "timezone: Asia/Kolkata" in stable and "locale: en-GB" in stable
assert "tools: search_web, fetch_url" in stable
assert "memory: on" in stable and "recall: off" in stable
assert "instructions: " in stable and "docs: " in stable and '<doc name="lore.md">' in stable
assert "<summary>" in volatile and "Earlier." in volatile
assert "<evidence-policy>" in volatile
# Without evidence the artifact instruction is omitted.
no_evidence = render_system(SystemParts.model_validate({"instructions": "Be brief.", "runtime": {}}), "m", [])
assert isinstance(no_evidence, str) and "<evidence-policy>" not in no_evidence
# The server tools argument is authoritative.
# Research prepare has no tool loop, so a client-supplied enabled_tools hint never renders a tools line.
research_hint = render_system(SystemParts.model_validate({"runtime": {"enabled_tools": ["search_web"]}}), "m", [])
assert isinstance(research_hint, str) and "tools:" not in research_hint
server_tools = render_system(SystemParts.model_validate({"runtime": {"enabled_tools": []}}), "m", ["search_web"])
assert isinstance(server_tools, str) and "tools: search_web" in server_tools
# Research preparation accepts the same structured system object.
prepared = PrepareRequest.model_validate(
    {"messages": [], "system": {"instructions": "Be brief.", "runtime": {}}, "model": "m"}
)
assert isinstance(prepared.system, SystemParts)
# String and list forms pass through unchanged.
assert render_system("plain", "m", []) == "plain"
assert render_system(["a", "b"], "m", []) == ["a", "b"]
# Without use_cache the renderer returns one joined string.
joined = render_system(SystemParts.model_validate({"instructions": "Be brief.", "runtime": {}}), "m", [])
assert isinstance(joined, str) and "<instructions>" in joined and "<runtime>" in joined
# An unknown part key is rejected.
try:
    ChatRequest.model_validate({"messages": [], "system": {"unknown": "x", "runtime": {}}})
except ValidationError:
    pass
else:
    raise AssertionError("unknown system part accepted")
# Runtime is the one required key.
try:
    ChatRequest.model_validate({"messages": [], "system": {"instructions": "Be brief."}})
except ValidationError:
    pass
else:
    raise AssertionError("structured system without runtime accepted")
# The system-preview endpoint reuses the chat request contract: a structured system object plus top-level enabled_tools.
# The render path is identical to chat.
preview_req = ChatRequest.model_validate(
    {
        "messages": [],
        "system": {"instructions": "Be brief.", "runtime": {}},
        "enabled_tools": ["search_web"],
    }
)
assert isinstance(preview_req.system, SystemParts)
assert preview_req.enabled_tools == ["search_web"]

# Detached chat turns, with stream_chat replaced by a stub the check controls.
stub_runs = {"started": 0, "finished": 0}
stub_gate: asyncio.Event
stub_frames: list[dict] = []
stub_raise: str | None = None


async def stub_stream_chat(*_args, **_kwargs):
    stub_runs["started"] += 1
    for index, frame in enumerate(stub_frames):
        if index == 1:
            await stub_gate.wait()
        yield frame
    if stub_raise:
        raise RuntimeError(stub_raise)
    stub_runs["finished"] += 1


chat_api.stream_chat = stub_stream_chat
chat_api.resolve_model = lambda _model: ("openai", "stub")


def turn(turn_id: str, **extra) -> chat_api.ChatTurnRequest:
    return chat_api.ChatTurnRequest.model_validate(
        {"messages": [{"role": "user", "content": "hi"}], "turn_id": turn_id, **extra}
    )


def decoded(chunk: str) -> dict | None:
    if not chunk.startswith("data: "):
        return None
    try:
        return json.loads(chunk[len("data: ") :])
    except json.JSONDecodeError as error:
        raise AssertionError(f"malformed SSE frame: {chunk!r}") from error


def body(response) -> AsyncGenerator[str]:
    return cast(AsyncGenerator[str], response.body_iterator)


async def read_all(response) -> list[dict]:
    return [frame async for chunk in body(response) if (frame := decoded(chunk)) is not None]


async def settle(turn_id: str) -> None:
    stream = chat_api.CHAT_STREAMS.get(turn_id)
    assert stream is not None and stream.task is not None
    await asyncio.wait({stream.task})


async def not_found(turn_id: str) -> bool:
    try:
        await chat_api.chat_stream(turn_id)
    except HTTPException as error:
        return error.status_code == 404 and cast(dict, error.detail)["code"] == "no_such_turn"
    return False


async def detached_checks() -> None:
    global stub_gate, stub_frames, stub_raise
    sentinel = "SENTINEL-TEXT-7f3"
    stub_frames = [{"text": sentinel}, {"text": " more"}, {"usage": {"input": 1}}, {"done": True}]

    stub_gate = asyncio.Event()
    stub_gate.set()
    uninterrupted = await read_all(await chat_api.chat(turn("t-full")))
    assert {"text": sentinel} in uninterrupted
    replay = await read_all(await chat_api.chat_stream("t-full"))
    assert [frame for frame in replay if frame != {"live": True}] == uninterrupted
    assert replay.count({"live": True}) == 1

    # A repeated turn id attaches to the existing stream instead of generating again.
    started = stub_runs["started"]
    assert await read_all(await chat_api.chat(turn("t-full"))) == uninterrupted
    assert stub_runs["started"] == started

    # An abandoned POST does not stop generation; a later GET replays from the beginning.
    stub_gate = asyncio.Event()
    finished = stub_runs["finished"]
    dropped = body(await chat_api.chat(turn("t-drop")))
    assert decoded(await anext(dropped)) == stub_frames[0]
    await dropped.aclose()
    stub_gate.set()
    await settle("t-drop")
    assert stub_runs["finished"] == finished + 1
    assert [
        frame for frame in await read_all(await chat_api.chat_stream("t-drop")) if frame != {"live": True}
    ] == stub_frames

    # The live marker follows exactly the frames present when the GET arrived.
    stub_gate = asyncio.Event()
    started_live = body(await chat_api.chat(turn("t-live")))
    await anext(started_live)
    attach = asyncio.create_task(read_all(await chat_api.chat_stream("t-live")))
    await asyncio.sleep(0)
    stub_gate.set()
    attached = await attach
    await started_live.aclose()
    assert attached.index({"live": True}) == 1 and attached.count({"live": True}) == 1
    # With an empty backlog the marker comes first.
    await chat_api.chat(turn("t-empty"))
    early = await read_all(await chat_api.chat_stream("t-empty"))
    assert early[0] == {"live": True} and early.count({"live": True}) == 1

    # Idle connections get a keepalive comment, which is not a data frame.
    chat_api.STREAM_IDLE_SECONDS, idle = 0.01, chat_api.STREAM_IDLE_SECONDS
    stub_gate = asyncio.Event()
    idling = body(await chat_api.chat(turn("t-idle")))
    await anext(idling)
    ping = await asyncio.wait_for(anext(idling), 1)
    assert ping.startswith(":") and decoded(ping) is None
    await idling.aclose()
    chat_api.STREAM_IDLE_SECONDS = idle

    # DELETE during generation stops the stub and forgets the turn.
    finished = stub_runs["finished"]
    await chat_api.chat_discard("t-idle")
    stub_gate.set()
    await asyncio.sleep(0)
    assert stub_runs["finished"] == finished
    assert await not_found("t-idle")
    await chat_api.chat_discard("t-never-existed")

    # An exception escaping the producer reaches a reattaching browser as an error frame.
    stub_raise = "SENTINEL-ERROR-91c"
    await read_all(await chat_api.chat(turn("t-raise")))
    errors = [frame for frame in await read_all(await chat_api.chat_stream("t-raise")) if "error" in frame]
    assert len(errors) == 1 and errors[0].get("code"), errors
    assert stub_raise not in errors[0]["error"], "raw exception text never reaches the public error frame"
    stub_raise = None

    # A request that fails validation leaves no stream behind.
    try:
        await chat_api.chat(turn("t-invalid", effort="not-an-effort"))
    except HTTPException as error:
        assert error.status_code == 400
    else:
        raise AssertionError("invalid effort accepted")
    assert await not_found("t-invalid")

    # "max" is accepted as a valid effort level.
    try:
        await chat_api.chat(turn("t-max-effort", effort="max"))
    except HTTPException as error:
        raise AssertionError(f"max effort rejected: {error}") from error

    # Unknown effort levels are rejected.
    try:
        await chat_api.chat(turn("t-unknown-effort", effort="ultra"))
    except HTTPException as error:
        assert error.status_code == 400
    else:
        raise AssertionError("unknown effort level accepted")


asyncio.run(detached_checks())


async def complete_fails(frames: list[dict]) -> dict:
    global stub_frames, stub_gate
    stub_frames, stub_gate = frames, asyncio.Event()
    stub_gate.set()
    try:
        await chat_api.complete(chat_api.ChatRequest(messages=[]))
    except HTTPException as error:
        assert error.status_code == 502
        return cast(dict, error.detail)
    raise AssertionError("complete returned a reply for a failed stream")


async def complete_checks() -> None:
    global stub_frames, stub_gate
    # One-shot completion: text joined in order and trimmed, the turn's usage handed back for spend.
    usage = {"calls": 1}
    stub_frames, stub_gate = (
        [{"text": " alpha"}, {"think": "omega"}, {"text": "-beta "}, {"usage": usage}, {"done": True}],
        asyncio.Event(),
    )
    stub_gate.set()
    result = await chat_api.complete(chat_api.ChatRequest(messages=[]))
    assert result["text"] == "alpha-beta", "text frames are joined in order, trimmed, and nothing else leaks in"
    assert result["usage"] is usage
    # A provider error fails the request even after partial text, and its message reaches the client.
    detail = await complete_fails([{"text": "partial"}, {"error": "sentinel-provider-error"}, {"done": True}])
    assert detail["code"] == "completion_failed" and "sentinel-provider-error" in detail["message"]
    # A stream that stops without done is not a reply.
    assert (await complete_fails([{"text": "partial"}]))["code"] == "completion_failed"


asyncio.run(complete_checks())

# A non-vision model's request drops its image blocks; a vision model keeps them. Only the outgoing
# request changes, so the stored message still carries the image for a later vision model.
captured: dict = {}


async def capture_stream(*args, **_kwargs):
    captured["args"] = args
    yield {"done": True}


async def vision_checks() -> None:
    chat_api.stream_chat = capture_stream
    img = {"type": "image", "source": {"type": "base64", "media_type": "image/webp", "data": "x"}}
    req = chat_api.ChatTurnRequest.model_validate(
        {
            "messages": [{"role": "user", "content": [img, {"type": "text", "text": "look"}]}],
            "turn_id": "t-vision",
            "model": "deepseek/deepseek-v4-pro",
        }
    )
    chat_api.resolve_model = lambda _model: ("deepseek", "deepseek-v4-pro")
    async for _ in chat_api.chat_events(req):
        pass
    sent = captured["args"][2]
    assert all(block.get("type") != "image" for block in sent[0]["content"]), "non-vision request drops image blocks"
    assert any(block.get("type") == "text" for block in sent[0]["content"]), "text survives the strip"
    chat_api.resolve_model = lambda _model: ("deepseek", "deepseek-flash")
    async for _ in chat_api.chat_events(req):
        pass
    sent = captured["args"][2]
    assert any(block.get("type") == "image" for block in sent[0]["content"]), "vision request keeps image blocks"


asyncio.run(vision_checks())


# All endpoints refuse a request without a token.
unauthed = TestClient(FastAPI(routes=chat_api.router.routes))
assert unauthed.post("/api/chat", json={"messages": [], "turn_id": "t-auth"}).status_code == 401
assert unauthed.get("/api/chat/t-auth/stream").status_code == 401
assert unauthed.delete("/api/chat/t-auth").status_code == 401
assert unauthed.post("/api/complete", json={"messages": []}).status_code == 401
# turn_id is required on POST.
try:
    chat_api.ChatTurnRequest.model_validate({"messages": []})
except ValidationError:
    pass
else:
    raise AssertionError("chat turn without turn_id accepted")

# Research mutations are fenced by client version; reads stay open. A stale tab (no header) is read-only.
research_client = TestClient(FastAPI(routes=research_api.router.routes))
research_auth = {"Authorization": f"Bearer {mint_token()}"}
fenced_ack = research_client.post("/api/research/missing/ack", headers=research_auth)
assert fenced_ack.status_code == 409 and fenced_ack.json()["detail"]["code"] == "client_outdated", fenced_ack.text
fenced_start = research_client.post(
    "/api/research",
    json={"goal": "gate probe", "models": {"search": "m", "note": "m", "report": "m"}},
    headers=research_auth,
)
assert fenced_start.status_code == 409 and fenced_start.json()["detail"]["code"] == "client_outdated", fenced_start.text
versioned = {**research_auth, "X-Conversa-Client": research_api.RESEARCH_CLIENT}
assert research_client.post("/api/research/missing/ack", headers=versioned).status_code == 200
assert research_client.get("/api/research/missing", headers=research_auth).status_code == 404
identity_run = SimpleNamespace(
    id="identity-run",
    status="running",
    phase="plan",
    data={"revision": 7, "frontier": []},
    payload={"summary": "sentinel"},
)
with patch.object(research_api.runs, "start", return_value=(identity_run, "created")):
    identity_response = research_client.post(
        "/api/research",
        json={
            "id": "identity-run",
            "goal": "identity response",
            "answers": {},
            "models": {"search": "m", "note": "m", "report": "m"},
        },
        headers=versioned,
    )
identity_start = identity_response.json()
assert identity_response.status_code == 200, identity_response.text
assert set(identity_start) == {"id", "outcome", "resumed", "status", "phase", "revision", "actionable"}
assert identity_start["id"] == identity_run.id and identity_start["outcome"] == "created"
assert identity_start["resumed"] is False and identity_start["revision"] == identity_run.data["revision"]
assert identity_start["status"] == identity_run.status and identity_start["phase"] == identity_run.phase
assert isinstance(identity_start["actionable"], bool)

print("api selfcheck OK")
