"""Fix 75: Submit a job and Run it again, through a cluster's nomad-gate.

    python -m pytest -q tests/console/test_console_fix75.py

The routes alone, with the caller, the users file, the audit log and nomad's
gate client stood in for: who may act (campus-signed-in accounts, never a
local one or a View as), that the person acted as is always the caller, that
nomad's own checks run before anything is logged or sent, and that an answer
is only ever its asker's.
"""
import time
import types

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nomad.console.app.api.routes import submit
from nomad.console.app.services.access import require_user

H = "b" * 64            # a send carries the sha256 of the script shown (fix 76, nomad 1.25.1)
USERS = {"amy": {"source": "directory"}, "sam": {"source": "sso"}, "admin": {"password_hash": "x", "salt": "y"},
         "old": {"role": "viewer"}, "eve": {"source": "directory", "password_hash": "x"}}


@pytest.fixture
def world(monkeypatch):
    from nomad.submit import gate, remote as real
    calls, audit = [], []
    sites = [{"name": "hpc1", "host": "hpc1.example.edu", "ssh_user": "hpcadmin", "submit": "gate"},
             {"name": "hpc0", "host": "hpc0.example.edu", "ssh_user": "monitor"}]

    def call(site, op, user=None, hub=None, **opts):
        calls.append((site["name"], op, user, opts))
        if op == "submit":
            return {"ok": True, "job": "4242", "said": "Submitted job 4242."}
        return {"ok": True, "jobs": []}
    fake = types.SimpleNamespace(hub_sites=lambda: (sites, {}), site_named=real.site_named, mode=real.mode,
                                 request=real.request, call=call)
    monkeypatch.setattr(submit, "_remote", lambda: fake)

    async def log_action(**kw):
        audit.append(kw)
    monkeypatch.setattr(submit, "log_action", log_action)
    from nomad.console.app.api.routes import auth
    monkeypatch.setattr(auth, "_load_users", lambda: USERS)
    submit._ASKED.clear()
    who = {"v": {"username": "amy", "role": "viewer", "via": "directory"}}
    app = FastAPI()
    app.include_router(submit.router, prefix="/api/submit")
    app.dependency_overrides[require_user] = lambda: who["v"]
    return TestClient(app), who, calls, audit, gate


def _wait(client, rid):
    for _ in range(100):
        d = client.get(f"/api/submit/ask/{rid}").json()
        if d.get("done"):
            return d
        time.sleep(0.02)
    raise AssertionError("no answer")


def test_clusters_and_who_may(world):
    client, who, calls, audit, _ = world
    d = client.get("/api/submit/clusters").json()
    assert d["available"] and d["may"] and d["me"] == "amy"
    assert d["clusters"] == [{"name": "hpc1", "mode": "gate", "edit": False},     # edit: fix 78
                             {"name": "hpc0", "mode": "copy", "edit": False}]
    for caller, why in (
            ({"username": "admin", "role": "admin", "via": "local"}, "campus sign-in"),
            ({"username": "admin", "role": "admin", "via": "directory"}, "Console account"),   # a local record
            ({"username": "eve", "role": "viewer", "via": "directory"}, "Console account"),     # has a password
            # a session from before this fix (no via), or a local account's old token for a name a
            # campus sign-in now holds: not them as far as the clusters know
            ({"username": "amy", "role": "viewer"}, "campus sign-in"),
            ({"username": "amy", "role": "viewer", "via": "local"}, "campus sign-in"),
            ({"username": "amy", "role": "viewer", "via": "demo"}, "campus sign-in"),
            ({"username": "amy", "role": "viewer", "via": "directory", "view_as_by": "admin", "read_only": True},
             "read only"),
            ({"username": "nobody9", "role": "viewer", "via": "sso"}, "Console account")):
        who["v"] = caller
        d = client.get("/api/submit/clusters").json()
        assert not d["may"] and why in d["why"], caller
        assert client.post("/api/submit/ask", json={"site": "hpc1", "op": "jobs"}).status_code == 403
    # a record older than "source" (no password, no source): the directory's, as elsewhere
    who["v"] = {"username": "old", "role": "viewer", "via": "directory"}
    assert client.get("/api/submit/clusters").json()["may"]
    who["v"] = {"username": "sam", "role": "viewer", "via": "sso"}
    assert client.get("/api/submit/clusters").json()["may"]
    assert calls == []


def test_always_as_the_caller_and_checked_first(world):
    client, who, calls, audit, _ = world
    r = client.post("/api/submit/ask", json={"site": "hpc1", "op": "submit", "script": "/scratch/amy/r/job.sh", "sha256": H,
                                             "mem": "8G", "gpus": 0, "localscratch": False, "user": "root"})
    assert r.status_code == 200, r.text
    d = _wait(client, r.json()["id"])
    assert d["answer"]["job"] == "4242"
    site, op, user, opts = calls[-1]
    assert (site, op, user) == ("hpc1", "submit", "amy")
    assert opts == {"script": "/scratch/amy/r/job.sh", "sha256": H, "mem": "8G", "gpus": 0, "localscratch": False}
    assert [a["action"] for a in audit] == ["gate_submit", "gate_submit_end"] and audit[0]["user"] == "amy"
    # nomad's checks, before anything is logged or sent
    n = len(calls)
    for body, code in (({"site": "hpc1", "op": "submit", "script": "job.sh", "sha256": H}, 400),
                       ({"site": "hpc1", "op": "submit", "script": "/x/j.sh", "sha256": H, "mem": "8G;id"}, 400),
                       ({"site": "hpc1", "op": "submit", "script": "/x/j.sh"}, 400),       # not pinned
                       ({"site": "hpc1", "op": "bash"}, 400),
                       ({"site": "nowhere", "op": "jobs"}, 404),
                       ({"site": "hpc0", "op": "jobs"}, 409),
                       ({"site": "hpc1", "op": "cancel"}, 400)):
        assert client.post("/api/submit/ask", json=body).status_code == code, body
    assert len(calls) == n and len(audit) == 2


