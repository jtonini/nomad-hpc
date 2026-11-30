"""Fix 139: copying between machines, lab workstations in My files (nomad 1.58.0).

    python -m pytest -q tests/console/test_console_fix139.py

A person copies a file or a whole folder of theirs from one machine to
another; the hub does it, as them on both, through each machine's gate, and
goes on with the browser closed. Lab workstations with the gate alone are
machines too, offered to staff and to the members of their lab only.
"""
import json
import os
import threading
import time
from types import SimpleNamespace

import pytest
from nomad.console.app.api.routes import files as files_routes
from nomad.console.app.services.access import require_user
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

SITES = [{"name": "c1", "host": "c1.example.edu", "submit": "gate", "edit": True}]


@pytest.fixture
def world(monkeypatch, tmp_path):
    from nomad.console.app.api.routes import auth, submit
    from nomad.submit import copies as C
    from nomad.submit import gate
    from nomad.submit import remote as real
    monkeypatch.setattr(gate, "MIN_UID", 0)
    roots = {"c1": tmp_path / "c1", "ws-kim": tmp_path / "ws-kim", "ws-pat": tmp_path / "ws-pat"}
    for r in roots.values():
        (r / "home" / "amy").mkdir(parents=True)
    lock = threading.Lock()
    calls = []

    def call(site, op, user, hub=None, *, timeout=None, data=None, **o):
        """The machine's gate, its own code, in this process (as whoever runs the tests)."""
        root = roots[site["name"]]
        calls.append((site["name"], op, user))
        with lock:
            try:
                if op == "version":
                    return {"ok": True, "home": str(root / "home" / user)}
                if op == "ls":
                    return {"ok": True, **gate.listing(o["dir"])}
                if op == "tree":
                    return {"ok": True, **gate.tree(o["dir"], int(o.get("most", gate.MAX_TREE)))}
                if op == "mkdir":
                    return {"ok": True, **gate.new_folder(o["dir"])}
                if op == "put-status":
                    return {"ok": True, **gate.put_status(o["path"], o["upload"])}
                if op == "put-cancel":
                    return {"ok": True, **gate.put_cancel(o["path"], o["upload"])}
                if op == "put":
                    return {"ok": True, **gate.put(o["path"], o["upload"], data, offset=int(o["offset"]),
                                                   total=int(o["total"]), piece_sha=gate._sha(data),
                                                   sha=o.get("sha256"), replace=bool(o.get("replace")))}
                if op == "get":
                    return {"ok": True, **gate.get_piece(o["path"], int(o.get("offset", 0)),
                                                         int(o.get("length", gate.GET_PIECE)))}
            except gate.Refused as e:
                return {**e.said, "ok": False, "error": str(e)}
        return {"ok": False, "error": f"not something the gate does: {op}"}

    fake = SimpleNamespace(hub_sites=lambda: (SITES, {}), mode=real.mode, editing=real.editing,
                           site_named=real.site_named, call=call)
    monkeypatch.setattr(files_routes, "_remote", lambda: fake)
    files_routes._home_cache.clear()
    files_routes._copies.update(store=None, runner=None)
    config = {"console": {"files": {
        "open": "everyone",
        "machines": [{"name": "ws-kim", "host": "ws-kim.example.edu"},
                     {"name": "ws-pat", "host": "ws-pat.example.edu", "groups": ["pat$"]}]}}}
    monkeypatch.setattr(files_routes, "_config", lambda: config)
    monkeypatch.setattr(files_routes, "_data_dir", lambda: str(tmp_path / "console"))
    member = {"groups": {"kim$"}}
    monkeypatch.setattr(files_routes, "_groups_and_labs",
                        lambda F, s, user: (member["groups"], {"ws-kim": "kim$", "ws-pat": "pat$"}))
    monkeypatch.setattr(submit, "submit_open", lambda: "everyone")
    monkeypatch.setattr(auth, "_load_users", lambda: {"amy": {"source": "directory"}})
    said = {"lately": True}

    def confirmed(request, credentials, user):
        if not said["lately"]:
            raise HTTPException(status_code=428, detail={"confirm": "password", "message": "Confirm it's you"})
    monkeypatch.setattr(files_routes, "_confirmed", confirmed)
    audit = []

    async def log_action(user, action, target="", details="{}"):
        audit.append((user, action, target, json.loads(details)))
    monkeypatch.setattr("nomad.console.app.models.activity.log_action", log_action)
    who = {"username": "amy", "role": "viewer", "via": "directory"}
    app = FastAPI()
    app.include_router(files_routes.router, prefix="/api/files")
    app.dependency_overrides[require_user] = lambda: who
    yield SimpleNamespace(client=TestClient(app), who=who, audit=audit, said=said, config=config, roots=roots,
                          member=member, calls=calls, C=C)
    files_routes._copies.update(store=None, runner=None)


def _home(w, site):
    return w.roots[site] / "home" / "amy"


