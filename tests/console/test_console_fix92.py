"""Fix 92: practice runs known for what they are (nomad 1.35.1).

    python -m pytest -q tests/console/test_console_fix92.py

The jobs list and a job's page say which jobs were practice runs, by nomad's
own rule (a folder named after a kit, and a job named practice-KIT or as the
kit's script names it). The folder's last parts are read to tell, and never
sent. A practice run's explain advice isn't noted as shown.
"""
import sqlite3
from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nomad.console.app.api.routes import edu, home, job
from nomad.console.app.services import practice
from nomad.console.app.services.access import require_user

NOW = datetime.now().replace(microsecond=0)
T = (NOW - timedelta(hours=1)).isoformat()
E = NOW.isoformat()


def _db(path, tails=True):
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE jobs (job_id TEXT, source_site TEXT, user_name TEXT, job_name TEXT, state TEXT, "
              "partition TEXT, submit_time TEXT, start_time TEXT, end_time TEXT, runtime_seconds INTEGER, "
              "req_cpus INTEGER, req_mem_mb INTEGER, req_nodes INTEGER, req_time_seconds INTEGER, node_list TEXT"
              + (", work_root TEXT, work_tail TEXT" if tails else "") + ")")
    rows = (("89550", "practice-r-bootstrap", "rcadmin/r-bootstrap"),
            ("89548", "bootstrap", "nomad-practice/r-bootstrap"),
            ("89547", "water", "nomad-practice/gromacs-water"),
            ("89001", "water", "thesis/water-box"),
            ("89002", "bootstrap", "chapter2/fits"),
            ("89003", "practice-r-bootstrap", "thesis/chapter3"),           # a practice script copied into real work
            ("89548@2026-10-01T10:00:00", "bootstrap", "nomad-practice/r-bootstrap"))   # an earlier job of the number
    for i, (jid, name, tail) in enumerate(rows):
        c.execute("INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?" + (",?,?" if tails else "") + ")",
                  (jid, "hpc1", "rcadmin", name, "COMPLETED", "condos", "2026-10-01T10:00:00" if "@" in jid else T,
                   T, E, 29 + i, 1, 2048, 1, 1200, "cn61") + (("/home", tail) if tails else ()))
    c.execute("CREATE TABLE job_summary (job_id TEXT, source_site TEXT, health_score REAL, avg_cpu_percent REAL, "
              "avg_memory_gb REAL, peak_memory_gb REAL)")
    c.commit()
    c.close()


@pytest.fixture
def world(tmp_path, monkeypatch):
    def make(tails=True):
        db = tmp_path / ("c.db" if tails else "old.db")
        _db(db, tails)
        for m in (home, job, edu):
            monkeypatch.setattr(m, "get_combined_db_path", lambda: db)

        async def site_column(table="jobs"):
            return "source_site"
        monkeypatch.setattr(edu, "site_column", site_column)
        monkeypatch.setattr(practice, "_hub_config", lambda: {})
        practice.forget()
        app = FastAPI()
        app.include_router(job.router, prefix="/api/job")
        app.include_router(edu.router, prefix="/api/edu")
        app.dependency_overrides[require_user] = lambda: {"username": "rcadmin", "role": "admin"}
        return TestClient(app)
    return make


def test_the_list_says_which_were_practice_runs_and_no_folder(world):
    client = world()
    got = {j["job_id"]: j for j in client.get("/api/edu/explain").json()["jobs"]}
    assert {k: v["practice"] for k, v in got.items()} == {
        "89550": "r-bootstrap", "89548": "r-bootstrap", "89547": "gromacs-water", "89001": None, "89002": None,
        "89003": None, "89548@2026-10-01T10:00:00": "r-bootstrap"}
    assert not any("work_tail" in j or "work_root" in j for j in got.values())
    assert "nomad-practice" not in str(got) and "thesis" not in str(got)


def test_a_practice_jobs_page_says_its_kit_and_its_recorded_run(world):
    client = world()
    d = client.get("/api/job", params={"job_id": "89548", "site": "hpc1", "submit_time": T}).json()
    assert d["job"]["practice"] == "r-bootstrap" and "work_tail" not in d["job"]
    p = d["practice"]
    assert p["kit"] == "r-bootstrap" and p["recorded_text"].startswith("A run of it (") and "mean nothing" in p["practice"]
    assert [x["file"] for x in p["look"]] == ["bootstrap-*.out", "bootstrap_slopes.pdf"]
    real = client.get("/api/job", params={"job_id": "89001", "site": "hpc1", "submit_time": T}).json()
    assert real["job"]["practice"] is None and "practice" not in real and "thesis" not in str(real)


def test_without_nomad_1351_or_the_folder_column_nothing_changes(world, monkeypatch):
    client = world(tails=False)
    got = client.get("/api/edu/explain").json()["jobs"]
    assert all(j["practice"] is None for j in got)                       # without its folder, none can be told
    monkeypatch.setattr(practice, "_kits_mod", lambda: None)
    practice.forget()
    got = client.get("/api/edu/explain").json()["jobs"]
    assert all(j["practice"] is None for j in got)
    d = client.get("/api/job", params={"job_id": "89550", "site": "hpc1", "submit_time": T}).json()
    assert d["job"]["practice"] is None and "practice" not in d


def test_a_person_sees_their_own_and_staff_others_without_folders(world):
    client = world()
    client.app.dependency_overrides[require_user] = lambda: {"username": "rcadmin", "role": "viewer"}
    got = client.get("/api/edu/explain").json()
    assert got["scoped"] and {j["job_id"]: j["practice"] for j in got["jobs"]}["89548"] == "r-bootstrap"
    assert "nomad-practice" not in str(got) and "thesis" not in str(got)
    d = client.get("/api/job", params={"job_id": "89548", "site": "hpc1"}).json()        # without its submit time
    assert d["job"]["practice"] == "r-bootstrap" and "work_tail" not in str(d) and "nomad-practice" not in str(d)
    assert d["others"] and all("work_tail" not in o for o in d["others"])        # the earlier job of its number
    client.app.dependency_overrides[require_user] = lambda: {"username": "eve", "role": "viewer"}
    assert client.get("/api/job", params={"job_id": "89548", "site": "hpc1"}).status_code == 404


def test_a_practice_runs_advice_isnt_noted(world, monkeypatch):
    client = world()
    noted = []

    async def record(user, where, items):
        noted.append((user, where))
    monkeypatch.setattr(edu.advice_log, "record", record)
    import nomad.edu.explain as ex
    monkeypatch.setattr(ex, "explain_job", lambda **kw: '{"user": "rcadmin", "job_id": "%s"}' % kw["job_id"])
    client.get("/api/edu/explain", params={"job_id": "89548", "cluster": "hpc1", "submit_time": T})
    assert noted == []
    client.get("/api/edu/explain", params={"job_id": "89001", "cluster": "hpc1", "submit_time": T})
    assert noted == [("rcadmin", "explain")]
