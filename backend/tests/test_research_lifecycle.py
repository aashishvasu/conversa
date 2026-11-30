# isort: skip_file
from app import TEST_PASSWORD, fake_services, live_server

import json
from concurrent.futures import ThreadPoolExecutor

import httpx2 as httpx

from config.constants import MAX_ACTIVE_RUNS


def auth(client, base):
    token = client.post(base + "/api/login", json={"password": TEST_PASSWORD}).json()["token"]
    return {"Authorization": "Bearer " + token, "x-conversa-client": "1"}


def payload(run_id):
    return {
        "id": run_id,
        "goal": "Research sentinel",
        "models": {role: "compatible/fake" for role in ("search", "note", "report")},
        "answers": {},
        "depth": 1,
    }


def events(response):
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]


# RES-3
def test_research_start_reattaches_and_concurrent_retries_join():
    with fake_services() as env, live_server(env) as base, httpx.Client(trust_env=False, timeout=25) as client:
        headers = auth(client, base)
        body = {**payload("start-original"), "goal": "Research sentinel [[scenario:failure]]"}
        response = client.post(base + "/api/research", headers=headers, json=body)
        assert response.status_code == 200, f"case start: {response.text}"
        result = response.json()
        assert (
            result.get("id") == body["id"]
            and {"outcome", "resumed", "status", "phase", "revision", "actionable"} <= result.keys()
        ), f"case start: {result}"
        final = events(client.get(base + "/api/research/start-original/stream", headers=headers))[-1]
        assert final.get("status") == "error", f"case failed predecessor: {final}"
        retry = {
            **body,
            "id": "retry-id",
            "predecessor": body["id"],
            "restart_failed": True,
            "checkpoint": final["checkpoint"],
        }

        def post_retry():
            with httpx.Client(trust_env=False, timeout=25) as other:
                return other.post(base + "/api/research", headers=headers, json=retry)

        with ThreadPoolExecutor(max_workers=2) as pool:
            replies = list(pool.map(lambda _: post_retry(), range(2)))
        assert all(item.status_code == 200 for item in replies), f"case retry: {[item.text for item in replies]}"
        values = [item.json() for item in replies]
        assert values[0]["id"] == values[1]["id"], f"case retries joined: {values}"
        assert all(value["id"] != body["id"] and value.get("status") == "running" for value in values), (
            f"case new retry: predecessor={body['id']}, replies={values}"
        )
        attached = client.post(base + "/api/research", headers=headers, json={**body, "id": values[0]["id"]})
        assert (
            attached.status_code == 200 and attached.json()["id"] == values[0]["id"] and attached.json()["resumed"]
        ), f"case attach: {attached.text}"
        for run_id in {body["id"], values[0]["id"]}:
            client.delete(base + "/api/research/" + run_id, headers=headers)

        active = {
            **payload("attach-active"),
            "goal": "[[scenario:slow]]",
            "models": {role: "claude-sonnet-5" for role in ("search", "note", "report")},
        }
        assert client.post(base + "/api/research", headers=headers, json=active).status_code == 200, "case active start"
        attached = client.post(base + "/api/research", headers=headers, json=active)
        assert (
            attached.status_code == 200
            and attached.json().get("id") == active["id"]
            and attached.json().get("outcome") == "already_running"
        ), f"case active attach: {attached.text}"
        client.delete(base + "/api/research/attach-active", headers=headers)
        client.delete(base + "/api/research/attach-active", headers=headers)


