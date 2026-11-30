"""Fix 115: Systems and busy times' figures open what they count.

    python -m pytest -q tests/console/test_console_fix115.py

Each cluster carries who submitted there, by name only those the caller may
see (staff everyone, anyone else themselves and their labs' members), with
how many others there are; the job list narrows to one cluster (&cluster=).
"""
import sqlite3
from datetime import datetime, timedelta

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from nomad.console.app.api.routes import edu, infrastructure
from nomad.console.app.services import access, database
from nomad.console.app.services.access import require_user

NOW = datetime.now().replace(microsecond=0)


def _db(path):
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE jobs (job_id TEXT, source_site TEXT, user_name TEXT, job_name TEXT, state TEXT, "
              "partition TEXT, submit_time TEXT, start_time TEXT, end_time TEXT, req_cpus INTEGER, req_mem_mb INTEGER, "
              "runtime_seconds INTEGER, wait_time_seconds INTEGER)")
    c.execute("CREATE TABLE job_summary (job_id TEXT, source_site TEXT, health_score REAL, avg_cpu_percent REAL, "
              "avg_memory_gb REAL)")
    rows = [("kim", "hpc1", "COMPLETED")] * 5 + [("kim", "hpc1", "FAILED")] * 2 + \
           [("pat", "hpc1", "COMPLETED")] * 3 + [("ann", "hpc0", "OUT_OF_MEMORY")]
    for i, (user, site, state) in enumerate(rows):
        t = (NOW - timedelta(days=2, hours=i)).isoformat()
        c.execute("INSERT INTO jobs VALUES (?, ?, ?, 'x', ?, 'basic', ?, ?, ?, 1, 1024, 60, 30)",
                  (str(100 + i), site, user, state, t, t, t))
    c.commit()
    c.close()


@pytest.fixture
def client(tmp_path, monkeypatch):
    db = tmp_path / "c.db"
    _db(db)
    monkeypatch.setattr(database, "_active_db_path", db)
    monkeypatch.setattr(edu, "get_combined_db_path", lambda: db)

    async def no_lab(caller):
        return None if caller.get("role") in ("admin", "operator") else {"people": [], "labs": []}
    monkeypatch.setattr(access, "lab_scope", no_lab)
    monkeypatch.setattr(access.settings, "GROUPS_PATTERN", None, raising=False)
    who = {"v": {"username": "olive", "role": "operator"}}
    app = FastAPI()
    app.include_router(infrastructure.router, prefix="/api/infrastructure", dependencies=[Depends(require_user)])
    app.include_router(edu.router, prefix="/api/edu", dependencies=[Depends(require_user)])
    app.dependency_overrides[require_user] = lambda: who["v"]
    return TestClient(app), who


def _cluster(c, name):
    return next(s for s in c.get("/api/infrastructure/").json()["sources"] if s["name"] == name)


def test_staff_see_who_submitted(client):
    c, _ = client
    s = _cluster(c, "hpc1")
    assert s["metrics"]["users"] == 2
    assert s["details"]["people"] == [{"user": "kim", "jobs": 7, "failed": 2}, {"user": "pat", "jobs": 3, "failed": 0}]
    assert s["details"]["people_others"] == 0


def test_anyone_else_sees_themselves_and_a_count(client):
    c, who = client
    who["v"] = {"username": "pat", "role": "viewer"}
    s = _cluster(c, "hpc1")
    assert s["metrics"]["users"] == 2                                  # the count is everyone's
    assert s["details"]["people"] == [{"user": "pat", "jobs": 3, "failed": 0}]
    assert s["details"]["people_others"] == 1
    assert "kim" not in str(c.get("/api/infrastructure/").json())     # never named to a viewer
    a = _cluster(c, "hpc0")
    assert a["details"]["people"] == [] and a["details"]["people_others"] == 1


def test_the_job_list_narrows_to_a_cluster(client):
    c, who = client
    got = c.get("/api/edu/explain?cluster=hpc0&days=30").json()["jobs"]
    assert [j["job_id"] for j in got] == ["110"]
    got = c.get("/api/edu/explain?cluster=hpc1&days=30&state=FAILED").json()["jobs"]
    assert {j["job_id"] for j in got} == {"105", "106"}
    who["v"] = {"username": "pat", "role": "viewer"}
    assert {j["user_name"] for j in c.get("/api/edu/explain?cluster=hpc1&days=30").json()["jobs"]} == {"pat"}
