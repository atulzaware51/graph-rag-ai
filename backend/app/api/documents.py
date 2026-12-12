"""Handle spreadsheet uploads and return prepared dataset information."""

# Import Path class for object-oriented filesystem path manipulation
from pathlib import Path
from pathlib import PureWindowsPath
# Import NamedTemporaryFile utility to create disk-backed temporary files
from tempfile import NamedTemporaryFile
from threading import Lock
from typing import Annotated

# Import FastAPI routing, file upload, status codes, and HTTP exception handling utilities
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from fastapi.concurrency import run_in_threadpool
import logging

from starlette.requests import ClientDisconnect
from starlette.types import ASGIApp, Message, Receive, Scope, Send

# Import dataset storage error class and store function from database storage service
from backend.app.services.dataset_store import (
    DatasetStorageError,  # Custom exception raised when storing data or chunks fails
    delete_spreadsheet,
    store_spreadsheet,    # Function to save dataset rows, metadata, and chunks into SQLite
    update_dataset_graph_status,
)
# Import spreadsheet ingestion error class and inspector function from ingestion service
from backend.app.services.ingestion import (
    IngestionError,       # Custom exception raised when validating or parsing spreadsheet fails
    get_spreadsheet_sheet_names,
    inspect_spreadsheet, # Function to parse spreadsheet, build previews, and generate chunks
    MAX_FILE_SIZE_BYTES,
)
from backend.app.services.graph_service import (
    GraphServiceError,
    build_graph_from_database,
)
from backend.app.services.sql_service import DEFAULT_DATABASE
from backend.app.api.auth import require_auth
from backend.app.api.auth import ownership_id
from backend.app.api.auth import rate_limit_dependency
from backend.app.services.auth_store import AuthUser

# Instantiate a FastAPI router with URL prefix '/documents' and OpenAPI documentation tag
router = APIRouter(
    prefix="/documents",
    tags=["Documents"],
    dependencies=[
        Depends(require_auth),
        Depends(
            rate_limit_dependency(
                "api",
                limit=120,
                window_seconds=60,
            )
        ),
    ],
)
logger = logging.getLogger(__name__)

# Define maximum allowed upload payload size in bytes (10 Megabytes)
MAX_UPLOAD_BYTES = MAX_FILE_SIZE_BYTES
MAX_UPLOAD_REQUEST_BYTES = MAX_UPLOAD_BYTES + 64 * 1024
MAX_UPLOAD_FILENAME_LENGTH = 255
# Define set of allowed spreadsheet file extension types
ALLOWED_EXTENSIONS = {".csv", ".xls", ".xlsx"}
_UPLOAD_PROCESSING_LOCK = Lock()


class UploadRequestSizeLimitMiddleware:
    """Bound the complete multipart request before Starlette parses the form."""

    def __init__(
        self,
        app: ASGIApp,
        max_body_size: int = MAX_UPLOAD_REQUEST_BYTES,
    ) -> None:
        self.app = app
        self.max_body_size = max_body_size

    async def __call__(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
    ) -> None:
        if (
            scope["type"] != "http"
            or scope["method"] != "POST"
            or scope["path"] != "/documents/upload"
        ):
            await self.app(scope, receive, send)
            return

        content_length = next(
            (
                value
                for name, value in scope.get("headers", [])
                if name.lower() == b"content-length"
            ),
            None,
        )
        if content_length is not None:
            try:
                declared_size = int(content_length)
            except ValueError:
                declared_size = None
            if declared_size is not None and declared_size > self.max_body_size:
                await self._send_too_large(send)
                return

        received_size = 0
        exceeded = False

        async def limited_receive() -> Message:
            nonlocal received_size, exceeded
            message = await receive()
            if message["type"] == "http.request":
                received_size += len(message.get("body", b""))
                if received_size > self.max_body_size:
                    exceeded = True
                    return {"type": "http.disconnect"}
            return message

        async def limited_send(message: Message) -> None:
            if not exceeded:
                await send(message)

        try:
            await self.app(scope, limited_receive, limited_send)
        except ClientDisconnect:
            if not exceeded:
                raise

        if exceeded:
            await self._send_too_large(send)

    async def _send_too_large(self, send: Send) -> None:
        body = b'{"detail":"The upload request exceeds the allowed size."}'
        await send(
            {
                "type": "http.response.start",
                "status": status.HTTP_413_CONTENT_TOO_LARGE,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode("ascii")),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})


