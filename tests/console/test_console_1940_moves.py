# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""1.94.0: a lab's research assistants pick what its NAS copies, as its PI.

GET /api/storage/lab/nas-copies gives a research assistant their PI's copies
(asked of the gate as the PI), marked "as": "assistant", without the PI's own
folders. POST .../choose with "lead" merges the assistant's choice into the
PI's: the PI's own folders and the loose files stay as the PI chose. Only a
lab's PI, or its assistants, pick; nobody picks for a PI who isn't theirs.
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

ANN, BO, PIDATA = token_of("ann"), token_of("bo"), token_of("pi-data")


def _db(path):
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE backup_results (system TEXT, user_name TEXT, finished_at TEXT, ok INTEGER)")
    c.execute("CREATE TABLE backup_systems (system TEXT, covers TEXT, place TEXT, format TEXT)")
    c.execute("INSERT INTO backup_systems VALUES ('nas1', '[\"/scratch/lab1\"]', 'hpc1:/scratch/lab1', 'nomad')")
    c.execute("CREATE TABLE storage_tops (scanned_at TEXT, server TEXT, path TEXT, top TEXT, top_owner TEXT)")
    for top, owner in (("ann", "ann"), ("bo", "bo"), ("pi-data", "pi1")):
        c.execute("INSERT INTO storage_tops VALUES ('2026-12-20T01:30', 'hpc1', '/scratch/lab1', ?, ?)", (top, owner))
    c.commit()
    c.close()


@pytest.fixture
def world(tmp_path, monkeypatch):
    db = tmp_path / "combined.db"
    _db(db)
    monkeypatch.setattr("nomad.console.app.services.database.get_combined_db_path", lambda: db)
    who = {"v": {"username": "ra1", "role": "viewer"}}
    state = {"more": False, "error": None}

    async def scope(caller):
        if caller.get("role") in ("admin", "operator"):
            return None
        if caller["username"] == "pi1":
            return {"labs": [{"group": "pi1$", "name": "Lab 1", "as": "pi"}], "people": ["ann", "bo", "ra1"]}
        if caller["username"] == "ra1":
            return {"labs": [{"group": "pi1$", "name": "Lab 1", "as": "assistant"}], "people": ["ann", "bo"]}
        return {"labs": [], "people": []}
    monkeypatch.setattr(access, "lab_scope", scope)
    monkeypatch.setattr(NC, "_leaders", lambda groups: {g: ["pi1"] for g in groups})
    asked, sent, audits = [], [], []

    class Remote:
        @staticmethod
        def site_named(sites, name):
            return next((s for s in sites if s["name"] == name), None)

        @staticmethod
        def call(site, op, user, hub, timeout=None, body=None, **opts):
            sent.append((site["name"], op, user, json.loads(body), opts))
            return {"ok": True, "saved": "2026-12-20T09:00:00"}

    monkeypatch.setattr(NC, "_gate_sites", lambda user=None: (Remote, [{"name": "hpc1"}], {}))

    async def ask(remote, site, hub, user, op, timeout, data=None, **opts):
        asked.append((site["name"], op, user, opts))
        if op == "nas-copies":
            return {"ok": True, "copies": [{"name": "nas1", "roots": ["/scratch/lab1"], "at": "23:40",
                                            "until_chosen": "nothing", "on": "fs1:/scratch"}]}
        if state["error"]:
            return {"ok": False, "error": state["error"]}
        return {"ok": True, "chose": True, "saved": "2026-12-19T10:00:00", "files": True, "more": state["more"],
                "entries": [{"id": ANN, "name": "ann", "owner": "ann", "chosen": False},
                            {"id": BO, "name": "bo", "owner": "bo", "chosen": True},
                            {"id": PIDATA, "name": "pi-data", "owner": "pi1", "chosen": True},
                            {"id": "@files", "name": "notes.txt", "owner": "pi1", "chosen": True}]}
    monkeypatch.setattr(FR, "_ask", ask)

    async def audit(*a, **kw):
        audits.append((a, kw))
    monkeypatch.setattr(FR, "_audit", audit)
    app = FastAPI()
    app.include_router(NC.router, prefix="/api/storage/lab/nas-copies", dependencies=[Depends(require_user)])
    app.dependency_overrides[require_user] = lambda: who["v"]
    return TestClient(app), who, asked, sent, state, audits


def test_an_assistant_sees_the_pis_copies_without_the_pis_own_folders(world):
    client, _who, asked, _sent, _state, _audits = world
    (c,) = client.get("/api/storage/lab/nas-copies").json()["copies"]
    assert (c["site"], c["nas"], c["lead"], c["as"]) == ("hpc1", "nas1", "pi1", "assistant")
    assert [(f["name"], f["chosen"]) for f in c["roots"][0]["folders"]] == [("ann", False), ("bo", True)]
    assert asked and all(user == "pi1" for _s, _op, user, _o in asked)     # each gate is asked as the PI


def test_the_pi_still_sees_their_own(world):
    client, who, _asked, _sent, _state, _audits = world
    who["v"] = {"username": "pi1", "role": "viewer"}
    (c,) = client.get("/api/storage/lab/nas-copies").json()["copies"]
    assert (c["lead"], c["as"]) == ("pi1", "pi")
    assert [f["name"] for f in c["roots"][0]["folders"]] == ["ann", "bo", "pi-data"]


