"""Fix 87: what a running job uses now (nomad 1.32's job_live), beside what it asked.

    python -m pytest -q tests/console/test_console_fix87.py

The running jobs list (GET /api/jobs/now) and a running job's details
(GET /api/job) carry ``live`` from the hub's job_live for that job at its site:
cores busy now and on average, memory at its peak so far and now, when read.
Only a running job's, only its own owner's row; a person sees their own jobs
only; a hub without job_live (no site sends it) answers as before.
"""
import sqlite3
from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nomad.console.app.api.routes import home, job
from nomad.console.app.services.access import require_user

NOW = datetime.now().replace(microsecond=0)


def _db(path, live=True):
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE jobs (job_id TEXT, source_site TEXT, user_name TEXT, job_name TEXT, state TEXT, "
              "partition TEXT, submit_time TEXT, start_time TEXT, end_time TEXT, req_cpus INTEGER, req_mem_mb INTEGER, "
              "req_time_seconds INTEGER, node_list TEXT)")
    start = (NOW - timedelta(hours=4)).isoformat()
    for r in (("87790", "hpc1", "bchen", "opa", "RUNNING", "cpunodes", start, start, None, 52, 358400, 12 * 86400, "cn10"),
              ("87791", "hpc1", "bchen", "opa", "RUNNING", "cpunodes", start, start, None, 52, 358400, 12 * 86400, "cn09"),
              ("87800", "hpc1", "rcadmin", "md", "PENDING", "basic", start, None, None, 4, 8192, 3600, None),
              ("87801", "hpc1", "rcadmin", "md2", "RUNNING", "basic", start, start, None, 4, 8192, 3600, "cn20")):
        c.execute("INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", r)
    if live:
        c.execute("CREATE TABLE job_live (id INTEGER PRIMARY KEY, job_id TEXT, source_site TEXT, user TEXT, "
                  "sampled_at TEXT, measured INTEGER, busy_now REAL, busy_avg REAL, rss_now_mb REAL, "
                  "peak_rss_mb REAL, elapsed_s INTEGER, start TEXT)")
        c.execute("INSERT INTO job_live (job_id, source_site, user, sampled_at, measured, busy_now, busy_avg, rss_now_mb, "
                  "peak_rss_mb, elapsed_s, start) VALUES ('87790', 'hpc1', 'bchen', ?, 1, 46.2, 45.8, 29812, 31799.7, "
                  "14400, ?)", (NOW.isoformat(), start))
        # another owner's row for the same number: never shown as this job's
        c.execute("INSERT INTO job_live (job_id, source_site, user, sampled_at, measured, busy_now) "
                  "VALUES ('87791', 'hpc1', 'someone', ?, 1, 3)", (NOW.isoformat(),))
        c.execute("INSERT INTO job_live (job_id, source_site, user, sampled_at, measured, busy_now, peak_rss_mb) "
                  "VALUES ('87801', 'hpc1', 'rcadmin', ?, 1, 3.9, 2048)", (NOW.isoformat(),))
        # the same number at another site: not this one
        c.execute("INSERT INTO job_live (job_id, source_site, user, sampled_at, measured, busy_now) "
                  "VALUES ('87790', 'hpc0', 'bchen', ?, 1, 1)", (NOW.isoformat(),))
    c.commit()
    c.close()


@pytest.fixture
def world(tmp_path, monkeypatch):
    who = {"v": {"username": "rcadmin", "role": "admin"}}

    def make(live=True):
        db = tmp_path / ("c.db" if live else "old.db")
        _db(db, live)
        monkeypatch.setattr(home, "get_combined_db_path", lambda: db)
        monkeypatch.setattr(job, "get_combined_db_path", lambda: db)
        app = FastAPI()
        app.include_router(home.jobs_router, prefix="/api/jobs")
        app.include_router(job.router, prefix="/api/job")
        app.dependency_overrides[require_user] = lambda: who["v"]
        return TestClient(app)
    return make, who


def test_staff_see_what_each_running_job_uses(world):
    make, who = world
    client = make()
    now = {j["job_id"]: j for j in client.get("/api/jobs/now?limit=50").json()["now"]}
    live = now["87790"]["live"]
    assert live["busy_now"] == 46.2 and live["peak_rss_mb"] == 31799.7 and live["rss_now_mb"] == 29812
    assert live["measured"] == 1 and live["elapsed_s"] == 14400 and "user" not in live
    assert "live" not in now["87791"]            # the row there is another owner's
    assert "live" not in now["87800"]            # waiting: nothing in use
    d = client.get("/api/job?job_id=87790&site=hpc1").json()
    assert d["job"]["live"]["busy_now"] == 46.2


def test_a_person_sees_their_own_only(world):
    make, who = world
    client = make()
    who["v"] = {"username": "rcadmin", "role": "viewer"}
    now = client.get("/api/jobs/now?limit=50").json()["now"]
    assert {j["job_id"] for j in now} == {"87800", "87801"}
    assert next(j for j in now if j["job_id"] == "87801")["live"]["busy_now"] == 3.9
    assert client.get("/api/job?job_id=87790&site=hpc1").status_code == 404


def test_a_hub_without_job_live_answers_as_before(world):
    make, _ = world
    client = make(live=False)
    now = client.get("/api/jobs/now?limit=50").json()["now"]
    assert len(now) == 4 and not any("live" in j for j in now)
    assert "live" not in client.get("/api/job?job_id=87790&site=hpc1").json()["job"]
