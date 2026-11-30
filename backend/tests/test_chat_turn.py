# isort: skip_file
import json
import threading
from concurrent.futures import ThreadPoolExecutor

import httpx2 as httpx
from app import TEST_PASSWORD, fake_services, live_server


def frames(response):
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]


def first_frame(lines):
    for line in lines:
        if line.startswith("data: "):
            return json.loads(line[6:])
    raise AssertionError("stream ended before its first frame")


# CHAT-2
def test_turn_streams_replays_and_can_be_discarded():
    with (
        fake_services("success,output_limit") as env,
        live_server(env) as base,
        httpx.Client(trust_env=False, timeout=25) as client,
    ):
        token = client.post(base + "/api/login", json={"password": TEST_PASSWORD}).json()["token"]
        headers = {"Authorization": "Bearer " + token}
        for model in ("claude-sonnet-5", "openai/gpt-5-mini", "compatible/fake"):
            turn = "turn-" + model.replace("/", "-")
            payload = {"turn_id": turn, "model": model, "messages": [{"role": "user", "content": "hello"}]}
            response = client.post(base + "/api/chat", headers=headers, json=payload)
            assert response.status_code == 200, f"case {model} status: {response.status_code}"
            original = frames(response)
            assert [item["text"] for item in original if "text" in item] == ["Alpha\n", "Beta"], (
                f"case {model} text: {original}"
            )
            assert len(original) >= 2, f"case {model} usage and done: {original}"
            usage = original[-2].get("usage", {})
            assert original[-1].get("done") is True and usage.get("input", 0) > 0 and usage.get("output", 0) > 0, (
                f"case {model} usage and done: {original}"
            )
            attached = frames(client.post(base + "/api/chat", headers=headers, json=payload))
            assert len(attached) >= 2, f"case {model} duplicate frames: {attached}"
            assert [item["text"] for item in attached if "text" in item] == [
                item["text"] for item in original if "text" in item
            ], f"case {model} duplicate text: {attached}"
            assert attached[-1].get("done") is True and attached[-1].get("finishReason") == original[-1].get(
                "finishReason"
            ), f"case {model} duplicate ending: {attached}"
            attached_usage = attached[-2].get("usage", {})
            assert (
                all(attached_usage.get(key) == usage.get(key) for key in ("calls", "input", "output"))
                and attached_usage.get("calls", 0) > 0
            ), f"case {model} duplicate usage: {attached}"
            next_payload = {**payload, "turn_id": turn + "-next"}
            next_frames = frames(client.post(base + "/api/chat", headers=headers, json=next_payload))
            assert next_frames[-1].get("finishReason") == "output_limit", (
                f"case {model} second provider call: {next_frames}"
            )
            assert client.delete(base + "/api/chat/" + turn, headers=headers).status_code == 200, f"case {model} delete"
            assert client.get(base + "/api/chat/" + turn + "/stream", headers=headers).status_code == 404, (
                f"case {model} deleted"
            )

        slow = {"turn_id": "slow-turn", "messages": [{"role": "user", "content": "[[scenario:slow]]"}]}
        with client.stream("POST", base + "/api/chat", headers=headers, json=slow) as response:
            assert first_frame(response.iter_lines()).get("text") == "Alpha\n", "case disconnect initial frame"
        ready = threading.Event()

        def attach_running():
            payload = {**slow, "messages": [{"role": "user", "content": "[[scenario:output_limit]]"}]}
            with (
                httpx.Client(trust_env=False, timeout=25) as other,
                other.stream("POST", base + "/api/chat", headers=headers, json=payload) as response,
            ):
                lines = response.iter_lines()
                first = first_frame(lines)
                ready.set()
                return [first] + [json.loads(line[6:]) for line in lines if line.startswith("data: ")]

        with ThreadPoolExecutor(max_workers=1) as pool:
            duplicate = pool.submit(attach_running)
            assert ready.wait(5), "case attach running response"
            with client.stream("GET", base + "/api/chat/slow-turn/stream", headers=headers) as response:
                lines = response.iter_lines()
                assert first_frame(lines).get("text") == "Alpha\n", "case reconnect history"
                assert first_frame(lines).get("live") is True, "case reconnect live marker"
                remaining = list(lines)
            attached = duplicate.result(timeout=25)
        assert [item["text"] for item in attached if "text" in item] == ["Alpha\n", "Beta"], (
            f"case attach running text: {attached}"
        )
        assert attached[-1].get("done") is True and not attached[-1].get("finishReason"), (
            f"case attach running ending: {attached}"
        )
        assert any(line.startswith(":") for line in remaining), f"case idle keepalive: {remaining}"
        live = [json.loads(line[6:]) for line in remaining if line.startswith("data: ")]
        assert any(frame.get("text") == "Beta" for frame in live), f"case generation after disconnect: {live}"
        assert live[-1].get("done") is True, f"case reconnect completion: {live}"
        client.delete(base + "/api/chat/slow-turn", headers=headers)

        slow["turn_id"] = "cancel-turn"
        with client.stream("POST", base + "/api/chat", headers=headers, json=slow) as response:
            lines = response.iter_lines()
            assert first_frame(lines).get("text") == "Alpha\n", "case delete running start"
            assert client.delete(base + "/api/chat/cancel-turn", headers=headers).status_code == 200, (
                "case delete running"
            )
            remaining = [json.loads(line[6:]) for line in lines if line.startswith("data: ")]
            assert not any(frame.get("text") == "Beta" or frame.get("done") for frame in remaining), (
                f"case delete stops generation: {remaining}"
            )
        assert client.get(base + "/api/chat/cancel-turn/stream", headers=headers).status_code == 404, (
            "case deleted running turn"
        )
        assert client.delete(base + "/api/chat/unknown-turn", headers=headers).status_code == 200, "case delete unknown"
