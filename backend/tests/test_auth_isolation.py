import sqlite3

import pytest

from fastapi import HTTPException, Response

from backend.app.services.auth_store import (
    AuthError,
    AuthUser,
    authenticate_user,
    create_session,
    get_session_user,
    register_user,
    revoke_session,
)
from backend.app.services.dataset_reader import (
    DatasetNotFoundError,
    get_dataset_details,
    list_datasets,
)
from backend.app.services.dataset_store import (
    delete_spreadsheet,
    store_spreadsheet,
)
from backend.app.services.conversation_store import (
    create_conversation,
    get_conversation,
    list_conversations,
)


def test_password_session_and_conversation_owner_isolation(tmp_path):
    database = tmp_path / "auth.db"

    try:
        register_user(
            "owner@example.com",
            "short",
            "Owner",
            database_path=database,
        )
    except AuthError as exc:
        assert exc.code == "WEAK_PASSWORD"
    else:
        raise AssertionError("Weak password was accepted")

    owner = register_user(
        "owner@example.com",
        "StrongPassword123!",
        "Owner",
        database_path=database,
    )
    token, _ = create_session(owner, database_path=database)
    assert get_session_user(token, database_path=database) == owner

    revoke_session(token, database_path=database)
    assert get_session_user(token, database_path=database) is None

    logged_in = authenticate_user(
        "OWNER@example.com",
        "StrongPassword123!",
        database_path=database,
    )
    assert logged_in.user_id == owner.user_id

    first = create_conversation(
        title="Owner chat",
        database_path=database,
        owner_id=owner.user_id,
    )
    second_owner = register_user(
        "other@example.com",
        "AnotherPassword123!",
        "Other",
        database_path=database,
    )
    assert [
        item["conversation_id"]
        for item in list_conversations(
            database_path=database,
            owner_id=second_owner.user_id,
        )
    ] == []
    try:
        get_conversation(
            first["conversation_id"],
            database_path=database,
            owner_id=second_owner.user_id,
        )
    except Exception:
        pass
    else:
        raise AssertionError("A conversation was readable by another user")


def test_dataset_owner_isolation(tmp_path):
    source = tmp_path / "owner.csv"
    source.write_text("name,value\nalpha,1\n", encoding="utf-8")
    database = tmp_path / "owner-datasets.db"

    stored = store_spreadsheet(
        source,
        "owner.csv",
        database,
        owner_id="owner-a",
    )
    assert [
        item["dataset_id"]
        for item in list_datasets(database_path=database, owner_id="owner-a")
    ] == [stored["dataset_id"]]
    assert list_datasets(database_path=database, owner_id="owner-b") == []

    try:
        get_dataset_details(
            stored["dataset_id"],
            database_path=database,
            owner_id="owner-b",
        )
    except Exception:
        pass
    else:
        raise AssertionError("A dataset was readable by another user")


def test_auth_attempt_rate_limit_is_persistent(tmp_path):
    from backend.app.services.auth_store import consume_auth_rate_limit

    database = tmp_path / "auth-rate.db"
    key = "127.0.0.1:test@example.invalid"
    first = consume_auth_rate_limit(
        "login",
        key,
        limit=2,
        window_seconds=900,
        database_path=database,
    )
    second = consume_auth_rate_limit(
        "login",
        key,
        limit=2,
        window_seconds=900,
        database_path=database,
    )
    third = consume_auth_rate_limit(
        "login",
        key,
        limit=2,
        window_seconds=900,
        database_path=database,
    )

    assert first.allowed is True
    assert second.allowed is True
    assert second.remaining == 0
    assert third.allowed is False
    assert third.retry_after_seconds >= 1


def test_cross_origin_state_change_is_rejected(monkeypatch):
    monkeypatch.setenv("AUTH_ENABLED", "true")
    monkeypatch.setenv(
        "CORS_ALLOW_ORIGINS",
        "https://app.example.com",
    )
    from fastapi.testclient import TestClient
    from backend.app.main import app

    client = TestClient(app)
    response = client.post(
        "/auth/logout",
        headers={
            "Origin": "https://evil.example.com",
            "X-Requested-With": "XMLHttpRequest",
        },
    )
    assert response.status_code == 403


