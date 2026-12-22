# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""1.90.0: the same folders in more than one place, in the Console.

GET /api/storage/me/copies: the caller's own places, no one's name.
GET /api/storage/lab/copies: the places the people of the labs the caller
leads own (theirs too), with whose each is; staff get {"staff": true}.
GET /api/diagnostics/storage-use/copies: every one, staff only.
"""
import sqlite3

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from nomad.collectors.storage_use import SCHEMA
from nomad.console.app.api.routes import storage_use as SU
from nomad.console.app.services.access import require_user

GB = 10**9


def _db(path):
    c = sqlite3.connect(path)
    c.executescript(SCHEMA)
    for s, of in (("old-nas", None), ("new-nas", None), ("bk", "new-nas")):
        c.execute("INSERT INTO storage_reports (server, mode, started, copy_of) VALUES (?, 'scan', "
                  "'2026-12-20T01:30', ?)", (s, of))
    rows = [("old-nas", "/mnt/old", "ann", "ann", 5 * GB, 100, "2025-01-01"),
            ("new-nas", "/mnt/new", "ann", "ann", 5 * GB, 100, "2026-12-01"),
            ("bk", "/mnt/bk", "ann", "ann", 5 * GB, 100, "2026-12-01"),
            ("old-nas", "/mnt/old", "zoe", "zoe", 7 * GB, 70, "2025-01-01"),
            ("new-nas", "/mnt/new", "zoe-old", "zoe", 7 * GB, 70, "2026-01-01"),
            ("old-nas", "/mnt/old", "pi1", "pi1", 3 * GB, 30, "2025-01-01"),
            ("new-nas", "/mnt/new", "pi1-copy", "pi1", 3 * GB, 30, "2026-01-01"),
            ("new-nas", "/mnt/new", "shared", "zoe", 3 * GB, 30, "2026-01-01")]
    for server, path, top, owner, b, n, newest in rows:
        c.execute("INSERT INTO storage_tops (scanned_at, server, path, top, top_uid, top_owner, bytes, files, newest, "
                  "complete, stands) VALUES ('2026-12-20T01:30', ?, ?, ?, 1001, ?, ?, ?, ?, 1, 1)",
                  (server, path, top, owner, b, n, newest))
    c.commit()
    c.close()


@pytest.fixture
def world(tmp_path, monkeypatch):
    db = tmp_path / "combined.db"
    _db(db)
    monkeypatch.setattr(SU, "get_combined_db_path", lambda: db)
    monkeypatch.setattr("nomad.config.load_config", lambda *a, **k: {})
    who = {"v": {"username": "ann", "role": "viewer"}}

    async def scope(caller):
        if caller.get("role") in ("admin", "operator"):
            return None
        if caller["username"] == "pi1":
            return {"labs": [{"group": "pi1$", "name": "Lab 1", "as": "pi"}], "people": ["ann"]}
        return {"labs": [], "people": []}
    monkeypatch.setattr(SU, "lab_scope", scope)
    app = FastAPI()
    app.include_router(SU.diag_router, prefix="/api/diagnostics/storage-use", dependencies=[Depends(require_user)])
    app.include_router(SU.mine_router, prefix="/api/storage", dependencies=[Depends(require_user)])
    app.dependency_overrides[require_user] = lambda: who["v"]
    return TestClient(app), who


def _wheres(d):
    return [sorted(f"{p['server']}:{p['where']}" for p in g["places"]) for g in d["groups"]]


def test_a_person_sees_their_own_places_and_no_name(world):
    client, who = world
    d = client.get("/api/storage/me/copies").json()
    assert _wheres(d) == [["bk:/mnt/bk/ann", "new-nas:/mnt/new/ann", "old-nas:/mnt/old/ann"]]
    (g,) = d["groups"]
    assert [p["role"] for p in g["places"]] == ["kept", "backup", "also"]
    assert g["places"][1]["backup_of"] == "new-nas" and g["extra_bytes"] == 5 * GB
    assert "zoe" not in str(d) and "owners" not in g and "pi1" not in str(d)
    who["v"] = {"username": "nobody1", "role": "viewer"}
    d = client.get("/api/storage/me/copies").json()
    assert d["groups"] == [] and d["totals"]["groups"] == 0


def test_a_pi_sees_their_labs_people_and_theirs_alone(world):
    client, who = world
    who["v"] = {"username": "pi1", "role": "viewer"}
    d = client.get("/api/storage/lab/copies").json()
    assert d["labs"] == ["Lab 1"]
    assert sorted(_wheres(d)) == [["bk:/mnt/bk/ann", "new-nas:/mnt/new/ann", "old-nas:/mnt/old/ann"],
                                  ["new-nas:/mnt/new/pi1-copy", "old-nas:/mnt/old/pi1"]]
    # zoe's folders (and zoe's "shared" of pi1's size) are someone else's: not shown, not named
    assert "zoe" not in str(d) and "shared" not in str(d)
    assert all(set(g["owners"]) <= {"ann", "pi1"} for g in d["groups"])
    # leading no lab: nothing; staff: told to look in Diagnostics
    who["v"] = {"username": "ann", "role": "viewer"}
    assert client.get("/api/storage/lab/copies").json() == {"labs": [], "groups": []}
    who["v"] = {"username": "op", "role": "operator"}
    assert client.get("/api/storage/lab/copies").json()["staff"] is True


def test_staff_see_every_one_with_whose(world):
    client, who = world
    assert client.get("/api/diagnostics/storage-use/copies").status_code == 403
    who["v"] = {"username": "pi1", "role": "viewer"}
    assert client.get("/api/diagnostics/storage-use/copies").status_code == 403
    who["v"] = {"username": "op", "role": "operator"}
    d = client.get("/api/diagnostics/storage-use/copies").json()
    assert len(d["groups"]) == 3 and d["totals"]["with_more"] == 3
    owners = {r["owner"]: r["extra_bytes"] for r in d["by_owner"]}
    assert owners["zoe"] == 7 * GB and owners["ann"] == 5 * GB
    # pi1's 3 GB matches zoe's "shared" too, to the byte: one match of three places; 1.91.0: zoe's
    # is her own, not a copy of pi1's, so only pi1's second place is more
    three = next(g for g in d["groups"] if len(g["places"]) == 3 and g["backups"] == 0)
    assert sorted(three["owners"]) == ["pi1", "zoe"] and three["extra_bytes"] == 3 * GB
