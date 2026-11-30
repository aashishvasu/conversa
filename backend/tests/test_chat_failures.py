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
                # Anthropic's SDK synthesizes a final message from a truncated stream, so EOF ends done, not provider_error.
                anthropic_eof = dialect == "anthropic" and scenario == "no_terminal"
                if not anthropic_eof and (
                    scenario in ("mid_stream_error", "no_terminal", "content_filter")
                    or (scenario == "refusal" and dialect == "responses")
                ):
                    assert terminal.get("error"), f"case {case}: {events}"
                    if scenario == "mid_stream_error" and dialect != "responses":
                        assert "scripted error" in terminal["error"], f"case {case} provider explanation: {events}"
                    if scenario == "no_terminal":
                        assert terminal.get("code") == "provider_error", f"case {case}: {events}"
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
            assert (
                f"{scenario} sentinel" in terminal.get("error", "") and "request-id-sentinel" not in terminal["error"]
            ), f"case {scenario} explanation: {terminal}"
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
