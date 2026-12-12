"""Assemble the FastAPI application, expose API routes, and serve the frontend."""

# Import the main FastAPI class to construct the web application
from contextlib import asynccontextmanager
from pathlib import Path
import asyncio
import hmac
import ipaddress
import logging
import sqlite3

from fastapi.middleware.cors import CORSMiddleware
from fastapi import FastAPI, Request, HTTPException, status
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse
import os
from urllib.parse import urlsplit

# Import the documents endpoint router from the application's API module
from backend.app.api.documents import (
    UploadRequestSizeLimitMiddleware,
    router as documents_router,
)

from backend.app.api.datasets import router as datasets_router

from backend.app.api.graph import router as graph_router
from backend.app.api.relationships import router as relationships_router
from backend.app.api.conversations import router as conversations_router
from backend.app.api.auth import (
    authentication_required,
    csrf_token_for_session,
    is_production_environment,
    router as auth_router,
    validate_auth_configuration,
    validate_trusted_proxy_configuration,
)
from backend.app.api.neo4j_errors import neo4j_unavailable_response
from backend.app.services.neo4j_store import (
    Neo4jStoreError,
    check_connectivity,
    close_driver,
    connection_info,
)
from backend.app.services.conversation_store import DEFAULT_DATABASE
from backend.app.services.graph_cleanup import process_graph_cleanup_jobs


DEVELOPMENT_CORS_ORIGINS = (
    "http://localhost:5173",
    "http://127.0.0.1:5173",
)
UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
AUTH_ENTRYPOINTS = frozenset({"/auth/login", "/auth/register"})
logger = logging.getLogger(__name__)


def _normalize_origin(origin: str, *, production: bool) -> str:
    if not origin or origin != origin.strip() or origin == "*":
        raise ValueError("Origin must be an exact URL origin.")

    try:
        parsed = urlsplit(origin)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        raise ValueError("Origin is malformed.") from exc

    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.netloc
        or not hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("Origin must contain only scheme and host.")
    if port == 0:
        raise ValueError("Origin port is invalid.")
    try:
        hostname.encode("ascii")
    except UnicodeEncodeError as exc:
        raise ValueError("Origin host must use ASCII or IDNA encoding.") from exc

    normalized_host = hostname.lower()
    if production:
        is_localhost = (
            normalized_host == "localhost"
            or normalized_host.endswith(".localhost")
        )
        try:
            ip_address = ipaddress.ip_address(normalized_host)
            if (
                isinstance(ip_address, ipaddress.IPv6Address)
                and ip_address.ipv4_mapped is not None
            ):
                ip_address = ip_address.ipv4_mapped
            is_localhost = is_localhost or not ip_address.is_global
        except ValueError:
            pass
        if parsed.scheme != "https" or is_localhost:
            raise ValueError("Production origins must use public HTTPS hosts.")

    default_port = 443 if parsed.scheme == "https" else 80
    port_suffix = f":{port}" if port is not None and port != default_port else ""
    if ":" in normalized_host:
        normalized_host = f"[{normalized_host}]"
    normalized = f"{parsed.scheme}://{normalized_host}{port_suffix}"
    if normalized != origin:
        raise ValueError("Origin must use its canonical representation.")
    return normalized


def configured_cors_origins(
    raw_origins: str | None = None,
    *,
    production: bool | None = None,
) -> tuple[str, ...]:
    """Return exact trusted origins and reject unsafe production settings."""
    if production is None:
        production = is_production_environment()
    if raw_origins is None:
        raw_origins = os.getenv("CORS_ALLOW_ORIGINS", "")

    origins: list[str] = []
    for candidate in raw_origins.split(","):
        candidate = candidate.strip()
        if not candidate:
            continue
        normalized = _normalize_origin(candidate, production=production)
        if normalized not in origins:
            origins.append(normalized)

    if production:
        if not origins:
            raise RuntimeError(
                "CORS_ALLOW_ORIGINS must contain at least one trusted "
                "production HTTPS origin."
            )
        return tuple(origins)

    return tuple(dict.fromkeys((*origins, *DEVELOPMENT_CORS_ORIGINS)))


def configure_cors(application: FastAPI) -> None:
    application.add_middleware(
        CORSMiddleware,
        allow_origins=list(configured_cors_origins()),
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "X-Requested-With",
            "X-CSRF-Token",
        ],
        expose_headers=[
            "Retry-After",
            "X-RateLimit-Limit",
            "X-RateLimit-Remaining",
            "X-RateLimit-Reset",
        ],
    )


