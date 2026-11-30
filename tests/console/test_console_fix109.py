"""Fix 109: data unchanged for a year, one list and the cases about it (nomad 1.44.0).

    python -m pytest -q tests/console/test_console_fix109.py

Operators and administrators only. GET /api/diagnostics/cold-data lists who
holds at least [console.cold_data] min_tb unchanged a year on a path; a case
is opened from a row and moves on (POST /cases, /cases/{n}), each step in the
audit log first; the spreadsheet download is audited too.
"""
import csv
import io
import sqlite3
from datetime import datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nomad.console.app.api.routes import storage_cold

cold_mod = pytest.importorskip("nomad.storage.cold")
TBYTES = int(1e12)
WHEN = "2026-11-10T03:00:00"
CONFIG = {"console": {"labs": {"group_pattern": "{netid}$"},
                      "cold_data": {"min_tb": 1, "notify": ["hpc@example.edu"]}}}


def _hub(path):
    from nomad.collectors.storage_use import SCHEMA as STORAGE
    c = sqlite3.connect(path)
    c.executescript(STORAGE)
    c.executescript("""
        CREATE TABLE jobs (job_id TEXT, user_name TEXT, submit_time TEXT);
        CREATE TABLE group_membership (username TEXT, group_name TEXT, gid INTEGER, cluster TEXT,
            collected_at TEXT, has_account INTEGER, source_site TEXT);""")
    c.execute("INSERT INTO storage_reports (server, mode, started, finished) VALUES ('fs1', 'usage', ?, ?)", (WHEN, WHEN))
    c.execute("INSERT INTO storage_paths (timestamp, server, path, total_bytes, used_bytes) VALUES (?, 'fs1', '/home', ?, ?)",
              (WHEN, 100 * TBYTES, 90 * TBYTES))
    for owner, size, old in (("ann", 5, 3), ("bob", 2, 0.5), ("cy", 4, 2)):
        c.execute("INSERT INTO storage_tops (scanned_at, server, path, top, top_owner, bytes, files, newest, "
                  "older1_bytes, older2_bytes, age1_days, age2_days, complete) VALUES (?, 'fs1', '/home', ?, ?, ?, 9, "
                  "'2025-05-01T00:00:00', ?, ?, 180, 365, 1)",
                  (WHEN, f"/home/{owner}", owner, size * TBYTES, int(old * TBYTES), int(old * TBYTES)))
    t = datetime.now().isoformat(timespec="seconds")
    c.execute("INSERT INTO group_membership VALUES ('pmorgan', 'pmorgan$', 1, 'hpc1', ?, 1, 'hpc1')", (t,))
    c.execute("INSERT INTO group_membership VALUES ('ann', 'pmorgan$', 1, 'hpc1', ?, 1, 'hpc1')", (t,))
    c.commit()
    c.close()


@pytest.fixture
def world(tmp_path, monkeypatch):
    from nomad import lab_check as L
    from nomad.facts import open_readonly
    C = cold_mod
    monkeypatch.setattr(L.os, "geteuid", lambda: 1000)
    _hub(tmp_path / "combined.db")
    rec_path = tmp_path / "lab_check.db"
    monkeypatch.setattr(storage_cold, "_context", lambda: (C, CONFIG, C.settings(CONFIG),
                                                           open_readonly(tmp_path / "combined.db"), rec_path))
    audit = []

    async def log_action(user, action, target="", details="{}"):
        audit.append((user, action, target))
    monkeypatch.setattr("nomad.console.app.models.activity.log_action", log_action)
    who = {"v": {"username": "olive", "role": "operator"}}
    from nomad.console.app.services.access import require_user
    app = FastAPI()
    app.include_router(storage_cold.router, prefix="/api/diagnostics/cold-data")
    app.dependency_overrides[require_user] = lambda: who["v"]
    return TestClient(app), who, audit


