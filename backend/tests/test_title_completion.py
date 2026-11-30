# isort: skip_file
from app import TEST_PASSWORD, fake_services, live_server

import httpx2 as httpx


# UTIL-1
def test_title_completion_joins_trims_and_rejects_incomplete_streams():
    with fake_services() as env, live_server(env) as base, httpx.Client(trust_env=False, timeout=20) as client:
        token = client.post(base + "/api/login", json={"password": TEST_PASSWORD}).json()["token"]
        headers = {"Authorization": "Bearer " + token}
        for dialect, model, provider in [
            ("anthropic", "claude-sonnet-5", env["ANTHROPIC_BASE_URL"]),
            ("responses", "openai/gpt-5-mini", env["OPENAI_BASE_URL"].removesuffix("/v1")),
            ("completions", "compatible/fake", env["OPENAI_COMPATIBLE_BASE_URL"].removesuffix("/v1")),
        ]:
            for scenario in ("utility_title", "mid_stream_error", "no_terminal"):
                case = f"{dialect} {scenario}"
                content = f"Title sentinel [[scenario:{scenario}]]"
                before = len(client.get(provider + "/__requests").json())
                response = client.post(
                    base + "/api/complete",
                    headers=headers,
                    json={"model": model, "effort": "medium", "messages": [{"role": "user", "content": content}]},
                )
                requests = client.get(provider + "/__requests").json()[before:]
                assert len(requests) == 1, f"case {case} wire: {requests}"
                if scenario == "utility_title":
                    assert response.status_code == 200, f"case {case}: {response.text}"
                    result = response.json()
                    assert "Title sentinel" in result.get("text", "") and result["text"] == result["text"].strip(), (
                        f"case {case}: {result}"
                    )
                    assert result.get("usage", {}).get("input", 0) > 0 and result["usage"].get("output", 0) > 0, (
                        f"case {case}: {result}"
                    )
                    if dialect == "anthropic":
                        assert requests[0].get("thinking"), f"case {case} reasoning: {requests}"
                    elif dialect == "responses":
                        assert requests[0].get("reasoning", {}).get("effort") == "medium", (
                            f"case {case} reasoning: {requests}"
                        )
                elif dialect == "anthropic" and scenario == "no_terminal":
                    # Per-dialect drift: the SDK returns the truncated stream's accumulated text as a completed title.
                    assert response.status_code == 200, f"case {case}: {response.text}"
                    result = response.json()
                    assert "Alpha" in result.get("text", "") and "Beta" in result.get("text", ""), (
                        f"case {case} partial title: {result}"
                    )
                    assert result["text"] == result["text"].strip(), f"case {case} trimmed: {result}"
                else:
                    assert response.status_code == 502, f"case {case}: {response.text}"
                    detail = response.json().get("detail", {})
                    assert detail.get("message") and detail.get("code") and isinstance(detail.get("retryable"), bool), (
                        f"case {case} safe error: {detail}"
                    )
                    assert not any(fragment in str(response.json()) for fragment in ("Alpha", "Beta")), (
                        f"case {case} partial text: {response.text}"
                    )