validate_auth_configuration()
validate_trusted_proxy_configuration()
configured_cors_origins()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Retry durable graph cleanup jobs and release Neo4j on shutdown."""
    cleanup_task = asyncio.create_task(_retry_graph_cleanup_jobs())
    try:
        yield
    finally:
        cleanup_task.cancel()
        try:
            await cleanup_task
        except asyncio.CancelledError:
            pass
        finally:
            close_driver()


async def _retry_graph_cleanup_jobs() -> None:
    while True:
        try:
            await asyncio.to_thread(
                process_graph_cleanup_jobs,
                DEFAULT_DATABASE,
            )
        except (OSError, sqlite3.Error):
            logger.exception("Could not process external graph cleanup jobs.")
        await asyncio.sleep(30)


# Initialize the core FastAPI application instance with metadata for interactive API docs
app = FastAPI(
    title="GraphSheet AI API",
    description=(
        "Knowledge Graph RAG, spreadsheet analysis, "
        "and Text-to-SQL platform"
    ),
    version="0.1.0",
    lifespan=lifespan,
)


configure_cors(app)
app.add_middleware(UploadRequestSizeLimitMiddleware)


@app.middleware("http")
async def validate_cookie_request_origin(request: Request, call_next):
    """Validate trusted origins and CSRF tokens for state-changing requests."""
    if (
        authentication_required()
        and request.method.upper() in UNSAFE_METHODS
    ):
        production = is_production_environment()
        origin = request.headers.get("origin")
        cookie_name = os.getenv("AUTH_SESSION_COOKIE", "graphsheet_session")
        session_token = request.cookies.get(cookie_name)
        authorization = request.headers.get("authorization", "")
        bearer_only_request = (
            not session_token
            and authorization.lower().startswith("bearer ")
            and request.url.path not in AUTH_ENTRYPOINTS
        )

        if origin is None:
            origin_is_valid = not production or bearer_only_request
        else:
            try:
                normalized_origin = _normalize_origin(
                    origin,
                    production=production,
                )
                origin_is_valid = normalized_origin in configured_cors_origins()
            except ValueError:
                origin_is_valid = False

        if not origin_is_valid:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content={"detail": "Origin validation failed."},
            )

        if session_token and request.url.path not in AUTH_ENTRYPOINTS:
            csrf_token = request.headers.get("x-csrf-token", "")
            expected_token = csrf_token_for_session(session_token)
            if not hmac.compare_digest(
                csrf_token.encode("utf-8"),
                expected_token.encode("ascii"),
            ):
                return JSONResponse(
                    status_code=status.HTTP_403_FORBIDDEN,
                    content={"detail": "A valid CSRF token is required."},
                )
    return await call_next(request)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    """Add conservative browser security headers to API and frontend responses."""
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault(
        "Permissions-Policy",
        "camera=(), microphone=(), geolocation=()",
    )
    return response


# Attach the documents router and its associated endpoints to the main FastAPI app
app.include_router(documents_router)

# attach the dataset router and its associated endpoint to the main fast api app
app.include_router(datasets_router)


# attach the graph router and its associated endpoints to the main fast api app
app.include_router(graph_router)
# attach the dataset router and its associated endpoints to the main fastapi app :
app.include_router(relationships_router)
app.include_router(conversations_router)
app.include_router(auth_router)
# Define a GET route at the root URL path ("/")
@app.get("/")
# Define the root endpoint handler returning basic application status and version info
def root():
    """Return a lightweight status payload for the API root."""
    return {
        "message": "GraphSheet AI API is running",
        "status": "success",
        "version": "0.1.0",
    }


# Define a GET route at the "/health" path for health check monitoring
@app.get("/health")
# Define the health check handler used by orchestrators (e.g., Docker, Kubernetes) to verify service availability
def health_check():
    """Expose dependency readiness details for local and deployment checks."""
    return {
        "status": "healthy",
        "service": "GraphSheet AI API",
        "checks": {
            "sqlite": sqlite_readiness(),
            "neo4j": {
                "configured": is_neo4j_configured(),
                "status": "not_checked",
                "readiness": "/ready/neo4j",
            }
        },
    }


def sqlite_readiness() -> dict[str, bool | str | None]:
    """Report SQLite availability without creating an uninitialized database."""
    database = Path(DEFAULT_DATABASE)
    if not database.is_file():
        return {"available": None, "status": "not_initialized"}

    try:
        database_uri = f"{database.resolve().as_uri()}?mode=ro"
        with sqlite3.connect(database_uri, uri=True, timeout=1) as connection:
            connection.execute("SELECT 1").fetchone()
    except (OSError, sqlite3.Error):
        return {"available": False, "status": "unavailable"}
    return {"available": True, "status": "available"}


def is_neo4j_configured() -> bool:
    """Read the connection configuration without testing the network."""
    try:
        return bool(connection_info()["configured"])
    except Neo4jStoreError:
        return True


@app.get("/ready/neo4j")
def neo4j_readiness():
    """Check Neo4j connectivity independently from API liveness."""
    try:
        result = check_connectivity()
        if not result["ready"]:
            return JSONResponse(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                content={
                    "status": "not_ready",
                    "neo4j": result,
                    "error": {
                        "code": "NEO4J_NOT_CONFIGURED",
                        "message": "Neo4j is not configured.",
                    },
                },
            )
        return {
            "status": "ready",
            "neo4j": result,
        }
    except Neo4jStoreError as exc:
        return neo4j_unavailable_response(exc)


PROJECT_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"
BACKEND_STATIC = Path(__file__).parent / "static"


def _mount_frontend(
    application: FastAPI,
    frontend_dist: Path,
    backend_static: Path,
) -> None:
    """Mount built frontend assets when available, otherwise the static fallback."""
    frontend_built = frontend_dist.is_dir()
    if frontend_built:
        application.mount(
            "/assets",
            StaticFiles(directory=frontend_dist / "assets"),
            name="frontend-assets",
        )
    frontend_directory = frontend_dist if frontend_built else backend_static
    application.mount(
        "/app",
        StaticFiles(directory=frontend_directory, html=True),
        name="frontend",
    )


_mount_frontend(app, FRONTEND_DIST, BACKEND_STATIC)