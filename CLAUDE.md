# CLAUDE.md

Reference MCP server for the **2026-07-28 MCP spec** ("MCP 2.0" informally), built to run on **Databricks Apps** for a partner engineering team.

## Decisions (keep unless the owner changes them)
- Python, **FastMCP 4.2.x** pinned exactly (only Python option with both the Tasks and Skills extensions). Bare `mcp` SDK 2.x lacks Tasks.
- **Complement UC Skills, don't duplicate them.** Team-wide skills live in Unity Catalog (served by Databricks' Skills MCP server). This server only ships skills that document its own tools.
- This server demonstrates what Databricks doesn't ship: Tasks wrapping Databricks Jobs, MCP Apps UI, stateless scaling, and sign-in via Databricks' built-in CIMD OAuth apps (Claude Code, Codex, Cursor).
- Tasks: `app/job_tasks.py` implements SEP-2663 itself (FastMCP's Docket needs Redis). Task rows: `TASK_STORE=memory` (local default, keep it working), `sqlite`, or `lakebase` (default when PGHOST is set on Apps). Polls use the caller's token; never store user tokens.

## Layout
- `playground/` - step 1 grounding: `server.py` (one tool per feature) and `trace.py` (raw wire walkthrough).
- `app/` - the reference server for Databricks Apps: `server.py` (tools), `job_tasks.py` (Tasks extension), `task_store.py` (Lakebase/SQLite), `jobs_backend.py` (per-user Databricks Jobs, plus `JOBS_BACKEND=fake`), `skills/` (only skills for this server's own tools), `ui/` (MCP Apps HTML). `app.yaml` + `requirements.txt` are the Apps deploy files.
- `tests/` - spins up `app.server` with the fake backend and talks raw 2026-07-28 HTTP.

## Commands
- `uv sync` (creates .venv from pyproject.toml)
- `python playground/server.py` then `python playground/trace.py`
- `JOBS_BACKEND=fake python -m app.server` (local, no workspace) / `python -m pytest -q tests`

## Wire facts verified locally (FastMCP 4.2.7 / mcp 2.3.0)
- `_meta` keys: `io.modelcontextprotocol/protocolVersion`, `io.modelcontextprotocol/clientCapabilities`; results carry `io.modelcontextprotocol/serverInfo` and `resultType`.
- Header/body mismatch on `Mcp-Name` -> error `-32020`.
- `ctx.elicit()` raises on 2026-07-28 connections; return `mcp_types.InputRequiredResult` and read `ctx.input_responses` instead.
- A `task=True` tool returns a task handle only if the client declares `io.modelcontextprotocol/tasks`; otherwise it runs synchronously.
- Use `fastmcp.skills.provider.SkillsDirectoryProvider` (SEP-2640). The one under `fastmcp.server.providers.skills` is deprecated and does NOT register `skills/list`.
- Legacy `initialize` (2025-11-25) still works on the same endpoint and gets an `mcp-session-id`.
- Background tasks capture the caller's HTTP headers (so `x-forwarded-access-token` works inside the worker). Set `FASTMCP_TASKS_ENCRYPTION_KEY` whenever the Docket backend is not memory://, since the snapshot holds the user's token.
- FastMCP Tasks run on Docket, which needs memory:// or Redis/Valkey. Lakebase (Postgres) cannot back it directly.
- MRTR `inputResponses` can be sent unprompted by any client: treat confirmations as UX, never as authorization.
