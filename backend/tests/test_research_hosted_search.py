# isort: skip_file
from app import TEST_PASSWORD, fake_services, live_server

import json

import httpx2 as httpx


# RES-9
def test_research_falls_back_to_hosted_search_and_counts_its_usage():
    with fake_services() as env:
        env["SEARXNG_URL"] = "http://127.0.0.1:9"
        with live_server(env) as base, httpx.Client(trust_env=False, timeout=35) as client:
            token = client.post(base + "/api/login", json={"password": TEST_PASSWORD}).json()["token"]
            headers = {"Authorization": "Bearer " + token, "x-conversa-client": "1"}
            body = {
                "id": "hosted-search",
                "goal": "Research sentinel [[scenario:hosted_search]]",
                "models": {role: "claude-sonnet-5" for role in ("search", "note", "report")},
                "answers": {},
                "depth": 1,
            }
            start = client.post(base + "/api/research", headers=headers, json=body)
            assert start.status_code == 200, f"case start: {start.text}"
            response = client.get(base + "/api/research/hosted-search/stream", headers=headers)
            events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
            requests = client.get(env["ANTHROPIC_BASE_URL"] + "/__requests").json()
            hosted = [
                request
                for request in requests
                if any(tool.get("name") == "web_search" for tool in request.get("tools", []))
            ]
            assert hosted, f"case hosted request: {requests}"
            assert any(
                source.get("url") == "http://8.8.8.8/hosted" and "hosted title sentinel" in source.get("title", "")
                for source in events[-1].get("sources", [])
            ), f"case hosted result: {events[-1]}"
            spend = events[-1].get("spend", {})
            assert (
                spend.get("calls") == len(requests)
                and spend.get("input", 0) > 0
                and spend.get("usd", 0) >= 0.01 * len(hosted)
            ), f"case spend: {spend}, {requests}"
            client.post(base + "/api/research/hosted-search/ack", headers=headers)
