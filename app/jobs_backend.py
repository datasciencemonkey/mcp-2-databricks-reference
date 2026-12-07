"""Databricks Jobs access, per user.

On Databricks Apps the platform signs the user in and forwards their token in the
`x-forwarded-access-token` header, so every Jobs call runs as that user. Locally
we fall back to the default Databricks auth chain (CLI profile, env vars), or to
an in-memory fake when JOBS_BACKEND=fake so tests need no workspace.
"""

from __future__ import annotations

import itertools
import json
import os
import time
from dataclasses import dataclass, field
from typing import Protocol

TERMINAL = {"TERMINATED", "SKIPPED", "INTERNAL_ERROR"}


@dataclass
class RunStatus:
    run_id: int
    job_id: int | None
    state: str  # life-cycle state, e.g. PENDING, RUNNING, TERMINATED
    result: str | None = None  # SUCCESS, FAILED, CANCELED ... once terminal
    message: str = ""
    url: str | None = None

    @property
    def done(self) -> bool:
        return self.state in TERMINAL


@dataclass
class JobSummary:
    job_id: int
    name: str


class JobsBackend(Protocol):
    def list_jobs(self, name_contains: str | None, limit: int) -> list[JobSummary]: ...
    def run_now(self, job_id: int, params: dict[str, str] | None,
                idempotency_token: str | None) -> int: ...
    def get_run(self, run_id: int) -> RunStatus: ...
    def cancel_run(self, run_id: int) -> None: ...


class DatabricksJobs:
    """Real backend: a WorkspaceClient bound to one user's token (or default auth)."""

    def __init__(self, user_token: str | None = None) -> None:
        from databricks.sdk import WorkspaceClient

        if user_token:
            # On Apps, DATABRICKS_HOST is set; the app's own client_id/secret are
            # also in the env, so pin auth_type to use the user's token, not the app's.
            self.w = WorkspaceClient(host=os.environ.get("DATABRICKS_HOST"),
                                     token=user_token, auth_type="pat")
        else:
            self.w = WorkspaceClient()

    def list_jobs(self, name_contains: str | None, limit: int) -> list[JobSummary]:
        out: list[JobSummary] = []
        for job in self.w.jobs.list(name=name_contains, limit=min(limit, 100)):
            name = job.settings.name if job.settings and job.settings.name else str(job.job_id)
            out.append(JobSummary(job_id=job.job_id, name=name))
            if len(out) >= limit:
                break
        return out

    def run_now(self, job_id: int, params: dict[str, str] | None,
                idempotency_token: str | None) -> int:
        waiter = self.w.jobs.run_now(job_id, job_parameters=params or None,
                                     idempotency_token=idempotency_token)
        return waiter.response.run_id

    def get_run(self, run_id: int) -> RunStatus:
        run = self.w.jobs.get_run(run_id)
        st = run.state
        return RunStatus(
            run_id=run_id,
            job_id=run.job_id,
            state=st.life_cycle_state.value if st and st.life_cycle_state else "UNKNOWN",
            result=st.result_state.value if st and st.result_state else None,
            message=(st.state_message or "") if st else "",
            url=run.run_page_url,
        )

    def cancel_run(self, run_id: int) -> None:
        self.w.jobs.cancel_run(run_id)


@dataclass
class _FakeRun:
    job_id: int
    started: float
    seconds: float
    cancelled: bool = False


@dataclass
class FakeJobs:
    """In-memory stand-in. Each run takes FAKE_JOB_SECONDS (default 3) to finish."""

    jobs: dict[int, str] = field(default_factory=lambda: {
        101: "partner-demo-provision", 102: "nightly-etl", 103: "poc-sizing-report"})
    runs: dict[int, _FakeRun] = field(default_factory=dict)
    tokens: dict[str, int] = field(default_factory=dict)
    _ids: itertools.count = field(default_factory=lambda: itertools.count(9001))

    # Optional file persistence so tests can restart the server mid-run.
    def _path(self) -> str | None:
        return os.environ.get("FAKE_JOBS_FILE")

    def _load(self) -> None:
        p = self._path()
        if p and os.path.exists(p):
            d = json.load(open(p))
            self.runs = {int(k): _FakeRun(**v) for k, v in d["runs"].items()}
            self.tokens = d["tokens"]
            self._ids = itertools.count(max(self.runs, default=9000) + 1)

    def _save(self) -> None:
        p = self._path()
        if p:
            json.dump({"runs": {k: vars(v) for k, v in self.runs.items()},
                       "tokens": self.tokens}, open(p, "w"))

    def list_jobs(self, name_contains: str | None, limit: int) -> list[JobSummary]:
        hits = [JobSummary(i, n) for i, n in self.jobs.items()
                if not name_contains or name_contains.lower() in n.lower()]
        return hits[:limit]

    def run_now(self, job_id: int, params: dict[str, str] | None,
                idempotency_token: str | None) -> int:
        if job_id not in self.jobs:
            raise ValueError(f"Job {job_id} not found")
        if idempotency_token and idempotency_token in self.tokens:
            return self.tokens[idempotency_token]  # same token -> same run, like the real API
        run_id = next(self._ids)
        self.runs[run_id] = _FakeRun(job_id, time.time(),
                                     float(os.environ.get("FAKE_JOB_SECONDS", "3")))
        if idempotency_token:
            self.tokens[idempotency_token] = run_id
        self._save()
        return run_id

    def get_run(self, run_id: int) -> RunStatus:
        r = self.runs.get(run_id)
        if r is None:
            raise ValueError(f"Run {run_id} not found")
        url = f"https://example.cloud.databricks.com/jobs/{r.job_id}/runs/{run_id}"
        if r.cancelled:
            return RunStatus(run_id, r.job_id, "TERMINATED", "CANCELED", "Cancelled by user", url)
        if time.time() - r.started >= r.seconds:
            return RunStatus(run_id, r.job_id, "TERMINATED", "SUCCESS", "", url)
        return RunStatus(run_id, r.job_id, "RUNNING", None, "", url)

    def cancel_run(self, run_id: int) -> None:
        self.get_run(run_id)
        self.runs[run_id].cancelled = True
        self._save()


_fake = FakeJobs()
_fake._load()


def jobs_for(user_token: str | None) -> JobsBackend:
    if os.environ.get("JOBS_BACKEND", "databricks") == "fake":
        return _fake
    return DatabricksJobs(user_token)