# RES-5
def test_research_failure_outcomes_and_gaps():
    import subprocess
    import sys

    with fake_services() as env:
        env["SEARXNG_URL"] = ""
        with live_server(env) as base, httpx.Client(trust_env=False, timeout=25) as client:
            headers = auth(client, base)
            started = client.post(base + "/api/research", headers=headers, json=payload("no-evidence"))
            assert started.status_code == 200, f"case no evidence start: {started.text}"
            result = events(client.get(base + "/api/research/no-evidence/stream", headers=headers))[-1]
            assert result.get("kind") == "final" and result.get("status") == "error", f"case no evidence: {result}"
            assert result.get("error") and not result.get("evidence") and result.get("gaps"), (
                f"case no results gap: {result}"
            )
            client.post(base + "/api/research/no-evidence/ack", headers=headers)

    with fake_services() as env, live_server(env) as base, httpx.Client(trust_env=False, timeout=40) as client:
        headers = auth(client, base)
        for scenario in (
            "no_results",
            "failure",
            "research_run",
            "research_failure",
            "authorization",
            "credit",
            "invalid_model",
        ):
            run_id = "failure-" + scenario
            body = {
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
            if scenario == "research_run":
                body["max_sources"] = 8
            if scenario == "failure":
                body["models"] = {role: "compatible/fake" for role in ("search", "note", "report")}
            started = client.post(base + "/api/research", headers=headers, json=body)
            assert started.status_code == 200, f"case {scenario} start: {started.text}"
            frames = events(client.get(base + f"/api/research/{run_id}/stream", headers=headers))
            result = frames[-1]
            if scenario in ("no_results", "failure"):
                expected = "no usable evidence" if scenario == "no_results" else "search failed"
                gaps = result.get("gaps", [])
                assert result.get("status") == "error" and any(expected in gap.lower() for gap in gaps), (
                    f"case {scenario}: {result}"
                )
                if scenario == "no_results":
                    assert any("Research sentinel" in gap and expected in gap.lower() for gap in gaps), (
                        f"case {scenario} question: {result}"
                    )
            elif scenario == "research_run":
                assert any(frame.get("kind") == "breaker" and frame.get("branch") == "global" for frame in frames), (
                    f"case budget breaker: {frames}"
                )
                assert result.get("status") == "partial" and result.get("evidence") and result.get("gaps"), (
                    f"case budget: {result}"
                )
            elif scenario == "research_failure":
                assert any(
                    frame.get("kind") == "source_failed" and "/failure" in frame.get("url", "") for frame in frames
                ), f"case source failure: {frames}"
                assert result.get("evidence") and result.get("payload"), f"case continues: {result}"
            else:
                reason = "authentication" if scenario == "authorization" else scenario.replace("_", " ")
                assert result.get("status") == "error" and reason in result.get("error", "").lower(), (
                    f"case {scenario}: {result}"
                )
            client.post(base + f"/api/research/{run_id}/ack", headers=headers)

    producer = """
import json
import sys
sys.path.insert(0, "tests")
from fakes import anthropic_messages as fake
original = fake.research_text

def research_text(scenario, body):
    if "coordinate an iterative research frontier" in str(body.get("system", "")):
        return json.dumps({"action": "continue", "resolve": [], "prune": [], "merge": [], "gaps": [],
                           "add": [{"question": "Follow-up [[scenario:research_run]] [[scenario:no_results]]"}]})
    return original(scenario, body)

fake.research_text = research_text
sys.argv = ["fake", "--port", "0"]
fake.serve(fake.Anthropic)
"""
    with fake_services() as env:
        process = subprocess.Popen(
            [sys.executable, "-c", producer], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
        )
        assert process.stdout is not None and process.stderr is not None
        try:
            port = process.stdout.readline().strip()
            assert port.isdigit(), f"case empty waves fake: {port}"
            env["ANTHROPIC_BASE_URL"] = f"http://127.0.0.1:{port}"
            with live_server(env) as base, httpx.Client(trust_env=False, timeout=40) as client:
                headers = auth(client, base)
                body = {
                    **payload("empty-waves"),
                    "goal": "First question [[scenario:research_run]] [[scenario:no_results]]",
                    "models": {role: "claude-sonnet-5" for role in ("search", "note", "report")},
                    "depth": 8,
                }
                started = client.post(base + "/api/research", headers=headers, json=body)
                assert started.status_code == 200, f"case empty waves start: {started.text}"
                frames = events(client.get(base + "/api/research/empty-waves/stream", headers=headers))
                waves = [frame for frame in frames if frame.get("kind") == "wave"]
                result = frames[-1]
                assert len(waves) >= 2, f"case empty waves count: {waves}"
                assert (
                    result.get("status") == "error"
                    and "no evidence" in (result.get("error") or "").lower()
                    and not result.get("evidence")
                ), f"case empty waves result: {result}"
                assert any(
                    frame.get("kind") == "breaker" and "two consecutive waves" in frame.get("message", "")
                    for frame in frames
                ), f"case empty waves breaker: {frames}"
                client.post(base + "/api/research/empty-waves/ack", headers=headers)
        finally:
            process.terminate()
            process.wait(timeout=5)
            process.stdout.close()
            process.stderr.close()


# RES-6
def test_research_rejects_active_ack_and_removes_acknowledged_runs(monkeypatch):
    with fake_services() as env, live_server(env) as base, httpx.Client(trust_env=False, timeout=25) as client:
        headers = auth(client, base)
        slow = {**payload("active-run"), "goal": "[[scenario:slow]]"}
        slow["models"] = {role: "claude-sonnet-5" for role in ("search", "note", "report")}
        start = client.post(base + "/api/research", headers=headers, json=slow)
        assert start.status_code == 200, f"case active start: {start.text}"
        ack = client.post(base + "/api/research/active-run/ack", headers=headers)
        assert ack.status_code == 400 and ack.json().get("detail", {}).get("code") == "run_still_active", (
            f"case active ack: {ack.text}"
        )
        cancelled = client.delete(base + "/api/research/active-run", headers=headers)
        assert cancelled.status_code == 200, f"case cancel: {cancelled.text}"
        state = client.get(base + "/api/research/active-run", headers=headers)
        assert state.status_code == 200 and state.json().get("status") == "cancelled", f"case stopped: {state.text}"
        client.delete(base + "/api/research/active-run", headers=headers)
        assert client.get(base + "/api/research/active-run", headers=headers).status_code == 404, "case removed"
        body = payload("finished-run")
        client.post(base + "/api/research", headers=headers, json=body)
        final = events(client.get(base + "/api/research/finished-run/stream", headers=headers))[-1]
        assert final.get("status") != "running", f"case finished: {final}"
        assert client.get(base + "/api/research/finished-run", headers=headers).status_code == 200, (
            "case finished retained"
        )
        ack = client.post(base + "/api/research/finished-run/ack", headers=headers)
        assert ack.status_code == 200, f"case finished ack: {ack.text}"
        assert client.get(base + "/api/research/finished-run", headers=headers).status_code == 404, (
            "case acknowledged removed"
        )

        failed = payload("limited-restart")
        assert client.post(base + "/api/research", headers=headers, json=failed).status_code == 200, (
            "case restart setup"
        )
        finished = events(client.get(base + "/api/research/limited-restart/stream", headers=headers))[-1]
        assert finished.get("status") == "error", f"case restart setup: {finished}"
        active_ids = []
        for index in range(MAX_ACTIVE_RUNS):
            run_id = f"slot-{index}"
            active_ids.append(run_id)
            result = client.post(base + "/api/research", headers=headers, json={**slow, "id": run_id})
            assert result.status_code == 200, f"case occupy slot {index}: {result.text}"
        blocked = client.post(base + "/api/research", headers=headers, json=failed)
        assert blocked.status_code == 429, f"case restart limit: {blocked.text}"
        client.delete(base + f"/api/research/{active_ids[0]}", headers=headers)
        retried = client.post(base + "/api/research", headers=headers, json=failed)
        assert retried.status_code == 200 and retried.json().get("outcome") == "restarted", (
            f"case restart after slot: {retried.text}"
        )
        for run_id in (*active_ids, failed["id"]):
            client.delete(base + f"/api/research/{run_id}", headers=headers)
            client.delete(base + f"/api/research/{run_id}", headers=headers)

    from app import client as local_client
    from research import runs
    from streams.registry import Registry

    clock = [100.0]
    monkeypatch.setattr(runs, "RUNS", Registry(ttl_seconds=runs.FINISHED_TTL, now=lambda: clock[0]))
    with local_client:
        headers = auth(local_client, "")
        started = local_client.post("/api/research", headers=headers, json=payload("expiry-run"))
        assert started.status_code == 200, f"case expiry start: {started.text}"
        final = events(local_client.get("/api/research/expiry-run/stream", headers=headers))[-1]
        assert final.get("status") != "running", f"case expiry finish: {final}"
        clock[0] += runs.FINISHED_TTL - 1
        retained = local_client.get("/api/research/expiry-run", headers=headers)
        assert retained.status_code == 200, f"case before expiry: {retained.text}"
        clock[0] += 2
        expired = local_client.get("/api/research/expiry-run", headers=headers)
        assert expired.status_code == 404, f"case after expiry: {expired.text}"