def test_an_answer_is_its_askers_only(world):
    client, who, calls, audit, _ = world
    rid = client.post("/api/submit/ask", json={"site": "hpc1", "op": "jobs"}).json()["id"]
    assert _wait(client, rid)["answer"]["ok"]
    rid2 = client.post("/api/submit/ask", json={"site": "hpc1", "op": "version"}).json()["id"]
    assert _wait(client, rid2)["answer"]["ok"] and calls[-1][1] == "version"
    who["v"] = {"username": "sam", "role": "viewer", "via": "sso"}
    assert client.get(f"/api/submit/ask/{rid}").status_code == 404
    who["v"] = {"username": "amy", "role": "viewer", "via": "directory", "view_as_by": "admin", "read_only": True}
    assert client.get(f"/api/submit/ask/{rid}").status_code == 403
    who["v"] = {"username": "amy", "role": "viewer", "via": "directory"}
    assert client.get("/api/submit/ask/nosuch").status_code == 404


def test_one_change_at_a_time_even_at_once(world):
    client, who, calls, audit, _ = world
    import threading
    release = threading.Event()
    slow = submit._remote()
    real_call = slow.call
    slow.call = lambda *a, **k: (release.wait(5), real_call(*a, **k))[1]
    from concurrent.futures import ThreadPoolExecutor
    body = {"site": "hpc1", "op": "submit", "script": "/scratch/amy/r/job.sh", "sha256": H}
    with ThreadPoolExecutor(5) as ex:
        codes = list(ex.map(lambda _: client.post("/api/submit/ask", json=body).status_code, range(5)))
    assert sorted(codes) == [200, 429, 429, 429, 429]
    release.set()


def test_limits_and_what_is_kept(world, monkeypatch):
    client, who, calls, audit, _ = world
    import threading
    release = threading.Event()
    slow = submit._remote()
    real_call = slow.call
    slow.call = lambda *a, **k: (release.wait(5), real_call(*a, **k))[1]
    ids = [client.post("/api/submit/ask", json={"site": "hpc1", "op": "jobs"}) for _ in range(submit.PER_PERSON)]
    assert all(r.status_code == 200 for r in ids)
    r = client.post("/api/submit/ask", json={"site": "hpc1", "op": "jobs"})
    assert r.status_code == 429 and "requests of yours are going" in r.json()["detail"]
    monkeypatch.setattr(submit, "IN_ALL", submit.PER_PERSON)
    who["v"] = {"username": "sam", "role": "viewer", "via": "sso"}
    assert client.post("/api/submit/ask", json={"site": "hpc1", "op": "jobs"}).status_code == 429
    # what is still going is never dropped to make room
    monkeypatch.setattr(submit, "MAX_KEPT", 1)
    with submit._LOCK:
        submit._forget_old()
        assert len(submit._ASKED) == submit.PER_PERSON
    release.set()
    who["v"] = {"username": "amy", "role": "viewer", "via": "directory"}
    for r in ids:
        assert _wait(client, r.json()["id"])["done"]


def test_one_change_at_a_time(world, monkeypatch):
    client, who, calls, audit, _ = world
    import threading
    release = threading.Event()
    slow = submit._remote()
    real_call = slow.call

    def call(*a, **k):
        release.wait(5)
        return real_call(*a, **k)
    slow.call = call
    first = client.post("/api/submit/ask", json={"site": "hpc1", "op": "cancel", "job": "4242"})
    assert first.status_code == 200
    again = client.post("/api/submit/ask", json={"site": "hpc1", "op": "cancel", "job": "4243"})
    assert again.status_code == 429
    assert client.post("/api/submit/ask", json={"site": "hpc1", "op": "jobs"}).status_code == 200   # reads may
    release.set()
    _wait(client, first.json()["id"])
    assert client.post("/api/submit/ask", json={"site": "hpc1", "op": "cancel", "job": "4243"}).status_code == 200


def test_without_nomad_125(world, monkeypatch):
    client, who, calls, audit, _ = world
    def broken():
        raise OSError("unreadable")
    fake = submit._remote()
    monkeypatch.setattr(fake, "hub_sites", broken)
    r = client.post("/api/submit/ask", json={"site": "hpc1", "op": "jobs"})
    assert r.status_code == 503 and "couldn't be read" in r.json()["detail"]
    monkeypatch.setattr(submit, "_remote", lambda: None)
    d = client.get("/api/submit/clusters").json()
    assert not d["available"] and "nomad 1.25" in d["why"]
    assert client.post("/api/submit/ask", json={"site": "hpc1", "op": "jobs"}).status_code == 503
