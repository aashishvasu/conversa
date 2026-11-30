# isort: skip_file
from app import TEST_PASSWORD, fake_services, live_server

import json
from itertools import pairwise

import httpx2 as httpx


def headers(client, base):
    token = client.post(base + "/api/login", json={"password": TEST_PASSWORD}).json()["token"]
    return {"Authorization": "Bearer " + token, "x-conversa-client": "1"}


def research_body(run_id, scenario):
    return {
        "id": run_id,
        "brief": {
            "objective": f"Research sentinel [[scenario:{scenario}]]",
            "deliverable": "Report sentinel",
            "scope": ["Research sentinel"],
            "constraints": ["public"],
            "questions": [],
        },
        "models": {role: "claude-sonnet-5" for role in ("search", "note", "report")},
        "answers": {},
        "depth": 8,
    }


def frames(response):
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]


# RES-4
def test_research_events_stream_in_order_and_replay_after_sequence():
    with fake_services() as env, live_server(env) as base, httpx.Client(trust_env=False, timeout=30) as client:
        auth = headers(client, base)
        body = research_body("stream-report", "research_live")
        start = client.post(base + "/api/research", headers=auth, json=body)
        assert start.status_code == 200, f"case start: {start.text}"
        with client.stream("GET", base + "/api/research/stream-report/stream", headers=auth) as response:
            assert response.status_code == 200, f"case stream: {response.status_code}"
            lines = response.iter_lines()
            first = next(json.loads(line[6:]) for line in lines if line.startswith("data: "))
            state = client.get(base + "/api/research/stream-report", headers=auth)
            assert state.status_code == 200 and state.json().get("status") == "running", f"case live: {state.text}"
            original = [first] + [json.loads(line[6:]) for line in lines if line.startswith("data: ")]
        numbered = [event for event in original if event.get("kind") not in ("tick", "final")]
        assert any(event.get("kind") == "evidence" for event in numbered), f"case evidence: {numbered}"
        assert all(type(event.get("seq")) is int for event in numbered), f"case event sequence missing: {numbered}"
        seqs = [event["seq"] for event in numbered]
        assert len(seqs) > 2 and all(left < right for left, right in pairwise(seqs)), f"case sequence: {seqs}"
        assert any(event.get("kind") == "done" for event in numbered), f"case done event: {numbered}"
        final = original[-1]
        assert final.get("kind") == "final" and final.get("status") == "done", f"case final: {final}"
        assert "Research sentinel" in final.get("payload", {}).get("report", {}).get("text", ""), (
            f"case report: {final}"
        )
        after = seqs[len(seqs) // 2]
        replay = frames(client.get(base + f"/api/research/stream-report/stream?after={after}", headers=auth))
        replay_events = [event for event in replay if event.get("kind") not in ("tick", "final")]
        assert all(type(event.get("seq")) is int for event in replay_events), (
            f"case replay sequence missing: {replay_events}"
        )
        replay_seqs = [event["seq"] for event in replay_events]
        assert replay_seqs == [seq for seq in seqs if seq > after], f"case replay: {replay_seqs}"
        client.post(base + "/api/research/stream-report/ack", headers=auth)


# RES-10
def test_research_report_rejects_unknown_citations_and_links_evidence():
    with fake_services() as env, live_server(env) as base, httpx.Client(trust_env=False, timeout=30) as client:
        auth = headers(client, base)
        for scenario in ("research_run", "research_bad_citation"):
            run_id = "citation-" + scenario
            start = client.post(base + "/api/research", headers=auth, json=research_body(run_id, scenario))
            assert start.status_code == 200, f"case {scenario} start: {start.text}"
            final = frames(client.get(base + f"/api/research/{run_id}/stream", headers=auth))[-1]
            if scenario == "research_bad_citation":
                assert final.get("status") == "error" and final.get("error") and not final.get("payload"), (
                    f"case {scenario}: {final}"
                )
            else:
                assert final.get("status") == "done", f"case {scenario}: {final}"
                payload = final["payload"]
                report = payload["report"]["text"]
                sources = {source["id"]: source["url"] for source in payload["sources"]}
                assert any(f"[{item['id']}]({sources[item['source_id']]})" in report for item in payload["evidence"]), (
                    f"case {scenario} links: {payload}"
                )
            client.post(base + f"/api/research/{run_id}/ack", headers=auth)
