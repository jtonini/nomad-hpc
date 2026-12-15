"""nomad 1.82.0: the menu's signs.

    python -m pytest -q tests/console/test_console_1820_signs.py

GET /api/home/signs gives counts for the menu, the caller's own only: their
jobs now, a late backup, their asks, answers to their help requests; a PI's
members' asks to approve; for staff, critical alerts, the policy watch's
findings now, licences ending soon and the help requests waiting for them.
A sign with nothing to say is left out, and so is one that can't be worked
out: the menu never goes down with a page.
"""
import importlib.util
import json
import sqlite3
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nomad.console.app.api.routes import home, lab_accounts
from nomad.console.app.services import signs
from nomad.console.app.services.access import require_user

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def stubs(monkeypatch):
    """Each sign's counts as given here; how often each was worked out."""
    asked = []
    given = {"jobs": {"running": 2, "waiting": 1}, "storage": None, "accounts": None, "approve": {"waiting": 1},
             "help": {"answered": 1}, "alerts": {"critical": 3}, "watch": {"now": 4}, "licenses": None,
             "staff_help": {"waiting": 2}}

    def plain(name):
        def f(*args):
            asked.append(name)
            return given[name]
        return f

    def coro(name):
        async def f(*args):
            asked.append(name)
            return given[name]
        return f
    monkeypatch.setattr(signs, "jobs", coro("jobs"))
    for name in ("storage", "accounts", "approve", "licenses"):
        monkeypatch.setattr(signs, name, plain(name))
    monkeypatch.setattr(signs, "alerts", coro("alerts"))
    monkeypatch.setattr(signs, "watch", coro("watch"))
    monkeypatch.setattr(signs, "help_counts",
                        lambda me: (asked.append("help" if me else "staff_help"), given["help" if me else "staff_help"])[1])
    signs.forget()
    yield given, asked
    signs.forget()


def client_as(who):
    app = FastAPI()
    app.include_router(home.router, prefix="/api/home")
    app.dependency_overrides[require_user] = lambda: who
    return TestClient(app)


def test_a_person_gets_their_own_counts_and_none_of_staffs(stubs):
    got = client_as({"username": "amy", "role": "viewer"}).get("/api/home/signs").json()["signs"]
    assert got == {"jobs": {"running": 2, "waiting": 1}, "approve": {"waiting": 1}, "help": {"answered": 1}}
    assert "amy" not in json.dumps(got)


def test_staff_get_theirs_and_staffs_and_help_is_whats_waiting_for_them(stubs):
    got = client_as({"username": "rc1", "role": "operator"}).get("/api/home/signs").json()["signs"]
    assert got["alerts"] == {"critical": 3} and got["watch"] == {"now": 4} and "licenses" not in got
    assert got["help"] == {"waiting": 2}                    # not their own requests' answers
    assert got["jobs"] == {"running": 2, "waiting": 1}


def test_view_as_shows_no_staff_signs(stubs):
    got = client_as({"username": "amy", "role": "admin", "view_as_by": "rc1"}).get("/api/home/signs").json()["signs"]
    assert not {"alerts", "watch", "licenses"} & set(got)


def test_kept_a_little_while_and_staffs_shared(stubs):
    _, asked = stubs
    for who in ("rc1", "rc2"):
        client_as({"username": who, "role": "admin"}).get("/api/home/signs")
    client_as({"username": "rc1", "role": "admin"}).get("/api/home/signs")
    assert asked.count("alerts") == 1 and asked.count("jobs") == 2


def test_a_sign_that_fails_is_left_out(stubs, monkeypatch):
    def broken(me):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(signs, "approve", broken)
    got = client_as({"username": "amy", "role": "viewer"}).get("/api/home/signs").json()["signs"]
    assert "approve" not in got and got["jobs"]


def test_no_name_no_signs(stubs):
    assert client_as({"username": "", "role": "viewer"}).get("/api/home/signs").json() == {"signs": {}}


# ── The counts behind them ──

def test_help_requests_waiting_and_answered(tmp_path, monkeypatch):
    from nomad import help_requests as H
    from nomad import lab_check as L
    monkeypatch.setattr(L.os, "geteuid", lambda: 1000)
    rec = H.open_records(tmp_path / "lab_check.db", True)
    try:
        a = H.ask(rec, "amy", "Job stuck", "It waits.")
        H.ask(rec, "amy", "Quota", "More room?")
        H.ask(rec, "bo", "Module", "Where is it?")
        H.say(rec, a["number"], "rc1", "staff", "It runs now.")
        assert H.waiting_counts(rec, by="amy") == {"open": 1, "answered": 1}
        assert H.waiting_counts(rec, by="AMY") == {"open": 1, "answered": 1}
        assert H.waiting_counts(rec) == {"open": 2, "answered": 0}
        # an answer from long ago is no longer news
        old = (datetime.now() - timedelta(days=30)).isoformat(timespec="seconds")
        rec.execute("UPDATE help_requests SET updated_at = ? WHERE number = ?", (old, a["number"]))
        assert H.waiting_counts(rec, by="amy", days=7)["answered"] == 0
    finally:
        rec.close()


