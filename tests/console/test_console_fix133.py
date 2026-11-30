"""Fix 133: whether the caller has an account on each cluster, and how to get one.

    python -m pytest -q tests/console/test_console_fix133.py

GET /api/home/accounts: the clusters Submit offers; for each, "yes" or "no"
from its gate asked as the caller (the gate's "no account NAME here"),
else "yes" where nomad's records have them, else "unknown"; and how to get
one: their lab's PI asks on My lab, a PI asks there themselves, anyone else
asks Research Computing. Only the caller's own; a View as never asks a gate.
"""
import sqlite3
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nomad.console.app.api.routes import auth, home, submit
from nomad.console.app.services import access
from nomad.console.app.services.access import require_user

CONFIG = {"console": {"labs": {"group_pattern": "{netid}$",
                               "resources": {"lee$": {"name": "Lee lab"}}}}}


@pytest.fixture
def world(monkeypatch, tmp_path):
    db = tmp_path / "combined.db"
    c = sqlite3.connect(db)
    c.executescript("""
        CREATE TABLE jobs (job_id TEXT, user_name TEXT, source_site TEXT, submit_time TEXT);
        CREATE TABLE group_membership (username TEXT, group_name TEXT, gid INTEGER, cluster TEXT,
                                       source_site TEXT, collected_at TEXT, has_account INTEGER);
    """)
    c.execute("INSERT INTO jobs VALUES ('7', 'amy', 'hpc2', '2026-11-01T10:00:00')")
    for user in ("amy", "lee", "bo"):
        c.execute("INSERT INTO group_membership VALUES (?, 'lee$', 5001, 'hpc1', 'hpc1', "
                  "'2026-11-16T10:00:00', 1)", (user,))
    c.commit()
    c.close()
    calls = []
    sites = [{"name": "hpc1", "submit": "gate"}, {"name": "hpc0", "submit": "gate"},
             {"name": "interactive1", "submit": "copy"}, {"name": "hpc2", "submit": "copy"}]

    def call(site, op, user, hub=None, timeout=None):
        calls.append((site["name"], op, user))
        if site["name"] == "hpc0":
            return {"ok": False, "error": f"no account {user} here"}
        return {"ok": True, "jobs": []}
    remote = SimpleNamespace(hub_sites=lambda: (sites, {}), call=call,
                             mode=lambda s: "gate" if s.get("submit") == "gate" else "copy")
    monkeypatch.setattr(submit, "_remote", lambda: remote)
    monkeypatch.setattr(home, "get_combined_db_path", lambda: db)
    monkeypatch.setattr(access, "_nomad_config", lambda: CONFIG)
    monkeypatch.setattr(home, "_support_email", lambda: "help@example.edu")
    monkeypatch.setattr(auth, "_load_users", lambda: {"amy": {"source": "directory"},
                                                      "lee": {"source": "directory"},
                                                      "zed": {"source": "directory"}})

    async def scope(caller):
        if caller.get("username") == "lee":
            return {"labs": [{"group": "lee$", "name": "Lee lab", "as": "pi"}]}
        return {"labs": []}
    monkeypatch.setattr(access, "lab_scope", scope)
    home._LIVE.clear()
    who = {"username": "amy", "role": "viewer", "via": "directory"}
    app = FastAPI()
    app.include_router(home.router, prefix="/api/home")
    app.dependency_overrides[require_user] = lambda: who
    yield TestClient(app), who, calls
    home._LIVE.clear()


def states(got):
    return {s["name"]: (s["account"], s["how"]) for s in got["sites"]}


def test_a_lab_member(world):
    client, who, calls = world
    got = client.get("/api/home/accounts").json()
    assert got["me"] == "amy"
    assert states(got) == {"hpc1": ("yes", "asked"), "hpc0": ("no", "asked"),
                           "interactive1": ("unknown", None), "hpc2": ("yes", "seen")}
    assert sorted(calls) == [("hpc0", "jobs", "amy"), ("hpc1", "jobs", "amy")]
    assert got["ask"] == {"how": "pi", "labs": ["Lee lab"]}         # her lab's PI asks for it


def test_a_pi_asks_on_my_lab(world):
    client, who, calls = world
    who["username"] = "lee"
    got = client.get("/api/home/accounts").json()
    assert got["ask"] == {"how": "request", "labs": ["Lee lab"]}
    assert states(got)["hpc1"] == ("yes", "asked")


def test_someone_in_no_lab_asks_research_computing(world):
    client, who, calls = world
    who["username"] = "zed"
    got = client.get("/api/home/accounts").json()
    assert got["ask"] == {"how": "contact", "email": "help@example.edu"}
    assert states(got)["hpc2"] == ("unknown", None)                # nomad never saw zed there


def test_no_gate_asked_in_a_view_as_or_when_submit_is_closed(world, monkeypatch):
    client, who, calls = world
    who["view_as_by"] = "rcadmin"
    got = client.get("/api/home/accounts").json()
    assert calls == []
    # records only: hpc1 from the groups reading, hpc0 not known
    assert states(got) == {"hpc1": ("yes", "seen"), "hpc0": ("unknown", None),
                           "interactive1": ("unknown", None), "hpc2": ("yes", "seen")}
    del who["view_as_by"]
    monkeypatch.setattr(submit, "submit_open", lambda: "staff")
    client.get("/api/home/accounts")
    assert calls == []


def test_the_gates_answer_is_shared_with_home_live(world):
    client, who, calls = world
    client.get("/api/home/accounts")
    client.get("/api/home/live")
    assert len(calls) == 2                                             # kept LIVE_TTL seconds, once
    assert home.NO_ACCOUNT.match("no account amy here")
    assert not home.NO_ACCOUNT.match("couldn't reach nomad@hpc0: no account here or there")
