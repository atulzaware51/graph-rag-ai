from fastapi.testclient import TestClient

from backend.app.api import datasets as datasets_api
from backend.app.main import app


client = TestClient(app)


def test_delete_dataset_returns_deletion_status(monkeypatch, tmp_path):
    monkeypatch.setattr(datasets_api, "DEFAULT_DATABASE", tmp_path / "test.db")
    monkeypatch.setattr(
        datasets_api,
        "has_pending_graph_cleanup",
        lambda *_args, **_kwargs: False,
    )
    monkeypatch.setattr(
        datasets_api,
        "delete_spreadsheet",
        lambda dataset_id, database_path=None, owner_id=None: (
            dataset_id == "a" * 32
        ),
    )

    response = client.delete(f"/datasets/{'a' * 32}")

    assert response.status_code == 200
    assert response.json() == {
        "status": "success",
        "dataset_id": "a" * 32,
        "deleted": True,
    }


def test_delete_dataset_returns_not_found(monkeypatch, tmp_path):
    monkeypatch.setattr(datasets_api, "DEFAULT_DATABASE", tmp_path / "test.db")
    monkeypatch.setattr(
        datasets_api,
        "has_pending_graph_cleanup",
        lambda *_args, **_kwargs: False,
    )
    monkeypatch.setattr(
        datasets_api,
        "delete_spreadsheet",
        lambda dataset_id, database_path=None, owner_id=None: False,
    )

    response = client.delete(f"/datasets/{'b' * 32}")

    assert response.status_code == 404
