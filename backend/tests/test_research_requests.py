# isort: skip_file
from app import client, login

from api.research import RESEARCH_CLIENT


# RES-2
def test_bad_research_starts_and_outdated_mutations_are_rejected():
    headers = {"Authorization": "Bearer " + login(), "x-conversa-client": RESEARCH_CLIENT}
    base = {
        "id": "invalid-research",
        "goal": "a goal",
        "models": {"search": "x", "note": "x", "report": "x"},
        "answers": {"question": "answer"},
    }
    cases = [
        ("missing answers", {key: value for key, value in base.items() if key != "answers"}),
        ("redundant settings", {**base, "settings": {}}),
        ("invalid model roles", {**base, "models": {"search": "x", "note": "x"}}),
        ("malformed answer", {**base, "answers": {"question": 4}}),
    ]
    for case, body in cases:
        response = client.post("/api/research", headers=headers, json=body)
        assert response.status_code == 422, f"case {case}: {response.status_code}"
    outdated = {"Authorization": headers["Authorization"], "x-conversa-client": "outdated"}
    for case, method, path, body in [
        ("start", "POST", "/api/research", base),
        ("discard", "DELETE", "/api/research/invalid-research", None),
        ("ack", "POST", "/api/research/invalid-research/ack", None),
    ]:
        response = client.request(method, path, headers=outdated, json=body)
        assert response.status_code == 409, f"case outdated {case}: {response.status_code}"
        assert response.json()["detail"]["code"] == "client_outdated", f"case outdated {case}: {response.json()}"
    for case, path in [
        ("state", "/api/research/invalid-research"),
        ("stream", "/api/research/invalid-research/stream"),
    ]:
        response = client.get(path, headers=outdated)
        assert response.status_code == 404, f"case read {case}: {response.status_code}"
