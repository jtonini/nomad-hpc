"""Fix 97: My jobs now, live through each cluster's gate (nomad 1.25+).

    python -m pytest -q tests/console/test_console_fix97.py

GET /api/home/live asks each cluster with a gate for the caller's own jobs,
as them (squeue -u): only for a campus sign-in, never a Console account or a
View as; no parameter names anyone; each answer kept LIVE_TTL seconds, a
failure too; the job's folder is not passed on.
"""
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nomad.console.app.api.routes import auth, home, submit
from nomad.console.app.services.access import require_user


@pytest.fixture
def world(monkeypatch):
    calls = []
    sites = [{"name": "hpc1", "submit": "gate"}, {"name": "hpc0", "submit": "gate"},
             {"name": "interactive1"}]

    def call(site, op, user, hub=None, timeout=None):
        calls.append((site["name"], op, user))
        if site["name"] == "hpc0":
            return {"ok": False, "error": "couldn't reach nomad@hpc0: Connection timed out", "where": "ssh"}
        return {"ok": True, "jobs": [
            {"job": "101", "name": "fit", "state": "RUNNING", "time": "1:02:03", "limit": "4:00:00",
             "nodes": "1", "where": "n07", "workdir": "/home/amy/secret-project"},
            {"job": "102_[1-5]", "name": "sweep", "state": "PENDING", "time": "0:00", "limit": "1:00:00",
             "nodes": "1", "where": "(Priority)", "workdir": "/home/amy"}]}
    remote = SimpleNamespace(hub_sites=lambda: (sites, {}), call=call,
                             mode=lambda s: "gate" if s.get("submit") == "gate" else "copy")
    monkeypatch.setattr(submit, "_remote", lambda: remote)
    monkeypatch.setattr(auth, "_load_users", lambda: {"amy": {"source": "directory"}, "loc": {"password_hash": "x"}})
    home._LIVE.clear()
    who = {"username": "amy", "role": "viewer", "via": "directory"}
    app = FastAPI()
    app.include_router(home.router, prefix="/api/home")
    app.dependency_overrides[require_user] = lambda: who
    yield TestClient(app), who, calls, remote
    home._LIVE.clear()


def test_my_jobs_live(world, monkeypatch):
    client, who, calls, _ = world
    got = client.get("/api/home/live").json()
    assert got["available"] is True and set(got["sites"]) == {"hpc1", "hpc0"}     # gates only
    sp = got["sites"]["hpc1"]
    assert sp["ok"] and sp["as_of"] and [j["job"] for j in sp["jobs"]] == ["101", "102_[1-5]"]
    want = {"job": "101", "name": "fit", "state": "RUNNING", "time": "1:02:03", "limit": "4:00:00", "nodes": "1",
            "where": "n07"}
    # fix 145: later fixes added the partition, cores and GPUs; still no folder
    assert {k: sp["jobs"][0][k] for k in want} == want and not {"dir", "folder", "workdir"} & set(sp["jobs"][0])
    assert got["sites"]["hpc0"] == {"ok": False, "error": "couldn't reach nomad@hpc0: Connection timed out"}
    assert sorted(calls) == [("hpc0", "jobs", "amy"), ("hpc1", "jobs", "amy")]       # as the caller
    # kept for a while, failures too: asked again only after LIVE_TTL
    client.get("/api/home/live")
    assert len(calls) == 2
    for k in list(home._LIVE):
        home._LIVE[k] = (home._LIVE[k][0] - home.LIVE_TTL - 1, home._LIVE[k][1])
    client.get("/api/home/live")
    assert len(calls) == 4
    # someone else asking is asked as themselves, never as amy
    who["username"] = "ben"
    monkeypatch.setattr(auth, "_load_users", lambda: {"ben": {"source": "directory"}})
    client.get("/api/home/live")
    assert {c[2] for c in calls[4:]} == {"ben"}


def test_never_for_a_view_as_or_a_console_account(world):
    client, who, calls, _ = world
    who["view_as_by"] = "rcadmin"
    got = client.get("/api/home/live").json()
    assert got["available"] is False and "read only" in got["why"]
    del who["view_as_by"]
    who.update(username="loc", via="local")
    assert client.get("/api/home/live").json()["available"] is False
    assert calls == []


def test_no_gates_or_an_older_nomad(world, monkeypatch):
    client, who, calls, remote = world
    monkeypatch.setattr(remote, "hub_sites", lambda: ([{"name": "interactive1"}], {}))
    assert client.get("/api/home/live").json() == {"available": False, "sites": {}}
    monkeypatch.setattr(submit, "_remote", lambda: None)
    assert client.get("/api/home/live").json()["available"] is False
    assert calls == []
