"""nomad 1.76.0: people ask for their own account in the Console; their PI approves.

    python -m pytest -q tests/console/test_console_1760_asks.py

GET /mine says a person's accounts and asks; GET /labs the labs to name;
POST /ask asks (the PI is emailed), POST /ask/withdraw takes it back, POST
/ask/decide is the lab's PI's: approved, it is the PI's request with the
same number and research computing is emailed; the person hears either way,
and again when research computing closes it.
"""
import sqlite3
import subprocess
from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nomad.console.app.api.routes import lab_accounts

NOW = datetime.now().replace(microsecond=0)
PM, TY = lab_accounts._key("pmorgan$"), lab_accounts._key("tyoung$")      # a lab as a person's page names it
CONFIG = {"console": {"labs": {"group_pattern": "{netid}$",
                               "check": {"mail_domain": "example.edu", "send_from": "RC <rc@example.edu>",
                                         "link": "https://nomad.example.edu/lab"},
                               "accounts": {"notify": ["hpc@example.edu"], "people_ask": True,
                                            "welcome": "https://hpc.example.edu/start"}}},
          "directory": {"uri": "ldaps://ldap.example.edu", "base": "ou=people,dc=example,dc=edu"}}
PEOPLE = {"ann": "Ann Lee", "bo": "Bo Kim", "pmorgan": "Pat Morgan", "tyoung": "Tess Young"}


def ldap(cmd, capture_output, text, timeout):
    import re
    uids = re.findall(r"\(uid=([^)*]+)\)", cmd[-6])
    out = "".join(f"dn: uid={u},ou=people\nuid: {u}\ndisplayName: {PEOPLE[u]}\n\n" for u in PEOPLE if u in uids)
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
    import json

    from nomad import account_requests as A
    from nomad import directory as D
    from nomad import lab_check as L
    from nomad import mail
    monkeypatch.setattr(L.os, "geteuid", lambda: 1000)
    _hub(tmp_path / "combined.db")
    rec_path = tmp_path / "lab_check.db"
    cfg = {"v": json.loads(json.dumps(CONFIG))}

    def context():
        from nomad.facts import open_readonly
        conn = open_readonly(tmp_path / "combined.db")
        cs = L.settings(cfg["v"], None)
        return A, D, cfg["v"], cs, A.settings(cfg["v"]), conn, rec_path
    monkeypatch.setattr(lab_accounts, "_context", context)
    monkeypatch.setattr(lab_accounts, "_report", lambda: None)
    monkeypatch.setattr(D.subprocess, "run", ldap)
    monkeypatch.setattr(D.Directory.__init__, "__defaults__", (ldap,))
    sent = []
    monkeypatch.setattr(mail, "send", lambda msg, cfg, timeout=15: sent.append(msg))
    audit = []

    async def log_action(user, action, target="", details="{}"):
        audit.append((user, action, target))
    monkeypatch.setattr("nomad.console.app.models.activity.log_action", log_action)
    lab_accounts._labs_kept.clear()
    who = {"v": {"username": "bo", "role": "viewer"}}
    from nomad.console.app.services.access import require_user
    app = FastAPI()
    app.include_router(lab_accounts.router, prefix="/api/v1/lab/accounts")
    app.dependency_overrides[require_user] = lambda: who["v"]
    return TestClient(app), who, audit, sent, cfg


def test_off_nobody_asks_for_themselves(world):
    client, who, audit, sent, cfg = world
    cfg["v"]["console"]["labs"]["accounts"]["people_ask"] = False
    assert client.get("/api/v1/lab/accounts/mine?brief=true").json() == {"on": True, "ask": False, "open": 0,
                                                                          "any": False}
    assert client.get("/api/v1/lab/accounts/labs").status_code == 409
    r = client.post("/api/v1/lab/accounts/ask", json={"lab": PM, "sites": ["hpc1"]})
    assert r.status_code == 409 and not audit and not sent
    # the PI's card as before: no asks in it
    who["v"] = {"username": "pmorgan", "role": "viewer"}
    got = client.get("/api/v1/lab/accounts").json()
    assert "people_ask" not in got and got["labs"] == [{"lab": "pmorgan$", "may_ask": True, "leads": True,
                                                        "requests": []}]


