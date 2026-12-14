"""nomad 1.79.0: backups another tool makes, in the Console.

    python -m pytest -q tests/console/test_console_1790_backups.py

GET /api/diagnostics/storage-use/backups: each night, for operators and
administrators only (it names people). GET /api/storage/me: the caller's own
latest line on each backup system.
"""
import json
import sqlite3
from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nomad.console.app.api.routes import storage_use as R
from nomad.console.app.services.access import require_user

NOW = datetime.now().replace(microsecond=0)
# The run starts just after midnight and the results come before 3 AM: one
# night, whatever the hour the tests run at (a result after noon and a run
# before it would be two nights).
NIGHT = (NOW if NOW.hour >= 3 else NOW - timedelta(days=1)).replace(hour=0, minute=1, second=0)


def _db(path):
    from nomad.collectors.backup_results import SCHEMA
    from nomad.collectors.storage_use import SCHEMA as USE
    c = sqlite3.connect(path)
    c.executescript(SCHEMA)
    c.executescript(USE)
    c.execute("INSERT INTO backup_systems (system, covers, place, late_hours, host, seen_at) VALUES "
              "('S3', ?, 'fs1:/home', 30, 'hpc1', ?)", (json.dumps(["~/backedup"]), NOW.isoformat()))
    done = (NIGHT + timedelta(hours=2)).isoformat(timespec="seconds")
    for user, failed in (("ann", 0), ("bo", 3)):
        c.execute("INSERT INTO backup_results (system, user_name, finished_at, uploaded, bytes, unchanged, skipped, "
                  "failed, errors, summary, ok, problem) VALUES ('S3', ?, ?, 2, 2000, 5, 0, ?, 0, 1, ?, ?)",
                  (user, done, failed, int(not failed), "3 files not copied" if failed else None))
    c.execute("INSERT INTO backup_runs (system, run_at, started, people) VALUES ('S3', ?, 3, ?)",
              (NIGHT.isoformat(timespec="seconds"), json.dumps(["ann", "bo", "cy"])))
    c.commit()
    c.close()


@pytest.fixture
def client(tmp_path, monkeypatch):
    db = tmp_path / "combined.db"
    _db(db)
    who = {"scope": None, "user": {"username": "olive", "role": "operator"}}

    async def lab_scope(caller):
        return who["scope"]
    monkeypatch.setattr(R, "lab_scope", lab_scope)
    monkeypatch.setattr(R, "get_combined_db_path", lambda: db)
    monkeypatch.setattr(R.svc, "available", lambda: True)
    app = FastAPI()
    app.include_router(R.diag_router, prefix="/api/diagnostics/storage-use")
    app.include_router(R.mine_router, prefix="/api/storage")
    app.dependency_overrides[require_user] = lambda: who["user"]
    return TestClient(app), who


def test_staff_see_each_night(client):
    c, who = client
    got = c.get("/api/diagnostics/storage-use/backups").json()
    assert [s["name"] for s in got["systems"]] == ["S3"]
    n = got["nights"][0]
    assert n["started"] == 3 and n["results"] == 2 and n["ok"] == 1 and n["missing"] == ["cy"]
    assert n["problems"] == [{"user": "bo", "problem": "3 files not copied", "failed": 3, "told": True}]


def test_a_pi_or_a_person_is_refused_the_nights(client):
    c, who = client
    who["scope"] = {"labs": [{"group": "pmorgan$", "name": "Morgan Lab", "as": "pi"}], "people": ["ann"]}
    who["user"] = {"username": "pmorgan", "role": "viewer"}
    assert c.get("/api/diagnostics/storage-use/backups").status_code == 403


def test_my_own_line(client, monkeypatch):
    c, who = client
    who["user"] = {"username": "ann", "role": "viewer"}

    async def people(names, days):
        return {}, []
    monkeypatch.setattr(R, "_people", people)
    got = c.get("/api/storage/me").json()
    assert got["me"] is None
    assert [(b["system"], b["ok"], b["covers"], b["late"]) for b in got["backups"]] == [("S3", True, ["~/backedup"], False)]
    who["user"] = {"username": "cy", "role": "viewer"}
    assert c.get("/api/storage/me").json()["backups"] == []
