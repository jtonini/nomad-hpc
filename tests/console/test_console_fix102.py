"""Fix 102: account requests (nomad 1.42.0): a lab's PI asks staff for accounts.

    python -m pytest -q tests/console/test_console_fix102.py

GET /api/v1/lab/accounts shows a lab's requests to its PI (staff: any);
POST /check looks people up in the campus directory, POST /request asks and
POST /withdraw takes one back, the lab's PI alone; GET /all and POST /close
are staff's. Each request and close is in the audit log first, and emailed.
"""
import base64
import sqlite3
import subprocess
from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nomad.console.app.api.routes import lab_accounts

NOW = datetime.now().replace(microsecond=0)
CONFIG = {"console": {"labs": {"group_pattern": "{netid}$",
                               "check": {"mail_domain": "example.edu", "send_from": "RC <rc@example.edu>"},
                               "accounts": {"notify": ["hpc@example.edu"]}}},
          "directory": {"uri": "ldaps://ldap.example.edu", "base": "ou=people,dc=example,dc=edu"}}
PEOPLE = {"ann": "Ann Lee", "bo": "Bo Kim", "cy": "Cy Young", "cy2": "Cyrus Young"}


def ldap(cmd, capture_output, text, timeout):
    """ldapsearch as a directory of PEOPLE would answer: by uid, or by surname and given name."""
    import re
    filt = cmd[-6]
    uids = re.findall(r"\(uid=([^)*]+)\)", filt)
    if uids:
        hits = [u for u in PEOPLE if u in uids]
    else:
        last, first = re.search(r"\(sn=([^)]+)\)\(givenName=([^)*]+)\*\)", filt).groups()
        hits = [u for u, n in PEOPLE.items() if n.split()[-1] == last and n.startswith(first)]
    out = "".join(f"dn: uid={u},ou=people\nuid: {u}\ndisplayName: {PEOPLE[u]}\n\n" for u in hits)
    return subprocess.CompletedProcess(cmd, 0, out, "")


def _hub(path):
    c = sqlite3.connect(path)
    c.executescript("""
        CREATE TABLE group_membership (username TEXT, group_name TEXT, gid INTEGER, cluster TEXT,
            collected_at TEXT, has_account INTEGER, source_site TEXT);
        CREATE TABLE jobs (job_id TEXT, user_name TEXT, partition TEXT, submit_time TEXT, source_site TEXT);
        CREATE TABLE node_state (timestamp TEXT, node_name TEXT, source_site TEXT);""")
    t = (NOW - timedelta(hours=1)).isoformat()
    for u, g in (("pmorgan", "pmorgan$"), ("ann", "pmorgan$"), ("tyoung", "tyoung$")):
        c.execute("INSERT INTO group_membership VALUES (?, ?, 1, 'hpc1', ?, 1, 'hpc1')", (u, g, t))
    for site in ("hpc1", "hpc0"):
        c.execute("INSERT INTO node_state VALUES (?, 'n1', ?)", (t, site))
    c.commit()
    c.close()


@pytest.fixture
def world(tmp_path, monkeypatch):
    from nomad import account_requests as A
    from nomad import directory as D
    from nomad import lab_check as L
    from nomad import mail
    monkeypatch.setattr(L.os, "geteuid", lambda: 1000)
    _hub(tmp_path / "combined.db")
    rec_path = tmp_path / "lab_check.db"
    cfg = {"v": CONFIG}

    def context():
        from nomad.facts import open_readonly
        conn = open_readonly(tmp_path / "combined.db")
        cs = L.settings(cfg["v"], None)
        return A, D, cfg["v"], cs, A.settings(cfg["v"]), conn, rec_path
    monkeypatch.setattr(lab_accounts, "_context", context)
    monkeypatch.setattr(D.subprocess, "run", ldap)
    monkeypatch.setattr(D.Directory.__init__, "__defaults__", (ldap,))
    sent = []
    monkeypatch.setattr(mail, "send", lambda msg, cfg, timeout=15: sent.append(msg))
    audit = []

    async def log_action(user, action, target="", details="{}"):
        audit.append((user, action, target))
    monkeypatch.setattr("nomad.console.app.models.activity.log_action", log_action)
    lab_accounts._checks.clear()
    who = {"v": {"username": "pmorgan", "role": "viewer"}}
    from nomad.console.app.services.access import require_user
    app = FastAPI()
    app.include_router(lab_accounts.router, prefix="/api/v1/lab/accounts")
    app.dependency_overrides[require_user] = lambda: who["v"]
    return TestClient(app), who, audit, sent, cfg