def test_a_student_asks_the_pi_approves_and_research_computing_makes_it(world):
    client, who, audit, sent, _ = world
    mine = client.get("/api/v1/lab/accounts/mine").json()
    assert mine["ask"] and mine["sites"] == ["hpc0", "hpc1"] and mine["have"] == [] and mine["asks"] == []
    assert mine["welcome"] == "https://hpc.example.edu/start"
    labs = client.get("/api/v1/lab/accounts/labs").json()["labs"]
    assert labs == [{"key": PM, "label": "Pat Morgan's lab", "pis": ["Pat Morgan"]},
                    {"key": TY, "label": "Tess Young's lab", "pis": ["Tess Young"]}]
    assert "pmorgan" not in str(labs)                   # no group's name, no NetID

    r = client.post("/api/v1/lab/accounts/ask", json={"lab": PM, "sites": ["hpc1"], "note": "thesis, spring"})
    assert r.status_code == 200, r.text
    a = r.json()["ask"]
    assert a["state"] == "waiting" and a["ref"] == "REQ-0001" and a["lab_label"] == "Pat Morgan's lab"
    assert r.json()["email"] == "sent" and sent[-1]["To"] == "pmorgan@example.edu"
    assert sent[-1]["Subject"] == "[REQ-0001] Bo Kim asks for an account on hpc1"
    assert audit[-2:] == [("bo", "account_ask", "pmorgan$"), ("bo", "account_asked", "pmorgan$")]
    assert client.get("/api/v1/lab/accounts/mine?brief=true").json()["open"] == 1
    assert client.get("/api/v1/lab/accounts/mine").json()["asks"][0]["said"] == "waiting for the PI"

    # the PI sees it on their card, and approves it
    who["v"] = {"username": "pmorgan", "role": "viewer"}
    card = client.get("/api/v1/lab/accounts").json()
    assert card["people_ask"] and card["labs"][0]["asks"][0]["netid"] == "bo" and card["labs"][0]["asks"][0]["has"] == []
    r = client.post("/api/v1/lab/accounts/ask/decide", json={"ask": a["id"], "approve": True})
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["status"] == "approved" and got["request"]["ref"] == "REQ-0001" and got["request"]["by"] == "pmorgan"
    assert got["email"] == "sent" and got["email_person"] == "sent"
    assert [m["To"] for m in sent[-2:]] == ["hpc@example.edu", "bo@example.edu"]
    assert audit[-2:] == [("pmorgan", "account_ask_decide", "pmorgan$"),
                          ("pmorgan", "lab_accounts_requested", "pmorgan$")]
    req = client.get("/api/v1/lab/accounts").json()["labs"][0]["requests"][0]
    assert req["ref"] == "REQ-0001" and req["their_own"] is True

    # the person sees research computing making it
    who["v"] = {"username": "bo", "role": "viewer"}
    mine = client.get("/api/v1/lab/accounts/mine").json()
    assert "pmorgan" not in str(mine)
    assert mine["requests"] == [{"id": 1, "ref": "REQ-0001", "lab_label": "Pat Morgan's lab",
                                 "at": mine["requests"][0]["at"],
                                 "accounts": [{"site": "hpc1", "state": "asked", "said": "still to make",
                                               "closed_at": None, "closed_note": None}]}]
    assert mine["asks"][0]["state"] == "approved" and "decided_by" not in mine["asks"][0]

    # staff make it: the PI and the person hear
    who["v"] = {"username": "adam", "role": "admin"}
    r = client.post("/api/v1/lab/accounts/close", json={"request": 1, "items": [{"netid": "bo", "site": "hpc1"}],
                                                        "state": "made"})
    assert r.status_code == 200, r.text
    assert r.json()["email"] == "sent" and r.json()["email_person"] == "sent"
    assert sent[-1]["To"] == "bo@example.edu" and sent[-1]["Subject"] == "[REQ-0001] Your account on hpc1 is ready"
    assert "How to start: https://hpc.example.edu/start" in sent[-1].get_content()


def test_staff_see_the_asks_waiting(world):
    client, who, audit, sent, _ = world
    client.post("/api/v1/lab/accounts/ask", json={"lab": TY, "sites": ["hpc0"]})
    who["v"] = {"username": "adam", "role": "admin"}
    got = client.get("/api/v1/lab/accounts/all").json()
    assert got["people_ask"] and [a["netid"] for a in got["asks_waiting"]] == ["bo"]
    # theirs to approve? no: the lab's PI's
    r = client.post("/api/v1/lab/accounts/ask/decide", json={"ask": 1, "approve": True})
    assert r.status_code == 403 and "PI" in r.json()["detail"]


