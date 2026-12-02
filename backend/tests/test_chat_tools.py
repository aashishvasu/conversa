# isort: skip_file
from app import TEST_PASSWORD, fake_services, live_server

import json

import httpx2 as httpx


def chat(client, base, headers, url, turn, tools, model="claude-sonnet-5", **options):
    before = client.get(url + "/__requests").json()
    response = client.post(
        base + "/api/chat",
        headers=headers,
        json={
            "turn_id": turn,
            "model": model,
            "messages": [{"role": "user", "content": "test"}],
            "enabled_tools": tools,
            **options,
        },
    )
    assert response.status_code == 200, f"case {turn}: {response.text}"
    frames = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
    requests = client.get(url + "/__requests").json()[len(before) :]
    client.delete(base + "/api/chat/" + turn, headers=headers)
    return frames, requests


def credentials(client, base):
    token = client.post(base + "/api/login", json={"password": TEST_PASSWORD}).json()["token"]
    return {"Authorization": "Bearer " + token}


def result_content(request):
    return request["messages"][-1]["content"][0]["content"]


# CHAT-5
def test_chat_tool_loop_returns_results_and_sourced_artifacts():
    cases = [
        ("split", "tool_call,success", ["calculator"], {}, None, "compatible/fake"),
        ("reasoning", "tool_reasoning,success", ["calculator"], {}, None, "claude-sonnet-5"),
        ("invalid", "tool_invalid,success", ["calculator"], {}, "invalid_arguments", "claude-sonnet-5"),
        ("failure", "tool_failure,success", ["calculator"], {}, "tool_error", "claude-sonnet-5"),
        ("fetch", "tool_fetch,success", ["fetch_url"], {}, None, "claude-sonnet-5"),
        ("search", "tool_search,success", ["search_web"], {}, None, "claude-sonnet-5"),
        ("rejected", "tool_rejected,success", ["fetch_url"], {}, "tool_rejected", "claude-sonnet-5"),
        (
            "round limit",
            "tool_call,tool_call,success",
            ["calculator"],
            {"tool_max_rounds": 1},
            "tool_round_limit",
            "claude-sonnet-5",
        ),
        (
            "call limit",
            "tool_search,tool_call,success",
            ["search_web", "calculator"],
            {"tool_max_calls": 1},
            "tool_call_limit",
            "claude-sonnet-5",
        ),
    ]
    for case, sequence, tools, options, error, model in cases:
        with fake_services(sequence) as env:
            env["MODELS"] = "compatible/fake@tools"
            with live_server(env) as base, httpx.Client(trust_env=False, timeout=20) as client:
                hits = client.get(env["SEARXNG_URL"] + "/search", params={"q": "search sentinel"}).json()["results"]
                expected_sources = [
                    {"title": hits[0]["title"], "url": hits[0]["url"].split("?")[0]},
                    {"title": hits[4]["title"], "url": hits[4]["url"]},
                ]
                provider = (
                    env["OPENAI_COMPATIBLE_BASE_URL"].removesuffix("/v1")
                    if case == "split"
                    else env["ANTHROPIC_BASE_URL"]
                )
                frames, requests = chat(
                    client,
                    base,
                    credentials(client, base),
                    provider,
                    case.replace(" ", "-"),
                    tools,
                    model=model,
                    **options,
                )
                assert len(requests) == (3 if "limit" in case else 2), f"case {case} requests: {requests}"
                raw_result = (
                    requests[-1]["messages"][-1]["content"] if case == "split" else result_content(requests[-1])
                )
                result = json.loads(raw_result)
                if error:
                    assert result.get("error", {}).get("code") == error, f"case {case} result: {result}"
                else:
                    assert "error" not in result, f"case {case} result: {result}"
                if case in ("split", "reasoning"):
                    assert result.get("result") == 2, f"case {case} result: {result}"
                if case == "reasoning":
                    assert any(
                        block.get("type") == "thinking" and block.get("thinking") == "earlier reasoning sentinel"
                        for block in requests[1]["messages"][-2]["content"]
                    ), f"case {case} reasoning: {requests[1]}"
                if case in ("search", "call limit"):
                    search_result = result if case == "search" else json.loads(result_content(requests[1]))
                    assert search_result["results"] == expected_sources, f"case {case} model sources: {search_result}"
                if case == "call limit":
                    assert requests[-1]["messages"][-2]["content"][0]["name"] == "calculator", (
                        f"case {case}: {requests[-1]}"
                    )
                assert [frame["text"] for frame in frames if "text" in frame] == ["Alpha\n", "Beta"], (
                    f"case {case} answer: {frames}"
                )
                usage = [frame["usage"] for frame in frames if "usage" in frame]
                assert len(usage) == 1 and all(
                    usage[0][key] == value * len(requests)
                    for key, value in (("calls", 1), ("input", 11), ("output", 7))
                ), f"case {case} usage: {frames}"
                artifacts = [frame["artifact"] for frame in frames if "artifact" in frame]
                if case in ("search", "call limit"):
                    assert len(artifacts) == 1 and artifacts[0]["tool"] == "search_web", (
                        f"case {case} artifact: {artifacts}"
                    )
                    assert artifacts[0]["output"] == {"results": expected_sources}, (
                        f"case {case} artifact sources: {artifacts}"
                    )
                elif case == "fetch":
                    assert len(artifacts) == 1 and artifacts[0]["tool"] == "fetch_url", (
                        f"case {case} artifact: {artifacts}"
                    )
                    assert (
                        "html-page" in artifacts[0]["output"]["excerpt"] and "content" not in artifacts[0]["output"]
                    ), f"case {case} artifact output: {artifacts}"
                else:
                    assert not artifacts, f"case {case} artifacts: {artifacts}"


