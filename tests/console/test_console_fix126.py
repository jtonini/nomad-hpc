"""Fix 126: each lab's term report in the Console (nomad 1.48.0).

    python -m pytest -q tests/console/test_console_fix126.py

GET /api/lab-reports/labs and /api/lab-reports/report: a PI opens the labs
they lead (not a research assistant, whose lab's report has the PI's own
work in it); staff any lab's and the summary; a lab nobody leads, or one the
caller doesn't, is refused without naming any other lab.
"""
import sqlite3
from datetime import datetime, timedelta

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from nomad.console.app.api.routes import lab_reports
from nomad.console.app.services import access
from nomad.console.app.services.access import require_user

pytest.importorskip("nomad.condo.term")


def _db(path):
    c = sqlite3.connect(path)
    c.executescript("""
    CREATE TABLE node_state (id INTEGER PRIMARY KEY, timestamp TEXT, node_name TEXT, state TEXT,
        cpus_total INTEGER, cpus_alloc INTEGER, memory_total_mb INTEGER, partitions TEXT, cluster TEXT,
        source_site TEXT);
    CREATE TABLE jobs (job_id TEXT, user_name TEXT, partition TEXT, node_list TEXT, submit_time TEXT,
        start_time TEXT, end_time TEXT, state TEXT, req_cpus INTEGER, req_mem_mb INTEGER, req_gpus INTEGER,
        runtime_seconds INTEGER, alloc_tres TEXT, source_site TEXT);
    CREATE TABLE job_summary (job_id TEXT, avg_cpu_percent REAL, peak_memory_gb REAL, source_site TEXT);
    CREATE TABLE group_membership (username TEXT, group_name TEXT, collected_at TEXT, has_account INTEGER,
        source_site TEXT, cluster TEXT);
    """)
    now = datetime.now()
    c.execute("INSERT INTO node_state (timestamp, node_name, state, cpus_total, cpus_alloc, memory_total_mb, "
              "partitions, cluster, source_site) VALUES (?, 'n01', 'IDLE', 32, 0, 256000, 'basic', 'hpc1', 'hpc1')",
              (now.isoformat(),))
    start = now - timedelta(hours=12)
    for jid, user in (("1", "kim"), ("2", "pat"), ("3", "olive")):
        c.execute("INSERT INTO jobs VALUES (?, ?, 'basic', 'n01', ?, ?, ?, 'COMPLETED', 8, 8000, 0, 36000, "
                  "'cpu=8,mem=8000M,node=1', 'hpc1')",
                  (jid, user, start.isoformat(), start.isoformat(), (start + timedelta(hours=10)).isoformat()))
    for user, group in (("kim", "kim$"), ("pat", "kim$"), ("olive", "olive$")):
        c.execute("INSERT INTO group_membership VALUES (?, ?, ?, 1, 'hpc1', 'hpc1')", (user, group, now.isoformat()))
    c.commit()
    c.close()


@pytest.fixture
def world(tmp_path, monkeypatch):
    db = tmp_path / "combined.db"
    _db(db)
    from nomad.condo import config as ccfg
    monkeypatch.setattr(lab_reports, "get_combined_db_path", lambda: db)
    monkeypatch.setattr(lab_reports, "_nomad_config", lambda: {"console": {"labs": {"group_pattern": "{netid}$"}}})
    monkeypatch.setattr(lab_reports, "_settings", lambda: (ccfg.from_dict({}), None))
    lab_reports._KEPT.clear()
    scopes = {"kim": [{"group": "kim$", "name": "kim$", "as": "pi"}],
              "pat": [{"group": "kim$", "name": "kim$", "as": "assistant"}], "sam": []}

    async def scope(caller):
        if caller.get("role") in ("admin", "operator"):
            return None
        return {"labs": scopes.get(caller.get("username"), []), "people": []}
    monkeypatch.setattr(lab_reports, "lab_scope", scope)
    monkeypatch.setattr(access, "lab_scope", scope)
    who = {"v": {"username": "kim", "role": "viewer"}}
    app = FastAPI()
    app.include_router(lab_reports.router, prefix="/api/lab-reports", dependencies=[Depends(require_user)])
    app.dependency_overrides[require_user] = lambda: who["v"]
    return TestClient(app), who


def test_a_pi_opens_their_own_labs_report(world):
    client, who = world
    d = client.get("/api/lab-reports/labs").json()
    assert d["available"] and not d["staff"] and d["labs"] == [{"group": "kim$", "name": "kim$"}]
    assert set(d["terms"]) == {"current", "last"} and d["terms"]["current"]["so_far"]
    r = client.get("/api/lab-reports/report", params={"lab": "kim$"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    assert "sandbox" in r.headers["content-security-policy"]
    assert "pat" in r.text and "olive" not in r.text
    for other in ({"lab": "olive$"}, {"summary": "true"}):
        refused = client.get("/api/lab-reports/report", params=other)
        assert refused.status_code == 403 and "olive" not in refused.text


def test_a_research_assistant_and_anyone_else_get_none(world):
    client, who = world
    for name in ("pat", "sam"):
        who["v"] = {"username": name, "role": "viewer"}
        assert client.get("/api/lab-reports/labs").json()["labs"] == []
        assert client.get("/api/lab-reports/report", params={"lab": "kim$"}).status_code == 403


def test_staff_open_any_lab_and_the_summary(world):
    client, who = world
    who["v"] = {"username": "op", "role": "operator"}
    d = client.get("/api/lab-reports/labs").json()
    assert d["staff"] and {x["group"] for x in d["labs"]} == {"kim$", "olive$"}
    assert next(x for x in d["labs"] if x["group"] == "kim$")["leaders"] == ["kim"]
    s = client.get("/api/lab-reports/report", params={"summary": "true", "term": "current"})
    assert s.status_code == 200 and "Lab reports" in s.text
    gone = client.get("/api/lab-reports/report", params={"lab": "nosuch$"})
    assert gone.status_code == 404 and "kim" not in gone.text and "olive" not in gone.text


def test_the_pdf_is_a_download(world):
    pytest.importorskip("fpdf")
    client, _ = world
    r = client.get("/api/lab-reports/report", params={"lab": "kim$", "format": "pdf"})
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert r.headers["content-disposition"].startswith('attachment; filename="kim-') and r.content[:4] == b"%PDF"


def test_a_report_is_kept_a_few_minutes(world, monkeypatch):
    from nomad.condo import term
    client, _ = world
    built = []
    real = term.build
    monkeypatch.setattr(term, "build", lambda *a, **k: built.append(1) or real(*a, **k))
    for _ in range(2):
        assert client.get("/api/lab-reports/report", params={"lab": "kim$"}).status_code == 200
    assert len(built) == 1
    assert client.get("/api/lab-reports/report", params={"lab": "kim$", "term": "last"}).status_code == 200
    assert len(built) == 2


def test_bad_asks_and_an_older_nomad(world, monkeypatch):
    client, _ = world
    for bad in ({"lab": "kim$", "term": "next"}, {"lab": "kim$", "format": "docx"}, {"lab": "a b"}, {}):
        assert client.get("/api/lab-reports/report", params=bad).status_code == 422
    monkeypatch.setattr(lab_reports, "available", lambda: False)
    d = client.get("/api/lab-reports/labs").json()
    assert d["available"] is False and "1.48.0" in d["why"]
    assert client.get("/api/lab-reports/report", params={"lab": "kim$"}).status_code == 409