@pytest.mark.parametrize("auth_enabled", ["true", "false"])
def test_dotenv_disable_does_not_bypass_production_auth(
    monkeypatch,
    auth_enabled,
):
    from fastapi.testclient import TestClient

    from backend.app.main import app

    monkeypatch.setenv("AUTH_ENABLED", auth_enabled)
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    monkeypatch.delenv("GRAPHSHEET_TEST_MODE", raising=False)

    with TestClient(app) as client:
        response = client.get("/auth/me")

    assert response.status_code == 401


def _create_legacy_dataset(database, dataset_id):
    table_name = f"dataset_{dataset_id}"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """
            CREATE TABLE datasets (
                dataset_id TEXT PRIMARY KEY,
                original_filename TEXT NOT NULL,
                table_name TEXT NOT NULL,
                row_count INTEGER NOT NULL,
                column_count INTEGER NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            f'CREATE TABLE "{table_name}" (name TEXT, value INTEGER)'
        )
        connection.execute(
            f'INSERT INTO "{table_name}" VALUES (?, ?)',
            ("private", 42),
        )
        connection.execute(
            """
            INSERT INTO datasets (
                dataset_id, original_filename, table_name,
                row_count, column_count, created_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                dataset_id,
                "legacy.csv",
                table_name,
                1,
                2,
                "2024-01-01T00:00:00+00:00",
            ),
        )


def _enable_authenticated_route_scope(monkeypatch):
    from backend.app.api import auth as auth_api

    monkeypatch.setenv("AUTH_ENABLED", "true")
    monkeypatch.setattr(auth_api, "_test_mode", lambda: False)


def test_legacy_dataset_stays_unowned_and_inaccessible(tmp_path, monkeypatch):
    from backend.app.api import datasets as datasets_api
    from backend.app.api import graph as graph_api
    from backend.app.api import relationships as relationships_api
    from backend.app.services import dataset_reader

    database = tmp_path / "legacy.db"
    dataset_id = "a" * 32
    _create_legacy_dataset(database, dataset_id)
    _enable_authenticated_route_scope(monkeypatch)

    owner = AuthUser("owner-a", "owner@example.com", "Owner")
    list_for_owner = lambda owner_id=None: dataset_reader.list_datasets(
        database_path=database,
        owner_id=owner_id,
    )
    details_for_owner = lambda requested_id, owner_id=None: (
        dataset_reader.get_dataset_details(
            requested_id,
            database_path=database,
            owner_id=owner_id,
        )
    )
    preview_for_owner = lambda requested_id, limit=10, owner_id=None: (
        dataset_reader.get_dataset_preview(
            requested_id,
            limit=limit,
            database_path=database,
            owner_id=owner_id,
        )
    )

    monkeypatch.setattr(datasets_api, "list_datasets", list_for_owner)
    monkeypatch.setattr(datasets_api, "get_dataset_details", details_for_owner)
    monkeypatch.setattr(datasets_api, "get_dataset_preview", preview_for_owner)
    monkeypatch.setattr(datasets_api, "DEFAULT_DATABASE", database)
    monkeypatch.setattr(
        datasets_api,
        "delete_spreadsheet",
        lambda requested_id, database_path=None, owner_id=None: delete_spreadsheet(
            requested_id,
            database_path=database,
            owner_id=owner_id,
        ),
    )
    monkeypatch.setattr(graph_api, "list_datasets", list_for_owner)
    monkeypatch.setattr(relationships_api, "list_datasets", list_for_owner)

    graph_scopes = []
    monkeypatch.setattr(
        graph_api,
        "build_graph_from_database",
        lambda *, dataset_ids: (
            graph_scopes.append(dataset_ids)
            or {"nodes": [], "edges": [], "status": "success"}
        ),
    )
    relationship_scopes = []
    monkeypatch.setattr(
        relationships_api,
        "infer_relationships",
        lambda *, dataset_ids: (
            relationship_scopes.append(dataset_ids)
            or {
                "dataset_count": len(dataset_ids),
                "relationship_count": 0,
                "relationships": [],
            }
        ),
    )

    def unexpected_retrieval(**kwargs):
        raise AssertionError(
            f"Retrieval ran for an unowned dataset: {tuple(kwargs)}"
        )

    monkeypatch.setattr(
        datasets_api,
        "retrieve_chunks",
        unexpected_retrieval,
    )

    assert datasets_api.get_all_datasets(owner)["datasets"] == []
    with pytest.raises(DatasetNotFoundError):
        dataset_reader.get_dataset_details(
            dataset_id,
            database_path=database,
            owner_id=owner.user_id,
        )
    with pytest.raises(DatasetNotFoundError):
        dataset_reader.get_dataset_preview(
            dataset_id,
            database_path=database,
            owner_id=owner.user_id,
        )
    with pytest.raises(HTTPException) as preview_error:
        datasets_api.get_dataset_rows(dataset_id, 10, owner)
    assert preview_error.value.status_code == 404
    with pytest.raises(HTTPException) as schema_error:
        datasets_api.get_dataset_schema(dataset_id, owner)
    assert schema_error.value.status_code == 404
    with pytest.raises(HTTPException) as search_error:
        datasets_api.search_dataset(dataset_id, "private", 5, owner)
    assert search_error.value.status_code == 404
    with pytest.raises(HTTPException) as ask_error:
        datasets_api.ask_dataset_question(
            dataset_id,
            datasets_api.AskRequest(query="private"),
            owner,
        )
    assert ask_error.value.status_code == 404
    with pytest.raises(HTTPException) as sql_error:
        datasets_api.ask_dataset_with_sql(
            dataset_id,
            datasets_api.AskSQLRequest(question="private"),
            owner,
        )
    assert sql_error.value.status_code == 404
    with pytest.raises(HTTPException) as delete_error:
        datasets_api.delete_dataset(dataset_id, owner, Response())
    assert delete_error.value.status_code == 404

    graph = graph_api.get_knowledge_graph(limit=500, user=owner)
    relationships = relationships_api.get_relationships(owner)
    assert graph["nodes"] == []
    assert graph_scopes == [[]]
    assert relationships["dataset_count"] == 0
    assert relationship_scopes == [[]]

    with sqlite3.connect(database) as connection:
        columns = {
            row[1]
            for row in connection.execute('PRAGMA table_info("datasets")')
        }
        assert "owner_id" not in columns
        assert connection.execute(
            "SELECT COUNT(*) FROM datasets WHERE dataset_id = ?",
            (dataset_id,),
        ).fetchone()[0] == 1
        assert connection.execute(
            f'SELECT value FROM "dataset_{dataset_id}"'
        ).fetchone()[0] == 42