def test_the_list_for_staff_only(world):
    client, who, audit = world
    got = client.get("/api/diagnostics/cold-data").json()
    assert [(r["person"], r["unchanged_bytes"] // TBYTES) for r in got["rows"]] == [("ann", 3), ("cy", 2)]
    assert got["people"] == 2 and got["paths"][0]["nearly_full"] is True and got["example"] == "REQ-0013"
    assert got["rows"][0]["labs"][0]["lab"] == "pmorgan$" and got["states"][0] == "to_contact"
    for role in ("viewer", None):
        who["v"] = {"username": "ann", "role": role}
        assert client.get("/api/diagnostics/cold-data").status_code == 403
        assert client.get("/api/diagnostics/cold-data/export.csv").status_code == 403
        assert client.post("/api/diagnostics/cold-data/cases",
                           json={"person": "ann", "server": "fs1", "path": "/home"}).status_code == 403
        assert client.post("/api/diagnostics/cold-data/cases/1", json={"state": "moved"}).status_code == 403
    assert not audit


def test_a_case_opens_and_moves_on(world):
    client, who, audit = world
    r = client.post("/api/diagnostics/cold-data/cases", json={"person": "ann", "server": "fs1", "path": "/home",
                                                              "note": "emailed her"})
    assert r.status_code == 200, r.text
    c = r.json()
    assert (c["ref"], c["state"], c["opened_by"], c["unchanged_at_open"]) == ("REQ-0001", "to_contact", "olive",
                                                                               3 * TBYTES)
    assert audit[-1] == ("olive", "cold_data_case_open", "fs1:/home")
    r = client.post("/api/diagnostics/cold-data/cases", json={"person": "ann", "server": "fs1", "path": "/home"})
    assert r.status_code == 409 and "REQ-0001 is already open" in r.json()["detail"]
    r = client.post("/api/diagnostics/cold-data/cases", json={"person": "bob", "server": "fs1", "path": "/home"})
    assert r.status_code == 400 and "isn't on the list" in r.json()["detail"]
    n = len(audit)
    for body in ({"state": "keep"}, {}, {"state": "lost"}):
        assert client.post("/api/diagnostics/cold-data/cases/1", json=body).status_code == 400, body
    assert client.post("/api/diagnostics/cold-data/cases/9", json={"state": "moved"}).status_code == 404
    assert len(audit) == n                                         # refused before the audit log
    r = client.post("/api/diagnostics/cold-data/cases/1", json={"state": "contacted", "note": "moving it soon"})
    assert r.status_code == 200 and r.json()["state"] == "contacted" and len(r.json()["notes"]) == 2
    assert audit[-1] == ("olive", "cold_data_case", "fs1:/home")
    r = client.post("/api/diagnostics/cold-data/cases/1", json={"state": "keep", "note": "reference data"})
    assert r.json()["reason"] == "reference data" and r.json()["open"] is False
    assert client.get("/api/diagnostics/cold-data/cases/1").json()["notes"][-1]["state"] == "keep"
    assert client.get("/api/diagnostics/cold-data/cases/7").status_code == 404
    row = client.get("/api/diagnostics/cold-data").json()["rows"][0]
    assert row["case"]["ref"] == "REQ-0001" and row["case"]["said"] == "kept"
    who["v"] = {"username": "pmorgan", "role": "operator", "view_as_by": "adam"}
    assert client.post("/api/diagnostics/cold-data/cases/1", json={"note": "x"}).status_code == 403


def test_the_spreadsheet_is_audited(world):
    client, who, audit = world
    r = client.get("/api/diagnostics/cold-data/export.csv")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    assert r.headers["content-disposition"].startswith('attachment; filename="data-unchanged-365-days-')
    rows = list(csv.DictReader(io.StringIO(r.text.lstrip("﻿"))))
    assert [x["person"] for x in rows] == ["ann", "cy"] and rows[0]["unchanged_tb"] == "3.0"
    assert audit == [("olive", "cold_data_export", "all servers")]


def test_bad_requests(world):
    client, *_ = world
    for body in ({"person": "ann", "server": "fs1", "path": "home"}, {"person": "a;b", "server": "fs1", "path": "/h"},
                 {"person": "ann", "server": "fs 1", "path": "/home"}, {"person": "ann", "server": "fs1",
                                                                        "path": "/home\n"}):
        assert client.post("/api/diagnostics/cold-data/cases", json=body).status_code == 400, body
