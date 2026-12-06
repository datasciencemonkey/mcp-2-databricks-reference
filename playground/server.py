"""Step 1 grounding server: the MCP 2026-07-28 features, one tool each.

Run:  python playground/server.py   (serves http://127.0.0.1:8000/mcp)
Then: python playground/trace.py    (prints every request/response on the wire)
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import mcp_types
from fastmcp import Context, FastMCP
from fastmcp.skills.provider import SkillsDirectoryProvider
from fastmcp_tasks import TasksExtension

mcp = FastMCP(
    "mcp-2026-playground",
    instructions=(
        "Playground for the 2026-07-28 spec. See the skill "
        "skill://run-databricks-job/SKILL.md before calling run_job."
    ),
)

# 1. Plain stateless tool: no session, every call stands alone.
@mcp.tool
def add(a: int, b: int) -> int:
    """Add two numbers."""
    return a + b


# 2. Multi round-trip request (MRTR): the tool asks the user to confirm.
#    Round 1 returns input_required; round 2 carries the answer.
@mcp.tool
def drop_table(table: str, ctx: Context) -> str | mcp_types.InputRequiredResult:
    """Drop a table, after the user confirms."""
    answers = ctx.input_responses
    if not answers:
        return mcp_types.InputRequiredResult(
            input_requests={
                "confirm": mcp_types.ElicitRequest(
                    params=mcp_types.ElicitRequestFormParams(
                        message=f"Really drop {table}?",
                        requested_schema={
                            "type": "object",
                            "properties": {"ok": {"type": "boolean"}},
                            "required": ["ok"],
                        },
                    )
                )
            }
        )
    reply = answers["confirm"]
    if reply.action == "accept" and reply.content and reply.content.get("ok"):
        return f"Dropped {table} (pretend)."
    return f"Kept {table}."


# 3. Background Task: the server answers with a task handle, the client polls.
@mcp.tool(task=True)
async def run_job(job_name: str, seconds: int = 3, ctx: Context | None = None) -> str:
    """Simulate a long Databricks Job run."""
    for i in range(seconds):
        await asyncio.sleep(1)
        if ctx:
            await ctx.report_progress(i + 1, seconds)
    return f"Job {job_name} finished after {seconds}s (run_id=demo-123)."


# 4. Skills over MCP (SEP-2640): every folder under skills/ is served.
mcp.add_provider(SkillsDirectoryProvider(Path(__file__).parent / "skills"))

# Tasks extension, in-memory backend (fine locally; use a durable store in prod).
mcp.add_extension(TasksExtension())

if __name__ == "__main__":
    mcp.run(transport="http", host="127.0.0.1", port=8000)
