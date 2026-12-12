from concurrent.futures import ThreadPoolExecutor
import sqlite3

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from starlette.requests import Request

from backend.app.api import auth as auth_api
from backend.app.services import auth_store
from backend.app.services.auth_store import AuthUser

USER = AuthUser("rate-limit-user", "user@example.test", "Test User")


def test_rate_limit_decision_is_atomic_under_concurrent_requests(tmp_path):
    database = tmp_path / "concurrent-rate-limit.db"
    auth_store.initialize_auth(database)

    def consume(_index):
        return auth_store.consume_auth_rate_limit(
            "concurrent-test",
            "user-and-ip",
            limit=5,
            window_seconds=60,
            database_path=database,
        )

    with ThreadPoolExecutor(max_workers=12) as executor:
        decisions = list(executor.map(consume, range(40)))

    assert sum(decision.allowed for decision in decisions) == 5
    assert all(
        decision.retry_after_seconds >= 1
        for decision in decisions
        if not decision.allowed
    )
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            """
            SELECT COUNT(*) FROM auth_attempts
            WHERE action = 'concurrent-test' AND key = 'user-and-ip'
            """
        ).fetchone()[0] == 5


def test_login_counts_all_attempts_and_returns_retry_headers(
    tmp_path,
    monkeypatch,
):
    database = tmp_path / "login-rate-limit.db"
    monkeypatch.setenv("AUTH_ENABLED", "true")
    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.setattr(auth_api, "_test_mode", lambda: False)
    monkeypatch.setattr(
        auth_api,
        "consume_auth_rate_limit",
        lambda action, key, *, limit, window_seconds: (
            auth_store.consume_auth_rate_limit(
                action,
                key,
                limit=limit,
                window_seconds=window_seconds,
                database_path=database,
            )
        ),
    )
    monkeypatch.setattr(
        auth_api,
        "authenticate_user",
        lambda *_args: (_ for _ in ()).throw(
            auth_store.AuthError(
                "Email or password is incorrect.",
                "INVALID_CREDENTIALS",
            )
        ),
    )
    application = FastAPI()
    application.include_router(auth_api.router)

    with TestClient(application) as client:
        responses = [
            client.post(
                "/auth/login",
                json={
                    "email": "user@example.test",
                    "password": "incorrect",
                },
            )
            for _ in range(6)
        ]

    assert [response.status_code for response in responses] == [
        401,
        401,
        401,
        401,
        401,
        429,
    ]
    assert responses[0].headers["x-ratelimit-limit"] == "5"
    assert responses[0].headers["x-ratelimit-remaining"] == "4"
    assert responses[-1].headers["x-ratelimit-remaining"] == "0"
    assert int(responses[-1].headers["retry-after"]) >= 1
    with sqlite3.connect(database) as connection:
        attempt_counts = dict(
            connection.execute(
                "SELECT action, COUNT(*) FROM auth_attempts GROUP BY action"
            ).fetchall()
        )
    assert attempt_counts == {"login": 5, "login-ip": 6}


def test_expensive_route_rate_limit_returns_headers_and_blocks_excess(
    tmp_path,
    monkeypatch,
):
    database = tmp_path / "endpoint-rate-limit.db"
    monkeypatch.setenv("AUTH_ENABLED", "true")
    monkeypatch.setattr(auth_api, "_test_mode", lambda: False)
    monkeypatch.setattr(auth_api, "require_auth", lambda: USER)
    monkeypatch.setattr(
        auth_api,
        "consume_auth_rate_limit",
        lambda action, key, *, limit, window_seconds: (
            auth_store.consume_auth_rate_limit(
                action,
                key,
                limit=limit,
                window_seconds=window_seconds,
                database_path=database,
            )
        ),
    )
    application = FastAPI()
    limiter = auth_api.rate_limit_dependency(
        "expensive-test",
        limit=1,
        window_seconds=60,
    )

    @application.get("/protected", dependencies=[Depends(limiter)])
    def protected():
        return {"status": "ok"}

    with TestClient(application) as client:
        first = client.get("/protected")
        blocked = client.get("/protected")

    assert first.status_code == 200
    assert first.headers["x-ratelimit-limit"] == "1"
    assert first.headers["x-ratelimit-remaining"] == "0"
    assert blocked.status_code == 429
    assert blocked.headers["x-ratelimit-remaining"] == "0"
    assert int(blocked.headers["retry-after"]) >= 1


def _request(peer: str, forwarded_for: str | None = None) -> Request:
    headers = []
    if forwarded_for is not None:
        headers.append((b"x-forwarded-for", forwarded_for.encode("ascii")))
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/",
            "headers": headers,
            "client": (peer, 12345),
            "server": ("api.example.test", 8000),
            "scheme": "https",
            "query_string": b"",
        }
    )


def test_untrusted_peer_cannot_spoof_forwarded_client_ip(monkeypatch):
    monkeypatch.setenv("TRUSTED_PROXY_CIDRS", "10.0.0.0/8")

    assert auth_api.client_ip_for_request(
        _request("203.0.113.20", "198.51.100.10")
    ) == "203.0.113.20"


def test_trusted_proxy_chain_uses_first_untrusted_address(monkeypatch):
    monkeypatch.setenv("TRUSTED_PROXY_CIDRS", "10.0.0.0/8")

    assert auth_api.client_ip_for_request(
        _request(
            "10.0.0.2",
            "198.51.100.10, 10.0.0.1",
        )
    ) == "198.51.100.10"


def test_malformed_forwarded_header_falls_back_to_trusted_peer(monkeypatch):
    monkeypatch.setenv("TRUSTED_PROXY_CIDRS", "10.0.0.0/8")

    assert auth_api.client_ip_for_request(
        _request("10.0.0.2", "198.51.100.10, not-an-ip")
    ) == "10.0.0.2"


def test_invalid_trusted_proxy_network_fails_validation(monkeypatch):
    monkeypatch.setenv("TRUSTED_PROXY_CIDRS", "not-a-network")

    with pytest.raises(RuntimeError, match="valid IP networks"):
        auth_api.validate_trusted_proxy_configuration()
