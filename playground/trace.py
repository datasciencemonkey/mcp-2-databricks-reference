"""Walk the MCP 2026-07-28 protocol on the wire against playground/server.py.

Uses only the standard library, so every header and JSON body is visible.
Run the server first:  python playground/server.py
"""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request

URL = "http://127.0.0.1:8000/mcp"
VERSION = "2026-07-28"
TASKS = "io.modelcontextprotocol/tasks"
SKILLS = "io.modelcontextprotocol/skills"
_next_id = 0


def call(method: str, params: dict | None = None, *, name: str | None = None,
         caps: dict | None = None, header_name: str | None = None, quiet=False) -> dict:
    """One stateless JSON-RPC POST. No session: version and capabilities ride in _meta."""
    global _next_id
    _next_id += 1
    params = dict(params or {})
    params["_meta"] = {
        "io.modelcontextprotocol/protocolVersion": VERSION,
        "io.modelcontextprotocol/clientCapabilities": caps or {},
    }
    body = {"jsonrpc": "2.0", "id": _next_id, "method": method, "params": params}
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": VERSION,
        "Mcp-Method": method,  # routing header: gateways route without parsing the body
    }
    if name or header_name:
        headers["Mcp-Name"] = header_name or name
    if not quiet:
        print(f"\n--> POST /mcp  " + "  ".join(f"{k}: {v}" for k, v in headers.items()
                                               if k.startswith(("Mcp", "MCP"))))
        print("    " + json.dumps(body))
    req = urllib.request.Request(URL, json.dumps(body).encode(), headers, method="POST")
    try:
        with urllib.request.urlopen(req) as resp:
            data = json.loads(resp.read())
    except urllib.error.HTTPError as e:
        data = json.loads(e.read())
    if not quiet:
        print("<-- " + json.dumps(data.get("result", data.get("error")), indent=2)[:1200])
    return data


def scene(title: str) -> None:
    print("\n" + "=" * 78 + f"\n{title}\n" + "=" * 78)


def main() -> None:
    scene("1. server/discover - replaces the initialize handshake (optional for clients)")
    call("server/discover")

    scene("2. Stateless tools/call - no Mcp-Session-Id anywhere")
    call("tools/call", {"name": "add", "arguments": {"a": 2, "b": 3}}, name="add")

    scene("3. Routing header mismatch - server must reject (-32020)")
    call("tools/call", {"name": "add", "arguments": {"a": 1, "b": 1}}, header_name="drop_table")

    scene("4. MRTR round 1 - server returns input_required instead of pushing a request")
    form = {"elicitation": {"form": {}}}
    call("tools/call", {"name": "drop_table", "arguments": {"table": "main.sales"}},
         name="drop_table", caps=form)
    scene("4b. MRTR round 2 - client retries the same call with inputResponses")
    call("tools/call", {"name": "drop_table", "arguments": {"table": "main.sales"},
                        "inputResponses": {"confirm": {"action": "accept", "content": {"ok": True}}}},
         name="drop_table", caps=form)

    scene("5. Tasks - client declares the tasks extension, server returns a task handle")
    tcaps = {"extensions": {TASKS: {}}}
    task = call("tools/call", {"name": "run_job", "arguments": {"job_name": "nightly_etl", "seconds": 3}},
                name="run_job", caps=tcaps)["result"]
    print("\n    ...polling tasks/get (any replica could answer this)...")
    while True:
        res = call("tasks/get", {"taskId": task["taskId"]}, caps=tcaps, quiet=True)["result"]
        print(f"    status={res['status']}")
        if res["status"] in ("completed", "failed", "cancelled"):
            print("<-- " + json.dumps(res.get("result", res), indent=2)[:600])
            break
        time.sleep(1)

    scene("5b. Same tool, client WITHOUT the tasks extension - plain synchronous result")
    call("tools/call", {"name": "run_job", "arguments": {"job_name": "quick", "seconds": 1}}, name="run_job")

    scene("6. Skills over MCP - skills/list returns frontmatter + per-file digests")
    scaps = {"extensions": {SKILLS: {}}}
    skills = call("skills/list", caps=scaps)["result"]["skills"]
    scene("6b. Read the skill file as a resource")
    call("resources/read", {"uri": skills[0]["uri"]}, name=skills[0]["uri"], caps=scaps)


if __name__ == "__main__":
    try:
        main()
    except urllib.error.URLError:
        sys.exit("Server not running: start it with `python playground/server.py`")
