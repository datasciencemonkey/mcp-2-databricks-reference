---
name: run-databricks-job
description: How to start a Databricks Job with the run_job tool and wait for it.
---
# Running a Databricks Job

1. Call `run_job` with the job name. It returns a task, not a result.
2. Poll the task until it completes; do not call `run_job` again.
3. Report the run_id from the result to the user.