CONFIG = {"console": {"labs": {"group_pattern": "{netid}$",
                               "check": {"mail_domain": "example.edu", "send_from": "RC <rc@example.edu>"},
                               "accounts": {"notify": ["hpc@example.edu"], "people_ask": True}}},
          "directory": {"uri": "ldaps://ldap.example.edu", "base": "ou=people,dc=example,dc=edu"}}
PEOPLE = {"ann": "Ann Lee", "bo": "Bo Kim", "pmorgan": "Pat Morgan", "tyoung": "Tess Young"}


def ldap(cmd, capture_output, text, timeout):
    import re
    uids = re.findall(r"\(uid=([^)*]+)\)", cmd[-6])
    out = "".join(f"dn: uid={u},ou=people\nuid: {u}\ndisplayName: {PEOPLE[u]}\n\n" for u in PEOPLE if u in uids)
    return subprocess.CompletedProcess(cmd, 0, out, "")


def test_a_pis_asks_to_approve(tmp_path, monkeypatch):
    from nomad import account_requests as A
    from nomad import directory as D
    from nomad import lab_check as L
    from nomad import mail
    monkeypatch.setattr(L.os, "geteuid", lambda: 1000)
    c = sqlite3.connect(tmp_path / "combined.db")
    c.executescript("""
        CREATE TABLE group_membership (username TEXT, group_name TEXT, gid INTEGER, cluster TEXT,
            collected_at TEXT, has_account INTEGER, source_site TEXT);
        CREATE TABLE jobs (job_id TEXT, user_name TEXT, partition TEXT, submit_time TEXT, source_site TEXT);
        CREATE TABLE node_state (timestamp TEXT, node_name TEXT, source_site TEXT);""")
    t = (datetime.now() - timedelta(hours=1)).isoformat()
    for u, g in (("pmorgan", "pmorgan$"), ("ann", "pmorgan$"), ("tyoung", "tyoung$")):
        c.execute("INSERT INTO group_membership VALUES (?, ?, 1, 'hpc1', ?, 1, 'hpc1')", (u, g, t))
    c.execute("INSERT INTO node_state VALUES (?, 'n1', 'hpc1')", (t,))
    c.commit()
    c.close()

    def context():
        from nomad.facts import open_readonly
        return (A, D, CONFIG, L.settings(CONFIG, None), A.settings(CONFIG),
                open_readonly(tmp_path / "combined.db"), tmp_path / "lab_check.db")
    monkeypatch.setattr(lab_accounts, "_context", context)
    monkeypatch.setattr(lab_accounts, "_report", lambda: None)
    monkeypatch.setattr(D.subprocess, "run", ldap)
    monkeypatch.setattr(D.Directory.__init__, "__defaults__", (ldap,))
    monkeypatch.setattr(mail, "send", lambda msg, cfg, timeout=15: None)

    async def log_action(user, action, target="", details="{}"):
        return None
    monkeypatch.setattr("nomad.console.app.models.activity.log_action", log_action)
    lab_accounts._labs_kept.clear()
    app = FastAPI()
    app.include_router(lab_accounts.router, prefix="/api/v1/lab/accounts")
    app.dependency_overrides[require_user] = lambda: {"username": "bo", "role": "viewer"}
    r = TestClient(app).post("/api/v1/lab/accounts/ask", json={"lab": lab_accounts._key("pmorgan$"), "sites": ["hpc1"]})
    assert r.status_code == 200, r.text
    assert lab_accounts.waiting_for_pi("pmorgan") == 1
    assert lab_accounts.waiting_for_pi("tyoung") == 0           # another lab's PI
    assert lab_accounts.waiting_for_pi("bo") == 0               # who asked leads no lab
    assert lab_accounts.waiting_for_pi("") == 0


def test_the_access_check_knows_the_address():
    spec = importlib.util.spec_from_file_location("check_scoping", ROOT / "console" / "scripts" / "check_scoping.py")
    cs = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cs)
    assert cs.policy_for("GET", "/api/home/signs") == cs.LOGIN
