"""Fix 89: the lab membership check (nomad 1.33.0): each term, a lab's PI says who is still in it.

    python -m pytest -q tests/console/test_console_fix89.py

GET /api/v1/lab/check gives the PI their labs' check (staff: any lab, by
?group=); POST /answer and /submit take the lab's PI's answers, or an
administrator's, never an operator's or another PI's, each in the audit log
first; GET /todo and POST /done are staff's.
"""
import sqlite3
from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nomad.console.app.api.routes import lab_check
from nomad.console.app.services.access import require_user

NOW = datetime.now().replace(microsecond=0)
OPENS = (NOW - timedelta(days=5)).strftime("%m-%d")
CONFIG = {"console": {"labs": {"group_pattern": "{netid}$",
                               "check": {"opens": [OPENS], "mail_domain": "example.edu", "review_to": []}}}}


def _hub(path):
    c = sqlite3.connect(path)
    c.executescript("""
        CREATE TABLE group_membership (username TEXT, group_name TEXT, gid INTEGER, cluster TEXT,
            collected_at TEXT, has_account INTEGER, source_site TEXT);
        CREATE TABLE jobs (job_id TEXT, user_name TEXT, partition TEXT, submit_time TEXT, source_site TEXT);""")
    t = (NOW - timedelta(hours=1)).isoformat()
    for u, g in (("pmorgan", "pmorgan$"), ("ann", "pmorgan$"), ("bo", "pmorgan$"),
                 ("tyoung", "tyoung$"), ("yu", "tyoung$")):
        c.execute("INSERT INTO group_membership VALUES (?, ?, 1, 'hpc1', ?, 1, 'hpc1')", (u, g, t))
    c.commit()
    c.close()


@pytest.fixture
def world(tmp_path, monkeypatch):
    from nomad import lab_check as L
    monkeypatch.setattr(L.os, "geteuid", lambda: 1000)
    _hub(tmp_path / "combined.db")
    rec_path = tmp_path / "lab_check.db"
    cfg = {"v": CONFIG}

    def context():
        from nomad.facts import open_readonly
        conn = open_readonly(tmp_path / "combined.db")
        s = L.settings(cfg["v"], None)
        return L, cfg["v"], None, conn, s, rec_path, None
    monkeypatch.setattr(lab_check, "_context", context)
    audit = []

    async def log_action(user, action, target="", details="{}"):
        audit.append((user, action, target))
    monkeypatch.setattr("nomad.console.app.models.activity.log_action", log_action)
    who = {"v": {"username": "pmorgan", "role": "viewer"}}
    app = FastAPI()
    app.include_router(lab_check.router, prefix="/api/v1/lab/check")
    app.dependency_overrides[require_user] = lambda: who["v"]
    return TestClient(app), who, audit, cfg, rec_path


def test_a_pi_sees_and_answers_their_labs_check(world):
    client, who, audit, _, rec_path = world
    got = client.get("/api/v1/lab/check").json()
    assert got["on"] and [v["lab"] for v in got["labs"]] == ["pmorgan$"]
    v = got["labs"][0]
    assert v["may_answer"] and v["as"] == "pi" and {q["netid"] for q in v["questions"]} == {"ann", "bo"}
    r = client.post("/api/v1/lab/check/answer", json={"group": "pmorgan$", "netid": "bo", "answer": "left",
                                                      "data": "keep", "note": "graduated"})
    assert r.status_code == 200 and r.json()["answer"]["by"] == "pmorgan"
    assert audit[-1] == ("pmorgan", "lab_check_answer", "bo in pmorgan$")
    n = len(audit)
    assert client.post("/api/v1/lab/check/answer", json={"group": "pmorgan$", "netid": "bo",
                                                         "answer": "left"}).status_code == 400
    assert len(audit) == n                                                     # refused: not in the audit log
    r = client.post("/api/v1/lab/check/answer", json={"group": "pmorgan$", "netid": "yu", "answer": "here"})
    assert r.status_code == 400 and "not someone" in r.json()["detail"]
    assert client.post("/api/v1/lab/check/submit", json={"group": "pmorgan$"}).status_code == 400
    client.post("/api/v1/lab/check/answer", json={"group": "pmorgan$", "netid": "ann", "answer": "here"})
    r = client.post("/api/v1/lab/check/submit", json={"group": "pmorgan$"})
    assert r.status_code == 200 and client.get("/api/v1/lab/check").json()["labs"][0]["submitted"]["by"] == "pmorgan"


