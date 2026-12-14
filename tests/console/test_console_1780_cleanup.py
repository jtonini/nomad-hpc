"""nomad 1.78.0: My lab's "What could be cleaned up" (GET /api/storage/lab/cleanup).

    python -m pytest -q tests/console/test_console_1780_cleanup.py

The labs the caller leads or assists: their people's data on every place
(copies apart), how much hasn't changed in a year, those the lab check says
have left (labs the caller leads only), the room on the lab's own storage.
Staff are told to look under Diagnostics > Storage; someone with no lab gets
an empty list.
"""
import sqlite3
from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nomad.console.app.api.routes import storage_cold
from nomad.console.app.api.routes import storage_use as R
from nomad.console.app.services.access import require_user

NOW = datetime.now().replace(microsecond=0)
GB = 10 ** 9
LAB = {"group": "pmorgan$", "name": "Morgan Lab", "as": "pi"}


def _data(tmp_path):
    from nomad import lab_check
    from nomad.collectors.storage_use import SCHEMA
    db = tmp_path / "combined.db"
    conn = sqlite3.connect(db)
    conn.executescript(SCHEMA)
    stamp = (NOW - timedelta(hours=3)).isoformat()
    for server, path, total, used in (("hpc1", "/scratch", 500_000, 300_000), ("nas1", "/mnt/lab", 20_000, 5_000)):
        conn.execute("INSERT INTO storage_paths (timestamp, server, path, fs, total_bytes, used_bytes, "
                     "available_bytes, accounting) VALUES (?, ?, ?, 'zfs', ?, ?, ?, 1)",
                     (stamp, server, path, total * GB, used * GB, (total - used) * GB))
    for server, path, who, size, old in (("hpc1", "/scratch", "ann", 9000, 8500), ("hpc1", "/scratch", "bo", 2500, 2400),
                                         ("hpc1", "/scratch", "zed", 7000, 7000), ("nas1", "/mnt/lab", "ann", 4000, 100)):
        conn.execute("INSERT INTO storage_tops (scanned_at, server, path, top, top_owner, bytes, files, "
                     "older1_bytes, older2_bytes, age1_days, age2_days, complete, newest) "
                     "VALUES (?, ?, ?, ?, ?, ?, 10, ?, ?, 180, 365, 1, ?)",
                     (stamp, server, path, who, who, size * GB, old * GB, old * GB, (NOW - timedelta(days=400)).isoformat()))
    conn.commit()
    conn.close()
    rec_path = tmp_path / "lab_check.db"
    rec = sqlite3.connect(rec_path)
    rec.executescript(lab_check.SCHEMA)
    rec.execute("INSERT INTO lab_check_answers (round, lab, netid, kind, answer, data, note, by, at) "
                "VALUES ('2026-fall', 'pmorgan$', 'bo', 'member', 'left', 'remove', NULL, 'pmorgan', ?)",
                (NOW.isoformat(),))
    rec.commit()
    rec.close()
    return db, rec_path


@pytest.fixture
def client(tmp_path, monkeypatch):
    from nomad.facts import open_readonly
    from nomad.storage import cold
    db, rec_path = _data(tmp_path)
    scope = {"v": None}

    async def lab_scope(caller):
        return scope["v"]
    monkeypatch.setattr(R, "lab_scope", lab_scope)
    monkeypatch.setattr(R, "get_combined_db_path", lambda: db)
    monkeypatch.setattr(R.svc, "available", lambda: True)
    monkeypatch.setattr(storage_cold, "_context",
                        lambda: (cold, {}, cold.settings({}), open_readonly(db), rec_path))
    app = FastAPI()
    app.include_router(R.mine_router, prefix="/api/storage")
    app.dependency_overrides[require_user] = lambda: {"username": "pmorgan", "role": "viewer"}
    return TestClient(app), scope


def test_a_pi_sees_the_labs_old_data_and_who_has_left(client):
    c, scope = client
    scope["v"] = {"labs": [LAB], "people": ["ann", "pmorgan"], "storage_whole": ["nas1"]}
    got = c.get("/api/storage/lab/cleanup").json()
    assert got["labs"] == ["Morgan Lab"]
    rows = [(r["person"], r["server"], r["own"], r["former"]) for r in got["rows"]]
    # zed isn't the lab's: never shown.
    assert rows == [("ann", "hpc1", False, False), ("bo", "hpc1", False, True), ("ann", "nas1", True, False)]
    assert got["rows"][1]["lab_check"]["said"] == "has left the lab; their data can be removed"
    assert got["shared_unchanged_bytes"] == 10_900 * GB and got["own_available_bytes"] == 15_000 * GB
    assert got["fits"] is True and got["backups"] == {"known": 0, "systems": []}


def test_an_assistant_sees_members_only(client):
    c, scope = client
    scope["v"] = {"labs": [dict(LAB, **{"as": "assistant"})], "people": ["ann"], "storage_whole": []}
    got = c.get("/api/storage/lab/cleanup").json()
    assert [(r["person"], r["server"]) for r in got["rows"]] == [("ann", "hpc1"), ("ann", "nas1")]
    assert got["own"] == [] and got["fits"] is None


def test_staff_and_no_lab(client):
    c, scope = client
    scope["v"] = None
    assert c.get("/api/storage/lab/cleanup").json() == {"staff": True}
    scope["v"] = {"labs": [], "people": [], "storage_whole": []}
    assert c.get("/api/storage/lab/cleanup").json() == {"labs": [], "rows": [], "places": [], "own": []}
