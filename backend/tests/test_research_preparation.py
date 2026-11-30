# isort: skip_file
from app import TEST_PASSWORD, fake_services, live_server

import httpx2 as httpx


# RES-1
def test_research_preparation_returns_a_decision_and_rejects_bad_decisions():
    import json

    from app import run_script

    script = """
import json
from fastapi.testclient import TestClient
from main import app
from research import runs
cases = ("prepare_answer", "prepare_brief", "unparsable", "prepare_missing", "prepare_many", "prepare_stray")
with TestClient(app) as client:
    token = client.post("/api/login", json={"password": __PASSWORD__}).json()["token"]
    headers = {"Authorization": "Bearer " + token}
    results = {}
    for case in cases:
        before = set(runs.RUNS._streams)
        prompt = f"Research sentinel Report sentinel Scope sentinel Constraint sentinel [[scenario:{case}]]"
        response = client.post("/api/research/prepare", headers=headers, json={"messages": [{"role": "user", "content": prompt}]})
        created = set(runs.RUNS._streams) - before
        results[case] = {"status": response.status_code, "body": response.json(), "created": sorted(created),
                         "retrievable": {run_id: client.get(f"/api/research/{run_id}", headers=headers).status_code for run_id in created}}
    print(json.dumps(results))
""".replace("__PASSWORD__", repr(TEST_PASSWORD))
    with fake_services() as env:
        with live_server(env) as base, httpx.Client(trust_env=False, timeout=20) as client:
            token = client.post(base + "/api/login", json={"password": TEST_PASSWORD}).json()["token"]
            headers = {"Authorization": "Bearer " + token}
            response = client.post(
                base + "/api/research/prepare",
                headers=headers,
                json={"messages": [{"role": "user", "content": "Research sentinel [[scenario:prepare_brief]]"}]},
            )
            assert response.status_code == 200 and response.json().get("action") == "research", (
                f"case probe brief: {response.text}"
            )
            probe = client.get(base + "/api/research/preparation-probe", headers=headers)
            assert probe.status_code == 404, f"case probe run: {probe.text}"
        results = json.loads(run_script(script, env).strip().splitlines()[-1])
    for case, result in results.items():
        body = result["body"]
        if case in ("prepare_answer", "prepare_brief"):
            assert result["status"] == 200, f"case {case}: {result}"
            assert not result["created"], f"case {case} created runs: {result}"
            assert not {"id", "run_id", "status", "phase"} & body.keys(), f"case {case}: {body}"
            assert body.get("action") == ("answer" if case == "prepare_answer" else "research"), f"case {case}: {body}"
            if case == "prepare_answer":
                assert body.get("brief") is None, f"case {case}: {body}"
            else:
                brief = body.get("brief", {})
                assert all(
                    sentinel in brief.get(field, "")
                    for field, sentinel in [("objective", "Research sentinel"), ("deliverable", "Report sentinel")]
                ), f"case {case}: {brief}"
                assert all(isinstance(brief.get(field), list) and brief[field] for field in ("scope", "constraints")), (
                    f"case {case}: {brief}"
                )
                assert len(brief.get("questions", [])) <= 3, f"case {case}: {brief}"
        else:
            assert result["status"] == 502 and body.get("detail", {}).get("code") == "research_prepare_failed", (
                f"case {case}: {result}"
            )
