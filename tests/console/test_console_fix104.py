"""Fix 104: acting on the interactive server's sessions from Interactive servers (nomad 1.43.0).

    python -m pytest -q tests/console/test_console_fix104.py

The four interactive actions go through the actions route like a node's
drain: on a site only, administrators only, who asked filled in by the
Console, and each change applied only after a dry run of exactly the same
request. Restarting JupyterHub with the number of servers it stops is its own
request: the page looks again with that number before it applies.
"""
import json
import time

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from nomad.console.app.api.routes import actions as route
from nomad.console.app.services.access import require_admin, require_user


@pytest.fixture
def world(monkeypatch):
    from nomad import actions as nomad_actions
    calls, audit = [], []

    def run(name, values, site=None, cancel=None, on_output=None):
        calls.append((name, dict(values), site))
        apply = bool(values.get("apply"))
        out = {"what": name.split(".")[1], "ok": True, "applied": apply, "problems": [],
               "said": "done" if apply else None}
        if name == "interactive.restart" and values.get("service") == "jupyter":
            out.update(asks=3, stops_servers=True)
            if values.get("servers") not in (None, 3):
                out.update(ok=False, problems=["3 people's servers would stop now, not 2"])
        return {"ok": out["ok"], "exit_code": 0 if out["ok"] else 1, "output": json.dumps(out), "errors": "",
                "seconds": 0.1}

    monkeypatch.setattr(nomad_actions, "run", run)
    monkeypatch.setattr(nomad_actions, "targets", lambda: {"hub": True, "sites": ["hpc1", "interactive1"]})

    async def log_action(user, action, target, details):
        audit.append((user, action, target, json.loads(details)))
    monkeypatch.setattr(route, "log_action", log_action)
    route._RUNS.clear()
    route._PREVIEWS.clear()
    app = FastAPI()
    app.include_router(route.router, prefix="/api/actions", dependencies=[Depends(require_admin)])
    who = {"v": {"username": "rcadmin", "role": "admin"}}
    app.dependency_overrides[require_user] = lambda: who["v"]
    return TestClient(app), who, calls, audit


def ask(client, action, params, site="interactive1"):
    r = client.post("/api/actions/run", json={"action": action, "site": site, "params": params})
    if r.status_code != 200:
        return r, None
    rid = r.json()["run"]["id"]
    for _ in range(100):
        d = client.get(f"/api/actions/runs/{rid}").json()["run"]
        if d["status"] not in ("running", "cancelling"):
            break
        time.sleep(0.02)
    time.sleep(0.05)
    return r, d


STOP = {"person": "ann", "pid": 4101, "started": "2026-11-10T08:00:00"}


def test_the_catalog_has_the_four_on_sites_only(world):
    client, *_ = world
    cat = {a["name"]: a for a in client.get("/api/actions").json()["catalog"]}
    assert cat["interactive.sessions"]["read_only"] is True and cat["interactive.sessions"]["names"] is True
    for n in ("interactive.stop", "interactive.clear", "interactive.restart"):
        assert cat[n]["read_only"] is False and cat[n]["apply"] == "apply" and cat[n]["where"] == ["site"]


def test_stopping_a_session_after_its_look(world):
    client, who, calls, audit = world
    r, _ = ask(client, "interactive.stop", {**STOP, "apply": True})
    assert r.status_code == 409 and not calls
    r, d = ask(client, "interactive.stop", {**STOP, "by": "someone_else"})
    assert d["status"] == "done" and calls[-1][1]["by"] == "rcadmin" and calls[-1][1]["apply"] is False
    r, _ = ask(client, "interactive.stop", {**STOP, "started": "2026-11-10T08:00:01", "apply": True})
    assert r.status_code == 409                                    # not the session looked at
    r, d = ask(client, "interactive.stop", {**STOP, "apply": True})
    assert r.status_code == 200 and d["status"] == "done" and calls[-1][1]["apply"] is True
    end = [a for a in audit if a[1] == "action_end"][-1]
    assert end[3]["applied"] is True and end[3]["action"] == "interactive.stop"


def test_clearing_needs_the_same_hours(world):
    client, _, calls, _ = world
    ask(client, "interactive.clear", {"hours": 48})
    r, _ = ask(client, "interactive.clear", {"hours": 24, "apply": True})
    assert r.status_code == 409
    r, d = ask(client, "interactive.clear", {"hours": 48, "apply": True})
    assert r.status_code == 200 and calls[-1][1] == {"hours": 48, "kind": "all", "by": "rcadmin", "apply": True}


def test_restarting_jupyterhub_needs_a_look_with_the_number(world):
    client, _, calls, _ = world
    _, d = ask(client, "interactive.restart", {"service": "jupyter"})
    assert json.loads(d["output"])["asks"] == 3
    r, _ = ask(client, "interactive.restart", {"service": "jupyter", "servers": 3, "apply": True})
    assert r.status_code == 409                                    # that look had no number
    _, d = ask(client, "interactive.restart", {"service": "jupyter", "servers": 2})
    assert d["status"] == "failed"                                 # the count moved on: no apply follows
    r, _ = ask(client, "interactive.restart", {"service": "jupyter", "servers": 2, "apply": True})
    assert r.status_code == 409
    ask(client, "interactive.restart", {"service": "jupyter", "servers": 3})
    r, d = ask(client, "interactive.restart", {"service": "jupyter", "servers": 3, "apply": True})
    assert r.status_code == 200 and d["status"] == "done"


