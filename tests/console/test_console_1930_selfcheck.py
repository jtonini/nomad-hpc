# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""1.93.0: Check it yourself in the Console's In more than one place.

Each place of a match a person is shown gets the machines of their labs (and
the seen_on ones) that show it, the command that takes its fingerprint
there, and nomad's own fingerprint; a machine showing two places, their
comparisons. Staff: every machine."""
import socket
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
    for s in ("old-nas", "new-nas"):
        c.execute("INSERT INTO storage_reports (server, mode, started) VALUES (?, 'scan', '2026-12-20T01:30')", (s,))
    for server, path in (("old-nas", "/mnt/old"), ("new-nas", "/mnt/new")):
        c.execute("INSERT INTO storage_tops (scanned_at, server, path, top, top_uid, top_owner, bytes, files, newest, "
                  "complete, stands, fingerprint) VALUES ('2026-12-20T01:30', ?, ?, 'ann', 1001, 'ann', ?, 100, "
                  "'2026-12-01', 1, 1, ?)", (server, path, 5 * GB, "md5:" + "ab" * 16))
    c.execute("CREATE TABLE workstation_state (hostname TEXT, timestamp TEXT, department TEXT)")
    c.execute("INSERT INTO workstation_state VALUES ('ws1', datetime('now'), 'lab1$')")
    c.execute("INSERT INTO workstation_state VALUES ('ws2', datetime('now'), 'lab2$')")
    c.execute("CREATE TABLE workstation_mount_state (id INTEGER PRIMARY KEY, timestamp TEXT, hostname TEXT, "
              "mountpoint TEXT, fstype TEXT, source TEXT, is_mounted INTEGER, is_responsive INTEGER)")
    for host, mp, src in (("ws1", "/old", "old-nas:/mnt/old"), ("ws1", "/new", "new-nas:/mnt/new"),
                          ("ws2", "/old", "old-nas:/mnt/old")):
        c.execute("INSERT INTO workstation_mount_state (timestamp, hostname, mountpoint, source, is_mounted, "
                  "is_responsive) VALUES (datetime('now'), ?, ?, ?, 1, 1)", (host, mp, src))
    c.execute("CREATE TABLE group_membership (username TEXT, group_name TEXT, source_site TEXT, cluster TEXT, "
              "collected_at TEXT, has_account INTEGER)")
    c.execute("INSERT INTO group_membership VALUES ('ann', 'lab1$', 's', 's', datetime('now'), 1)")
    c.commit()
    c.close()


@pytest.fixture
def world(tmp_path, monkeypatch):
    db = tmp_path / "combined.db"
    _db(db)
    monkeypatch.setattr(SU, "get_combined_db_path", lambda: db)
    monkeypatch.setattr("nomad.config.load_config", lambda *a, **k: {})

    def no_dns(name):
        raise OSError("no DNS in tests")
    monkeypatch.setattr(socket, "gethostbyname_ex", no_dns)
    who = {"v": {"username": "ann", "role": "viewer"}}

    async def scope(caller):
        if caller.get("role") in ("admin", "operator"):
            return None
        return {"labs": [], "people": []}
    monkeypatch.setattr(SU, "lab_scope", scope)
    app = FastAPI()
    app.include_router(SU.diag_router, prefix="/api/diagnostics/storage-use", dependencies=[Depends(require_user)])
    app.include_router(SU.mine_router, prefix="/api/storage", dependencies=[Depends(require_user)])
    app.dependency_overrides[require_user] = lambda: who["v"]
    return TestClient(app), who


def test_a_person_gets_the_commands_on_their_labs_machine(world):
    client, who = world
    d = client.get("/api/storage/me/copies").json()
    (g,) = d["groups"]
    checks = {p["server"]: p["check"] for p in g["places"]}
    assert checks["old-nas"]["on"] == [{"machine": "ws1", "path": "/old/ann"}]          # ws2 is another lab's
    assert checks["new-nas"]["on"] == [{"machine": "ws1", "path": "/new/ann"}]
    assert checks["old-nas"]["command"].startswith("cd /old/ann && find . -xdev -type f")
    assert checks["old-nas"]["fingerprint"] == "ab" * 6
    assert g["together"]["machine"] == "ws1" and sorted(g["together"]["paths"]) == ["/new/ann", "/old/ann"]
    assert "ws2" not in str(d)


def test_staff_get_every_machine(world):
    client, who = world
    who["v"] = {"username": "adam", "role": "admin"}
    d = client.get("/api/diagnostics/storage-use/copies").json()
    on = {p["server"]: {x["machine"] for x in p["check"]["on"]} for p in d["groups"][0]["places"]}
    assert on == {"old-nas": {"ws1", "ws2"}, "new-nas": {"ws1"}}