# Define POST endpoint at '/documents/upload' returning 200 OK status on success
@router.post(
    "/upload",
    status_code=status.HTTP_200_OK,
    dependencies=[
        Depends(
            rate_limit_dependency(
                "upload",
                limit=10,
                window_seconds=60 * 60,
            )
        )
    ],
)
async def upload_spreadsheet(
    file: UploadFile = File(...),
    user: Annotated[AuthUser, Depends(require_auth)] = None,
):
    """Upload, inspect, chunk, and persist a spreadsheet."""
    # Extract clean filename string from upload payload (fallback to empty string if missing)
    filename = Path(PureWindowsPath(file.filename or "").name).name
    # Extract lowercase file extension for extension validation
    extension = Path(filename).suffix.lower()

    # Reject requests with missing filenames or unsupported file extensions
    if (
        not filename
        or len(filename) > MAX_UPLOAD_FILENAME_LENGTH
        or extension not in ALLOWED_EXTENSIONS
    ):
        raise HTTPException(
            status_code=400,  # Return 400 Bad Request
            detail=(
                "Provide a filename of at most 255 characters and use "
                "a .csv, .xls, or .xlsx extension."
            ),
        )

    if not _UPLOAD_PROCESSING_LOCK.acquire(blocking=False):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Another upload is currently being processed. Try again shortly.",
            headers={"Retry-After": "1"},
        )

    # Initialize temporary file path reference variable for cleanup in finally block
    temporary_path = None

    try:
        # Counter tracking cumulative uploaded bytes written to disk
        total_bytes = 0

        # Create a named temporary file on disk to safely stream and inspect large uploads
        with NamedTemporaryFile(
            mode="wb",           # Write binary mode
            suffix=extension,    # Preserve file extension for parser detection
            delete=False,        # Prevent auto-deletion on file close so downstream services can read it
        ) as temporary_file:
            # Store temporary file Path object
            temporary_path = Path(temporary_file.name)

            # Async loop to stream file content in 1MB chunks to avoid memory spikes
            while True:
                chunk = await file.read(1024 * 1024)  # Read 1 MB chunk asynchronously

                # Break loop when end of uploaded file stream is reached
                if not chunk:
                    break

                # Increment byte counter by current chunk size
                total_bytes += len(chunk)

                # Raise HTTP 413 Payload Too Large if byte size exceeds upper threshold limit
                if total_bytes > MAX_UPLOAD_BYTES:
                    raise HTTPException(
                        status_code=413,  # Return 413 Payload Too Large
                        detail="The uploaded file exceeds the 10 MB limit.",
                    )

                # Write binary chunk to disk file
                temporary_file.write(chunk)

        # Reject empty files containing zero bytes
        if total_bytes == 0:
            raise HTTPException(
                status_code=400,  # Return 400 Bad Request
                detail="The uploaded file is empty.",
            )

        sheet_names = await run_in_threadpool(
            get_spreadsheet_sheet_names,
            temporary_path,
            filename,
        )
        inspected_sheets = []
        for sheet_name in sheet_names:
            inspected_sheets.append(
                await run_in_threadpool(
                    inspect_spreadsheet,
                    temporary_path,
                    filename,
                    sheet_name,
                )
            )
        stored_sheets = []
        created_dataset_ids = []
        try:
            for inspected in inspected_sheets:
                owner_id = ownership_id(user)
                store_kwargs = {
                    "file_path": temporary_path,
                    "original_filename": filename,
                    "chunks": inspected["chunks"],
                    "sheet_name": inspected["sheet_name"],
                    "database_path": DEFAULT_DATABASE,
                }
                if owner_id is not None:
                    store_kwargs["owner_id"] = owner_id
                stored = await run_in_threadpool(
                    store_spreadsheet,
                    **store_kwargs,
                )
                if not stored.get("duplicate"):
                    created_dataset_ids.append(stored["dataset_id"])
                stored_sheets.append(stored)
        except Exception as storage_error:
            cleanup_errors = []
            for dataset_id in created_dataset_ids:
                try:
                    deleted = await run_in_threadpool(
                        delete_spreadsheet,
                        dataset_id,
                        DEFAULT_DATABASE,
                    )
                    if not deleted:
                        cleanup_errors.append(dataset_id)
                except Exception:
                    cleanup_errors.append(dataset_id)
            if cleanup_errors:
                logger.error(
                    "Could not remove %d partially stored workbook sheet(s).",
                    len(cleanup_errors),
                )
                raise DatasetStorageError(
                    "The workbook could not be stored completely, and some "
                    "partially stored sheets could not be removed."
                ) from storage_error
            raise

        dataset_ids = [
            item["dataset_id"]
            for item in stored_sheets
            if isinstance(item.get("dataset_id"), str)
        ]
        if dataset_ids:
            try:
                await run_in_threadpool(
                    build_graph_from_database,
                    DEFAULT_DATABASE,
                    dataset_ids=dataset_ids,
                    include_evidence=True,
                )
                for item in stored_sheets:
                    item["graph_build_status"] = "complete"
                    item["graph_error"] = None
            except GraphServiceError as exc:
                logger.exception(
                    "Knowledge graph build failed after spreadsheet upload."
                )
                try:
                    await run_in_threadpool(
                        update_dataset_graph_status,
                        dataset_ids,
                        "failed",
                        str(exc),
                        DEFAULT_DATABASE,
                    )
                except DatasetStorageError:
                    logger.exception(
                        "Could not persist failed graph status after upload."
                    )
                for item in stored_sheets:
                    item["graph_build_status"] = "failed"
                    item["graph_error"] = str(exc)

        stored_dataset = {
            **stored_sheets[0],
            "sheets": stored_sheets,
        }
        public_sheets = [
            {
                key: value
                for key, value in inspected.items()
                if key != "chunks"
            }
            for inspected in inspected_sheets
        ]
        preview = {
            **public_sheets[0],
            "sheets": public_sheets,
        }
        all_reused = all(item.get("duplicate") for item in stored_sheets)
        return {
            "status": "success",
            "message": (
                "This spreadsheet is already available. Existing sheets were reused."
                if all_reused
                else "Spreadsheet sheets were inspected and processed successfully."
            ),
            "data": preview,
            "storage": stored_dataset,
        }

    # Re-raise explicit HTTP exceptions without catching them as standard internal errors
    except HTTPException:
        raise

    # Invalid source files are client errors; storage failures are server errors.
    except IngestionError as exc:
        raise HTTPException(
            status_code=400,  # Return 400 Bad Request
            detail=str(exc),  # Pass specific exception message to client
        ) from exc           # Maintain full exception traceback chain
    except DatasetStorageError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not store the uploaded dataset.",
        ) from exc

    finally:
        try:
            await file.close()
        finally:
            try:
                if temporary_path is not None:
                    temporary_path.unlink(missing_ok=True)
            finally:
                _UPLOAD_PROCESSING_LOCK.release()