def test_a_pi_checks_asks_and_sees_it(world):
    client, who, audit, sent, _ = world
    got = client.get("/api/v1/lab/accounts").json()
    assert got["on"] and got["sites"] == ["hpc0", "hpc1"]
    assert got["labs"] == [{"lab": "pmorgan$", "may_ask": True, "leads": True, "requests": []}]
    csv = base64.b64encode(b"Last name,First name\nKim,Bo\n").decode()
    r = client.post("/api/v1/lab/accounts/check",
                    json={"group": "pmorgan$", "text": "ann\nCy Young\nnobody", "file": {"name": "s.csv", "data": csv}})
    assert r.status_code == 200, r.text
    rows = {x["text"]: x for x in r.json()["rows"]}
    assert rows["ann"]["name"] == "Ann Lee" and rows["ann"]["has"] == ["hpc1"]
    assert rows["Cy Young"]["status"] == "choose" and rows["nobody"]["status"] == "not_found"
    assert rows["Kim, Bo"]["netid"] == "bo"
    assert audit[-1] == ("pmorgan", "lab_accounts_check", "pmorgan$")
    r = client.post("/api/v1/lab/accounts/request", json={"group": "pmorgan$", "sites": ["hpc0"],
                                                          "netids": ["bo", "CY2"], "note": "REU"})
    assert r.status_code == 200, r.text
    req = r.json()["request"]
    assert req["email"] == "sent" and sent[-1]["To"] == "hpc@example.edu" and "Cyrus Young" in sent[-1].get_content()
    assert {(x["netid"], x["name"]) for x in req["rows"]} == {("bo", "Bo Kim"), ("cy2", "Cyrus Young")}
    assert audit[-2:] == [("pmorgan", "lab_accounts_request", "pmorgan$"),          # before it is kept
                          ("pmorgan", "lab_accounts_requested", "pmorgan$")]        # fix 108: once kept, its number
    mine = client.get("/api/v1/lab/accounts?group=pmorgan$").json()["labs"][0]["requests"]
    assert mine[0]["id"] == req["id"] and mine[0]["open"] == 2
    r = client.post("/api/v1/lab/accounts/withdraw", json={"request": req["id"], "netid": "bo", "site": "hpc0"})
    assert r.status_code == 200 and r.json()["account"]["state"] == "withdrawn"


def test_what_is_refused(world):
    client, who, audit, sent, _ = world
    r = client.post("/api/v1/lab/accounts/request", json={"group": "pmorgan$", "sites": ["hpc0"],
                                                          "netids": ["bo", "ghost"]})
    assert r.status_code == 400 and "ghost" in r.json()["detail"] and not audit and not sent
    r = client.post("/api/v1/lab/accounts/request", json={"group": "pmorgan$", "sites": ["hpc3"], "netids": ["bo"]})
    assert r.status_code == 400 and "not a cluster" in r.json()["detail"]
    for path, body in (("check", {"group": "tyoung$", "text": "bo"}),
                       ("request", {"group": "tyoung$", "sites": ["hpc1"], "netids": ["bo"]})):
        assert client.post(f"/api/v1/lab/accounts/{path}", json=body).status_code == 403
    assert client.get("/api/v1/lab/accounts?group=tyoung$").status_code == 403
    assert client.get("/api/v1/lab/accounts/all").status_code == 403
    who["v"] = {"username": "adam", "role": "admin"}                 # an administrator: not their lab to ask for
    r = client.post("/api/v1/lab/accounts/request", json={"group": "pmorgan$", "sites": ["hpc1"], "netids": ["bo"]})
    assert r.status_code == 403 and "PI" in r.json()["detail"]
    assert client.get("/api/v1/lab/accounts?group=pmorgan$").json()["labs"][0]["may_ask"] is False
    who["v"] = {"username": "pmorgan", "role": "viewer", "view_as_by": "adam"}
    r = client.post("/api/v1/lab/accounts/check", json={"group": "pmorgan$", "text": "bo"})
    assert r.status_code == 403 and not audit and not sent


