# CLAUDE.md

Reference MCP server for the **2026-07-28 MCP spec** ("MCP 2.0" informally), built to run on **Databricks Apps** for a partner engineering team.

## Decisions (keep unless the owner changes them)
- Python, **FastMCP 4.2.x** pinned exactly (only Python option with both the Tasks and Skills extensions). Bare `mcp` SDK 2.x lacks Tasks.
- **Complement UC Skills, don't duplicate them.** Team-wide skills live in Unity Catalog (served by Databricks' Skills MCP server). This server only ships skills that document its own tools.
- This server demonstrates what Databricks doesn't ship: Tasks wrapping Databricks Jobs, MCP Apps UI, stateless scaling, and sign-in via Databricks' built-in CIMD OAuth apps (Claude Code, Codex, Cursor).
- Tasks need a durable store on Apps (multiple replicas, restarts). In-memory is local-only.

## Layout
- `playground/` - step 1 grounding: `server.py` (one tool per feature) and `trace.py` (raw wire walkthrough).
- `app/` - (step 2) the reference server deployed to Databricks Apps.

## Commands
- `uv venv && uv pip install -e .` (or `pip install -e .`)
- `python playground/server.py` then `python playground/trace.py`

## Wire facts verified locally (FastMCP 4.2.7 / mcp 2.3.0)
- `_meta` keys: `io.modelcontextprotocol/protocolVersion`, `io.modelcontextprotocol/clientCapabilities`; results carry `io.modelcontextprotocol/serverInfo` and `resultType`.
- Header/body mismatch on `Mcp-Name` -> error `-32020`.
- `ctx.elicit()` raises on 2026-07-28 connections; return `mcp_types.InputRequiredResult` and read `ctx.input_responses` instead.
- A `task=True` tool returns a task handle only if the client declares `io.modelcontextprotocol/tasks`; otherwise it runs synchronously.
- Use `fastmcp.skills.provider.SkillsDirectoryProvider` (SEP-2640). The one under `fastmcp.server.providers.skills` is deprecated and does NOT register `skills/list`.
- Legacy `initialize` (2025-11-25) still works on the same endpoint and gets an `mcp-session-id`.
