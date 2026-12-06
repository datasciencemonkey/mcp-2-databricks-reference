import json
import time
import urllib.request

TASKS = {"extensions": {"io.modelcontextprotocol/tasks": {}}}
SKILLS = {"extensions": {"io.modelcontextprotocol/skills": {}}}
FORM = {"elicitation": {"form": {}}}


def structured(resp):
    return resp["result"]["structuredContent"]


def test_health(wire):
    assert json.load(urllib.request.urlopen(wire.base + "/health"))["spec"] == "2026-07-28"


def test_discover_advertises_extensions(wire):
    res = wire.call("server/discover")["result"]
    assert "2026-07-28" in res["supportedVersions"]
    exts = res["capabilities"]["extensions"]
    for ext in ("tasks", "skills", "ui"):
        assert f"io.modelcontextprotocol/{ext}" in exts


def test_routing_header_mismatch_rejected(wire):
    resp = wire.call("tools/call", {"name": "list_jobs", "arguments": {}}, header_name="run_job")
    assert resp["error"]["code"] == -32020


def test_list_jobs(wire):
    names = [j["name"] for j in structured(wire.tool("list_jobs", {"name_contains": "demo"}))["result"]]
    assert names == ["partner-demo-provision"]


def test_run_job_as_task_then_poll(wire):
    res = wire.tool("run_job", {"job_id": 101}, caps=TASKS)["result"]
    assert res["resultType"] == "task"
    for _ in range(40):
        got = wire.call("tasks/get", {"taskId": res["taskId"]}, caps=TASKS)["result"]
        if got["status"] == "completed":
            break
        time.sleep(0.25)
    assert got["status"] == "completed"
    assert got["result"]["structuredContent"]["result"] == "SUCCESS"


def test_run_job_without_tasks_extension_is_synchronous(wire):
    res = wire.tool("run_job", {"job_id": 102})["result"]
    assert res["resultType"] == "complete"
    assert res["structuredContent"]["result"] == "SUCCESS"


def test_idempotency_token_reuses_run(wire):
    a = structured(wire.tool("run_job", {"job_id": 103, "idempotency_token": "t-1"}))
    b = structured(wire.tool("run_job", {"job_id": 103, "idempotency_token": "t-1"}))
    assert a["run_id"] == b["run_id"]


def test_cancel_asks_for_confirmation_then_cancels(wire):
    run = structured(wire.tool("run_job", {"job_id": 102, "idempotency_token": "c-1"}))
    first = wire.tool("cancel_job_run", {"run_id": run["run_id"]}, caps=FORM)["result"]
    assert first["resultType"] == "input_required"
    assert "confirm" in first["inputRequests"]
    second = wire.tool("cancel_job_run", {"run_id": run["run_id"]}, caps=FORM,
                       inputResponses={"confirm": {"action": "accept", "content": {"cancel": True}}})
    assert structured(second)["cancelled"] is True


def test_cancel_declined(wire):
    run = structured(wire.tool("run_job", {"job_id": 101, "idempotency_token": "c-2"}))
    resp = wire.tool("cancel_job_run", {"run_id": run["run_id"]}, caps=FORM,
                     inputResponses={"confirm": {"action": "decline"}})
    assert structured(resp)["cancelled"] is False


def test_skill_served(wire):
    skills = wire.call("skills/list", caps=SKILLS)["result"]["skills"]
    assert [s["frontmatter"]["name"] for s in skills] == ["databricks-jobs"]
    assert skills[0]["resources"][0]["digest"].startswith("sha256:")


def test_mcp_app_ui_linked(wire):
    tools = {t["name"]: t for t in wire.call("tools/list")["result"]["tools"]}
    ui = tools["show_job_run"]["_meta"]["ui"]["resourceUri"]
    page = wire.call("resources/read", {"uri": ui}, name=ui)["result"]["contents"][0]
    assert page["mimeType"].startswith("text/html")
    assert "ui/initialize" in page["text"]


def test_task_cancel(wire):
    res = wire.tool("run_job", {"job_id": 103, "idempotency_token": "tc-1"}, caps=TASKS)["result"]
    assert wire.call("tasks/cancel", {"taskId": res["taskId"]}, caps=TASKS)["result"]["resultType"] == "complete"
    assert wire.call("tasks/get", {"taskId": res["taskId"]}, caps=TASKS)["result"]["status"] == "cancelled"


def test_tasks_methods_require_capability(wire):
    res = wire.tool("run_job", {"job_id": 101, "idempotency_token": "cap-1"}, caps=TASKS)["result"]
    err = wire.call("tasks/get", {"taskId": res["taskId"]})["error"]
    assert err["code"] == -32021


def test_unknown_task(wire):
    err = wire.call("tasks/get", {"taskId": "nope"}, caps=TASKS)["error"]
    assert "Unknown task" in err["message"]
