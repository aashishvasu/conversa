# isort: skip_file
from app import fake_services, run_script

import json

RETRY_SCRIPT = """
import asyncio, json, os
import httpx2 as httpx
from research.gather import gather_task, search

async def main():
    async with httpx.AsyncClient(trust_env=False) as client:
        if os.environ['SEARXNG_URL']:
            url = os.environ['HTTP_PROXY'] + '/__counts'
            for case in ['retry-server', 'retry-policy']:
                before = (await client.get(url)).json()
                result = await gather_task({'id': case, 'question': case}, {'objective': 'x', 'scope': 'x'}, 'claude-sonnet-5', 'claude-sonnet-5', {}, [], set(), limit=1)
                after = (await client.get(url)).json()
                path = '/failure' if case == 'retry-server' else '/redirect'
                print(json.dumps({'case': case, 'requests': after.get(path, 0) - before.get(path, 0), 'result': result}))
        else:
            url = os.environ['ANTHROPIC_BASE_URL'] + '/__requests'
            for case in ['rate_limit', 'authorization']:
                before = len((await client.get(url)).json())
                try:
                    await search('[[scenario:' + case + ']]', 'claude-sonnet-5')
                except Exception as error:
                    name = type(error).__name__
                else:
                    name = 'no error'
                after = len((await client.get(url)).json())
                print(json.dumps({'case': case, 'requests': after - before, 'error': name}))

asyncio.run(main())
"""


# PROV-7
def test_research_retries_by_failure_kind():
    for provider in (False, True):
        with fake_services() as env:
            if provider:
                env["SEARXNG_URL"] = ""
            output = run_script(RETRY_SCRIPT, env)
            results = [json.loads(line) for line in output.splitlines() if line.startswith('{"case"')]
            assert len(results) == 2, f"cases missing: {output}"
            for item in results:
                case = item["case"]
                if case == "rate_limit":
                    assert item["requests"] == 3 and item["error"] == "RateLimitError", f"case {case}: {item}"
                elif case == "authorization":
                    assert item["requests"] == 1 and item["error"] == "AuthenticationError", f"case {case}: {item}"
                else:
                    assert item["result"]["evidence"] and "error" in item["result"]["evidence"][0], (
                        f"case {case}: {item}"
                    )
                    assert item["requests"] == (3 if case == "retry-server" else 1), f"case {case}: {item}"
