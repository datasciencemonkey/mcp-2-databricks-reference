"""The point of a durable task store: a task handle survives a server restart."""

import time

from conftest import start_server, stop_server

TASKS = {"extensions": {"io.modelcontextprotocol/tasks": {}}}


def test_task_survives_restart(tmp_path):
    env = {"TASK_STORE": "sqlite", "TASK_STORE_PATH": str(tmp_path / "tasks.db"),
           "FAKE_JOBS_FILE": str(tmp_path / "jobs.json"), "FAKE_JOB_SECONDS": "2"}
    proc, wire = start_server(env)
    task = wire.tool("run_job", {"job_id": 102}, caps=TASKS)["result"]
    assert task["status"] == "working"
    stop_server(proc)  # simulate an Apps redeploy mid-run

    proc, wire = start_server(env)
    try:
        for _ in range(40):
            got = wire.call("tasks/get", {"taskId": task["taskId"]}, caps=TASKS)["result"]
            if got["status"] == "completed":
                break
            time.sleep(0.25)
        assert got["status"] == "completed"
        assert got["result"]["structuredContent"]["result"] == "SUCCESS"
    finally:
        stop_server(proc)
