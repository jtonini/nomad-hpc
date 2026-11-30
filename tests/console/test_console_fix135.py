"""Fix 135: My files (nomad 1.55.0's nomad.submit.files and the gate's put/get).

    python -m pytest -q tests/console/test_console_fix135.py

A person puts files of theirs on a cluster from the browser and takes them
back, as themselves, through the cluster's gate: only where its gate has
editing on, both sides; sending asks them to say it is them when they start
a file; pieces go through, nothing is kept here; a download link is good
once, for its person.
"""
import base64
import hashlib
from types import SimpleNamespace

import pytest
from nomad.console.app.api.routes import files as files_routes
from nomad.console.app.services.access import require_user
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

SITES = [{"name": "c1", "host": "c1.example.edu", "submit": "gate", "edit": True},
         {"name": "c2", "host": "c2.example.edu", "submit": "gate"},              # editing off
         {"name": "c3", "host": "c3.example.edu", "submit": "copy", "edit": True}]


def _h(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


class Gate:
    """The cluster's gate, in memory: what put and get would do there."""

    def __init__(self):
        self.files = {"/home/amy/run/out.dat": b"results " * 5}
        self.parts = {}
        self.calls = []

    def call(self, site, op, user, hub=None, *, timeout=None, data=None, **o):
        self.calls.append((site["name"], op, user, {k: v for k, v in o.items()}, len(data or b"")))
        if op == "version":
            return {"ok": True, "home": f"/home/{user}"}
        if op == "ls":
            return {"ok": True, "dir": o["dir"], "entries": [{"name": "out.dat", "kind": "file", "size": 40}]}
        if op == "mkdir":
            return {"ok": True, "dir": o["dir"]}
        if op == "put-status":
            return {"ok": True, "have": len(self.parts.get(o["upload"], b"")), "exists": o["path"] in self.files}
        if op == "put-cancel":
            return {"ok": True, "removed": self.parts.pop(o["upload"], None) is not None}
        if op == "put":
            if o["offset"] == 0 and o["path"] in self.files and not o.get("replace"):
                return {"ok": False, "exists": True, "error": "there already"}
            have = self.parts.get(o["upload"], b"")[:o["offset"]] + data
            self.parts[o["upload"]] = have
            if len(have) < o["total"]:
                return {"ok": True, "have": len(have), "done": False}
            if _h(have) != o["sha256"]:
                self.parts.pop(o["upload"])
                return {"ok": False, "have": 0, "error": "didn't arrive whole"}
            self.files[o["path"]] = self.parts.pop(o["upload"])
            return {"ok": True, "done": True, "have": len(have), "size": len(have), "sha256": _h(have)}
        if op == "get":
            blob = self.files.get(o["path"])
            if blob is None:
                return {"ok": False, "error": f"{o['path']}: No such file or directory"}
            at, n = o.get("offset", 0), o.get("length", 8)
            piece = blob[at:at + n]
            return {"ok": True, "size": len(blob), "version": f"v{len(blob)}", "length": len(piece),
                    "sha256": _h(piece), "data": base64.b64encode(piece).decode()}
        return {"ok": False, "error": f"not something the gate does: {op}"}


@pytest.fixture
def world(monkeypatch):
    from nomad.console.app.api.routes import auth, submit
    from nomad.submit import remote as real
    gate = Gate()
    fake = SimpleNamespace(hub_sites=lambda: (SITES, {}), mode=real.mode, editing=real.editing,
                           site_named=real.site_named, call=gate.call)
    monkeypatch.setattr(files_routes, "_remote", lambda: fake)
    files_routes._home_cache.clear()
    files_routes._started.clear()
    files_routes._tickets.clear()
    config = {"console": {"files": {"max_mb": 2, "piece_mb": 1, "sites": {"c1": {"login": "login.c1.example.edu"}}}}}
    monkeypatch.setattr(files_routes, "_config", lambda: config)
    monkeypatch.setattr(submit, "submit_open", lambda: "staff")
    monkeypatch.setattr(auth, "_load_users", lambda: {"amy": {"source": "directory"}, "pat": {"source": "sso"}})
    said = {"lately": False}

    def confirmed(request, credentials, user):
        if not said["lately"]:
            raise HTTPException(status_code=428, detail={"confirm": "password", "message": "Confirm it's you"})
    monkeypatch.setattr(files_routes, "_confirmed", confirmed)
    audit = []

    async def log_action(user, action, target="", details="{}"):
        audit.append((user, action, target))
    monkeypatch.setattr("nomad.console.app.models.activity.log_action", log_action)
    who = {"username": "amy", "role": "operator", "via": "directory"}
    app = FastAPI()
    app.include_router(files_routes.router, prefix="/api/files")
    app.dependency_overrides[require_user] = lambda: who
    return SimpleNamespace(client=TestClient(app), who=who, gate=gate, audit=audit, said=said, config=config)


def test_only_where_both_sides_say_so(world):
    got = world.client.get("/api/files/config").json()
    assert got["may"] and got["max_mb"] == 2 and got["piece"] == 1024 * 1024
    assert got["clusters"] == [{"name": "c1", "login": "login.c1.example.edu"}]        # not c2 (edit off), c3 (copy)
    assert world.client.get("/api/files/start?site=c2").status_code == 404
    start = world.client.get("/api/files/start?site=c1").json()
    assert start["home"] == "/home/amy" and start["folders"] == ["/home/amy"]
    # a viewer, while it is staff's: said why, nothing asked of the cluster
    world.who.update(role="viewer")
    got = world.client.get("/api/files/config").json()
    assert got["may"] is False and "scp or rsync" in got["why"]
    said = world.client.get("/api/files/ls?site=c1&dir=/home/amy").json()          # said in the answer
    assert said["ok"] is False and said["may"] is False and "scp or rsync" in said["error"]
    assert world.gate.calls == [("c1", "version", "amy", {}, 0)]                       # nothing more asked of it
    assert world.client.post("/api/files/mkdir", json={"site": "c1", "dir": "/home/amy/x"}).status_code == 403
    world.config["console"]["files"]["open"] = "everyone"
    assert world.client.get("/api/files/config").json()["may"] is True
    world.who.update(view_as_by="rcadmin")
    assert "read only" in world.client.get("/api/files/ls?site=c1&dir=/home/amy").json()["error"]
    assert world.client.post("/api/files/download", json={"site": "c1", "path": "/home/amy/a"}).status_code == 403
    world.who.pop("view_as_by")
    world.who.update(via="local")
    assert "campus sign-in" in world.client.get("/api/files/config").json()["why"]


def test_a_folder_and_the_commands_for_it(world):
    c = world.client
    got = c.get("/api/files/ls?site=c1&dir=/home/amy/run").json()
    assert got["ok"] and got["commands"]["put_rsync"] == \
        "rsync -av --partial --progress FILE amy@login.c1.example.edu:/home/amy/run/"
    assert c.get("/api/files/ls?site=c1&dir=/home/amy/.ssh").status_code == 422
    assert c.post("/api/files/mkdir", json={"site": "c1", "dir": "/home/amy/new"}).json()["ok"]
    assert ("amy", "files_mkdir", "c1") in world.audit


def _put(c, blob, path="/home/amy/run/in.dat", upload="ab" * 10, piece=1024 * 1024, replace=False, start=0):
    at, doc = start, None
    while True:
        part = blob[at:at + piece]
        last = at + len(part) == len(blob)
        q = f"site=c1&path={path}&upload={upload}&offset={at}&total={len(blob)}" + \
            (f"&sha256={_h(blob)}" if last else "") + ("&replace=1" if replace else "")
        r = c.post(f"/api/files/put?{q}", content=part)
        if r.status_code != 200:
            return r
        doc = r.json()
        if not doc["ok"] or last:
            return doc
        at += len(part)


def test_sending_a_file(world):
    c = world.client
    blob = bytes(range(256)) * 5000                                 # 1.2 MB: two pieces
    r = _put(c, blob)
    assert r.status_code == 428 and r.json()["detail"]["confirm"] == "password"
    assert world.gate.calls == [] or all(x[1] != "put" for x in world.gate.calls)
    world.said["lately"] = True
    first = blob[:1024 * 1024]
    assert c.post(f"/api/files/put?site=c1&path=/home/amy/run/in.dat&upload={'ab' * 10}&offset=0"
                  f"&total={len(blob)}", content=first).json()["have"] == len(first)
    world.said["lately"] = False                                    # 15 minutes on: the file they started goes on
    rest = blob[1024 * 1024:]
    doc = c.post(f"/api/files/put?site=c1&path=/home/amy/run/in.dat&upload={'ab' * 10}&offset={len(first)}"
                 f"&total={len(blob)}&sha256={_h(blob)}", content=rest).json()
    assert doc["done"] and world.gate.files["/home/amy/run/in.dat"] == blob
    assert [a[1] for a in world.audit] == ["files_put", "files_put_end"]
    puts = [x for x in world.gate.calls if x[1] == "put"]
    assert [x[4] for x in puts] == [1024 * 1024, len(rest)] and all(x[2] == "amy" for x in puts)
    # a new one asks again; one over the largest, never
    assert _put(c, b"x" * 10, path="/home/amy/run/b.dat").status_code == 428
    world.said["lately"] = True
    assert _put(c, b"x" * (2 * 1024 * 1024 + 1), path="/home/amy/run/c.dat").status_code == 413
    r = c.post(f"/api/files/put?site=c1&path=/home/amy/run/d.dat&upload={'cd' * 10}&offset=0&total=3",
               content=b"x" * (1024 * 1024 + 1))
    assert r.status_code == 413                                     # more than a piece
    assert _put(c, b"abc", path="/home/amy/.bashrc").status_code == 422


def test_never_over_a_file_unless_asked(world):
    c = world.client
    world.said["lately"] = True
    doc = _put(c, b"new", path="/home/amy/run/out.dat")
    assert doc["exists"] and world.gate.files["/home/amy/run/out.dat"] == b"results " * 5
    assert _put(c, b"new", path="/home/amy/run/out.dat", replace=True)["done"]
    assert world.gate.files["/home/amy/run/out.dat"] == b"new"


def test_a_break_and_a_cancel(world):
    c = world.client
    world.said["lately"] = True
    blob = b"z" * (1024 * 1024) + b"tail"
    up = "ef" * 10
    c.post(f"/api/files/put?site=c1&path=/home/amy/run/e.dat&upload={up}&offset=0&total={len(blob)}",
           content=blob[:1024 * 1024])
    st = c.get(f"/api/files/put-status?site=c1&path=/home/amy/run/e.dat&upload={up}").json()
    assert st["have"] == 1024 * 1024
    assert c.post("/api/files/put-cancel", json={"site": "c1", "path": "/home/amy/run/e.dat", "upload": up}
                  ).json()["removed"] is True
    assert ("amy", "files_put_cancel", "c1") in world.audit


def test_taking_a_file_back(world):
    c = world.client
    got = c.post("/api/files/download", json={"site": "c1", "path": "/home/amy/run/out.dat"}).json()
    assert got["ok"] and got["size"] == 40 and got["name"] == "out.dat"
    r = c.get(got["url"])
    assert r.status_code == 200 and r.content == b"results " * 5
    assert r.headers["content-disposition"].startswith('attachment; filename="out.dat"')
    assert c.get(got["url"]).status_code == 404                     # good once
    assert ("amy", "files_get", "c1") in world.audit
    gets = [x for x in world.gate.calls if x[1] == "get"]
    assert all(x[2] == "amy" for x in gets) and len(gets) >= 2
    missing = c.post("/api/files/download", json={"site": "c1", "path": "/home/amy/run/none.dat"}).json()
    assert not missing["ok"] and "No such file" in missing["error"]
    world.gate.files["/home/amy/big.dat"] = b"b" * (2 * 1024 * 1024 + 1)
    big = c.post("/api/files/download", json={"site": "c1", "path": "/home/amy/big.dat"}).json()
    assert big["too_big"] and big["commands"]["get_rsync"] == \
        "rsync -av --partial --progress amy@login.c1.example.edu:/home/amy/big.dat ."


def test_without_nomad_155(world, monkeypatch):
    def old():
        raise HTTPException(status_code=503, detail=files_routes.NEED)
    monkeypatch.setattr(files_routes, "_F", old)
    assert world.client.get("/api/files/config").json()["available"] is False
    assert world.client.get("/api/files/ls?site=c1&dir=/home/amy").status_code == 503
    assert world.client.post("/api/files/download", json={"site": "c1", "path": "/home/amy/a"}).status_code == 503
