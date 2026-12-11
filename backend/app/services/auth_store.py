"""SQLite-backed registration, password hashing, and session management."""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_DATABASE = PROJECT_ROOT / "data" / "graphsheet.db"
SESSION_TTL_HOURS = 24
PASSWORD_ITERATIONS = 200_000


class AuthError(RuntimeError):
    def __init__(self, message: str, code: str = "AUTH_FAILED") -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class AuthUser:
    user_id: str
    email: str
    display_name: str


def auth_enabled() -> bool:
    return os.getenv("AUTH_ENABLED", "true").strip().lower() in {
        "1", "true", "yes", "on",
    }


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _utc_iso(value: datetime | None = None) -> str:
    return (value or _utc_now()).replace(microsecond=0).isoformat()


def _connection(database_path: str | Path) -> sqlite3.Connection:
    database = Path(database_path)
    database.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(database, timeout=5)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 5000")
    return connection


def initialize_auth(database_path: str | Path = DEFAULT_DATABASE) -> None:
    with _connection(database_path) as connection:
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id TEXT PRIMARY KEY,
                email TEXT NOT NULL UNIQUE,
                display_name TEXT NOT NULL,
                password_salt TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS auth_sessions (
                session_id TEXT PRIMARY KEY,
                token_hash TEXT NOT NULL UNIQUE,
                user_id TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                created_at TEXT NOT NULL,
                revoked_at TEXT,
                FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_auth_sessions_user ON auth_sessions(user_id)"
        )


def _hash_password(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        PASSWORD_ITERATIONS,
    ).hex()


def _normalize_email(email: str) -> str:
    return email.strip().lower()


def register_user(
    email: str,
    password: str,
    display_name: str,
    database_path: str | Path = DEFAULT_DATABASE,
) -> AuthUser:
    normalized_email = _normalize_email(email)
    name = display_name.strip()
    if len(normalized_email) > 254 or "@" not in normalized_email:
        raise AuthError("Enter a valid email address.", "INVALID_EMAIL")
    if len(password) < 10:
        raise AuthError(
            "Password must be at least 10 characters.",
            "WEAK_PASSWORD",
        )
    if not name:
        raise AuthError("Display name is required.", "INVALID_NAME")

    initialize_auth(database_path)
    salt = secrets.token_hex(32)
    password_hash = _hash_password(password, salt)
    user_id = uuid.uuid4().hex
    timestamp = _utc_iso()
    with _connection(database_path) as connection:
        try:
            connection.execute(
                """
                INSERT INTO users (
                    user_id, email, display_name, password_salt,
                    password_hash, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    normalized_email,
                    name,
                    salt,
                    password_hash,
                    timestamp,
                    timestamp,
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise AuthError(
                "An account with this email already exists.",
                "EMAIL_IN_USE",
            ) from exc
    return AuthUser(user_id, normalized_email, name)


def authenticate_user(
    email: str,
    password: str,
    database_path: str | Path = DEFAULT_DATABASE,
) -> AuthUser:
    initialize_auth(database_path)
    normalized_email = _normalize_email(email)
    with _connection(database_path) as connection:
        row = connection.execute(
            """
            SELECT user_id, email, display_name, password_salt, password_hash
            FROM users WHERE email = ?
            """,
            (normalized_email,),
        ).fetchone()
    if row is None:
        raise AuthError("Email or password is incorrect.", "INVALID_CREDENTIALS")
    candidate = _hash_password(password, row["password_salt"])
    if not hmac.compare_digest(candidate, row["password_hash"]):
        raise AuthError("Email or password is incorrect.", "INVALID_CREDENTIALS")
    return AuthUser(row["user_id"], row["email"], row["display_name"])


def create_session(
    user: AuthUser,
    database_path: str | Path = DEFAULT_DATABASE,
) -> tuple[str, datetime]:
    initialize_auth(database_path)
    token = secrets.token_urlsafe(48)
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    expires = _utc_now() + timedelta(hours=SESSION_TTL_HOURS)
    with _connection(database_path) as connection:
        connection.execute(
            """
            INSERT INTO auth_sessions (
                session_id, token_hash, user_id, expires_at, created_at
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (
                uuid.uuid4().hex,
                token_hash,
                user.user_id,
                _utc_iso(expires),
                _utc_iso(),
            ),
        )
    return token, expires


def get_session_user(
    token: str | None,
    database_path: str | Path = DEFAULT_DATABASE,
) -> AuthUser | None:
    if not token:
        return None
    initialize_auth(database_path)
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    with _connection(database_path) as connection:
        row = connection.execute(
            """
            SELECT u.user_id, u.email, u.display_name, s.expires_at
            FROM auth_sessions s
            JOIN users u ON u.user_id = s.user_id
            WHERE s.token_hash = ? AND s.revoked_at IS NULL
            """,
            (token_hash,),
        ).fetchone()
    if row is None:
        return None
    try:
        expires = datetime.fromisoformat(row["expires_at"])
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    if expires <= _utc_now():
        return None
    return AuthUser(row["user_id"], row["email"], row["display_name"])


def revoke_session(
    token: str | None,
    database_path: str | Path = DEFAULT_DATABASE,
) -> None:
    if not token:
        return
    initialize_auth(database_path)
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    with _connection(database_path) as connection:
        connection.execute(
            """
            UPDATE auth_sessions
            SET revoked_at = ?
            WHERE token_hash = ?
            """,
            (_utc_iso(), token_hash),
        )
