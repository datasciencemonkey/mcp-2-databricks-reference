"""Partner-engineering MCP server for Databricks Apps (MCP spec 2026-07-28).

What it shows that UC Skills alone does not:
  * Tasks: `run_job` starts a Databricks Job and returns a task handle stored in
    Lakebase; the agent polls, and handles survive restarts and replicas.
  * MRTR: `cancel_job_run` asks the user to confirm with input_required (no held stream).
  * MCP Apps: `show_job_run` renders a live status card in hosts that support UI.
  * Skills: ships one skill that documents these tools. Team-wide skills live in UC.
  * Stateless: no session state, so Apps restarts and replicas don't drop clients.
Every Databricks call runs as the signed-in user (x-forwarded-access-token).
"""

from __future__ import annotations

import asyncio
import os
from dataclasses import asdict
from pathlib import Path

import mcp_types
from fastmcp import Context, FastMCP
from fastmcp.apps import UI_MIME_TYPE, AppConfig
from fastmcp.server.dependencies import get_http_headers
from fastmcp.skills.provider import SkillsDirectoryProvider
from starlette.requests import Request
from starlette.responses import JSONResponse

from app.job_tasks import JobTasksExtension
from app.jobs_backend import jobs_for
from app.task_store import make_store

HERE = Path(__file__).parent
POLL_SECONDS = float(os.environ.get("JOB_POLL_SECONDS", "5"))
UI_URI = "ui://partner-eng/job-run.html"

mcp = FastMCP(
    "partner-eng",
    instructions=(
        "Partner engineering tools for Databricks Jobs. Read the skill "
        "skill://databricks-jobs/SKILL.md before starting or cancelling runs. "
        "Team playbooks (POC sizing, demos, partner setup) are served separately "
        "by the Unity Catalog Skills server."
    ),
)


def _user_token() -> str | None:
    """The signed-in user's token, forwarded by Databricks Apps. None when local."""
    return get_http_headers(include={"x-forwarded-access-token"}).get("x-forwarded-access-token")


def _jobs():
    return jobs_for(_user_token())


@mcp.tool(annotations={"readOnlyHint": True})
def list_jobs(name_contains: str | None = None, limit: int = 20) -> list[dict]:
    """List Databricks Jobs the user can see, optionally filtered by name."""
    return [asdict(j) for j in _jobs().list_jobs(name_contains, limit)]


@mcp.tool
async def run_job(
    job_id: int,
    job_parameters: dict[str, str] | None = None,
    idempotency_token: str | None = None,
    ctx: Context | None = None,
) -> dict:
    """Start a Databricks Job and wait for it to finish.

    Clients that declare the Tasks extension get a task handle straight away
    (see app/job_tasks.py); other clients wait here for the run to finish. Pass an
    idempotency_token so a retried call reuses the same run.
    """
    jobs = _jobs()
    run_id = await asyncio.to_thread(jobs.run_now, job_id, job_parameters, idempotency_token)
    step = 0
    while True:
        status = await asyncio.to_thread(jobs.get_run, run_id)
        if status.done:
            return asdict(status)
        step += 1
        if ctx:
            await ctx.report_progress(step, None, f"run {run_id}: {status.state}")
        await asyncio.sleep(POLL_SECONDS)


@mcp.tool(annotations={"readOnlyHint": True})
def get_job_run(run_id: int) -> dict:
    """Current status of a Job run. Databricks is the source of truth, so this
    works even if the server restarted while the run was in flight."""
    return asdict(_jobs().get_run(run_id))


@mcp.tool(annotations={"destructiveHint": True})
def cancel_job_run(run_id: int, ctx: Context) -> dict | mcp_types.InputRequiredResult:
    """Cancel a Job run after the user confirms."""
    answers = ctx.input_responses
    if not answers or "confirm" not in answers:
        status = _jobs().get_run(run_id)
        return mcp_types.InputRequiredResult(input_requests={
            "confirm": mcp_types.ElicitRequest(params=mcp_types.ElicitRequestFormParams(
                message=f"Cancel run {run_id} (currently {status.state})?",
                requested_schema={"type": "object",
                                  "properties": {"cancel": {"type": "boolean", "title": "Cancel the run"}},
                                  "required": ["cancel"]},
            ))
        })
    reply = answers["confirm"]
    if getattr(reply, "action", None) == "accept" and (reply.content or {}).get("cancel"):
        _jobs().cancel_run(run_id)
        return {"run_id": run_id, "cancelled": True}
    return {"run_id": run_id, "cancelled": False}


@mcp.tool(app=AppConfig(resource_uri=UI_URI), annotations={"readOnlyHint": True})
def show_job_run(run_id: int) -> dict:
    """Show a live status card for a Job run (MCP Apps hosts render it as UI)."""
    return asdict(_jobs().get_run(run_id))


@mcp.resource(UI_URI, mime_type=UI_MIME_TYPE)
def job_run_ui() -> str:
    return (HERE / "ui" / "job_run.html").read_text()


@mcp.custom_route("/health", methods=["GET"])
async def health(_: Request) -> JSONResponse:
    return JSONResponse({"ok": True, "spec": "2026-07-28"})


mcp.add_provider(SkillsDirectoryProvider(HERE / "skills"))
# Tasks extension: Lakebase on Apps, memory locally (TASK_STORE overrides). See app/job_tasks.py.
mcp.add_extension(JobTasksExtension(make_store()))


def main() -> None:
    port = int(os.environ.get("DATABRICKS_APP_PORT", os.environ.get("PORT", "8000")))
    host = "0.0.0.0" if "DATABRICKS_APP_PORT" in os.environ else "127.0.0.1"
    mcp.run(transport="http", host=host, port=port, path="/mcp")


if __name__ == "__main__":
    main()
