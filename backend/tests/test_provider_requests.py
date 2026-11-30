# isort: skip_file
from app import TEST_PASSWORD, fake_services, live_server

import httpx2 as httpx


class ProviderSession:
    def __init__(self, client, base, env):
        self.client = client
        self.base = base
        self.urls = {
            "anthropic": env["ANTHROPIC_BASE_URL"],
            "openai": env["OPENAI_BASE_URL"].removesuffix("/v1"),
            "compatible": env["OPENAI_COMPATIBLE_BASE_URL"].removesuffix("/v1"),
        }
        token = client.post(base + "/api/login", json={"password": TEST_PASSWORD}).json()["token"]
        self.headers = {"Authorization": "Bearer " + token}
        self.index = 0

    def send(self, model, extra, endpoint="chat"):
        provider = model.partition("/")[0] if "/" in model else "anthropic"
        url = self.urls[provider] + "/__requests"
        before = self.client.get(url).json()
        self.index += 1
        payload = {"model": model, "messages": [{"role": "user", "content": "hello"}], **extra}
        if endpoint == "chat":
            payload["turn_id"] = f"provider-request-{self.index}"
        response = self.client.post(self.base + "/api/" + endpoint, headers=self.headers, json=payload)
        assert response.status_code == 200, f"case {model} {endpoint}: {response.text}"
        requests = self.client.get(url).json()[len(before) :]
        assert len(requests) == 1, f"case {model} {endpoint} provider requests: {requests}"
        if endpoint == "chat":
            self.client.delete(self.base + "/api/chat/" + payload["turn_id"], headers=self.headers)
        return requests[0]


def tool_names(request):
    return [tool.get("name", tool.get("function", {}).get("name")) for tool in request.get("tools", [])]


# CHAT-4
def test_chat_offers_exactly_enabled_tools():
    with fake_services() as env, live_server(env) as base, httpx.Client(trust_env=False, timeout=20) as client:
        session = ProviderSession(client, base, env)
        for case, model, options, expected in [
            (
                "ordered",
                "claude-sonnet-5",
                {"enabled_tools": ["calculator", "search_web", "fetch_url"]},
                ["calculator", "search_web", "fetch_url"],
            ),
            ("empty overrides legacy", "claude-sonnet-5", {"enabled_tools": [], "allow_tools": True}, []),
            ("legacy on", "claude-sonnet-5", {"allow_tools": True}, ["search_web", "fetch_url"]),
            ("legacy off", "claude-sonnet-5", {}, []),
            ("unsupported model", "compatible/fake", {"enabled_tools": ["calculator", "search_web"]}, []),
        ]:
            request = session.send(model, options)
            assert tool_names(request) == expected, f"case {case}: {request.get('tools')}"


# PROV-1
def test_provider_requests_preserve_system_order_and_vision_capability():
    image = {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "aW1hZ2U="}}
    messages = [
        {"role": "user", "content": [{"type": "text", "text": "first sentinel"}, image]},
        {"role": "assistant", "content": "second sentinel"},
        {"role": "user", "content": "third sentinel"},
    ]
    with fake_services() as env:
        env["MODELS"] = (
            "claude-novis@deepseek/deepseek-v4-pro,openai/novis@deepseek/deepseek-v4-pro,compatible/novis@deepseek/deepseek-v4-pro"
        )
        with live_server(env) as base, httpx.Client(trust_env=False, timeout=20) as client:
            session = ProviderSession(client, base, env)
            for dialect, model, novis in [
                ("anthropic", "claude-sonnet-5", "claude-novis"),
                ("responses", "openai/gpt-5-mini", "openai/novis"),
                ("chat", "compatible/fake", "compatible/novis"),
            ]:
                for endpoint in ("chat", "complete"):
                    for selected, vision in ((model, True), (novis, False)):
                        case = f"{dialect} {endpoint} vision={vision}"
                        request = session.send(selected, {"system": "system sentinel", "messages": messages}, endpoint)
                        items = request.get("input", request.get("messages"))
                        if dialect == "anthropic":
                            assert request.get("system") == "system sentinel", f"case {case}: {request}"
                        else:
                            assert items[0]["role"] == "system" and items[0]["content"] == "system sentinel", (
                                f"case {case}: {items}"
                            )
                            items = items[1:]
                        assert [item["role"] for item in items] == ["user", "assistant", "user"], (
                            f"case {case}: {items}"
                        )
                        assert (
                            items[0]["content"][0]["text"] == "first sentinel"
                            and items[1]["content"] == "second sentinel"
                            and items[2]["content"] == "third sentinel"
                        ), f"case {case}: {items}"
                        parts = items[0]["content"]
                        assert len(parts) == (2 if vision else 1), f"case {case} image: {parts}"
                        if vision:
                            block = parts[1]
                            if dialect == "anthropic":
                                assert block.get("type") == "image" and block.get("source") == image["source"], (
                                    f"case {case}: {block}"
                                )
                            elif dialect == "responses":
                                assert (
                                    block.get("type") == "input_image"
                                    and block.get("image_url") == "data:image/png;base64,aW1hZ2U="
                                ), f"case {case}: {block}"
                            else:
                                assert (
                                    block.get("type") == "image_url"
                                    and block.get("image_url", {}).get("url") == "data:image/png;base64,aW1hZ2U="
                                ), f"case {case}: {block}"


