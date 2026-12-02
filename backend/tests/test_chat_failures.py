# isort: skip_file
from app import TEST_PASSWORD, fake_services, live_server

import json

import httpx2 as httpx


def frames(response):
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]


# CHAT-3
def test_failed_turns_keep_partial_text_and_end_with_terminal_frames(monkeypatch):
    with fake_services() as env, live_server(env) as base, httpx.Client(trust_env=False, timeout=20) as client:
        token = client.post(base + "/api/login", json={"password": TEST_PASSWORD}).json()["token"]
        headers = {"Authorization": "Bearer " + token}
        for dialect, model in [
            ("anthropic", "claude-sonnet-5"),
            ("responses", "openai/gpt-5-mini"),
            ("completions", "compatible/fake"),
        ]:
            for scenario in ("mid_stream_error", "no_terminal", "refusal", "output_limit", "content_filter"):
                if dialect == "anthropic" and scenario == "content_filter":
                    continue
                case = f"{dialect} {scenario}"
                turn = f"{dialect}-{scenario}"
                response = client.post(
                    base + "/api/chat",
                    headers=headers,
                    json={
                        "turn_id": turn,
                        "model": model,
                        "messages": [{"role": "user", "content": f"[[scenario:{scenario}]]"}],
                    },
                )
                assert response.status_code == 200, f"case {case}: {response.text}"
                events = frames(response)
                assert events, f"case {case}: {events}"
                terminal = events[-1]
                # A refusal is non-retryable across dialects; anthropic exposes it as stop_reason refusal, the other
                # two through their content_filter signal or a delta.refusal notice. content_filter is anthropic-skipped.
                refusal = (scenario == "refusal" and dialect == "anthropic") or (
                    scenario in ("refusal", "content_filter") and dialect in ("responses", "completions")
                )
                # A stream that ends with no terminal event is interrupted for every dialect.
                interrupted = scenario == "no_terminal"
                if refusal:
                    assert terminal.get("error"), f"case {case} refusal: {events}"
                    assert terminal.get("code") == "refusal", f"case {case} refusal code: {events}"
                    assert terminal.get("retryable") is False, f"case {case} refusal retryable: {events}"
                    if scenario == "refusal":
                        assert any("usage" in e for e in events[:-1]), f"case {case} refusal usage: {events}"
                        if dialect == "anthropic":
                            # The banner is the app's fixed message; the streamed wording stays in the content frames.
                            assert terminal["error"] == "the model declined to answer", (
                                f"case {case} refusal banner: {events}"
                            )
                            assert any("scripted refusal" in item.get("text", "") for item in events[:-1]), (
                                f"case {case} refusal wording in content: {events}"
                            )
                        else:
                            assert "scripted refusal" in terminal["error"], f"case {case} refusal wording: {events}"
                elif interrupted:
                    assert terminal.get("error"), f"case {case} interrupted: {events}"
                    assert terminal.get("code") == "stream_interrupted", f"case {case} interrupted code: {events}"
                    assert terminal.get("retryable") is True, f"case {case} interrupted retryable: {events}"
                elif scenario == "mid_stream_error":
                    assert terminal.get("error"), f"case {case}: {events}"
                    assert "scripted error" not in terminal["error"], f"case {case} provider text leaked: {events}"
                    # Anthropic's overloaded SSE error classifies as reachable-provider, retryable.
                    if dialect == "anthropic":
                        assert terminal.get("code") == "provider_unavailable", f"case {case}: {events}"
                        assert terminal.get("retryable") is True, f"case {case}: {events}"
                else:
                    assert terminal.get("done") is True, f"case {case}: {events}"
                    if scenario == "output_limit":
                        assert terminal.get("finishReason") == "output_limit", f"case {case}: {events}"
                if scenario in ("mid_stream_error", "no_terminal", "output_limit"):
                    assert any(item.get("text") for item in events[:-1]), f"case {case} partial text: {events}"
                replay = frames(client.get(base + "/api/chat/" + turn + "/stream", headers=headers))
                replay_terminal = replay[-2 if replay[-1].get("live") else -1]
                assert all(
                    replay_terminal.get(key) == terminal.get(key)
                    for key in ("error", "code", "retryable", "done", "finishReason")
                ), f"case {case} replay: {replay}"
                client.delete(base + "/api/chat/" + turn, headers=headers)

        for scenario, code, retryable in [
            ("billing", "provider_balance", False),
            ("unavailable", "provider_unavailable", True),
            ("invalid_model", "provider_rejected", False),
        ]:
            response = client.post(
                base + "/api/chat",
                headers=headers,
                json={
                    "turn_id": scenario,
                    "model": "claude-sonnet-5",
                    "messages": [{"role": "user", "content": f"[[scenario:{scenario}]]"}],
                },
            )
            terminal = frames(response)[-1]
            assert terminal.get("code") == code and terminal.get("retryable") is retryable, (
                f"case {scenario}: {terminal}"
            )
            assert "sentinel" not in terminal.get("error", "") and "request-id-sentinel" not in terminal["error"], (
                f"case {scenario} provider text leaked: {terminal}"
            )
            client.delete(base + "/api/chat/" + scenario, headers=headers)

    from app import client as local_client
    from api import chat as chat_api

    for case, error, code, retryable in [
        ("internal", RuntimeError("private-error-sentinel"), "internal", False),
        ("timeout", TimeoutError("private-error-sentinel"), "network", True),
    ]:

        async def failed_stream(_request, failure=error):
            yield {"text": "partial sentinel"}
            raise failure

        monkeypatch.setattr(chat_api, "chat_events", failed_stream)
        with local_client:
            token = local_client.post("/api/login", json={"password": TEST_PASSWORD}).json()["token"]
            headers = {"Authorization": "Bearer " + token}
            response = local_client.post(
                "/api/chat", headers=headers, json={"turn_id": case, "messages": [{"role": "user", "content": case}]}
            )
            original = frames(response)
            assert response.status_code == 200 and original[0].get("text") == "partial sentinel", (
                f"case {case}: {original}"
            )
            terminal = original[-1]
            assert terminal.get("error") and terminal.get("code") == code and terminal.get("retryable") is retryable, (
                f"case {case}: {terminal}"
            )
            assert "private-error-sentinel" not in terminal["error"], f"case {case} safety: {terminal}"
            replay = frames(local_client.get(f"/api/chat/{case}/stream", headers=headers))
            assert terminal in replay, f"case {case} reconnect: {replay}"
            local_client.delete(f"/api/chat/{case}", headers=headers)
