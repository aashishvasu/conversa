# isort: skip_file
from app import client, login


# CHAT-1
def test_invalid_chat_requests_are_rejected_before_a_turn_exists():
    headers = {"Authorization": "Bearer " + login()}
    base = {"turn_id": "invalid-chat-turn", "messages": [{"role": "user", "content": "hello"}]}
    cases = [
        ("missing turn_id", {"messages": base["messages"]}, 422),
        ("unsupported effort", {**base, "effort": "invalid-effort"}, 400),
        ("unknown tool", {**base, "enabled_tools": ["invalid-tool"]}, 400),
        ("duplicate tool", {**base, "enabled_tools": ["calculator", "calculator"]}, 400),
        (
            "unsupported image",
            {
                **base,
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "image", "source": {"type": "base64", "media_type": "image/bmp", "data": "AA=="}}
                        ],
                    }
                ],
            },
            422,
        ),
        ("unknown system field", {**base, "system": {"runtime": {}, "unknown": "value"}}, 422),
        ("missing runtime", {**base, "system": {"instructions": "hello"}}, 422),
    ]
    for case, request, status in cases:
        response = client.post("/api/chat", headers=headers, json=request)
        assert response.status_code == status, f"case {case} status: {response.status_code}"
        detail = response.json()["detail"]
        assert isinstance(detail.get("code"), str) and detail["code"], f"case {case} code: {detail}"
        assert isinstance(detail.get("retryable"), bool), f"case {case} retryable: {detail}"
        turn = client.get("/api/chat/invalid-chat-turn/stream", headers=headers)
        assert turn.status_code == 404, f"case {case} left turn: {turn.status_code}"