def test_staff_close_and_the_pi_is_told(world):
    client, who, audit, sent, _ = world
    req = client.post("/api/v1/lab/accounts/request", json={"group": "pmorgan$", "sites": ["hpc1", "hpc0"],
                                                            "netids": ["ann", "bo"]}).json()["request"]
    who["v"] = {"username": "olive", "role": "operator"}
    got = client.get("/api/v1/lab/accounts/all").json()
    people = {(p["netid"], p["site"]): p for p in got["requests"][0]["people"]}
    assert people[("ann", "hpc1")]["seen"] is True and people[("bo", "hpc1")]["seen"] is False
    assert got["notify"] == ["hpc@example.edu"] and got["directory"]
    r = client.post("/api/v1/lab/accounts/close", json={"request": req["id"], "state": "not_made",
                                                        "items": [{"netid": "bo", "site": "hpc1"}]})
    assert r.status_code == 400 and "why" in r.json()["detail"]
    n = len(sent)
    r = client.post("/api/v1/lab/accounts/close", json={"request": req["id"], "state": "made",
                                                        "items": [{"netid": "ann", "site": "hpc1"},
                                                                  {"netid": "bo", "site": "hpc1"}]})
    assert r.status_code == 200 and r.json()["email"] == "sent" and len(sent) == n + 1
    assert sent[-1]["To"] == "pmorgan@example.edu" and "2 ready" in sent[-1]["Subject"]
    assert audit[-1] == ("olive", "lab_accounts_close", "pmorgan$")
    r = client.post("/api/v1/lab/accounts/close", json={"request": req["id"], "state": "made",
                                                        "items": [{"netid": "ann", "site": "hpc1"}]})
    assert r.status_code == 400 and "already closed" in r.json()["detail"]
    r = client.post("/api/v1/lab/accounts/close", json={"request": req["id"], "state": "made",
                                                        "items": [{"netid": "zed", "site": "hpc1"}]})
    assert r.status_code == 400
    assert client.post("/api/v1/lab/accounts/close", json={"request": 999, "state": "made",
                                                           "items": [{"netid": "ann", "site": "hpc1"}]}).status_code == 404


def test_off_without_a_directory(world):
    client, who, audit, sent, cfg = world
    cfg["v"] = {"console": {"labs": {"group_pattern": "{netid}$"}}}
    assert client.get("/api/v1/lab/accounts").json() == {"on": False, "sites": [], "most": 100, "labs": []}
    assert client.post("/api/v1/lab/accounts/check", json={"group": "pmorgan$", "text": "bo"}).status_code == 409


def test_checks_are_limited(world, monkeypatch):
    client, *_ = world
    monkeypatch.setattr(lab_accounts, "CHECKS_PER_HOUR", 2)
    for _ in range(2):
        assert client.post("/api/v1/lab/accounts/check", json={"group": "pmorgan$", "text": "bo"}).status_code == 200
    assert client.post("/api/v1/lab/accounts/check", json={"group": "pmorgan$", "text": "bo"}).status_code == 429
