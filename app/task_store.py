"""Where task handles live: memory (local default), SQLite, or Lakebase on Databricks Apps.

A row only maps task_id -> (owner, job_id, run_id). The work itself is the
Databricks Job run, which Databricks persists, so the store stays tiny and any
replica can answer tasks/get after a restart.
"""

from __future__ import annotations

import os
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol

DDL = """CREATE TABLE IF NOT EXISTS mcp_job_tasks (
  task_id TEXT PRIMARY KEY,
  owner TEXT NOT NULL,
  job_id BIGINT NOT NULL,
  run_id BIGINT NOT NULL,
  created_at TEXT NOT NULL
)"""


@dataclass
class TaskRow:
    task_id: str
    owner: str
    job_id: int
    run_id: int
    created_at: str


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class TaskStore(Protocol):
    def put(self, row: TaskRow) -> None: ...
    def get(self, task_id: str, owner: str) -> TaskRow | None: ...


class MemoryTaskStore:
    """Local default: no setup, gone when the process exits."""

    def __init__(self) -> None:
        self._rows: dict[str, TaskRow] = {}

    def put(self, row: TaskRow) -> None:
        self._rows[row.task_id] = row

    def get(self, task_id: str, owner: str) -> TaskRow | None:
        row = self._rows.get(task_id)
        return row if row and row.owner == owner else None


class SqliteTaskStore:
    def __init__(self, path: str) -> None:
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock:
            self._conn.execute(DDL)
            self._conn.commit()

    def put(self, row: TaskRow) -> None:
        with self._lock:
            self._conn.execute("INSERT INTO mcp_job_tasks VALUES (?,?,?,?,?)",
                               (row.task_id, row.owner, row.job_id, row.run_id, row.created_at))
            self._conn.commit()

    def get(self, task_id: str, owner: str) -> TaskRow | None:
        with self._lock:
            r = self._conn.execute(
                "SELECT task_id, owner, job_id, run_id, created_at FROM mcp_job_tasks "
                "WHERE task_id=? AND owner=?", (task_id, owner)).fetchone()
        return TaskRow(*r) if r else None


class LakebaseTaskStore:
    """Postgres store for a Lakebase database attached to the App as a resource.

    Databricks Apps injects PGHOST/PGPORT/PGDATABASE/PGUSER/PGSSLMODE; the password
    is a short-lived OAuth token for the app's service principal, minted per connection.
    """

    def __init__(self) -> None:
        import psycopg
        from databricks.sdk import WorkspaceClient

        self._psycopg = psycopg
        self._w = WorkspaceClient()  # the app's own service principal
        with self._connect() as conn:
            conn.execute(DDL)

    def _connect(self):
        token = self._w.config.oauth_token().access_token
        return self._psycopg.connect(
            host=os.environ["PGHOST"], port=os.environ.get("PGPORT", "5432"),
            dbname=os.environ["PGDATABASE"], user=os.environ["PGUSER"],
            password=token, sslmode=os.environ.get("PGSSLMODE", "require"), autocommit=True)

    def put(self, row: TaskRow) -> None:
        with self._connect() as conn:
            conn.execute("INSERT INTO mcp_job_tasks VALUES (%s,%s,%s,%s,%s)",
                         (row.task_id, row.owner, row.job_id, row.run_id, row.created_at))

    def get(self, task_id: str, owner: str) -> TaskRow | None:
        with self._connect() as conn:
            r = conn.execute(
                "SELECT task_id, owner, job_id, run_id, created_at FROM mcp_job_tasks "
                "WHERE task_id=%s AND owner=%s", (task_id, owner)).fetchone()
        return TaskRow(*r) if r else None


def make_store() -> TaskStore:
    """TASK_STORE = memory | sqlite | lakebase. Default: lakebase when Apps has
    attached a database (PGHOST set), otherwise memory for local testing."""
    kind = os.environ.get("TASK_STORE", "lakebase" if os.environ.get("PGHOST") else "memory")
    if kind == "lakebase":
        return LakebaseTaskStore()
    if kind == "sqlite":
        return SqliteTaskStore(os.environ.get("TASK_STORE_PATH", "tasks.db"))
    return MemoryTaskStore()
