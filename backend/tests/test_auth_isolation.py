from backend.app.services.auth_store import (
    AuthError,
    authenticate_user,
    create_session,
    get_session_user,
    register_user,
    revoke_session,
)
from backend.app.services.dataset_reader import (
    get_dataset_details,
    list_datasets,
)
from backend.app.services.dataset_store import store_spreadsheet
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