def _wait(w, cid, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        got = w.client.get("/api/files/copies").json()
        c = next(x for x in got["copies"] if x["id"] == cid)
        if not c["going"]:
            return c
        time.sleep(0.1)
    raise AssertionError("the copy didn't end")


def test_a_labs_machines_for_its_members_and_staff(world):
    c = world.client
    got = c.get("/api/files/config").json()
    assert [x["name"] for x in got["clusters"]] == ["c1", "ws-kim"]                 # not ws-pat: not their lab
    assert got["clusters"][1]["machine"] is True and "machine" not in got["clusters"][0]
    assert got["copy"] is True and got["copy_max_bytes"] == 200 * 1000 ** 3
    assert c.get("/api/files/start?site=ws-kim").json()["home"] == str(_home(world, "ws-kim"))
    assert c.get("/api/files/start?site=ws-pat").status_code == 404
    world.member["groups"] = set()                                                    # left the lab
    assert [x["name"] for x in c.get("/api/files/config").json()["clusters"]] == ["c1"]
    assert c.get("/api/files/ls?site=ws-kim&dir=/x").status_code == 404
    world.who.update(role="operator")                                                 # staff: every one
    assert [x["name"] for x in c.get("/api/files/config").json()["clusters"]] == ["c1", "ws-kim", "ws-pat"]


def test_a_folder_copied_from_a_workstation_to_the_cluster(world):
    src = _home(world, "ws-kim") / "project"
    (src / "inputs").mkdir(parents=True)
    (src / "inputs" / "a.dat").write_bytes(os.urandom(3 * 1024 * 1024))
    (src / "run.sh").write_text("#!/bin/bash\n")
    (src / ".secret").write_text("never")
    body = {"from_site": "ws-kim", "from_path": str(src), "kind": "folder", "to_site": "c1",
            "to_dir": str(_home(world, "c1"))}
    world.said["lately"] = False
    r = world.client.post("/api/files/copy", json=body)
    assert r.status_code == 428 and not world.audit                                   # say it is them first
    world.said["lately"] = True
    r = world.client.post("/api/files/copy", json=body)
    assert r.status_code == 200, r.text
    cid = r.json()["copy"]["id"]
    c = _wait(world, cid)
    assert c["state"] == "done" and c["files_done"] == 2 and c["left_out"] == {"hidden": 1}
    dst = _home(world, "c1") / "project"
    assert (dst / "inputs" / "a.dat").read_bytes() == (src / "inputs" / "a.dat").read_bytes()
    assert (dst / "run.sh").exists() and not (dst / ".secret").exists()
    actions = [a[1] for a in world.audit]
    assert actions[0] == "files_copy" and "files_copy_end" in actions
    end = next(a for a in world.audit if a[1] == "files_copy_end")
    assert end[3]["state"] == "done" and end[3]["files_done"] == 2
    # all of it done as them, on both
    assert {(s, u) for s, op, u in world.calls if op in ("tree", "get", "put")} == {("ws-kim", "amy"), ("c1", "amy")}
    # again: everything there, so skipped (the default)
    c2 = _wait(world, world.client.post("/api/files/copy", json=body).json()["copy"]["id"])
    assert c2["state"] == "done" and c2["files_skipped"] == 2 and len(c2["problems"]) == 2
    assert world.client.post(f"/api/files/copies/{cid}/again").status_code == 409       # nothing to do again


def test_what_isnt_asked(world):
    c = world.client
    home = str(_home(world, "c1"))
    (_home(world, "c1") / "d").mkdir()
    (_home(world, "c1") / "f.txt").write_text("x")
    into_itself = {"from_site": "c1", "from_path": f"{home}/d", "kind": "folder", "to_site": "c1",
                   "to_dir": f"{home}/d"}
    assert c.post("/api/files/copy", json=into_itself).status_code == 422
    same_folder = {"from_site": "c1", "from_path": f"{home}/f.txt", "kind": "file", "to_site": "c1",
                   "to_dir": home}
    assert "Keep both" in c.post("/api/files/copy", json=same_folder).json()["detail"]
    kept = c.post("/api/files/copy", json={**same_folder, "if_there": "keep"})
    assert kept.status_code == 200
    assert _wait(world, kept.json()["copy"]["id"])["state"] == "done"
    assert (_home(world, "c1") / "f (2).txt").read_text() == "x"
    hidden = {**same_folder, "from_path": f"{home}/.ssh"}
    assert c.post("/api/files/copy", json=hidden).status_code == 422
    not_theirs = {**same_folder, "to_site": "ws-pat"}
    assert c.post("/api/files/copy", json=not_theirs).status_code == 404
    assert c.post("/api/files/copy", json={**same_folder, "kind": "link"}).status_code == 422
    world.config["console"]["files"]["copy"] = False
    assert c.get("/api/files/config").json()["copy"] is False
    assert c.post("/api/files/copy", json={**same_folder, "if_there": "keep"}).status_code == 403
    world.who.update(view_as_by="rcadmin")
    assert c.post("/api/files/copy", json={**same_folder, "if_there": "keep"}).status_code == 403


def test_theirs_alone_and_stopping(world):
    c = world.client
    store, _runner = files_routes._store_and_runner()
    other = store.add("pat", "c1", "/x/y", "file", "c1", "/z")
    mine = c.get("/api/files/copies").json()["copies"]
    assert all(x["id"] != other for x in mine)
    assert c.post(f"/api/files/copies/{other}/cancel").status_code == 404
    assert c.post(f"/api/files/copies/{other}/again").status_code == 404
    # one of theirs, stopped while it waits (the runner held back meanwhile)
    _runner.at_once = 0
    waiting = store.add("amy", "c1", str(_home(world, "c1") / "nothing"), "file", "c1", "/z")
    r = c.post(f"/api/files/copies/{waiting}/cancel")
    assert r.status_code == 200 and r.json()["state"] == "cancelled"
    assert any(a[1] == "files_copy_cancel" for a in world.audit)
    assert c.post(f"/api/files/copies/{waiting}/cancel").status_code == 404          # ended
    _runner.at_once = 2
    # started again: it goes, and fails (no such file), saying why
    assert c.post(f"/api/files/copies/{waiting}/again").status_code == 200
    _runner.wake()
    got = _wait(world, waiting)
    assert got["state"] == "failed" and "No such file" in got["error"]
