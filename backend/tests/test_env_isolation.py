"""The test app's environment, not the real backend/.env, decides which providers are configured.

backend/.env carries a real OPENAI_API_KEY; app.py overrides it to "" before main is imported. If the
override were skipped, load_dotenv() would fill the unset variable from backend/.env and the real key
would reach this process.
"""

from app import client, login


# Step 3a.6
def test_app_under_test_reports_overridden_provider_as_not_configured():
    token = login()
    response = client.get("/api/models", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200, f"expected 200, got {response.status_code}"

    models = response.json()
    assert not any(model["provider"] == "openai" for model in models), (
        "a model from the openai provider is listed, so OPENAI_API_KEY was not overridden to empty "
        "and the real backend/.env key may have reached the app under test"
    )
