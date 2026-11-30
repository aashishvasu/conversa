"""auth: the password-for-token exchange and which credentials protected routes accept."""

import os
import re
import time

import jwt

from app import app, client, login, login_statuses


def protected_routes() -> list[tuple[str, str]]:
    """Every (method, path) the app publishes except login, read from its OpenAPI document."""
    paths = app.openapi()["paths"]
    return [(method.upper(), path) for path, methods in paths.items() for method in methods if path != "/api/login"]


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


# AUTH-2
def test_every_protected_route_refuses_a_bad_credential():
    secret = os.environ["JWT_SECRET"]
    now = int(time.time())
    cases = [
        ("no token", None),
        ("malformed", "Bearer not-a-jwt"),
        ("expired", "Bearer " + jwt.encode({"iat": now - 50, "exp": now - 10}, secret, algorithm="HS256")),
        ("signed but without exp", "Bearer " + jwt.encode({"iat": now}, secret, algorithm="HS256")),
    ]
    routes = protected_routes()
    assert ("GET", "/api/settings") in routes, f"route listing is missing a known protected route: {routes}"
    for method, path in routes:
        url = re.sub(r"\{[^}]+\}", "1", path)
        for case, credential in cases:
            headers = {} if credential is None else {"Authorization": credential}
            response = client.request(method, url, headers=headers)
            assert response.status_code == 401, (
                f"{method} {path}: case {case}: expected a refusal, got {response.status_code}"
            )


# AUTH-3
def test_refresh_trades_a_valid_token_and_refuses_an_invalid_one():
    secret = os.environ["JWT_SECRET"]
    now = int(time.time())

    token = login()
    response = client.post("/api/refresh", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200, f"refresh refused a valid token: {response.status_code}"
    replacement = response.json()["token"]
    assert replacement, "refresh did not return a token"
    accepted = client.get("/api/settings", headers={"Authorization": f"Bearer {replacement}"})
    assert accepted.status_code == 200, f"replacement token was not accepted: {accepted.status_code}"

    invalid = [
        ("malformed", "not-a-jwt"),
        ("expired", jwt.encode({"exp": now - 10}, secret, algorithm="HS256")),
        ("signed without exp", jwt.encode({"iat": now}, secret, algorithm="HS256")),
    ]
    for case, value in invalid:
        response = client.post("/api/refresh", headers={"Authorization": f"Bearer {value}"})
        assert response.status_code == 401, f"case {case}: refresh returned {response.status_code}"
        assert "token" not in response.json(), f"case {case}: refresh returned a token for an invalid one"


# AUTH-4
def test_login_refused_past_the_rate_limit_even_with_the_correct_password():
    overrides = {"LOGIN_RATE_LIMIT": "3/minute"}
    allowed = int(overrides["LOGIN_RATE_LIMIT"].split("/")[0])
    statuses = login_statuses(allowed + 1, overrides=overrides)
    assert statuses[:allowed] == [200] * allowed, f"correct-password attempts refused under the limit: {statuses}"
    assert statuses[allowed] == 429, f"attempt past the limit was not refused: {statuses}"