def test_legacy_schema_migration_does_not_assign_old_datasets(
    tmp_path,
):
    database = tmp_path / "legacy-migration.db"
    legacy_id = "b" * 32
    _create_legacy_dataset(database, legacy_id)
    source = tmp_path / "new.csv"
    source.write_text("name,value\nnew,7\n", encoding="utf-8")

    new_dataset = store_spreadsheet(
        source,
        "new.csv",
        database,
        owner_id="owner-a",
    )

    assert [
        item["dataset_id"]
        for item in list_datasets(database_path=database, owner_id="owner-a")
    ] == [new_dataset["dataset_id"]]
    with pytest.raises(DatasetNotFoundError):
        get_dataset_details(
            legacy_id,
            database_path=database,
            owner_id="owner-a",
        )
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT owner_id FROM datasets WHERE dataset_id = ?",
            (legacy_id,),
        ).fetchone()[0] is None


def test_users_cannot_access_each_others_dataset_endpoints(
    tmp_path,
    monkeypatch,
):
    from backend.app.api import datasets as datasets_api
    from backend.app.api import graph as graph_api
    from backend.app.api import relationships as relationships_api
    from backend.app.services import dataset_reader

    database = tmp_path / "owners.db"
    source = tmp_path / "shared.csv"
    source.write_text("name,value\nshared,7\n", encoding="utf-8")
    owner_a = AuthUser("owner-a", "a@example.com", "A")
    owner_b = AuthUser("owner-b", "b@example.com", "B")
    dataset_a = store_spreadsheet(
        source,
        "shared.csv",
        database,
        owner_id=owner_a.user_id,
    )
    dataset_b = store_spreadsheet(
        source,
        "shared.csv",
        database,
        owner_id=owner_b.user_id,
    )
    duplicate_a = store_spreadsheet(
        source,
        "shared.csv",
        database,
        owner_id=owner_a.user_id,
    )
    assert dataset_a["dataset_id"] != dataset_b["dataset_id"]
    assert dataset_b["duplicate"] is False
    assert duplicate_a["duplicate"] is True
    assert duplicate_a["dataset_id"] == dataset_a["dataset_id"]

    _enable_authenticated_route_scope(monkeypatch)
    list_for_owner = lambda owner_id=None: dataset_reader.list_datasets(
        database_path=database,
        owner_id=owner_id,
    )
    details_for_owner = lambda requested_id, owner_id=None: (
        dataset_reader.get_dataset_details(
            requested_id,
            database_path=database,
            owner_id=owner_id,
        )
    )
    preview_for_owner = lambda requested_id, limit=10, owner_id=None: (
        dataset_reader.get_dataset_preview(
            requested_id,
            limit=limit,
            database_path=database,
            owner_id=owner_id,
        )
    )
    monkeypatch.setattr(datasets_api, "list_datasets", list_for_owner)
    monkeypatch.setattr(datasets_api, "get_dataset_details", details_for_owner)
    monkeypatch.setattr(datasets_api, "get_dataset_preview", preview_for_owner)
    monkeypatch.setattr(datasets_api, "DEFAULT_DATABASE", database)
    monkeypatch.setattr(
        datasets_api,
        "delete_spreadsheet",
        lambda requested_id, database_path=None, owner_id=None: delete_spreadsheet(
            requested_id,
            database_path=database,
            owner_id=owner_id,
        ),
    )
    monkeypatch.setattr(graph_api, "list_datasets", list_for_owner)
    monkeypatch.setattr(relationships_api, "list_datasets", list_for_owner)

    graph_scopes = []
    monkeypatch.setattr(
        graph_api,
        "build_graph_from_database",
        lambda *, dataset_ids: (
            graph_scopes.append(dataset_ids)
            or {"nodes": [], "edges": [], "status": "success"}
        ),
    )
    relationship_scopes = []
    monkeypatch.setattr(
        relationships_api,
        "infer_relationships",
        lambda *, dataset_ids: (
            relationship_scopes.append(dataset_ids)
            or {
                "dataset_count": len(dataset_ids),
                "relationship_count": 0,
                "relationships": [],
            }
        ),
    )
    monkeypatch.setattr(
        datasets_api,
        "retrieve_chunks",
        lambda **kwargs: [{"dataset_id": kwargs["dataset_id"]}],
    )

    assert [
        item["dataset_id"]
        for item in datasets_api.get_all_datasets(owner_a)["datasets"]
    ] == [dataset_a["dataset_id"]]
    assert [
        item["dataset_id"]
        for item in datasets_api.get_all_datasets(owner_b)["datasets"]
    ] == [dataset_b["dataset_id"]]

    for owner, foreign_dataset in (
        (owner_a, dataset_b),
        (owner_b, dataset_a),
    ):
        with pytest.raises(DatasetNotFoundError):
            dataset_reader.get_dataset_details(
                foreign_dataset["dataset_id"],
                database_path=database,
                owner_id=owner.user_id,
            )
        with pytest.raises(DatasetNotFoundError):
            dataset_reader.get_dataset_preview(
                foreign_dataset["dataset_id"],
                database_path=database,
                owner_id=owner.user_id,
            )
        assert not delete_spreadsheet(
            foreign_dataset["dataset_id"],
            database_path=database,
            owner_id=owner.user_id,
        )

    with pytest.raises(HTTPException) as preview_error:
        datasets_api.get_dataset_rows(dataset_a["dataset_id"], 10, owner_b)
    assert preview_error.value.status_code == 404
    with pytest.raises(HTTPException) as search_error:
        datasets_api.search_dataset(dataset_a["dataset_id"], "shared", 5, owner_b)
    assert search_error.value.status_code == 404
    with pytest.raises(HTTPException) as delete_error:
        datasets_api.delete_dataset(
            dataset_a["dataset_id"],
            owner_b,
            Response(),
        )
    assert delete_error.value.status_code == 404
    assert datasets_api.search_dataset(
        dataset_b["dataset_id"],
        "shared",
        5,
        owner_b,
    )["results"] == [{"dataset_id": dataset_b["dataset_id"]}]

    graph_api.get_knowledge_graph(limit=500, user=owner_b)
    relationships_api.get_relationships(owner_b)
    assert graph_scopes == [[dataset_b["dataset_id"]]]
    assert relationship_scopes == [[dataset_b["dataset_id"]]]
    assert get_dataset_details(
        dataset_a["dataset_id"],
        database_path=database,
        owner_id=owner_a.user_id,
    )["dataset_id"] == dataset_a["dataset_id"]


