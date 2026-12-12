"""Authentication endpoints and FastAPI dependencies."""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import os
import sys
from datetime import datetime, timedelta, timezone
from typing import Annotated, Callable

from fastapi import (
    APIRouter,
    Depends,
    Header,
    HTTPException,
    Request,
    Response,
    status,
)
from pydantic import BaseModel, Field

from backend.app.services.auth_store import (
    AuthError,
    AuthUser,
    RateLimitDecision,
    authenticate_user,
    auth_enabled,
    consume_auth_rate_limit,
    create_session,
    get_session_user,
    register_user,
    revoke_session,
)

router = APIRouter(prefix="/auth", tags=["Authentication"])


class RegisterRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=10, max_length=128)
    display_name: str = Field(min_length=1, max_length=100)


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)


def is_production_environment() -> bool:
    return (
        os.getenv("RENDER", "").strip().lower() == "true"
        or os.getenv("ENVIRONMENT", "").strip().lower() == "production"
    )


def _test_mode() -> bool:
    return (
        os.getenv("GRAPHSHEET_TEST_MODE") == "1"
        and "pytest" in sys.modules
        and bool(os.getenv("PYTEST_CURRENT_TEST"))
    )


def authentication_required() -> bool:
    """Require sessions when auth is enabled or the app is in production."""
    return auth_enabled() or is_production_environment()


def _cookie_settings() -> tuple[str, bool, str | None]:
    production = is_production_environment()
    same_site = os.getenv("AUTH_COOKIE_SAMESITE", "lax").strip().lower()
    if same_site not in {"lax", "strict", "none"}:
        if production:
            raise RuntimeError(
                "AUTH_COOKIE_SAMESITE must be lax, strict, or none."
            )
        same_site = "lax"

    secure_value = os.getenv(
        "AUTH_COOKIE_SECURE",
        "true" if production else "false",
    ).strip().lower()
    if secure_value in {"1", "true", "yes", "on"}:
        secure = True
    elif secure_value in {"0", "false", "no", "off"}:
        secure = False
    elif production:
        raise RuntimeError("AUTH_COOKIE_SECURE must be a boolean value.")
    else:
        secure = False

    if production and not secure:
        raise RuntimeError("AUTH_COOKIE_SECURE must be true in production.")
    if same_site == "none" and not secure:
        raise RuntimeError(
            "AUTH_COOKIE_SECURE must be true when SameSite is none."
        )

    cookie_domain = os.getenv("AUTH_COOKIE_DOMAIN", "").strip() or None
    return same_site, secure, cookie_domain


def validate_auth_configuration() -> None:
    """Fail startup for insecure production session-cookie settings."""
    _cookie_settings()


def _trusted_proxy_networks() -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    networks = []
    for candidate in os.getenv("TRUSTED_PROXY_CIDRS", "").split(","):
        candidate = candidate.strip()
        if not candidate:
            continue
        try:
            networks.append(ipaddress.ip_network(candidate, strict=False))
        except ValueError as exc:
            raise RuntimeError(
                "TRUSTED_PROXY_CIDRS must contain valid IP networks."
            ) from exc
    return tuple(networks)


def validate_trusted_proxy_configuration() -> None:
    """Reject malformed proxy trust configuration before accepting requests."""
    _trusted_proxy_networks()


def client_ip_for_request(request: Request) -> str:
    """Use forwarded client addresses only when the immediate peer is trusted."""
    peer = request.client.host if request.client else ""
    try:
        peer_address = ipaddress.ip_address(peer)
    except ValueError:
        return "unknown"

    networks = _trusted_proxy_networks()
    if not any(peer_address in network for network in networks):
        return str(peer_address)

    forwarded_for = request.headers.get("x-forwarded-for", "")
    if not forwarded_for:
        return str(peer_address)
    try:
        forwarded_addresses = [
            ipaddress.ip_address(value.strip())
            for value in forwarded_for.split(",")
        ]
    except ValueError:
        return str(peer_address)

    for address in reversed([*forwarded_addresses, peer_address]):
        if not any(address in network for network in networks):
            return str(address)
    return str(forwarded_addresses[0]) if forwarded_addresses else str(peer_address)


def _rate_limit_headers(decision: RateLimitDecision) -> dict[str, str]:
    return {
        "X-RateLimit-Limit": str(decision.limit),
        "X-RateLimit-Remaining": str(decision.remaining),
        "X-RateLimit-Reset": str(int(decision.reset_at.timestamp())),
    }


def _consume_rate_limit(
    action: str,
    key: str,
    *,
    limit: int,
    window_seconds: int,
) -> RateLimitDecision:
    if _test_mode():
        now = datetime.now(timezone.utc)
        return RateLimitDecision(
            allowed=True,
            limit=limit,
            remaining=limit - 1,
            reset_at=now + timedelta(seconds=window_seconds),
            retry_after_seconds=window_seconds,
        )
    return consume_auth_rate_limit(
        action,
        key,
        limit=limit,
        window_seconds=window_seconds,
    )


def rate_limit_dependency(
    action: str,
    *,
    limit: int,
    window_seconds: int,
) -> Callable[..., None]:
    """Build a user-and-address scoped dependency for expensive endpoints."""

    def enforce(
        request: Request,
        response: Response,
        user: Annotated[AuthUser, Depends(require_auth)],
    ) -> None:
        owner_id = ownership_id(user) or user.user_id
        key = f"{owner_id}:{client_ip_for_request(request)}"
        decision = _consume_rate_limit(
            action,
            key,
            limit=limit,
            window_seconds=window_seconds,
        )
        headers = _rate_limit_headers(decision)
        if not decision.allowed:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many requests. Please retry later.",
                headers={
                    **headers,
                    "Retry-After": str(decision.retry_after_seconds),
                },
            )
        response.headers.update(headers)

    return enforce


