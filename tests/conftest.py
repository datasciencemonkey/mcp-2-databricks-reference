import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
VERSION = "2026-07-28"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Wire:
    """Minimal stateless 2026-07-28 client: one POST per request, no session."""

    def __init__(self, base: str):
        self.base, self.url, self._id = base, base + "/mcp", 0

    def call(self, method, params=None, *, name=None, caps=None, header_name=None):
        self._id += 1
        params = dict(params or {})
        params["_meta"] = {"io.modelcontextprotocol/protocolVersion": VERSION,
                           "io.modelcontextprotocol/clientCapabilities": caps or {}}
        headers = {"Content-Type": "application/json",
                   "Accept": "application/json, text/event-stream",
                   "MCP-Protocol-Version": VERSION, "Mcp-Method": method}
        if name or header_name:
            headers["Mcp-Name"] = header_name or name
        body = json.dumps({"jsonrpc": "2.0", "id": self._id, "method": method, "params": params})
        req = urllib.request.Request(self.url, body.encode(), headers, method="POST")
        try:
            with urllib.request.urlopen(req) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            return json.loads(e.read())

    def tool(self, name, args=None, caps=None, **extra):
        return self.call("tools/call", {"name": name, "arguments": args or {}, **extra},
                         name=name, caps=caps)


def start_server(extra_env=None):
    port = _free_port()
    env = {**os.environ, "JOBS_BACKEND": "fake", "FAKE_JOB_SECONDS": "2",
           "JOB_POLL_SECONDS": "0.5", "PORT": str(port), "TASK_STORE": "sqlite",
           **(extra_env or {})}
    proc = subprocess.Popen([sys.executable, "-m", "app.server"], cwd=ROOT, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}"
    for _ in range(60):
        try:
            urllib.request.urlopen(base + "/health")
            break
        except Exception:
            time.sleep(0.25)
    else:
        proc.kill()
        raise RuntimeError("server did not start")
    return proc, Wire(base)


def stop_server(proc):
    proc.terminate()
    proc.wait(5)


@pytest.fixture(scope="session")
def wire(tmp_path_factory):
    d = tmp_path_factory.mktemp("srv")
    proc, w = start_server({"TASK_STORE_PATH": str(d / "tasks.db")})
    yield w
    stop_server(proc)
