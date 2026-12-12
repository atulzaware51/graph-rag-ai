
import asyncio
from io import BytesIO
from threading import Lock

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from backend.app import main as main_module
from backend.app.main import app
from backend.app.api import documents as documents_api
from backend.app.services.dataset_store import (
    DatasetStorageError,
    store_spreadsheet,
)

client = TestClient(app)


@pytest.fixture(autouse=True)
def isolate_upload_services(tmp_path, monkeypatch):
    database_path = tmp_path / "uploads.db"
    monkeypatch.setattr(documents_api, "DEFAULT_DATABASE", database_path)
    monkeypatch.setattr(
        documents_api,
        "build_graph_from_database",
        lambda *_args, **_kwargs: {
            "status": "success",
            "nodes": [],
            "edges": [],
        },
    )


def test_health_endpoint(tmp_path, monkeypatch):
    monkeypatch.setattr(
        main_module,
        "DEFAULT_DATABASE",
        tmp_path / "health.db",
    )
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "healthy"


def test_upload_csv_returns_preview(tmp_path, monkeypatch):
    def store_in_test_database(
        file_path,
        original_filename,
        chunks,
        sheet_name=None,
        database_path=None,
        owner_id=None,
    ):
        return store_spreadsheet(
            file_path=file_path,
            original_filename=original_filename,
            database_path=database_path,
            chunks=chunks,
            sheet_name=sheet_name,
            owner_id=owner_id,
        )

    monkeypatch.setattr(
        documents_api,
        "store_spreadsheet",
        store_in_test_database,
    )

    csv_content = (
        b"product,quantity,price\n"
        b"Laptop,2,50000\n"
        b"Mouse,5,500\n"
    )

    response = client.post(
        "/documents/upload",
        files={
            "file": (
                "sales.csv",
                csv_content,
                "text/csv",
            )
        },
    )

    # assert response.status_code == 200
    assert response.status_code == 200, (
    f"Status: {response.status_code}\n"
    f"Response body: {response.text}"
)

    body = response.json()
    assert body["status"] == "success"
    assert body["data"]["row_count"] == 2
    assert body["data"]["column_count"] == 3
    assert body["data"]["preview"][0]["product"] == "Laptop"
    assert "chunks" not in body["data"]
    assert body["storage"]["dataset_id"]
    assert body["storage"]["row_count"] == 2
    assert body["storage"]["column_count"] == 3
    assert body["storage"]["table_name"].startswith("dataset_")    


def test_upload_xlsx_exposes_each_worksheet_as_a_dataset(tmp_path, monkeypatch):
    def store_in_test_database(
        file_path,
        original_filename,
        chunks,
        sheet_name=None,
        database_path=None,
        owner_id=None,
    ):
        return store_spreadsheet(
            file_path=file_path,
            original_filename=original_filename,
            database_path=database_path,
            chunks=chunks,
            sheet_name=sheet_name,
            owner_id=owner_id,
        )

    monkeypatch.setattr(
        documents_api,
        "store_spreadsheet",
        store_in_test_database,
    )
    workbook = Workbook()
    products = workbook.active
    products.title = "Products"
    products.append(["product", "price"])
    products.append(["Laptop", 1200])
    employees = workbook.create_sheet("Employees")
    employees.append(["name", "department"])
    employees.append(["Alex", "Sales"])
    content = BytesIO()
    workbook.save(content)

    response = client.post(
        "/documents/upload",
        files={
            "file": (
                "analysis.xlsx",
                content.getvalue(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert [sheet["sheet_name"] for sheet in body["data"]["sheets"]] == [
        "Products",
        "Employees",
    ]
    assert all("chunks" not in sheet for sheet in body["data"]["sheets"])
    assert [sheet["sheet_name"] for sheet in body["storage"]["sheets"]] == [
        "Products",
        "Employees",
    ]
    assert len({
        sheet["dataset_id"] for sheet in body["storage"]["sheets"]
    }) == 2


def test_upload_rejects_unsupported_extension():
    response = client.post(
        "/documents/upload",
        files={
            "file": (
                "notes.txt",
                b"hello",
                "text/plain",
            )
        },
    )

    assert response.status_code == 400


def test_upload_rejects_empty_file():
    response = client.post(
        "/documents/upload",
        files={
            "file": (
                "empty.csv",
                b"",
                "text/csv",
            )
        },
    )

    assert response.status_code == 400


def test_upload_rejects_oversized_multipart_body_before_form_parsing():
    response = client.post(
        "/documents/upload",
        content=b"x" * (documents_api.MAX_UPLOAD_REQUEST_BYTES + 1),
        headers={"Content-Type": "multipart/form-data; boundary=unused"},
    )

    assert response.status_code == 413
    assert "request exceeds" in response.json()["detail"]


def test_upload_middleware_limits_streamed_body_without_content_length():
    downstream_called = []
    sent = []

    async def downstream(_scope, receive, _send):
        downstream_called.append(True)
        message = await receive()
        assert message["type"] == "http.disconnect"

    middleware = documents_api.UploadRequestSizeLimitMiddleware(
        downstream,
        max_body_size=4,
    )
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/documents/upload",
        "headers": [],
    }

    async def receive():
        return {
            "type": "http.request",
            "body": b"12345",
            "more_body": True,
        }

    async def send(message):
        sent.append(message)

    asyncio.run(middleware(scope, receive, send))

    assert downstream_called == [True]
    assert sent[0]["status"] == 413


def test_upload_normalizes_windows_path_filename():
    response = client.post(
        "/documents/upload",
        files={
            "file": (
                r"..\..\sensitive.csv",
                b"name,value\nsample,7\n",
                "text/csv",
            )
        },
    )

    assert response.status_code == 200, response.text
    assert response.json()["data"]["filename"] == "sensitive.csv"


def test_upload_rejects_when_another_upload_is_processing(monkeypatch):
    lock = Lock()
    lock.acquire()
    monkeypatch.setattr(documents_api, "_UPLOAD_PROCESSING_LOCK", lock)

    response = client.post(
        "/documents/upload",
        files={"file": ("sample.csv", b"name\nvalue\n", "text/csv")},
    )

    assert response.status_code == 429
    assert response.headers["retry-after"] == "1"


def test_failed_workbook_storage_cleans_up_created_sheets(
    monkeypatch,
    tmp_path,
):
    workbook = Workbook()
    first = workbook.active
    first.title = "First"
    first.append(["name", "value"])
    first.append(["first", 1])
    second = workbook.create_sheet("Second")
    second.append(["name", "value"])
    second.append(["second", 2])
    content = BytesIO()
    workbook.save(content)

    stored_calls = []
    cleanup_calls = []

    def store_sheet(**kwargs):
        stored_calls.append(kwargs)
        if len(stored_calls) == 1:
            return {"dataset_id": "a" * 32, "duplicate": False}
        raise DatasetStorageError("simulated storage failure")

    def delete_sheet(dataset_id, database_path):
        cleanup_calls.append((dataset_id, database_path))
        return True

    monkeypatch.setattr(documents_api, "store_spreadsheet", store_sheet)
    monkeypatch.setattr(documents_api, "delete_spreadsheet", delete_sheet)

    response = client.post(
        "/documents/upload",
        files={
            "file": (
                "workbook.xlsx",
                content.getvalue(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )

    assert response.status_code == 500
    assert len(stored_calls) == 2
    assert cleanup_calls == [
        ("a" * 32, documents_api.DEFAULT_DATABASE),
    ]
