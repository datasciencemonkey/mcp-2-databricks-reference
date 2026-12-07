"""A small, Databricks-native implementation of the MCP Tasks extension (SEP-2663).

Why not FastMCP's built-in Tasks? It queues work on Docket, which supports only
memory:// or Redis. Here the long-running work is a Databricks Job run, which
Databricks already runs and persists, so a task is just a handle to that run:

  tools/call run_job   -> start the run, store task_id -> run_id, return the task
  tasks/get            -> look up run_id, ask Databricks for its state (as the caller)
  tasks/cancel         -> cancel the run
  tasks/update         -> not used (runs never ask for input)

No user token is stored: every poll uses the caller's own forwarded token.
"""

from __future__ import annotations

import asyncio
import secrets
from collections.abc import Sequence
from dataclasses import asdict
from typing import Any

from fastmcp.server.dependencies import get_http_headers
from fastmcp.server.extensions import MethodBinding, ServerExtension, read_client_extension_settings
from fastmcp.utilities.tasks import TASKS_EXTENSION_ID
from fastmcp_tasks.models import (
    MISSING_REQUIRED_CLIENT_CAPABILITY,
    CancelTaskParams,
    CancelTaskResult,
    CreateTaskResult,
    GetTaskParams,
    GetTaskResult,
    UpdateTaskParams,
)
from mcp.shared.exceptions import MCPError
from mcp_types import INVALID_PARAMS
from mcp_types.version import MODERN_PROTOCOL_VERSIONS

from app.jobs_backend import RunStatus, jobs_for
from app.task_store import TaskRow, TaskStore, now_iso

TASK_TOOLS = {"run_job"}
TTL_MS = 7 * 24 * 3600 * 1000  # keep handles a week; Databricks keeps the run itself
POLL_MS = 10_000
_VERSIONS = frozenset(MODERN_PROTOCOL_VERSIONS)


def _caller() -> tuple[str, str | None]:
    """(owner, token) for the current request. Apps forwards both headers."""
    h = get_http_headers(include={"x-forwarded-access-token", "x-forwarded-email"})
    return h.get("x-forwarded-email", "local"), h.get("x-forwarded-access-token")


def _tool_result(status: RunStatus) -> dict[str, Any]:
    data = asdict(status)
    failed = status.result not in (None, "SUCCESS")
    text = f"Run {status.run_id} finished: {status.result or status.state}. {status.url or ''}".strip()
    return {"content": [{"type": "text", "text": text}], "structuredContent": data,
            "isError": failed, "resultType": "complete"}


class JobTasksExtension(ServerExtension):
    identifier = TASKS_EXTENSION_ID

    def __init__(self, store: TaskStore) -> None:
        self.store = store

    def methods(self) -> Sequence[MethodBinding]:
        return [
            MethodBinding("tasks/get", GetTaskParams, self._get, _VERSIONS),
            MethodBinding("tasks/cancel", CancelTaskParams, self._cancel, _VERSIONS),
            MethodBinding("tasks/update", UpdateTaskParams, self._update, _VERSIONS),
        ]

    async def intercept_tool_call(self, params, context, call_next):
        rc = context.request_context
        opted_in = (params.name in TASK_TOOLS and rc is not None
                    and rc.protocol_version in MODERN_PROTOCOL_VERSIONS
                    and context.client_extension_settings(TASKS_EXTENSION_ID) is not None)
        if not opted_in:
            return await call_next()  # no Tasks support: run_job runs synchronously
        args = params.arguments or {}
        owner, token = _caller()
        jobs = jobs_for(token)
        run_id = await asyncio.to_thread(jobs.run_now, int(args["job_id"]),
                                         args.get("job_parameters"), args.get("idempotency_token"))
        row = TaskRow(secrets.token_urlsafe(24), owner, int(args["job_id"]), run_id, now_iso())
        await asyncio.to_thread(self.store.put, row)  # durable before we return the id (spec MUST)
        return CreateTaskResult(task_id=row.task_id, status="working", created_at=row.created_at,
                                last_updated_at=row.created_at, ttl_ms=TTL_MS,
                                status_message=f"Databricks run {run_id} started",
                                poll_interval_ms=POLL_MS)

    def _require_capability(self, ctx) -> None:
        if read_client_extension_settings(ctx, TASKS_EXTENSION_ID) is None:
            raise MCPError(code=MISSING_REQUIRED_CLIENT_CAPABILITY,
                           message="Declare the tasks extension to use tasks/* methods.")

    async def _row(self, task_id: str) -> tuple[TaskRow, str | None]:
        owner, token = _caller()
        row = await asyncio.to_thread(self.store.get, task_id, owner)
        if row is None:  # unknown, or owned by someone else: same answer either way
            raise MCPError(code=INVALID_PARAMS, message=f"Unknown task {task_id}")
        return row, token

    async def _get(self, ctx, params: GetTaskParams) -> GetTaskResult:
        self._require_capability(ctx)
        row, token = await self._row(params.task_id)
        status = await asyncio.to_thread(jobs_for(token).get_run, row.run_id)
        base = dict(task_id=row.task_id, created_at=row.created_at, last_updated_at=now_iso(),
                    ttl_ms=TTL_MS, poll_interval_ms=POLL_MS,
                    status_message=f"Databricks run {row.run_id}: {status.result or status.state}")
        if not status.done:
            return GetTaskResult(status="working", **base)
        if status.result == "CANCELED":
            return GetTaskResult(status="cancelled", **base)
        return GetTaskResult(status="completed", result=_tool_result(status), **base)

    async def _cancel(self, ctx, params: CancelTaskParams) -> CancelTaskResult:
        self._require_capability(ctx)
        row, token = await self._row(params.task_id)
        await asyncio.to_thread(jobs_for(token).cancel_run, row.run_id)
        return CancelTaskResult()

    async def _update(self, ctx, params: UpdateTaskParams):
        self._require_capability(ctx)
        await self._row(params.task_id)
        raise MCPError(code=INVALID_PARAMS, message="Job tasks never wait for input.")
