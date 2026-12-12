from datetime import datetime, timedelta, timezone
from typing import Annotated

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from backend.app.api import auth as auth_api
from backend.app import main as main_module
from backend.app.services.auth_store import AuthUser, RateLimitDecision


TRUSTED_ORIGIN = "https://frontend.example.test"
SESSION_TOKEN = "test-cookie-session-token"
BEARER_TOKEN = "test-bearer-session-token"
USER = AuthUser("user-1", "user@example.test", "Test User")


def _client(monkeypatch, *, production=True):
    monkeypatch.setenv(
        "ENVIRONMENT",
        "production" if production else "development",
    )
    monkeypatch.setenv("RENDER", "false")
    monkeypatch.setenv("AUTH_ENABLED", "true")
    monkeypatch.setenv("AUTH_COOKIE_SECURE", "true" if production else "false")
    monkeypatch.setenv("AUTH_COOKIE_SAMESITE", "lax")
    monkeypatch.setenv("CORS_ALLOW_ORIGINS", TRUSTED_ORIGIN)
    monkeypatch.setattr(auth_api, "_test_mode", lambda: False)
    monkeypatch.setattr(
        auth_api,
        "get_session_user",
        lambda token: USER if token in {SESSION_TOKEN, BEARER_TOKEN} else None,
    )
    monkeypatch.setattr(auth_api, "revoke_session", lambda _token: None)
    auth_api.validate_auth_configuration()

    application = FastAPI()
    main_module.configure_cors(application)
    application.middleware("http")(
        main_module.validate_cookie_request_origin
    )
    application.include_router(auth_api.router)

    @application.post("/protected")
    def protected(
        user: Annotated[AuthUser, Depends(auth_api.require_auth)],
    ):
        return {"user_id": user.user_id}

    return TestClient(application)


def _cookie_headers(*, origin=TRUSTED_ORIGIN, csrf=True):
    headers = {"Cookie": f"graphsheet_session={SESSION_TOKEN}"}
    if origin is not None:
        headers["Origin"] = origin
    if csrf:
        headers["X-CSRF-Token"] = auth_api.csrf_token_for_session(
            SESSION_TOKEN
        )
    return headers


def test_production_accepts_configured_origin_with_valid_cookie_csrf(
    monkeypatch,
):
    client = _client(monkeypatch)

    response = client.post(
        "/protected",
        headers=_cookie_headers(),
    )

    assert response.status_code == 200
    assert response.json() == {"user_id": USER.user_id}


@pytest.mark.parametrize(
    "origin",
    [
        "https://untrusted.example.test",
        "http://localhost:5173",
        "https://10.0.0.1",
        "https://frontend.example.test/path",
        "null",
    ],
)
def test_production_rejects_untrusted_local_or_malformed_origins(
    monkeypatch,
    origin,
):
    client = _client(monkeypatch)

    response = client.post(
        "/protected",
        headers=_cookie_headers(origin=origin),
    )

    assert response.status_code == 403


def test_production_rejects_missing_origin_even_with_valid_csrf(monkeypatch):
    client = _client(monkeypatch)

    response = client.post(
        "/protected",
        headers=_cookie_headers(origin=None),
    )

    assert response.status_code == 403


@pytest.mark.parametrize("csrf", [False, True])
def test_production_rejects_missing_or_invalid_csrf_token(
    monkeypatch,
    csrf,
):
    client = _client(monkeypatch)
    headers = _cookie_headers(csrf=csrf)
    if csrf:
        headers["X-CSRF-Token"] = "not-a-valid-token"

    response = client.post("/protected", headers=headers)

    assert response.status_code == 403


def test_safe_get_with_session_cookie_needs_no_origin_or_csrf(monkeypatch):
    client = _client(monkeypatch)

    response = client.get(
        "/auth/me",
        headers={"Cookie": f"graphsheet_session={SESSION_TOKEN}"},
    )

    assert response.status_code == 200
    assert response.json()["user"]["user_id"] == USER.user_id


