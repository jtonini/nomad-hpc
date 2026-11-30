"""Fix 86: what an ended job used of what it asked for, in Jobs and My jobs.

    python -m pytest -q tests/console/test_console_fix86.py

The list of ended jobs (GET /api/edu/explain) carries each job's memory at
its peak and the nodes it asked for beside what it asked (cores, memory) and
its average CPU use; a database without those columns still answers (NULL).
A person still sees only their own jobs.
"""
import sqlite3

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nomad.console.app.api.routes import edu
from nomad.console.app.services.access import require_user


def _db(path, with_peak=True):
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE jobs (job_id TEXT, source_site TEXT, user_name TEXT, job_name TEXT, state TEXT, "
              "partition TEXT, submit_time TEXT, start_time TEXT, end_time TEXT, runtime_seconds INTEGER, "
              "req_cpus INTEGER, req_mem_mb INTEGER" + (", req_nodes INTEGER" if with_peak else "") + ")")
    c.execute("CREATE TABLE job_summary (job_id TEXT, source_site TEXT, health_score REAL, avg_cpu_percent REAL, "
              "avg_memory_gb REAL" + (", peak_memory_gb REAL" if with_peak else "") + ")")
    rows = [("87737", "hpc1", "bchen", "opa", "COMPLETED", "cpunodes", "2026-11-05T11:34:00", "2026-11-05T11:34:10",
             "2026-11-06T13:07:00", 92000, 52, 358400),
            ("87701", "hpc1", "rcadmin", "md", "COMPLETED", "basic", "2026-11-04T10:00:00", "2026-11-04T10:01:00",
             "2026-11-04T16:00:00", 21540, 16, 65536)]
    for r in rows:
        c.execute(f"INSERT INTO jobs VALUES ({','.join('?' * (len(r) + (1 if with_peak else 0)))})",
                  r + ((1,) if with_peak else ()))
    c.execute(f"INSERT INTO job_summary VALUES (?,?,?,?,?{',?' if with_peak else ''})",
              ("87737", "hpc1", 0.6, 88.6, 29.1) + ((31.05,) if with_peak else ()))
    c.execute(f"INSERT INTO job_summary VALUES (?,?,?,?,?{',?' if with_peak else ''})",
              ("87701", "hpc1", 0.4, 24.0, 3.9) + ((4.2,) if with_peak else ()))
    c.commit()
    c.close()


@pytest.fixture
def world(tmp_path, monkeypatch):
    who = {"v": {"username": "rcadmin", "role": "admin"}}

    def make(with_peak=True):
        db = tmp_path / ("c.db" if with_peak else "old.db")
        _db(db, with_peak)
        monkeypatch.setattr(edu, "get_combined_db_path", lambda: db)

        async def site_column(table="jobs"):              # the synced hub's name for it
            return "source_site"
        monkeypatch.setattr(edu, "site_column", site_column)
        app = FastAPI()
        app.include_router(edu.router, prefix="/api/edu")
        app.dependency_overrides[require_user] = lambda: who["v"]
        return TestClient(app)
    return make, who


def test_the_list_carries_peak_memory_and_nodes(world):
    make, who = world
    client = make()
    jobs = {j["job_id"]: j for j in client.get("/api/edu/explain?limit=50").json()["jobs"]}
    j = jobs["87737"]
    assert (j["req_cpus"], j["req_mem_mb"], j["req_nodes"], j["peak_memory_gb"], j["avg_cpu_percent"]) == \
        (52, 358400, 1, 31.05, 88.6)
    # a person: their own jobs only, with the same figures
    who["v"] = {"username": "rcadmin", "role": "viewer"}
    got = client.get("/api/edu/explain?limit=50").json()
    assert [x["job_id"] for x in got["jobs"]] == ["87701"] and got["jobs"][0]["peak_memory_gb"] == 4.2


def test_a_database_without_those_columns_still_answers(world):
    make, _ = world
    client = make(with_peak=False)
    jobs = client.get("/api/edu/explain?limit=50").json()["jobs"]
    assert len(jobs) == 2 and all(j["peak_memory_gb"] is None and j["req_nodes"] is None for j in jobs)