# CHAT-6
def test_unavailable_search_switches_to_hosted_without_affecting_other_tools():
    with fake_services("tool_search,tool_call,hosted_search,tool_rejected,success") as env:
        env["SEARXNG_URL"] = ""
        with live_server(env) as base, httpx.Client(trust_env=False, timeout=20) as client:
            headers = credentials(client, base)
            url = env["ANTHROPIC_BASE_URL"]
            for case, tools in [("unavailable", ["search_web", "calculator"]), ("policy", ["fetch_url", "calculator"])]:
                frames, requests = chat(client, base, headers, url, "fallback-" + case, tools)
                assert len(requests) == (3 if case == "unavailable" else 2), f"case {case}: {frames}, {requests}"
                names = [tool.get("name") for tool in requests[1].get("tools", [])]
                assert "calculator" in names, f"case {case} other tools: {names}"
                assert "web_fetch" not in names, f"case {case} unrelated or rejected hosted fetch: {names}"
                if case == "unavailable":
                    assert "web_search" in names and "search_web" not in names, f"case {case}: {names}"
                    later_names = [tool.get("name") for tool in requests[2].get("tools", [])]
                    assert (
                        "web_search" in later_names and "calculator" in later_names and "web_fetch" not in later_names
                    ), f"case {case} later round: {later_names}"
                    artifacts = [frame["artifact"] for frame in frames if "artifact" in frame]
                    assert len(artifacts) == 1 and artifacts[0]["tool"] == "search_web", (
                        f"case {case} artifact: {artifacts}"
                    )
                    assert (
                        artifacts[0]["input"]["query"] == "hosted query sentinel"
                        and artifacts[0]["output"]["results"][0]["url"] == "https://example.org/hosted"
                    ), f"case {case} source: {artifacts}"
                    assert "raw-page-sentinel" not in json.dumps(artifacts), f"case {case} raw page: {artifacts}"
                else:
                    assert "web_search" not in names and "fetch_url" in names, f"case {case}: {names}"
    with fake_services("tool_search,success") as env:
        env.update({"SEARXNG_URL": "", "MODELS": "compatible/fake@tools"})
        with live_server(env) as base, httpx.Client(trust_env=False, timeout=20) as client:
            url = env["OPENAI_COMPATIBLE_BASE_URL"].removesuffix("/v1")
            frames, requests = chat(
                client,
                base,
                credentials(client, base),
                url,
                "fallback-compatible",
                ["search_web", "calculator"],
                model="compatible/fake",
            )
            assert len(requests) == 2, f"case compatible: {frames}, {requests}"
            assert any(
                frame.get("tool", {}).get("name") == "search_web" and frame["tool"].get("status") == "error"
                for frame in frames
            ), f"case compatible unavailable: {frames}"
            tools = requests[1].get("tools", [])
            assert [tool.get("function", {}).get("name") for tool in tools] == ["calculator"], (
                f"case compatible hosted tools absent: {tools}"
            )


# CHAT-6
def test_last_unavailable_tool_leaves_no_tools_on_the_next_request():
    with fake_services("tool_search,success") as env:
        env.update({"SEARXNG_URL": "", "MODELS": "compatible/fake@tools"})
        with live_server(env) as base, httpx.Client(trust_env=False, timeout=20) as client:
            url = env["OPENAI_COMPATIBLE_BASE_URL"].removesuffix("/v1")
            frames, requests = chat(
                client,
                base,
                credentials(client, base),
                url,
                "fallback-last-tool",
                ["search_web"],
                model="compatible/fake",
            )
            assert len(requests) == 2, f"case last-tool: {frames}, {requests}"
            assert "tools" not in requests[1], f"case last-tool next request: {requests[1]}"
