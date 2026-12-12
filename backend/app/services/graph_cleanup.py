"""Durable retry queue for external graph-projection cleanup."""

from __future__ import annotations

import logging
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable

logger = logging.getLogger(__name__)
_CLEANUP_OPERATIONS = {"delete_graphs", "delete_dataset_graph"}


def ensure_graph_cleanup_table(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS graph_cleanup_jobs (
            job_id TEXT PRIMARY KEY,
            operation TEXT NOT NULL,
            scope_id TEXT NOT NULL,
            group_id TEXT NOT NULL,
            created_at TEXT NOT NULL,
            next_attempt_at TEXT NOT NULL,
            attempt_count INTEGER NOT NULL DEFAULT 0,
            last_error_code TEXT,
            UNIQUE (operation, scope_id, group_id)
        )
        """
    )
    connection.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_graph_cleanup_jobs_due
        ON graph_cleanup_jobs(next_attempt_at, created_at)
        """
    )
    connection.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_graph_cleanup_jobs_group
        ON graph_cleanup_jobs(group_id)
        """
    )


def enqueue_graph_cleanup(
    connection: sqlite3.Connection,
    operation: str,
    scope_ids: Iterable[str],
    *,
    group_id: str,
) -> None:
    if operation not in _CLEANUP_OPERATIONS:
        raise ValueError("Graph cleanup operation is invalid.")
    if not isinstance(group_id, str) or not group_id.strip():
        raise ValueError("Graph cleanup group ID must not be empty.")
    normalized_scope_ids = list(
        dict.fromkeys(
            scope_id.strip()
            for scope_id in scope_ids
            if isinstance(scope_id, str) and scope_id.strip()
        )
    )
    if not normalized_scope_ids:
        return

    ensure_graph_cleanup_table(connection)
    timestamp = _utc_timestamp()
    connection.executemany(
        """
        INSERT OR IGNORE INTO graph_cleanup_jobs (
            job_id, operation, scope_id, group_id, created_at,
            next_attempt_at
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        [
            (
                uuid.uuid4().hex,
                operation,
                scope_id,
                group_id,
                timestamp,
                timestamp,
            )
            for scope_id in normalized_scope_ids
        ],
    )


def has_pending_graph_cleanup(
    database_path: str | Path,
    *,
    group_id: str,
) -> bool:
    database = Path(database_path)
    if not database.is_file():
        return False
    with sqlite3.connect(database, timeout=5) as connection:
        exists = connection.execute(
            """
            SELECT 1 FROM sqlite_master
            WHERE type = 'table' AND name = 'graph_cleanup_jobs'
            """
        ).fetchone()
        if exists is None:
            return False
        return connection.execute(
            "SELECT 1 FROM graph_cleanup_jobs WHERE group_id = ? LIMIT 1",
            (group_id,),
        ).fetchone() is not None


def process_graph_cleanup_jobs(
    database_path: str | Path,
    *,
    group_id: str | None = None,
    max_jobs: int = 50,
) -> int:
    if max_jobs < 1:
        raise ValueError("Graph cleanup batch size must be positive.")
    database = Path(database_path)
    if not database.is_file():
        return 0

    from backend.app.services import neo4j_store

    if not neo4j_store.is_configured():
        return 0

    now = datetime.now(timezone.utc).replace(microsecond=0)
    with sqlite3.connect(database, timeout=5) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout = 5000")
        exists = connection.execute(
            """
            SELECT 1 FROM sqlite_master
            WHERE type = 'table' AND name = 'graph_cleanup_jobs'
            """
        ).fetchone()
        if exists is None:
            return 0
        if group_id is None:
            rows = connection.execute(
                """
                SELECT job_id, operation, scope_id, group_id,
                       attempt_count
                FROM graph_cleanup_jobs
                WHERE next_attempt_at <= ?
                ORDER BY created_at, job_id
                LIMIT ?
                """,
                (now.isoformat(), max_jobs),
            ).fetchall()
        else:
            rows = connection.execute(
                """
                SELECT job_id, operation, scope_id, group_id,
                       attempt_count
                FROM graph_cleanup_jobs
                WHERE group_id = ? AND next_attempt_at <= ?
                ORDER BY created_at, job_id
                LIMIT ?
                """,
                (group_id, now.isoformat(), max_jobs),
            ).fetchall()

    processed = 0
    for row in rows:
        try:
            if row["operation"] == "delete_graphs":
                neo4j_store.delete_graphs([row["scope_id"]])
            elif row["operation"] == "delete_dataset_graph":
                neo4j_store.delete_dataset_graph(row["scope_id"])
            else:
                raise ValueError("Stored graph cleanup operation is invalid.")
        except neo4j_store.Neo4jStoreError as exc:
            attempt_count = int(row["attempt_count"]) + 1
            delay_seconds = min(
                30 * (2 ** min(attempt_count - 1, 7)),
                60 * 60,
            )
            next_attempt = (
                now + timedelta(seconds=delay_seconds)
            ).isoformat()
            with sqlite3.connect(database, timeout=5) as connection:
                connection.execute(
                    """
                    UPDATE graph_cleanup_jobs
                    SET attempt_count = ?,
                        next_attempt_at = ?,
                        last_error_code = ?
                    WHERE job_id = ?
                    """,
                    (
                        attempt_count,
                        next_attempt,
                        exc.code or "NEO4J_CLEANUP_FAILED",
                        row["job_id"],
                    ),
                )
            logger.warning(
                "External graph cleanup remains pending "
                "(operation=%s, code=%s).",
                row["operation"],
                exc.code,
            )
            continue

        with sqlite3.connect(database, timeout=5) as connection:
            connection.execute(
                "DELETE FROM graph_cleanup_jobs WHERE job_id = ?",
                (row["job_id"],),
            )
        processed += 1

    return processed


def _utc_timestamp() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()
