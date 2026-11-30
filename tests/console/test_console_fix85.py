"""Fix 85: draining a node and resuming it from the Nodes page (nomad 1.31.0).

    python -m pytest -q tests/console/test_console_fix85.py

The actions route fills in who asked (a "caller" parameter) with the
administrator signed in, whatever the page sent; an action that changes
something applies only after a dry run of exactly the same request, by the
same administrator, said it could be done within PREVIEW_SECONDS, and each
dry run allows one apply; one change to a node at a time; operators and
viewers are refused; the audit log has the start (with apply) and the end
(with what the site said).
"""
import json
import threading
import time

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from nomad.console.app.api.routes import actions as route
from nomad.console.app.services.access import require_admin, require_user


@pytest.fixture
def world(monkeypatch):
    from nomad import actions as nomad_actions
    calls, audit, gate = [], [], {"hold": None}

    def run(name, values, site=None, cancel=None, on_output=None):
        calls.append((name, dict(values), site))
        if gate["hold"] is not None:
            gate["hold"].wait(10)
        ok = values.get("node") != "bad"
        out = {"what": name.split(".")[1], "node": values.get("node"), "ok": ok, "applied": bool(values.get("apply")),
               "problems": [] if ok else ["changing nodes is off here"],
               "said": "node07 is now draining" if values.get("apply") else None}
        return {"ok": ok, "exit_code": 0 if ok else 1, "output": json.dumps(out), "errors": "", "seconds": 0.1}

    monkeypatch.setattr(nomad_actions, "run", run)
    monkeypatch.setattr(nomad_actions, "targets", lambda: {"hub": True, "sites": ["hpc0", "hpc1"]})

    async def log_action(user, action, target, details):
        audit.append((user, action, target, json.loads(details)))
    monkeypatch.setattr(route, "log_action", log_action)
    route._RUNS.clear()
    route._PREVIEWS.clear()

    app = FastAPI()
    app.include_router(route.router, prefix="/api/actions", dependencies=[Depends(require_admin)])
    who = {"v": {"username": "rcadmin", "role": "admin"}}
    app.dependency_overrides[require_user] = lambda: who["v"]
    return TestClient(app), who, calls, audit, gate


def ask(client, apply=False, node="node07", reason="disk errors", site="hpc0", action="node.drain", **extra):
    body = {"action": action, "site": site, "params": {"node": node, "reason": reason, "apply": apply, **extra}}
    r = client.post("/api/actions/run", json=body)
    if r.status_code != 200:
        return r, None
    rid = r.json()["run"]["id"]
    for _ in range(100):
        d = client.get(f"/api/actions/runs/{rid}").json()["run"]
        if d["status"] not in ("running", "cancelling"):
            break
        time.sleep(0.02)
    time.sleep(0.05)                             # its end, and the preview, are recorded after
    return r, d


def test_the_catalog_has_the_two_and_says_they_change_something(world):
    client, *_ = world
    cat = {a["name"]: a for a in client.get("/api/actions").json()["catalog"]}
    assert cat["node.drain"]["read_only"] is False and cat["node.drain"]["apply"] == "apply"
    assert cat["collectors"]["read_only"] is True


def test_who_asked_is_the_administrator_signed_in(world):
    client, who, calls, audit, _ = world
    r, d = ask(client, by="someone_else")
    assert r.status_code == 200 and d["status"] == "done"
    assert calls[-1] == ("node.drain", {"node": "node07", "reason": "disk errors", "by": "rcadmin", "apply": False},
                         "hpc0")
    start = [a for a in audit if a[1] == "action_run"][-1]
    assert start[0] == "rcadmin" and start[2] == "hpc0" and start[3]["params"]["by"] == "rcadmin"
    assert start[3]["params"]["apply"] is False


def test_apply_only_after_the_same_dry_run_once(world):
    client, who, calls, audit, _ = world
    r, _d = ask(client, apply=True)
    assert r.status_code == 409 and "Look first" in r.json()["detail"] and not calls
    ask(client)                                                     # the look
    r, _d = ask(client, apply=True, reason="another reason")      # not what was shown
    assert r.status_code == 409
    r, d = ask(client, apply=True)
    assert r.status_code == 200 and d["status"] == "done" and calls[-1][1]["apply"] is True
    end = [a for a in audit if a[1] == "action_end"][-1]
    assert end[3]["applied"] is True and end[3]["said"] == "node07 is now draining"
    r, _d = ask(client, apply=True)                                 # one look, one apply
    assert r.status_code == 409
    # another administrator's look is theirs
    ask(client)
    who["v"] = {"username": "other", "role": "admin"}
    r, _d = ask(client, apply=True)
    assert r.status_code == 409
    # a look that found something in the way allows nothing
    who["v"] = {"username": "rcadmin", "role": "admin"}
    ask(client, node="bad")
    r, _d = ask(client, apply=True, node="bad")
    assert r.status_code == 409
    # a look too old allows nothing
    ask(client)
    for k in route._PREVIEWS:
        route._PREVIEWS[k] -= route.PREVIEW_SECONDS + 1
    r, _d = ask(client, apply=True)
    assert r.status_code == 409


def test_one_change_to_a_node_at_a_time(world):
    client, _who, calls, _audit, gate = world
    gate["hold"] = threading.Event()
    r = client.post("/api/actions/run", json={"action": "node.drain", "site": "hpc0",
                                               "params": {"node": "node07", "reason": "x"}})
    assert r.status_code == 200
    r2 = client.post("/api/actions/run", json={"action": "node.resume", "site": "hpc0",
                                                "params": {"node": "node07", "reason": "y"}})
    assert r2.status_code == 409 and "already being done to node07" in r2.json()["detail"]
    r3 = client.post("/api/actions/run", json={"action": "node.resume", "site": "hpc0",
                                                "params": {"node": "node08", "reason": "y"}})
    assert r3.status_code == 200
    gate["hold"].set()


def test_what_nomad_refuses_is_refused_here_first(world):
    client, _who, calls, _audit, _ = world
    for params in ({"node": "node07", "reason": 'x" State=DOWN'}, {"node": "n[1-3]", "reason": "x"},
                   {"node": "node07"}, {"node": "node07", "reason": "x", "state": "DOWN"},
                   {"node": "node07", "reason": "x", "apply": "maybe"}):
        r = client.post("/api/actions/run", json={"action": "node.drain", "site": "hpc0", "params": params})
        assert r.status_code == 400, params
    r = client.post("/api/actions/run", json={"action": "node.drain", "params": {"node": "n1", "reason": "x"}})
    assert r.status_code == 400                                    # a site's, never the hub's
    r = client.post("/api/actions/run", json={"action": "node.drain", "site": "elsewhere",
                                              "params": {"node": "n1", "reason": "x"}})
    assert r.status_code == 400
    assert not calls


def test_only_administrators(world):
    client, who, calls, _audit, _ = world
    for role in ("operator", "viewer"):
        who["v"] = {"username": "op", "role": role}
        r = client.post("/api/actions/run", json={"action": "node.drain", "site": "hpc0",
                                                  "params": {"node": "node07", "reason": "x"}})
        assert r.status_code == 403
    assert not calls