def csrf_token_for_session(session_token: str) -> str:
    """Create a session-bound CSRF token without storing another secret."""
    return hmac.new(
        session_token.encode("utf-8"),
        b"graphsheet-csrf-v1",
        hashlib.sha256,
    ).hexdigest()


def get_bearer_token(
    request: Request,
    authorization: Annotated[str | None, Header()] = None,
) -> str | None:
    cookie_name = os.getenv("AUTH_SESSION_COOKIE", "graphsheet_session")
    cookie_token = request.cookies.get(cookie_name)
    if cookie_token:
        return cookie_token
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip() or None
    return None


def require_auth(
    request: Request,
    token: Annotated[str | None, Depends(get_bearer_token)] = None,
) -> AuthUser:
    if _test_mode() or not authentication_required():
        return AuthUser(
            user_id="test-local-user",
            email="local@example.invalid",
            display_name="Local test user",
        )
    user = get_session_user(token)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
        )
    return user


@router.get("/csrf")
def get_csrf_token(
    request: Request,
):
    if _test_mode() or not authentication_required():
        csrf_token = None
    else:
        cookie_name = os.getenv("AUTH_SESSION_COOKIE", "graphsheet_session")
        session_token = request.cookies.get(cookie_name)
        if session_token is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication required.",
            )
        csrf_token = csrf_token_for_session(session_token)

    from fastapi.responses import JSONResponse

    return JSONResponse(
        content={"csrf_token": csrf_token},
        headers={"Cache-Control": "no-store"},
    )


def ownership_id(user: AuthUser) -> str | None:
    """Scope data to authenticated users outside explicit test/local mode."""
    if _test_mode() or not authentication_required():
        return None
    return user.user_id


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register(request: RegisterRequest, http_request: Request):
    client_ip = client_ip_for_request(http_request)
    rate_key = f"{client_ip}:register"
    decision = _consume_rate_limit(
        "register",
        rate_key,
        limit=10,
        window_seconds=15 * 60,
    )
    rate_headers = _rate_limit_headers(decision)
    if not decision.allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many registration attempts. Please try again later.",
            headers={
                **rate_headers,
                "Retry-After": str(decision.retry_after_seconds),
            },
        )
    try:
        user = register_user(
            request.email,
            request.password,
            request.display_name,
        )
        token, expires = create_session(user)
    except AuthError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": exc.code, "message": str(exc)},
            headers=rate_headers,
        ) from exc
    response = _session_response(user, token, expires)
    response.headers.update(rate_headers)
    return response


@router.post("/login")
def login(request: LoginRequest, http_request: Request):
    client_ip = client_ip_for_request(http_request)
    normalized_email = request.email.strip().lower()
    rate_key = f"{client_ip}:{normalized_email}"
    ip_decision = _consume_rate_limit(
        "login-ip",
        client_ip,
        limit=30,
        window_seconds=15 * 60,
    )
    decision = ip_decision if not ip_decision.allowed else _consume_rate_limit(
        "login",
        rate_key,
        limit=5,
        window_seconds=15 * 60,
    )
    rate_headers = _rate_limit_headers(decision)
    if not decision.allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many login attempts. Please try again later.",
            headers={
                **rate_headers,
                "Retry-After": str(decision.retry_after_seconds),
            },
        )
    try:
        user = authenticate_user(request.email, request.password)
        token, expires = create_session(user)
    except AuthError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": exc.code, "message": str(exc)},
            headers=rate_headers,
        ) from exc
    response = _session_response(user, token, expires)
    response.headers.update(rate_headers)
    return response


def _session_response(user: AuthUser, token: str, expires) -> dict:
    from fastapi.responses import JSONResponse

    response = JSONResponse(
        content={
            "status": "success",
            "user": {
                "user_id": user.user_id,
                "email": user.email,
                "display_name": user.display_name,
            },
            "expires_at": expires.isoformat(),
        }
    )
    cookie_name = os.getenv("AUTH_SESSION_COOKIE", "graphsheet_session")
    same_site, cookie_secure, cookie_domain = _cookie_settings()
    response.set_cookie(
        key=cookie_name,
        value=token,
        httponly=True,
        secure=cookie_secure,
        samesite=same_site,
        expires=expires,
        max_age=24 * 60 * 60,
        path="/",
        domain=cookie_domain,
    )
    return response


@router.get("/me")
def current_user(user: Annotated[AuthUser, Depends(require_auth)]):
    return {
        "status": "success",
        "user": {
            "user_id": user.user_id,
            "email": user.email,
            "display_name": user.display_name,
        },
    }


@router.post("/logout")
def logout(
    request: Request,
    token: Annotated[str | None, Depends(get_bearer_token)] = None,
):
    revoke_session(token)
    cookie_name = os.getenv("AUTH_SESSION_COOKIE", "graphsheet_session")
    same_site, cookie_secure, cookie_domain = _cookie_settings()
    from fastapi.responses import JSONResponse

    response = JSONResponse(
        content={"status": "success", "message": "Logged out."}
    )
    response.delete_cookie(
        cookie_name,
        path="/",
        domain=cookie_domain,
        secure=cookie_secure,
        samesite=same_site,
    )
    return response