# PROV-3
def test_provider_reasoning_and_temperature_follow_capabilities():
    with fake_services() as env:
        env["MODELS"] = "openai/gpt-4.1"
        with live_server(env) as base, httpx.Client(trust_env=False, timeout=20) as client:
            session = ProviderSession(client, base, env)
            for case, model, effort, accepts_temperature in [
                ("adaptive", "claude-sonnet-5", "medium", False),
                ("budget", "claude-haiku-4-5", "medium", False),
                ("responses", "openai/gpt-5.5", "medium", False),
                ("adaptive off", "claude-sonnet-5", "", False),
                ("budget off", "claude-haiku-4-5", "", True),
                ("responses off", "openai/gpt-5.5", "", False),
                ("no reasoning", "openai/gpt-4.1", "medium", True),
                ("completions", "compatible/fake", "medium", True),
            ]:
                request = session.send(model, {"effort": effort, "temperature": 0.37})
                if accepts_temperature:
                    assert request.get("temperature") == 0.37, f"case {case} temperature: {request}"
                else:
                    assert "temperature" not in request, f"case {case} temperature: {request}"
                if case == "adaptive":
                    assert (
                        request.get("thinking", {}).get("type") == "adaptive"
                        and request.get("output_config", {}).get("effort") == effort
                    ), f"case {case}: {request}"
                elif case == "budget":
                    assert (
                        request.get("thinking", {}).get("type") == "enabled"
                        and request["thinking"].get("budget_tokens", 0) > 0
                        and "output_config" not in request
                    ), f"case {case}: {request}"
                elif case == "responses":
                    assert request.get("reasoning", {}).get("effort") == effort, f"case {case}: {request}"
                elif case == "responses off":
                    assert request.get("reasoning", {}).get("effort") == "none", f"case {case}: {request}"
                else:
                    assert all(
                        key not in request for key in ("thinking", "output_config", "reasoning", "reasoning_effort")
                    ), f"case {case}: {request}"


# PROV-4
def test_cache_marks_only_nonempty_stable_system():
    with fake_services() as env, live_server(env) as base, httpx.Client(trust_env=False, timeout=20) as client:
        session = ProviderSession(client, base, env)
        for case, system in [
            ("both", ["stable sentinel", "volatile sentinel"]),
            ("empty stable", ["", "volatile sentinel"]),
        ]:
            request = session.send("claude-sonnet-5", {"system": system})
            blocks = request.get("system")
            assert isinstance(blocks, list), f"case {case} blocks: {request}"
            assert [block["text"] for block in blocks] == [part for part in system if part], (
                f"case {case} blocks: {blocks}"
            )
            for block in blocks:
                if block["text"] == "stable sentinel":
                    assert block.get("cache_control", {}).get("type") == "ephemeral", f"case {case} stable: {block}"
                else:
                    assert "cache_control" not in block, f"case {case} volatile: {block}"