def test_an_assistants_choice_keeps_the_pis_own_folders_and_files(world):
    client, _who, _asked, sent, _state, audits = world
    # ann on, bo off; the PI's own folder and the loose files aren't the assistant's to change
    body = {"site": "hpc1", "nas": "nas1", "lead": "pi1", "roots": {"/scratch/lab1": {"files": False, "folders": [ANN, PIDATA]}}}
    r = client.post("/api/storage/lab/nas-copies/choose", json=body)
    assert r.status_code == 200, r.text
    site, op, user, sent_body, opts = sent[-1]
    assert (site, op, user, opts) == ("hpc1", "nas-choose", "pi1", {"nas": "nas1"})
    assert sent_body == {"roots": {"/scratch/lab1": {"files": True, "folders": sorted([ANN, PIDATA])}}}
    body["roots"]["/scratch/lab1"]["folders"] = [ANN]          # leaving the PI's folder out doesn't drop it
    assert client.post("/api/storage/lab/nas-copies/choose", json=body).status_code == 200
    assert sent[-1][3]["roots"]["/scratch/lab1"]["folders"] == sorted([ANN, PIDATA])
    assert audits                                               # who picked is written down


def test_nobody_picks_for_a_pi_who_isnt_theirs(world):
    client, who, _asked, sent, _state, _audits = world
    body = {"site": "hpc1", "nas": "nas1", "lead": "pi2", "roots": {"/scratch/lab1": {"files": False, "folders": [ANN]}}}
    assert client.post("/api/storage/lab/nas-copies/choose", json=body).status_code == 403
    who["v"] = {"username": "ann", "role": "viewer"}            # a lab member, neither PI nor assistant
    assert client.get("/api/storage/lab/nas-copies").json() == {"copies": []}
    assert client.post("/api/storage/lab/nas-copies/choose", json={**body, "lead": "pi1"}).status_code == 403
    who["v"] = {"username": "ra1", "role": "viewer", "view_as_by": "olive"}   # staff viewing as them
    assert client.post("/api/storage/lab/nas-copies/choose", json={**body, "lead": "pi1"}).status_code == 403
    assert sent == []


def test_a_choice_read_only_in_part_changes_nothing(world):
    client, _who, _asked, sent, state, _audits = world
    body = {"site": "hpc1", "nas": "nas1", "lead": "pi1", "roots": {"/scratch/lab1": {"files": False, "folders": [ANN]}}}
    state["more"] = True                                        # a list cut short hides some of the PI's choice
    assert client.post("/api/storage/lab/nas-copies/choose", json=body).status_code == 409
    state["more"], state["error"] = False, "the NAS didn't answer"
    assert client.post("/api/storage/lab/nas-copies/choose", json=body).status_code == 502
    assert sent == []


def test_merge_by_itself():
    now = {"/a": {"files": True, "folders": ["@p", "@x"]}, "/b": {"files": False, "folders": ["@y"]}}
    owners = {"/a": {"@p": "pi1", "@x": "ann", "@z": "bo"}, "/b": {"@y": "bo"}}
    got = NC._merge({"/a": {"files": False, "folders": ["@z"]}}, now, "pi1", owners)
    assert got == {"/a": {"files": True, "folders": ["@p", "@z"]}, "/b": {"files": False, "folders": ["@y"]}}
    shown = NC._for_assistant({"roots": [{"root": "/a", "folders": [{"id": "@p", "owner": "pi1"},
                                                                     {"id": "@x", "owner": "ann"}]}]}, "pi1")
    assert [f["id"] for f in shown["roots"][0]["folders"]] == ["@x"]


def test_the_demo_assistant_adds_to_the_pis_choice(world, monkeypatch):
    client, _who, asked, sent, _state, _audits = world
    monkeypatch.setattr(NC, "_demo", lambda: True)
    NC._demo_choice.clear()
    (c,) = client.get("/api/storage/lab/nas-copies").json()["copies"]
    assert (c["lead"], c["as"]) == ("pi1", "assistant")
    assert [f["name"] for f in c["roots"][0]["folders"]] == ["ann", "bo"]
    body = {"site": "hpc1", "nas": "nas1", "lead": "pi1", "roots": {"/scratch/lab1": {"files": False, "folders": [ANN]}}}
    assert client.post("/api/storage/lab/nas-copies/choose", json=body).json()["demo"] is True
    kept = NC._demo_choice[("pi1", "nas1")]["/scratch/lab1"]
    assert set(kept["folders"]) == {ANN, PIDATA} and kept["files"] is True   # bo off; the PI's own kept
    assert asked == [] and sent == []
    NC._demo_choice.clear()


# -- My lab > Storage's own storage, for an assistant too (1.94.0) ------------------------

from tests.console.test_console_1780_cleanup import LAB, client  # noqa: E402, F401


def test_whole_servers_are_the_labs_own_for_an_assistant_too(client):  # noqa: F811
    c, scope = client
    # nas1 the lab's whole; hpc1 only an export its machines mount: shared, as before
    scope["v"] = {"labs": [dict(LAB, **{"as": "assistant"})], "people": ["ann"], "storage_whole": [],
                  "storage_own": ["nas1"], "storage": ["hpc1", "nas1"]}
    got = c.get("/api/storage/lab/cleanup").json()
    assert [(r["person"], r["server"], r["own"]) for r in got["rows"]] == [("ann", "hpc1", False), ("ann", "nas1", True)]
    assert [d["server"] for d in got["devices"]] == ["nas1"] and got["can_move"] is True
    scope["v"] = dict(scope["v"], storage_own=[])            # without it, nothing of nas1's is called the lab's
    got = c.get("/api/storage/lab/cleanup").json()
    assert got["devices"] == [] and all(not r["own"] for r in got["rows"])
