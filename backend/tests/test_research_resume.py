# isort: skip_file
from app import TEST_PASSWORD, fake_services, live_server

import json
import time

import httpx2 as httpx


def final(client, base, headers, run_id):
    response = client.get(base + f"/api/research/{run_id}/stream", headers=headers)
    frames = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
    return frames[-1]


# RES-7
def test_research_resumes_browser_checkpoints_without_repeating_completed_work():
    with fake_services() as env, live_server(env) as base, httpx.Client(trust_env=False, timeout=30) as client:
        token = client.post(base + "/api/login", json={"password": TEST_PASSWORD}).json()["token"]
        headers = {"Authorization": "Bearer " + token, "x-conversa-client": "1"}
        brief = {
            "objective": "Research sentinel [[scenario:research_run]]",
            "deliverable": "Report sentinel",
            "scope": ["Research sentinel"],
            "constraints": ["public"],
            "questions": [],
        }
        body = {
            "id": "checkpoint-original",
            "brief": brief,
            "models": {role: "claude-sonnet-5" for role in ("search", "note", "report")},
            "answers": {},
            "depth": 8,
        }
        started = client.post(base + "/api/research", headers=headers, json=body)
        assert started.status_code == 200, f"case original start: {started.text}"
        original = final(client, base, headers, body["id"])
        assert original.get("status") == "done", f"case original: {original}"
        checkpoint = original["checkpoint"]
        before = client.get(env["HTTP_PROXY"] + "/__counts").json()
        older = {**checkpoint, "version": 1, "budgets": {**checkpoint["budgets"], "elapsed": 25.0}}
        resume = {**body, "id": "checkpoint-resumed", "checkpoint": older}
        started = client.post(base + "/api/research", headers=headers, json=resume)
        assert started.status_code == 200 and started.json().get("resumed"), f"case older checkpoint: {started.text}"
        assert started.json().get("revision", -1) >= checkpoint["revision"], f"case revision: {started.text}"
        restored = final(client, base, headers, resume["id"])
        after = client.get(env["HTTP_PROXY"] + "/__counts").json()
        restored_checkpoint = restored["checkpoint"]
        assert restored.get("status") == "done", f"case resumed: {restored}"
        assert restored_checkpoint["brief"]["scope"] == brief["scope"], f"case scope: {restored}"
        assert restored_checkpoint["budgets"]["calls"] >= checkpoint["budgets"]["calls"], f"case calls: {restored}"
        assert restored_checkpoint["budgets"]["elapsed"] >= 25.0, f"case elapsed: {restored}"
        completed = checkpoint["operations"]["completed"]
        restored_completed = restored_checkpoint["operations"]["completed"]
        assert all(restored_completed.get(key) == value for key, value in completed.items()), (
            f"case completed: {restored}"
        )
        assert all(after.get(path, 0) == before.get(path, 0) for path in before.keys() | after.keys()), (
            f"case source fetches repeated: before={before}, after={after}"
        )
        for run_id in (body["id"], resume["id"]):
            client.post(base + f"/api/research/{run_id}/ack", headers=headers)

        failed = {
            "id": "checkpoint-failed",
            "goal": "Retry sentinel [[scenario:failure]]",
            "models": {role: "compatible/fake" for role in ("search", "note", "report")},
            "answers": {},
            "depth": 1,
        }
        started = client.post(base + "/api/research", headers=headers, json=failed)
        assert started.status_code == 200, f"case failed start: {started.text}"
        previous = final(client, base, headers, failed["id"])
        assert previous.get("status") == "error", f"case initial failure: {previous}"
        previous_checkpoint = previous["checkpoint"]
        previous_task = previous_checkpoint["frontier"][0]
        old_operation = previous_task["operation_id"]
        assert old_operation in previous_checkpoint["operations"]["completed"], f"case failed operation: {previous}"
        retry = {**failed, "id": "checkpoint-retry", "checkpoint": previous_checkpoint, "restart_failed": True}
        started = client.post(base + "/api/research", headers=headers, json=retry)
        assert started.status_code == 200 and started.json().get("resumed"), f"case retry: {started.text}"
        final(client, base, headers, retry["id"])
        response = client.get(base + f"/api/research/{retry['id']}", headers=headers)
        assert response.status_code == 200, f"case retry state: {response.text}"
        state = response.json()
        retry_checkpoint = state["checkpoint"]
        task = retry_checkpoint["frontier"][0]
        assert task["attempts"] > previous_task["attempts"], f"case reopened task: {task}"
        completed = retry_checkpoint["operations"]["completed"]
        assert old_operation not in completed and task["operation_id"] in completed, (
            f"case retry operations: previous={old_operation}, current={task['operation_id']}, completed={completed}"
        )
        query = " ".join(task["question"].lower().split())
        assert retry_checkpoint["operations"]["queries"].get(query) == 1, f"case cleared search history: {state}"
        exhausted_body = {**retry, "id": "checkpoint-exhausted", "checkpoint": retry_checkpoint}
        started = client.post(base + "/api/research", headers=headers, json=exhausted_body)
        assert started.status_code == 200, f"case final retry: {started.text}"
        exhausted = final(client, base, headers, exhausted_body["id"])
        assert exhausted.get("status") == "error" and exhausted.get("actionable") is False, (
            f"case not worth resuming: {exhausted}"
        )
        for run_id in (failed["id"], retry["id"], exhausted_body["id"]):
            client.post(base + f"/api/research/{run_id}/ack", headers=headers)

        slow = {
            "id": "inflight-original",
            "goal": "[[scenario:slow]]",
            "models": {role: "claude-sonnet-5" for role in ("search", "note", "report")},
            "answers": {},
            "depth": 1,
        }
        started = client.post(base + "/api/research", headers=headers, json=slow)
        assert started.status_code == 200, f"case in-flight start: {started.text}"
        deadline = time.monotonic() + 5
        while True:
            running = client.get(base + "/api/research/inflight-original", headers=headers).json()
            if any(task["status"] == "running" for task in running["checkpoint"]["frontier"]):
                break
            assert time.monotonic() < deadline, f"case in-flight source: {running}"
            time.sleep(0.05)
        client.delete(base + "/api/research/inflight-original", headers=headers)
        checkpoint = client.get(base + "/api/research/inflight-original", headers=headers).json()["checkpoint"]
        assert any(task["status"] == "running" for task in checkpoint["frontier"]), (
            f"case in-flight checkpoint: {checkpoint}"
        )
        resumed = client.post(
            base + "/api/research", headers=headers, json={**slow, "id": "inflight-resumed", "checkpoint": checkpoint}
        )
        assert resumed.status_code == 200 and resumed.json().get("resumed"), f"case in-flight resume: {resumed.text}"
        deadline = time.monotonic() + 5
        while True:
            state = client.get(base + "/api/research/inflight-resumed", headers=headers).json()
            if any(event.get("kind") == "task_started" for event in state["events"]):
                break
            assert time.monotonic() < deadline, f"case requeued: {state}"
            time.sleep(0.05)
        for run_id in ("inflight-original", "inflight-resumed"):
            client.delete(base + f"/api/research/{run_id}", headers=headers)
            client.delete(base + f"/api/research/{run_id}", headers=headers)