def test_no_one_else_answers(world):
    client, who, audit, _, _ = world
    assert client.get("/api/v1/lab/check?group=tyoung$").status_code == 403       # another PI's lab
    r = client.post("/api/v1/lab/check/answer", json={"group": "tyoung$", "netid": "yu", "answer": "here"})
    assert r.status_code == 403 and not audit
    who["v"] = {"username": "olive", "role": "operator"}
    v = client.get("/api/v1/lab/check?group=tyoung$").json()["labs"][0]
    assert not v["may_answer"] and v["as"] == "staff"                          # staff see it
    r = client.post("/api/v1/lab/check/answer", json={"group": "tyoung$", "netid": "yu", "answer": "here"})
    assert r.status_code == 403 and not audit                                 # operators don't answer
    # an operator who leads a lab answers for it, as its PI
    who["v"] = {"username": "tyoung", "role": "operator"}
    v = client.get("/api/v1/lab/check").json()["labs"][0]
    assert v["lab"] == "tyoung$" and v["may_answer"] and v["as"] == "pi"
    r = client.post("/api/v1/lab/check/answer", json={"group": "tyoung$", "netid": "yu", "answer": "here"})
    assert r.status_code == 200 and r.json()["answer"]["as_role"] == "pi"
    who["v"] = {"username": "adam", "role": "admin"}
    r = client.post("/api/v1/lab/check/answer", json={"group": "tyoung$", "netid": "yu", "answer": "not_mine"})
    assert r.status_code == 200 and r.json()["answer"]["as_role"] == "admin"
    assert client.get("/api/v1/lab/check?group=bad name").status_code == 400


def test_staffs_to_do(world):
    client, who, audit, _, _ = world
    client.post("/api/v1/lab/check/answer", json={"group": "pmorgan$", "netid": "bo", "answer": "left", "data": "ask"})
    assert client.get("/api/v1/lab/check/todo").status_code == 403
    who["v"] = {"username": "olive", "role": "operator"}
    t = client.get("/api/v1/lab/check/todo").json()
    kinds = sorted((i["kind"], i["netid"], i["site"]) for i in t["todo"]["items"])
    assert kinds == [("data", "bo", ""), ("remove", "bo", "hpc1")]
    assert [l["lab"] for l in t["status"]["labs"]] == ["pmorgan$", "tyoung$"]
    item = next(i for i in t["todo"]["items"] if i["kind"] == "data")
    r = client.post("/api/v1/lab/check/done", json={"round": item["round"], "lab": "pmorgan$", "netid": "bo",
                                                    "kind": "data", "site": "", "note": " "})
    assert r.status_code == 400
    r = client.post("/api/v1/lab/check/done", json={"round": item["round"], "lab": "pmorgan$", "netid": "bo",
                                                    "kind": "data", "site": "", "note": "asked Carol: kept"})
    assert r.status_code == 200 and audit[-1][1] == "lab_check_done"
    t = client.get("/api/v1/lab/check/todo").json()
    assert [i["kind"] for i in t["todo"]["items"]] == ["remove"] and t["todo"]["done"][0]["done"]["note"]


def test_the_check_off(world):
    client, who, _, cfg, _ = world
    cfg["v"] = {"console": {"labs": {"group_pattern": "{netid}$"}}}
    assert client.get("/api/v1/lab/check").json() == {"on": False, "labs": []}
    r = client.post("/api/v1/lab/check/answer", json={"group": "pmorgan$", "netid": "bo", "answer": "here"})
    assert r.status_code == 409
