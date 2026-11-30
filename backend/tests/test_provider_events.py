# isort: skip_file
from app import TEST_PASSWORD, fake_services, live_server

import json

import httpx2 as httpx


# PROV-2
def test_provider_stream_orders_events_and_normalizes_usage():
    with fake_services("tool_call,success") as env:
        env["MODELS"] = "compatible/fake@tools"
        with live_server(env) as base, httpx.Client(trust_env=False, timeout=20) as client:
            token = client.post(base + "/api/login", json={"password": TEST_PASSWORD}).json()["token"]
            headers = {"Authorization": "Bearer " + token}
            cases = [
                ("anthropic", "claude-sonnet-5", "events"),
                ("responses", "openai/gpt-5-mini", "events"),
                ("completions", "compatible/fake", "events"),
                ("anthropic citation", "claude-sonnet-5", "hosted_search"),
                ("no usage", "openai/gpt-5-mini", "no_usage"),
                ("anthropic tool", "claude-sonnet-5", None),
                ("responses tool", "openai/gpt-5-mini", None),
                ("completions tool", "compatible/fake", None),
            ]
            for case, model, scenario in cases:
                turn = "provider-events-" + case.replace(" ", "-")
                response = client.post(
                    base + "/api/chat",
                    headers=headers,
                    json={
                        "turn_id": turn,
                        "model": model,
                        "messages": [
                            {"role": "user", "content": f"[[scenario:{scenario}]]" if scenario else "tool call"}
                        ],
                        "enabled_tools": ["calculator"] if scenario is None else [],
                    },
                )
                assert response.status_code == 200, f"case {case}: {response.text}"
                frames = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
                events = []
                for frame in frames:
                    if "tool" in frame:
                        events.append(("tool", frame["tool"]["name"], frame["tool"]["status"]))
                    elif "think" in frame:
                        events.append(("think", frame["think"]))
                    elif "text" in frame:
                        events.append(("text", frame["text"]))
                    elif "search" in frame:
                        events.append(("search", frame["search"]))
                    elif "results" in frame:
                        events.append(("results", [(hit["title"], hit["url"]) for hit in frame["results"]]))
                answer = [("text", "Alpha\n"), ("text", "Beta")]
                if scenario is None:
                    expected = [("tool", "calculator", "running"), ("tool", "calculator", "completed"), *answer]
                elif case == "responses":
                    expected = [
                        ("think", "reasoning sentinel"),
                        answer[0],
                        ("results", [("citation sentinel", "https://example.org/source")]),
                        answer[1],
                    ]
                elif case == "anthropic citation":
                    expected = [
                        ("search", "hosted query sentinel"),
                        ("results", [("hosted title sentinel", "https://example.org/hosted")]),
                        *answer,
                    ]
                elif scenario == "events":
                    expected = [("think", "reasoning sentinel"), *answer]
                else:
                    expected = answer
                assert events == expected, f"case {case} ordered stream: {frames}"
                usage = [frame["usage"] for frame in frames if "usage" in frame]
                if case == "no usage":
                    assert not usage, f"case {case} usage: {frames}"
                else:
                    count = 2 if scenario is None else 1
                    assert len(usage) == 1, f"case {case} usage count: {frames}"
                    required = {"model", "calls", "input", "output", "cache_read", "cache_write", "usd", "unpriced"}
                    assert required <= usage[0].keys(), f"case {case} usage keys: {usage}"
                    assert usage[0]["model"] == model, f"case {case} usage model: {usage}"
                    assert (usage[0]["calls"], usage[0]["input"], usage[0]["output"]) == (
                        count,
                        11 * count,
                        7 * count,
                    ), f"case {case} usage totals: {usage}"
                    assert usage[0]["cache_read"] == 0 and usage[0]["cache_write"] == 0, (
                        f"case {case} cache usage: {usage}"
                    )
                    assert isinstance(usage[0]["usd"], (int, float)) and isinstance(usage[0]["unpriced"], int), (
                        f"case {case} pricing: {usage}"
                    )
                    assert "usage" in frames[-2], f"case {case} usage position: {frames}"
                assert frames[-1].get("done") is True, f"case {case} terminal: {frames}"
                client.delete(base + "/api/chat/" + turn, headers=headers)
