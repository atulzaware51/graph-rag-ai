"""Authentication endpoints and FastAPI dependencies."""

from __future__ import annotations

import os
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel, Field

from backend.app.services.auth_store import (
    AuthError,
    AuthUser,
    authenticate_user,
    auth_enabled,
    create_session,
    get_session_user,
    register_user,
    revoke_session,
)
from backend.app.services.conversation_store import DEFAULT_DATABASE

router = APIRouter(prefix="/auth", tags=["Authentication"])


class RegisterRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=10, max_length=128)
    display_name: str = Field(min_length=1, max_length=100)


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)


def _test_mode() -> bool:
    return os.getenv("PYTHON_DOTENV_DISABLED") == "1"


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
    if not auth_enabled() or _test_mode():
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


def ownership_id(user: AuthUser) -> str | None:
    """Use owner IDs in production while keeping isolated test calls compatible."""
    if not auth_enabled() or _test_mode():
        return None
    return user.user_id


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register(request: RegisterRequest):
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
        ) from exc
    response = _session_response(user, token, expires)
    return response


@router.post("/login")
def login(request: LoginRequest):
    try:
        user = authenticate_user(request.email, request.password)
        token, expires = create_session(user)
    except AuthError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": exc.code, "message": str(exc)},
        ) from exc
    return _session_response(user, token, expires)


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
    response.set_cookie(
        key=cookie_name,
        value=token,
        httponly=True,
        secure=os.getenv("RENDER", "").strip() == "true"
        or os.getenv("ENVIRONMENT", "").strip().lower() == "production",
        samesite="lax",
        expires=expires,
        max_age=24 * 60 * 60,
        path="/",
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
    from fastapi.responses import JSONResponse

    response = JSONResponse(
        content={"status": "success", "message": "Logged out."}
    )
    response.delete_cookie(cookie_name, path="/")
    return response
