# isort: skip_file
from app import fake_services, run_script

import json

import httpx2 as httpx

SYSTEM = ["stable sentinel", "volatile sentinel"]
JOINED_SYSTEM = "stable sentinel\n\nvolatile sentinel"
PROMPT = "Title sentinel [[scenario:utility_title]]"
MODELS = ("claude-sonnet-5", "openai/gpt-5-mini", "compatible/fake")

# Runs in its own process: provider clients read their base URLs at import, so the fakes' URLs come in through env.
SCRIPT = f"""
import asyncio
import json
from providers import Spend, complete, complete_messages

async def main():
    spend = Spend()
    texts = {{}}
    for model in {MODELS!r}:
        texts[model] = [
            await complete(model, {SYSTEM!r}, {PROMPT!r}, max_tokens=64, spend=spend),
            await complete_messages(model, {SYSTEM!r}, [{{"role": "user", "content": {PROMPT!r}}}], max_tokens=64),
        ]
    print(json.dumps({{"texts": texts, "spend": spend.as_dict()}}))

asyncio.run(main())
"""


# PROV-9
def test_completion_entry_points_send_dialect_requests_and_account_spend():
    with fake_services() as env, httpx.Client(trust_env=False, timeout=20) as client:
        urls = {
            "anthropic": env["ANTHROPIC_BASE_URL"],
            "responses": env["OPENAI_BASE_URL"].removesuffix("/v1"),
            "chat": env["OPENAI_COMPATIBLE_BASE_URL"].removesuffix("/v1"),
        }
        before = {name: len(client.get(url + "/__requests").json()) for name, url in urls.items()}
        result = json.loads(run_script(SCRIPT, env).strip().splitlines()[-1])
        requests = {name: client.get(url + "/__requests").json()[before[name] :] for name, url in urls.items()}

    for name in urls:
        assert len(requests[name]) == 2, f"case {name} wire requests: {requests[name]}"
        for request in requests[name]:
            if name == "anthropic":
                blocks = request.get("system")
                assert [block["text"] for block in blocks] == SYSTEM, f"case {name} system blocks: {blocks}"
                assert blocks[0].get("cache_control", {}).get("type") == "ephemeral", f"case {name}: {blocks}"
                assert "cache_control" not in blocks[1], f"case {name} volatile block: {blocks}"
                items = request["messages"]
            elif name == "responses":
                items = request["input"]
                assert items[0]["role"] == "system" and items[0]["content"] == JOINED_SYSTEM, (
                    f"case {name} system item: {items}"
                )
                items = items[1:]
            else:
                items = request["messages"]
                assert items[0]["role"] == "system" and items[0]["content"] == JOINED_SYSTEM, (
                    f"case {name} system message: {items}"
                )
                items = items[1:]
            assert len(items) == 1 and items[0]["role"] == "user" and items[0]["content"] == PROMPT, (
                f"case {name} user turn: {items}"
            )

    for model, (from_complete, from_messages) in result["texts"].items():
        assert from_complete == from_messages and from_complete == from_complete.strip(), (
            f"case {model} text: {from_complete!r} vs {from_messages!r}"
        )
    assert result["texts"]["claude-sonnet-5"][0] == "Title sentinel", f"case anthropic text: {result['texts']}"

    spend = result["spend"]
    assert spend["calls"] == len(MODELS), f"case spend calls: {spend}"
    assert spend["input"] == 11 * len(MODELS) and spend["output"] == 7 * len(MODELS), f"case spend tokens: {spend}"
