import json

from app import fake_services, run_script

SEARCH_SCRIPT = """
import asyncio, json, os
import httpx2 as httpx
from tools.conversa_tool import ToolCall, execute_tool
from tools.registry import TOOL_REGISTRY

async def main():
    async with httpx.AsyncClient(trust_env=False) as client:
        url = os.environ['HTTP_PROXY'] + '/__requests'
        before = (await client.get(url)).json()
        result = await execute_tool(TOOL_REGISTRY['search_web'], ToolCall('search', 'search_web', {'query': os.environ['TEST_QUERY']}))
        after = (await client.get(url)).json()
    print(json.dumps({'content': json.loads(result.content), 'error': result.error, 'connects': after[len(before):]}))

asyncio.run(main())
"""


# TOOL-5
def test_search_falls_back_and_filters_results():
    with fake_services() as env:
        env.update({"HTTPS_PROXY": env["HTTP_PROXY"], "https_proxy": env["HTTP_PROXY"]})
        exa, brave = "api.exa.ai:443", "api.search.brave.com:443"
        cases = [
            ("searxng only", {}, []),
            ("exa failure", {"EXA_API_KEY": "test-key"}, [exa]),
            ("brave failure", {"BRAVE_API_KEY": "test-key"}, [brave]),
            ("both failures", {"EXA_API_KEY": "test-key", "BRAVE_API_KEY": "test-key"}, [exa, brave]),
        ]
        for case, changes, connects in cases:
            output = run_script(SEARCH_SCRIPT, {**env, **changes, "TEST_QUERY": "search sentinel"})
            result = json.loads(output.strip().splitlines()[-1])
            assert result["error"] is None, f"case {case}: {result}"
            assert result["connects"] == connects, f"case {case} finder order: {result['connects']}"
            hits = result["content"]["results"]
            urls = [hit["url"] for hit in hits]
            assert urls == ["http://example.org/article", "https://notmedium.com/article"], f"case {case}: {hits}"
            assert all(hit["title"] != "Missing" for hit in hits), f"case {case} missing URL: {hits}"
        for case, changes, expected in [
            ("no finder", {"SEARXNG_URL": "", "TEST_QUERY": "anything"}, "tool_unavailable"),
            ("finder fails", {"TEST_QUERY": "[[scenario:failure]]"}, "tool_unavailable"),
        ]:
            result = json.loads(run_script(SEARCH_SCRIPT, {**env, **changes}).strip().splitlines()[-1])
            assert result["error"] == expected, f"case {case}: {result}"
