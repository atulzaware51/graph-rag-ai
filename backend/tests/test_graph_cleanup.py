import sqlite3
from datetime import datetime, timedelta, timezone

from fastapi import Response

from backend.app.api import conversations as conversations_api
from backend.app.api import datasets as datasets_api
from backend.app.services import conversation_store, neo4j_store
from backend.app.services.auth_store import AuthUser
from backend.app.services.conversation_store import create_conversation
from backend.app.services.dataset_store import store_spreadsheet
from backend.app.services.graph_cleanup import (
    has_pending_graph_cleanup,
    process_graph_cleanup_jobs,
)


def test_dataset_deletion_reports_pending_cleanup_and_retries(
    tmp_path,
    monkeypatch,
):
    database = tmp_path / "dataset-cleanup.db"
    source = tmp_path / "private.csv"
    source.write_text("name,value\nprivate,42\n", encoding="utf-8")
    dataset = store_spreadsheet(
        source,
        "private.csv",
        database,
        owner_id="owner-a",
    )
    conversation = create_conversation(
        owner_id="owner-a",
        selected_dataset_ids=[dataset["dataset_id"]],
        database_path=database,
    )
    failure = neo4j_store.Neo4jStoreError(
        "Neo4j unavailable.",
        code="NEO4J_UNAVAILABLE",
    )
    monkeypatch.setattr(neo4j_store, "is_configured", lambda: True)
    monkeypatch.setattr(
        neo4j_store,
        "delete_dataset_graph",
        lambda _dataset_id: (_ for _ in ()).throw(failure),
    )
    monkeypatch.setattr(
        neo4j_store,
        "delete_graphs",
        lambda _scope_ids: (_ for _ in ()).throw(failure),
    )
    monkeypatch.setattr(datasets_api, "DEFAULT_DATABASE", database)
    monkeypatch.setattr(datasets_api, "ownership_id", lambda _user: "owner-a")
    response = Response()

    result = datasets_api.delete_dataset(
        dataset["dataset_id"],
        AuthUser("owner-a", "a@example.test", "A"),
        response,
    )

    assert response.status_code == 202
    assert result["status"] == "accepted"
    assert result["cleanup_pending"] is True
    assert has_pending_graph_cleanup(
        database,
        group_id=dataset["dataset_id"],
    )
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM datasets WHERE dataset_id = ?",
            (dataset["dataset_id"],),
        ).fetchone()[0] == 0
        assert connection.execute(
            "SELECT COUNT(*) FROM conversations WHERE conversation_id = ?",
            (conversation["conversation_id"],),
        ).fetchone()[0] == 0
        connection.execute(
            "UPDATE graph_cleanup_jobs SET next_attempt_at = ?",
            ((datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(),),
        )

    removed_dataset_scopes = []
    removed_conversation_scopes = []
    monkeypatch.setattr(
        neo4j_store,
        "delete_dataset_graph",
        lambda dataset_id: removed_dataset_scopes.append(dataset_id),
    )
    monkeypatch.setattr(
        neo4j_store,
        "delete_graphs",
        lambda scope_ids: removed_conversation_scopes.extend(scope_ids),
    )

    assert process_graph_cleanup_jobs(
        database,
        group_id=dataset["dataset_id"],
    ) == 3
    assert removed_dataset_scopes == [dataset["dataset_id"]]
    assert set(removed_conversation_scopes) == {
        conversation["conversation_id"],
        f"chat-schema:{conversation['conversation_id']}",
    }
    assert not has_pending_graph_cleanup(
        database,
        group_id=dataset["dataset_id"],
    )


def test_conversation_deletion_reports_pending_neo4j_cleanup(
    tmp_path,
    monkeypatch,
):
    database = tmp_path / "conversation-cleanup.db"
    conversation = create_conversation(database_path=database)
    failure = neo4j_store.Neo4jStoreError(
        "Neo4j unavailable.",
        code="NEO4J_UNAVAILABLE",
    )
    monkeypatch.setattr(neo4j_store, "is_configured", lambda: True)
    monkeypatch.setattr(
        neo4j_store,
        "delete_graphs",
        lambda _scope_ids: (_ for _ in ()).throw(failure),
    )
    monkeypatch.setattr(
        conversations_api,
        "DEFAULT_DATABASE",
        database,
    )
    monkeypatch.setattr(
        conversations_api,
        "ownership_id",
        lambda _user: None,
    )
    monkeypatch.setattr(
        conversations_api,
        "delete_conversation",
        lambda conversation_id, database_path, owner_id=None: (
            conversation_store.delete_conversation(
                conversation_id,
                database_path=database_path,
                owner_id=owner_id,
            )
        ),
    )
    response = Response()

    result = conversations_api.delete_conversation_endpoint(
        conversation["conversation_id"],
        AuthUser("owner-a", "a@example.test", "A"),
        response,
    )

    assert response.status_code == 202
    assert result["status"] == "accepted"
    assert result["cleanup_pending"] is True
    assert has_pending_graph_cleanup(
        database,
        group_id=conversation["conversation_id"],
    )
