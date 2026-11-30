import json

from app import fake_services, run_script

FETCH_SCRIPT = """
import asyncio, json, os
import httpx2 as httpx
from tools.conversa_tool import ToolCall, execute_tool
from tools.fetch import TOPIC_BUDGET
from tools.registry import TOOL_REGISTRY

async def call(url, **options):
    result = await execute_tool(TOOL_REGISTRY['fetch_url'], ToolCall('fetch', 'fetch_url', {'url': url, **options}))
    return {'content': json.loads(result.content), 'error': result.error}

async def counts():
    async with httpx.AsyncClient(trust_env=False) as client:
        return (await client.get(os.environ['HTTP_PROXY'] + '/__counts')).json()

async def main():
    root = 'http://8.8.8.8'
    blocked = ['http://10.0.0.1/', 'http://127.0.0.1/', 'http://169.254.1.1/', 'http://169.254.169.254/', 'http://[::1]/', 'http://[::ffff:127.0.0.1]/', 'http://localhost/', 'file:///etc/passwd']
    blocked += [root + '/redirect' + suffix for suffix in ['', '/private', '/linklocal', '/metadata', '/ipv6', '/mapped', '/localhost', '/file']]
    result = {'blocked': {url: await call(url) for url in blocked}, 'topic_budget': TOPIC_BUDGET}
    result['pages'] = {path: await call(root + path) for path in ['/html', '/pdf', '/json', '/text']}
    result['raw'] = await call(root + '/html', raw=True, topic='not-present')
    result['topic'] = await call(root + '/html', topic='Targetneedle')
    result['missing_topic'] = await call(root + '/long', topic='unmatchedneedle')
    result['headingless'] = await call(root + '/headingless', topic='quartzneedle')
    result['long_topic'] = await call(root + '/topic', topic='Topicneedle')
    windows = []
    offset = 0
    while offset is not None:
        page = await call(root + '/long', offset=offset)
        windows.append(page)
        next_offset = page['content']['nextOffset']
        assert next_offset is None or next_offset > offset, f'case paging did not advance: {next_offset}, {offset}'
        offset = next_offset
    result['windows'] = windows
    result['equivalent'] = [await call(root + '/same?utm_source=one'), await call(root + '/same?utm_source=two')]
    result['concurrent'] = await asyncio.gather(call(root + '/slow'), call(root + '/slow'))
    result['failures'] = await asyncio.gather(call(root + '/failure'), call(root + '/failure'))
    result['fail_again'] = await call(root + '/failure')
    result['counts'] = await counts()
    print(json.dumps(result))

asyncio.run(main())
"""

LRU_SCRIPT = """
import asyncio, json, os
import httpx2 as httpx
from tools.conversa_tool import ToolCall, execute_tool
from tools.registry import TOOL_REGISTRY

async def call(path):
    result = await execute_tool(TOOL_REGISTRY['fetch_url'], ToolCall('fetch', 'fetch_url', {'url': 'http://8.8.8.8' + path}))
    assert result.error is None, (path, result.content)

async def main():
    for path in ['/huge-a', '/huge-b', '/huge-c', '/huge-d', '/huge-a', '/huge-e', '/huge-a', '/huge-b']:
        await call(path)
    async with httpx.AsyncClient(trust_env=False) as client:
        print(json.dumps((await client.get(os.environ['HTTP_PROXY'] + '/__counts')).json()))

asyncio.run(main())
"""


# TOOL-4
def test_fetch_public_pages_and_refuse_private_targets():
    with fake_services() as env:
        result = json.loads(run_script(FETCH_SCRIPT, env).strip().splitlines()[-1])
        for case, page in result["blocked"].items():
            assert page["error"] == "tool_rejected", f"case forbidden {case}: {page}"
        for case, kind, sentinel in [
            ("/html", "article", "html-page"),
            ("/pdf", "pdf", "pdf-page"),
            ("/json", "json", "json-page"),
            ("/text", "text", "text-page"),
        ]:
            page = result["pages"][case]
            assert page["error"] is None and page["content"]["kind"] == kind, f"case {case}: {page}"
            assert sentinel in page["content"]["content"], f"case {case} content: {page}"
        raw = result["raw"]["content"]["content"]
        assert "<html>" in raw and "html-page" in raw, f"case raw: {raw}"
        selected = result["topic"]["content"]["content"]
        assert "html-page" in selected and "other-page" not in selected, f"case topic match: {selected}"
        missing = result["missing_topic"]["content"]["content"]
        assert missing == ("page-sentinel-" * 15000)[: result["topic_budget"]], "case missing topic"
        headingless = result["headingless"]["content"]["content"]
        assert "headingless-sentinel" in headingless and "intro-sentinel" not in headingless, "case topic without headings"
        long_topic = result["long_topic"]["content"]["content"]
        assert "section-sentinel" in long_topic and "other-sentinel" not in long_topic and len(long_topic) < len("section-sentinel " * 4000), "case topic budget"
        pages = [window["content"] for window in result["windows"]]
        content = "".join(page["content"] for page in pages)
        assert content == "page-sentinel-" * 15000, "case paging gaps or overlaps"
        assert all(page["totalChars"] == len(content) for page in pages), "case paging total"
        assert all(page["nextOffset"] == pages[i + 1]["offset"] for i, page in enumerate(pages[:-1])) and pages[-1]["nextOffset"] is None, "case paging offsets"
        assert all(page["error"] is None for page in result["equivalent"] + result["concurrent"]), "case cache success"
        assert all(page["error"] == "tool_error" for page in result["failures"] + [result["fail_again"]]), "case failure"
        counts = result["counts"]
        for case, expected in [("/html", 2), ("/same", 1), ("/slow", 1), ("/failure", 2)]:
            assert counts.get(case) == expected, f"case cache {case}: {counts}"
        lru = json.loads(run_script(LRU_SCRIPT, env).strip().splitlines()[-1])
        assert lru.get('/huge-a') == 1 and lru.get('/huge-b') == 2, f"case least recently used: {lru}"