def test_csrf_token_endpoint_returns_uncached_session_token(monkeypatch):
    client = _client(monkeypatch)

    response = client.get(
        "/auth/csrf",
        headers={"Cookie": f"graphsheet_session={SESSION_TOKEN}"},
    )

    assert response.status_code == 200
    assert response.json()["csrf_token"] == auth_api.csrf_token_for_session(
        SESSION_TOKEN
    )
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("auth_route", ["login", "register"])
def test_authentication_routes_accept_trusted_origin_without_csrf(
    monkeypatch,
    auth_route,
):
    client = _client(monkeypatch)
    monkeypatch.setattr(
        auth_api,
        "consume_auth_rate_limit",
        lambda _action, _key, *, limit, window_seconds: RateLimitDecision(
            allowed=True,
            limit=limit,
            remaining=limit - 1,
            reset_at=datetime.now(timezone.utc)
            + timedelta(seconds=window_seconds),
            retry_after_seconds=window_seconds,
        ),
    )
    monkeypatch.setattr(auth_api, "authenticate_user", lambda *_args: USER)
    monkeypatch.setattr(auth_api, "register_user", lambda *_args: USER)
    monkeypatch.setattr(
        auth_api,
        "create_session",
        lambda _user: (
            SESSION_TOKEN,
            datetime.now(timezone.utc) + timedelta(hours=1),
        ),
    )
    request_data = (
        {"email": "user@example.test", "password": "valid-password"}
        if auth_route == "login"
        else {
            "email": "user@example.test",
            "password": "valid-password-123",
            "display_name": "Test User",
        }
    )

    response = client.post(
        f"/auth/{auth_route}",
        json=request_data,
        headers={"Origin": TRUSTED_ORIGIN},
    )

    assert response.status_code in {200, 201}
    set_cookie = response.headers["set-cookie"].lower()
    assert "httponly" in set_cookie
    assert "secure" in set_cookie
    assert "samesite=lax" in set_cookie


def test_production_login_rejects_missing_origin(monkeypatch):
    client = _client(monkeypatch)

    response = client.post(
        "/auth/login",
        json={"email": "user@example.test", "password": "valid-password"},
    )

    assert response.status_code == 403


def test_production_bearer_only_client_may_omit_origin(monkeypatch):
    client = _client(monkeypatch)

    response = client.post(
        "/protected",
        headers={"Authorization": f"Bearer {BEARER_TOKEN}"},
    )

    assert response.status_code == 200


def test_development_allows_local_origin_and_originless_api_requests(
    monkeypatch,
):
    client = _client(monkeypatch, production=False)

    local_origin_response = client.post(
        "/protected",
        headers=_cookie_headers(origin="http://localhost:5173"),
    )
    originless_response = client.post(
        "/protected",
        headers=_cookie_headers(origin=None),
    )

    assert local_origin_response.status_code == 200
    assert originless_response.status_code == 200


def test_development_without_auth_returns_no_csrf_token(monkeypatch):
    client = _client(monkeypatch, production=False)
    monkeypatch.setenv("AUTH_ENABLED", "false")

    token_response = client.get("/auth/csrf")
    protected_response = client.post("/protected")

    assert token_response.status_code == 200
    assert token_response.json() == {"csrf_token": None}
    assert protected_response.status_code == 200


def test_cors_preflight_allows_only_configured_origins_and_csrf_header(
    monkeypatch,
):
    client = _client(monkeypatch)

    allowed = client.options(
        "/protected",
        headers={
            "Origin": TRUSTED_ORIGIN,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "x-csrf-token",
        },
    )
    rejected = client.options(
        "/protected",
        headers={
            "Origin": "https://untrusted.example.test",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "x-csrf-token",
        },
    )

    assert allowed.status_code == 200
    assert allowed.headers["access-control-allow-origin"] == TRUSTED_ORIGIN
    assert allowed.headers["access-control-allow-credentials"] == "true"
    assert "x-csrf-token" in allowed.headers[
        "access-control-allow-headers"
    ].lower()
    assert rejected.status_code == 400


def test_production_cors_configuration_is_exact_and_rejects_unsafe_values():
    assert main_module.configured_cors_origins(
        TRUSTED_ORIGIN,
        production=True,
    ) == (TRUSTED_ORIGIN,)

    for origins in (
        "",
        "*",
        "http://localhost:5173",
        "https://frontend.example.test/path",
    ):
        with pytest.raises((RuntimeError, ValueError)):
            main_module.configured_cors_origins(
                origins,
                production=True,
            )


def test_production_rejects_insecure_cookie_configuration(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("AUTH_COOKIE_SECURE", "false")
    monkeypatch.setenv("AUTH_COOKIE_SAMESITE", "lax")

    with pytest.raises(RuntimeError, match="AUTH_COOKIE_SECURE"):
        auth_api.validate_auth_configuration()

    monkeypatch.setenv("AUTH_COOKIE_SECURE", "false")
    monkeypatch.setenv("AUTH_COOKIE_SAMESITE", "none")
    with pytest.raises(RuntimeError, match="AUTH_COOKIE_SECURE"):
        auth_api.validate_auth_configuration()
