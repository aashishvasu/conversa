"""auth: the password-for-token exchange."""

from app import client, login


# AUTH-1
def test_login_token_accepted_wrong_password_refused():
    token = login()
    response = client.get("/api/settings", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200, (
        f"correct password: token was not accepted by a protected route, got {response.status_code}"
    )

    wrong_passwords = {
        "wrong ASCII": "definitely-the-wrong-password",
        "wrong non-ASCII": "d\u00e9finitement-le-mauvais-mot-de-passe",
    }
    for case, password in wrong_passwords.items():
        response = client.post("/api/login", json={"password": password})
        assert response.status_code == 401, (
            f"case {case}: expected a refusal (401), got {response.status_code}: {response.text}"
        )