def test_refused_here_first(world):
    client, who, calls, _ = world
    for params in ({**STOP, "pid": 1}, {**STOP, "person": "-ann"}, {**STOP, "started": 'a"b'},
                   {"person": "ann", "pid": 4101}, {**STOP, "signal": "KILL"}):
        r, _ = ask(client, "interactive.stop", params)
        assert r.status_code == 400, params
    r, _ = ask(client, "interactive.stop", STOP, site=None)
    assert r.status_code == 400 and "runs on a site" in r.json()["detail"]
    r, _ = ask(client, "interactive.restart", {"service": "httpd"})
    assert r.status_code == 400
    who["v"] = {"username": "op", "role": "operator"}
    r, _ = ask(client, "interactive.sessions", {})
    assert r.status_code == 403
    assert not calls


# --- how long each session has been idle, from interactive_idle (synced) ---------------

@pytest.fixture
def hub(tmp_path, monkeypatch):
    import sqlite3
    from datetime import datetime, timedelta

    from nomad.console.app.api.routes import interactive
    from nomad.console.app.services import database
    db = tmp_path / "combined.db"
    monkeypatch.setattr(database, "_active_db_path", db)
    now = datetime.now().replace(microsecond=0)
    at = lambda h: (now - timedelta(hours=h)).isoformat()  # noqa: E731
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE interactive_sessions (timestamp TEXT, server_id TEXT, user TEXT, session_type TEXT, "
              "pid INTEGER, cpu_percent REAL, mem_percent REAL, mem_mb REAL, mem_virtual_mb REAL, start_time TEXT, "
              "age_hours REAL, is_idle INTEGER, environment TEXT, source_site TEXT)")
    c.execute("CREATE TABLE interactive_summary (timestamp TEXT, server_id TEXT, source_site TEXT)")
    rows = [("ann", "RStudio", 101, 9000, 80, 0), ("bob", "Jupyter Server", 202, 300, 50, 1),
            ("cat", "RStudio", 303, 600, 30, 1), ("dan", "RStudio", 404, 500, 30, 0),
            ("eve", "RStudio", 505, 500, 30, 1)]
    ts = now.isoformat()
    for user, kind, pid, mem, opened, idle in rows:
        c.execute("INSERT INTO interactive_sessions VALUES (?, 'interactive1', ?, ?, ?, 0.1, 1, ?, 0, ?, ?, ?, NULL, "
                  "'interactive1')", (ts, user, kind, pid, mem, at(opened), opened, idle))
    c.execute("INSERT INTO interactive_summary VALUES (?, 'interactive1', 'interactive1')", (ts,))
    c.commit()
    c.close()
    app = FastAPI()
    app.include_router(interactive.router, prefix="/api/interactive")
    app.dependency_overrides[require_user] = lambda: {"username": "rcadmin", "role": "admin"}
    return {"db": db, "at": at, "get": lambda: TestClient(app).get("/api/interactive/").json()}


def test_idle_hours_unknown_before_nomad_143(hub):
    d = hub["get"]()
    assert d["idle_known"] is False and all(s.get("idle_hours") is None for s in d["sessions"])
    assert {s["user"] for s in d["alerts"]["stale_sessions"]} == {"bob", "cat", "eve"}    # by ps's average


def test_idle_hours_and_stale_by_when_each_last_used_cpu(hub):
    import sqlite3
    c = sqlite3.connect(hub["db"])
    c.execute("CREATE TABLE interactive_idle (server_id TEXT, pid INTEGER, start_time TEXT, busy_at TEXT, "
              "busy_known INTEGER, source_site TEXT)")
    at = hub["at"]
    c.executemany("INSERT INTO interactive_idle VALUES ('interactive1', ?, ?, ?, ?, 'interactive1')", [
        (101, at(80), at(40), 1),      # ann: lifetime-active, but idle 40 h: stale
        (202, at(50), at(2), 1),       # bob: lifetime-idle, but busy 2 h ago: not stale
        (303, at(30), at(5), 0),       # cat: idle 5 h or more (watched 5 h): ps's average decides: stale
        (404, at(30), at(26), 0),      # dan: idle 26 h or more: stale
    ])                                 # eve: not watched: ps's average decides: stale
    c.commit()
    c.close()
    d = hub["get"]()
    by = {s["user"]: s for s in d["sessions"]}
    assert d["idle_known"] is True
    assert (by["ann"]["idle_hours"], by["ann"]["idle_at_least"]) == (40.0, False)
    assert (by["cat"]["idle_hours"], by["cat"]["idle_at_least"]) == (5.0, True)
    assert by["eve"]["idle_hours"] is None
    assert [s["user"] for s in d["alerts"]["stale_sessions"]] == ["ann", "dan", "cat", "eve"]