def test_conversation_graph_and_analysis_reject_foreign_selected_datasets(
    tmp_path,
    monkeypatch,
):
    from backend.app.api import conversations as conversations_api
    from backend.app.services import conversation_store, dataset_reader

    database = tmp_path / "conversation-owners.db"
    source = tmp_path / "private.csv"
    source.write_text("secret,value\nprivate,42\n", encoding="utf-8")
    owner_a = AuthUser("owner-a", "a@example.test", "A")
    owner_b = AuthUser("owner-b", "b@example.test", "B")
    dataset_a = store_spreadsheet(
        source,
        "private.csv",
        database,
        owner_id=owner_a.user_id,
    )
    dataset_b = store_spreadsheet(
        source,
        "private.csv",
        database,
        owner_id=owner_b.user_id,
    )
    conversation_a = create_conversation(
        owner_id=owner_a.user_id,
        selected_dataset_ids=[dataset_b["dataset_id"]],
        database_path=database,
    )
    conversation_b = create_conversation(
        owner_id=owner_b.user_id,
        selected_dataset_ids=[dataset_a["dataset_id"]],
        database_path=database,
    )

    monkeypatch.setattr(
        conversations_api,
        "ownership_id",
        lambda user: user.user_id,
    )
    monkeypatch.setattr(
        conversations_api,
        "get_conversation",
        lambda conversation_id, owner_id=None: conversation_store.get_conversation(
            conversation_id,
            database_path=database,
            owner_id=owner_id,
        ),
    )
    monkeypatch.setattr(
        conversations_api,
        "get_conversation_graph",
        lambda conversation_id: conversation_store.get_conversation_graph(
            conversation_id,
            database_path=database,
        ),
    )
    monkeypatch.setattr(
        conversations_api,
        "validate_dataset_ids",
        lambda dataset_ids: conversation_store.validate_dataset_ids(
            dataset_ids,
            database_path=database,
        ),
    )
    monkeypatch.setattr(
        conversations_api,
        "get_dataset_details",
        lambda dataset_id, owner_id=None: dataset_reader.get_dataset_details(
            dataset_id,
            database_path=database,
            owner_id=owner_id,
        ),
    )
    graph_calls = []
    monkeypatch.setattr(
        conversations_api,
        "build_graph_for_scope",
        lambda *args, **kwargs: graph_calls.append((args, kwargs)),
    )

    requests = (
        (conversation_a, owner_a),
        (conversation_b, owner_b),
    )
    for conversation, owner in requests:
        conversation_id = conversation["conversation_id"]
        handlers = (
            lambda: conversations_api.get_conversation_graph_endpoint(
                conversation_id,
                owner,
            ),
            lambda: conversations_api.ask_conversation_question(
                conversation_id,
                conversations_api.ChatQuestionRequest(
                    query="What is the private value?"
                ),
                owner,
            ),
            lambda: conversations_api.run_conversation_sql(
                conversation_id,
                conversations_api.ChatSQLRequest(
                    question="Read the private value."
                ),
                owner,
            ),
            lambda: conversations_api.get_conversation_sql_relationships(
                conversation_id,
                owner,
            ),
            lambda: conversations_api.approve_conversation_sql_relationship(
                conversation_id,
                "foreign-relationship",
                owner,
            ),
            lambda: conversations_api.run_conversation_sql_analysis(
                conversation_id,
                conversations_api.ChatSQLAnalysisRequest(
                    question="Analyze the private value."
                ),
                owner,
            ),
        )
        for handler in handlers:
            with pytest.raises(HTTPException) as error:
                handler()
            assert error.value.status_code == 404

    assert graph_calls == []
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM datasets"
        ).fetchone()[0] == 2
