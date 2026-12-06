---
name: databricks-jobs
description: Start, watch and cancel Databricks Jobs with the partner-eng MCP tools. Use when a user asks to run a job, check a run, or stop one.
---
# Databricks Jobs with partner-eng tools

1. Find the job with `list_jobs` (filter with `name_contains`). Never guess a job_id.
2. Start it with `run_job`. Always pass an `idempotency_token` (for example the user's
   request plus today's date) so a retried call does not start a second run.
3. `run_job` may come back as a task. Poll it; do not call `run_job` again while it runs.
4. If you lose track of a run, call `get_job_run` with the run_id. Databricks keeps the
   truth even if the MCP server restarted.
5. To show progress visually, call `show_job_run`.
6. `cancel_job_run` asks the user to confirm. Only call it when the user asked to stop.

Report the run's `url` so the user can open it in Databricks.