def test_not_approved_the_person_reads_why(world):
    client, who, audit, sent, _ = world
    client.post("/api/v1/lab/accounts/ask", json={"lab": PM, "sites": ["hpc0", "hpc1"]})
    who["v"] = {"username": "pmorgan", "role": "viewer"}
    r = client.post("/api/v1/lab/accounts/ask/decide", json={"ask": 1, "approve": False})
    assert r.status_code == 400 and "note" in r.json()["detail"]
    r = client.post("/api/v1/lab/accounts/ask/decide", json={"ask": 1, "approve": False, "note": "not in my lab"})
    assert r.status_code == 200 and r.json()["request"] is None and r.json()["email_person"] == "sent"
    assert sent[-1]["To"] == "bo@example.edu" and "not in my lab" in sent[-1].get_content()
    r = client.post("/api/v1/lab/accounts/ask/decide", json={"ask": 1, "approve": True})
    assert r.status_code == 400 and r.json()["detail"] == "Already not approved by the PI."


def test_what_is_refused(world):
    client, who, audit, sent, _ = world
    # someone with an account there already
    who["v"] = {"username": "ann", "role": "viewer"}
    r = client.post("/api/v1/lab/accounts/ask", json={"lab": PM, "sites": ["hpc1"]})
    assert r.status_code == 400 and r.json()["detail"] == "You have an account on hpc1 already."
    # not in the directory
    who["v"] = {"username": "ghost", "role": "viewer"}
    r = client.post("/api/v1/lab/accounts/ask", json={"lab": PM, "sites": ["hpc1"]})
    assert r.status_code == 400 and "campus directory" in r.json()["detail"]
    # a lab nomad doesn't know (or a group's name), a cluster not asked for, the PI's own lab
    assert client.post("/api/v1/lab/accounts/ask", json={"lab": "pmorgan$", "sites": ["hpc1"]}).status_code == 400
    who["v"] = {"username": "bo", "role": "viewer"}
    assert client.post("/api/v1/lab/accounts/ask", json={"lab": lab_accounts._key("nolab$"), "sites": ["hpc1"]}).status_code == 400
    r = client.post("/api/v1/lab/accounts/ask", json={"lab": PM, "sites": ["hpc9"]})
    assert r.status_code == 400 and "not a cluster" in r.json()["detail"]
    who["v"] = {"username": "pmorgan", "role": "viewer"}
    r = client.post("/api/v1/lab/accounts/ask", json={"lab": PM, "sites": ["hpc0"]})
    assert r.status_code == 400 and "You lead that lab" in r.json()["detail"]
    assert PM not in [x["key"] for x in client.get("/api/v1/lab/accounts/labs").json()["labs"]]
    # View as: read only
    who["v"] = {"username": "bo", "role": "viewer", "view_as_by": "adam"}
    assert client.post("/api/v1/lab/accounts/ask", json={"lab": PM, "sites": ["hpc1"]}).status_code == 403
    assert not sent
    # another lab's PI decides nothing; another person withdraws nothing
    who["v"] = {"username": "bo", "role": "viewer"}
    assert client.post("/api/v1/lab/accounts/ask", json={"lab": PM, "sites": ["hpc1"]}).status_code == 200
    who["v"] = {"username": "tyoung", "role": "viewer"}
    assert client.post("/api/v1/lab/accounts/ask/decide", json={"ask": 1, "approve": True}).status_code == 403
    assert client.post("/api/v1/lab/accounts/ask/withdraw", json={"ask": 1}).status_code == 404
    who["v"] = {"username": "pmorgan", "role": "viewer", "view_as_by": "adam"}
    assert client.post("/api/v1/lab/accounts/ask/decide", json={"ask": 1, "approve": True}).status_code == 403
    # the person withdraws it while it waits
    who["v"] = {"username": "bo", "role": "viewer"}
    r = client.post("/api/v1/lab/accounts/ask/withdraw", json={"ask": 1})
    assert r.status_code == 200 and r.json()["ask"]["state"] == "withdrawn"
    assert client.post("/api/v1/lab/accounts/ask/withdraw", json={"ask": 1}).status_code == 400


def test_a_lab_whose_pi_has_no_name_isnt_listed(world, monkeypatch):
    client, who, audit, sent, _ = world
    monkeypatch.delitem(PEOPLE, "tyoung")
    got = client.get("/api/v1/lab/accounts/labs").json()
    assert [x["key"] for x in got["labs"]] == [PM] and got["unnamed"] == 1 and "tyoung" not in str(got)
    assert client.post("/api/v1/lab/accounts/ask", json={"lab": TY, "sites": ["hpc1"]}).status_code == 400
