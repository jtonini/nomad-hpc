# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""1.88.0: My lab > Storage, the folders a lab's NAS copies, picked by its PI.

GET /api/storage/lab/nas-copies asks each machine's gate, as the caller, for
the copies they pick (nas-copies) and each copied folder's folders
(nas-folders), with each owner's last copy from the combined database. POST
.../choose sends the choice to that machine's gate as them (nas-choose).
Staff get {"staff": true}; viewing as someone asks nothing. The demo: its
made-up copy, and a choice kept in the process.
"""
import json
import sqlite3

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from nomad.console.app.api.routes import files as FR
from nomad.console.app.api.routes import nas_copies as NC
from nomad.console.app.services import access
from nomad.console.app.services.access import require_user
from nomad.submit.gate_backup import token_of

ANN, BO = token_of("ann"), token_of("bo")


def _db(path):
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE backup_results (system TEXT, user_name TEXT, finished_at TEXT, ok INTEGER)")
    c.execute("INSERT INTO backup_results VALUES ('nas1', 'bo', '2026-12-19T23:58:00', 1)")
    c.execute("CREATE TABLE backup_systems (system TEXT, covers TEXT, place TEXT, format TEXT)")
    c.execute("INSERT INTO backup_systems VALUES ('nas1', '[\"/scratch/lab1\"]', 'hpc1:/scratch/lab1', 'nomad')")
    c.execute("CREATE TABLE storage_tops (scanned_at TEXT, server TEXT, path TEXT, top TEXT, top_owner TEXT)")
    for top, owner in (("ann", "ann"), ("bo", "bo")):
        c.execute("INSERT INTO storage_tops VALUES ('2026-12-20T01:30', 'hpc1', '/scratch/lab1', ?, ?)", (top, owner))
    c.commit()
    c.close()


@pytest.fixture
def world(tmp_path, monkeypatch):
    db = tmp_path / "combined.db"
    _db(db)
    monkeypatch.setattr("nomad.console.app.services.database.get_combined_db_path", lambda: db)
    who = {"v": {"username": "pi1", "role": "viewer"}}

    async def scope(caller):
        if caller.get("role") in ("admin", "operator"):
            return None
        if caller["username"] == "pi1":
            return {"labs": [{"group": "pi1$", "name": "Lab 1", "as": "pi"}], "people": ["ann", "bo"]}
        return {"labs": [], "people": []}
    monkeypatch.setattr(access, "lab_scope", scope)
    asked, sent = [], []

    class Remote:
        @staticmethod
        def site_named(sites, name):
            return next((s for s in sites if s["name"] == name), None)

        @staticmethod
        def call(site, op, user, hub, timeout=None, body=None, **opts):
            sent.append((site["name"], op, user, json.loads(body), opts))
            return {"ok": True, "saved": "2026-12-20T09:00:00"}

    sites = [{"name": "hpc1"}, {"name": "ws1"}, {"name": "old"}]
    monkeypatch.setattr(NC, "_gate_sites", lambda user=None: (Remote, sites, {}))

    async def ask(remote, site, hub, user, op, timeout, data=None, **opts):
        asked.append((site["name"], op, user, opts))
        if site["name"] == "old":
            return {"ok": False, "error": "not something the gate does: nas-copies"}
        if op == "nas-copies":
            if site["name"] == "ws1":
                return {"ok": True, "copies": []}
            return {"ok": True, "copies": [{"name": "nas1", "roots": ["/scratch/lab1"], "at": "23:40",
                                            "until_chosen": "nothing", "on": "fs1:/scratch"}]}
        return {"ok": True, "chose": True, "saved": "2026-12-19T10:00:00", "files": False, "more": False,
                "entries": [{"id": ANN, "name": "ann", "owner": "ann", "chosen": False},
                            {"id": BO, "name": "bo", "owner": "bo", "chosen": True},
                            {"id": "@files", "name": "notes.txt", "owner": "pi1", "chosen": False}]}
    monkeypatch.setattr(FR, "_ask", ask)

    async def audit(*a, **kw):
        return None
    monkeypatch.setattr(FR, "_audit", audit)
    app = FastAPI()
    app.include_router(NC.router, prefix="/api/storage/lab/nas-copies", dependencies=[Depends(require_user)])
    app.dependency_overrides[require_user] = lambda: who["v"]
    return TestClient(app), who, asked, sent


def test_a_pi_sees_the_copies_they_pick(world):
    client, who, asked, _sent = world
    d = client.get("/api/storage/lab/nas-copies").json()
    assert "problems" not in d                                  # an older gate: left out, not a problem
    (c,) = d["copies"]
    assert (c["site"], c["nas"], c["at"], c["until_chosen"], c["chose"]) == ("hpc1", "nas1", "23:40", "nothing", True)
    (r,) = c["roots"]
    assert r["root"] == "/scratch/lab1" and r["has_files"] is True and r["files"] is False
    assert [(f["name"], f["chosen"]) for f in r["folders"]] == [("ann", False), ("bo", True)]
    assert r["folders"][1]["last"] == {"at": "2026-12-19T23:58:00", "ok": True} and r["folders"][0]["last"] is None
    assert ("hpc1", "nas-folders", "pi1", {"nas": "nas1", "root": "/scratch/lab1"}) in asked
    assert all(user == "pi1" for _s, _op, user, _o in asked)    # each gate is asked as the PI


def test_the_choice_goes_to_that_machine_as_the_pi(world):
    client, _who, _asked, sent = world
    body = {"site": "hpc1", "nas": "nas1", "roots": {"/scratch/lab1": {"files": False, "folders": [BO, ANN]}}}
    r = client.post("/api/storage/lab/nas-copies/choose", json=body)
    assert r.status_code == 200 and r.json() == {"ok": True, "saved": "2026-12-20T09:00:00", "chosen": 2}
    site, op, user, sent_body, opts = sent[-1]
    assert (site, op, user, opts) == ("hpc1", "nas-choose", "pi1", {"nas": "nas1"})
    assert sent_body == {"roots": {"/scratch/lab1": {"files": False, "folders": sorted([ANN, BO])}}}
    for bad in ({**body, "roots": {"/scratch/lab1": {"folders": ["ann"]}}}, {"site": "hpc1", "nas": "nas1"}):
        assert client.post("/api/storage/lab/nas-copies/choose", json=bad).status_code == 422
    assert client.post("/api/storage/lab/nas-copies/choose", json={**body, "site": "elsewhere"}).status_code == 404


def test_others_are_asked_nothing(world):
    client, who, asked, sent = world
    for v, want in (({"username": "olive", "role": "operator"}, {"staff": True, "copies": []}),
                    ({"username": "pi1", "role": "viewer", "view_as_by": "olive"}, {"read_only": True, "copies": []}),
                    ({"username": "ann", "role": "viewer"}, {"copies": []})):
        who["v"] = v
        assert client.get("/api/storage/lab/nas-copies").json() == want
        r = client.post("/api/storage/lab/nas-copies/choose", json={"site": "hpc1", "nas": "nas1", "roots": {}})
        assert r.status_code == 403
    assert asked == [] and sent == []


def test_the_demo_keeps_a_choice_in_the_process(world, monkeypatch):
    client, _who, asked, sent = world
    monkeypatch.setattr(NC, "_demo", lambda: True)
    NC._demo_choice.clear()
    (c,) = client.get("/api/storage/lab/nas-copies").json()["copies"]
    assert c["nas"] == "nas1" and c["until_chosen"] == "everything" and c["chose"] is False and c["demo"] is True
    assert [(f["name"], f["chosen"]) for f in c["roots"][0]["folders"]] == [("ann", True), ("bo", True)]
    body = {"site": "hpc1", "nas": "nas1", "roots": {"/scratch/lab1": {"files": False, "folders": [BO]}}}
    got = client.post("/api/storage/lab/nas-copies/choose", json=body).json()
    assert got["ok"] and got["demo"] is True and got["chosen"] == 1
    (c,) = client.get("/api/storage/lab/nas-copies").json()["copies"]
    assert c["chose"] is True and [(f["name"], f["chosen"]) for f in c["roots"][0]["folders"]] == [("ann", False),
                                                                                                ("bo", True)]
    assert asked == [] and sent == []
    NC._demo_choice.clear()
