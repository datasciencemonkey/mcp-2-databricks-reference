# mcp-2-databricks-reference

A reference MCP server for the 2026-07-28 MCP specification, built to run on Databricks Apps.

## Step 1: see the new protocol on the wire

```bash
uv sync && . .venv/bin/activate
python playground/server.py          # terminal 1: http://127.0.0.1:8000/mcp
python playground/trace.py           # terminal 2: walks every feature with raw HTTP
```

`trace.py` uses only the standard library, so each header and JSON body is printed as sent:

| Scene | What it shows |
| --- | --- |
| 1 | `server/discover` replaces the `initialize` handshake |
| 2 | A stateless `tools/call`: version and capabilities in `_meta`, no session ID |
| 3 | `Mcp-Name` header that disagrees with the body is rejected (`-32020`) |
| 4 | MRTR: `input_required`, then a retry carrying `inputResponses` |
| 5 | Tasks: a task handle, then `tasks/get` polling to `completed` |
| 5b | The same tool from a client without the Tasks extension runs synchronously |
| 6 | Skills over MCP: `skills/list` with SHA-256 digests, then `resources/read` |

Point any MCP client at the server too, e.g. `claude mcp add --transport http playground http://127.0.0.1:8000/mcp`.

## Step 2: the partner-engineering server (`app/`)

Tools, each showing one 2026-07-28 feature on top of Databricks Jobs:

| Tool | Feature it shows |
| --- | --- |
| `list_jobs` | Plain stateless call, running as the signed-in user |
| `run_job` | **Tasks**: returns a task handle stored in Lakebase for clients that support it, synchronous otherwise. `idempotency_token` makes retries safe |
| `get_job_run` | Recovery: Databricks is the source of truth if the server restarts mid-run |
| `cancel_job_run` | **MRTR**: asks the user to confirm with `input_required` |
| `show_job_run` | **MCP Apps**: a status card UI (`ui://partner-eng/job-run.html`) |

It also serves one skill (`databricks-jobs`) that documents these tools. Team-wide playbooks belong in Unity Catalog Skills, not here.

```bash
JOBS_BACKEND=fake python -m app.server   # no workspace needed
python -m pytest -q tests                # 15 end-to-end tests over raw HTTP, incl. a restart
python -m app.server                     # real Jobs via your default Databricks auth
```

On Databricks Apps every call uses the user's forwarded token (`x-forwarded-access-token`).

### Why a custom Tasks implementation

FastMCP's built-in Tasks queue work on Docket, which supports only `memory://` or Redis. Here the long-running work is a Databricks Job, which Databricks already runs and persists. So `app/job_tasks.py` implements the Tasks wire protocol directly: a task is a row in Lakebase mapping `task_id -> (owner, run_id)`, and `tasks/get` asks Databricks for the run's state using the caller's own token. No user tokens are stored, any replica can answer, and handles survive redeploys (`tests/test_restart.py`). Pick the store with `TASK_STORE`: `memory` (local default, nothing to set up), `sqlite` (survives local restarts), or `lakebase` (default on Apps when a database is attached).
