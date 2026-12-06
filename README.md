# mcp-databricks-reference

A reference MCP server for the 2026-07-28 MCP specification, built to run on Databricks Apps.

## Step 1: see the new protocol on the wire

```bash
uv venv && . .venv/bin/activate && uv pip install -e .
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
