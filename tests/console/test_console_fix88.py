"""Fix 88: a job of many tasks at once: Slurm's peak is its largest task's, not the job's.

    python -m pytest -q tests/console/test_console_fix88.py

An ended job's list row (GET /api/edu/explain) and its details (GET /api/job)
carry ``max_tasks`` (nomad's job_summary: the most tasks that ran at once), so
a job of several has its peak said a task. A running job's ``live`` carries
its tasks and steps (tasks at once), its nodes, and, from nomad 1.32.2's
job_live, the most its tasks held together (held_most_mb) and their own peaks
added up (peaks_sum_mb), and whether a step went unseen (steps_unseen); a
site's older nomad sends no such columns, and the
hub answers as before.
"""
import sqlite3
from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nomad.console.app.api.routes import edu, home, job
from nomad.console.app.services.access import require_user

NOW = datetime.now().replace(microsecond=0)
START = (NOW - timedelta(hours=2)).isoformat()
NEW = "held_most_mb REAL, peaks_sum_mb REAL, steps_unseen INTEGER, "


def _db(path, new=True):
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE jobs (job_id TEXT, source_site TEXT, user_name TEXT, job_name TEXT, state TEXT, "
              "partition TEXT, submit_time TEXT, start_time TEXT, end_time TEXT, runtime_seconds INTEGER, "
              "req_cpus INTEGER, req_mem_mb INTEGER, req_nodes INTEGER, req_time_seconds INTEGER, node_list TEXT)")
    for r in (("500", "hpc1", "ab3cd", "vasp", "RUNNING", "cpunodes", START, START, None, None, 40, 102400, 1,
               86400, "cn20"),
              ("400", "hpc1", "ab3cd", "vasp", "COMPLETED", "cpunodes", START, START, NOW.isoformat(), 7200, 40,
               102400, 1, 86400, "cn20"),
              ("401", "hpc1", "rcadmin", "md", "COMPLETED", "basic", START, START, NOW.isoformat(), 7200, 4,
               8192, 1, 3600, "cn21")):
        c.execute("INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", r)
    c.execute("CREATE TABLE job_summary (job_id TEXT, source_site TEXT, health_score REAL, avg_cpu_percent REAL, "
              "avg_memory_gb REAL, peak_memory_gb REAL" + (", max_tasks INTEGER" if new else "") + ")")
    c.execute("INSERT INTO job_summary VALUES (?,?,?,?,?,?" + (",?" if new else "") + ")",
              ("400", "hpc1", 0.7, 95.0, 1.8, 2.2) + ((40,) if new else ()))
    c.execute("INSERT INTO job_summary VALUES (?,?,?,?,?,?" + (",?" if new else "") + ")",
              ("401", "hpc1", 0.5, 60.0, 2.0, 2.5) + ((1,) if new else ()))
    c.execute("CREATE TABLE job_live (id INTEGER PRIMARY KEY, job_id TEXT, source_site TEXT, user TEXT, "
              "sampled_at TEXT, measured INTEGER, tasks INTEGER, steps TEXT, nodes INTEGER, busy_now REAL, "
              "busy_avg REAL, rss_now_mb REAL, peak_rss_mb REAL, " + (NEW if new else "") + "elapsed_s INTEGER, start TEXT)")
    if new:
        c.execute("INSERT INTO job_live (job_id, source_site, user, sampled_at, measured, tasks, steps, nodes, busy_now, "
                  "peak_rss_mb, rss_now_mb, held_most_mb, peaks_sum_mb, steps_unseen, elapsed_s, start) VALUES "
                  "('500', 'hpc1', 'ab3cd', ?, 1, 41, '0,batch', 1, 39, 2253, 77926, 79000, 90214, 0, 7200, ?)",
                  (NOW.isoformat(), START))
    else:
        c.execute("INSERT INTO job_live (job_id, source_site, user, sampled_at, measured, tasks, steps, nodes, busy_now, "
                  "peak_rss_mb, rss_now_mb, elapsed_s, start) VALUES ('500', 'hpc1', 'ab3cd', ?, 1, 41, '0,batch', 1, "
                  "39, 2253, 77926, 7200, ?)", (NOW.isoformat(), START))
    c.commit()
    c.close()


@pytest.fixture
def world(tmp_path, monkeypatch):
    who = {"v": {"username": "rcadmin", "role": "admin"}}

    def make(new=True):
        db = tmp_path / ("c.db" if new else "old.db")
        _db(db, new)
        for m in (home, job, edu):
            monkeypatch.setattr(m, "get_combined_db_path", lambda: db)

        async def site_column(table="jobs"):
            return "source_site"
        monkeypatch.setattr(edu, "site_column", site_column)
        app = FastAPI()
        app.include_router(home.jobs_router, prefix="/api/jobs")
        app.include_router(job.router, prefix="/api/job")
        app.include_router(edu.router, prefix="/api/edu")
        app.dependency_overrides[require_user] = lambda: who["v"]
        return TestClient(app)
    return make, who


def test_a_running_jobs_tasks_and_their_memory_together(world):
    make, _ = world
    client = make()
    now = {j["job_id"]: j for j in client.get("/api/jobs/now?limit=50").json()["now"]}
    live = now["500"]["live"]
    assert (live["tasks"], live["steps"], live["nodes"], live["held_most_mb"], live["peaks_sum_mb"],
            live["steps_unseen"]) == (41, "0,batch", 1, 79000, 90214, 0)
    assert client.get("/api/job?job_id=500&site=hpc1").json()["job"]["live"]["peaks_sum_mb"] == 90214


def test_an_ended_jobs_tasks(world):
    make, who = world
    client = make()
    jobs = {j["job_id"]: j for j in client.get("/api/edu/explain?limit=50").json()["jobs"]}
    assert jobs["400"]["max_tasks"] == 40 and jobs["400"]["peak_memory_gb"] == 2.2
    assert jobs["401"]["max_tasks"] == 1
    assert client.get("/api/job?job_id=400&site=hpc1").json()["summary"]["max_tasks"] == 40
    who["v"] = {"username": "rcadmin", "role": "viewer"}          # a person: their own only, as before
    assert [j["job_id"] for j in client.get("/api/edu/explain?limit=50").json()["jobs"]] == ["401"]


def test_older_nomad_answers_as_before(world):
    make, _ = world
    client = make(new=False)
    live = {j["job_id"]: j for j in client.get("/api/jobs/now?limit=50").json()["now"]}["500"]["live"]
    assert live["peak_rss_mb"] == 2253 and live["tasks"] == 41 and "held_most_mb" not in live
    jobs = {j["job_id"]: j for j in client.get("/api/edu/explain?limit=50").json()["jobs"]}
    assert jobs["400"]["max_tasks"] is None
    assert "max_tasks" not in (client.get("/api/job?job_id=400&site=hpc1").json()["summary"] or {})
