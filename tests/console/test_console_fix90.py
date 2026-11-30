"""Fix 90: the lab check's answer for several at once (nomad 1.33.1), and staff's routes refused first.

    python -m pytest -q tests/console/test_console_fix90.py

POST /api/v1/lab/check/answers keeps the same answer for several of a lab's
people, all or none, checked before the audit log has it, and only from the
lab's PI or an administrator; GET /todo and POST /done refuse anyone but
staff before reading what they sent.
"""
from datetime import timedelta

from test_console_fix89 import NOW, world  # noqa: F401 -- the fixture


def _add(tmp, *names):
    import sqlite3
    c = sqlite3.connect(tmp)
    t = (NOW - timedelta(hours=1)).isoformat()
    for n in names:
        c.execute("INSERT INTO group_membership VALUES (?, 'pmorgan$', 1, 'hpc1', ?, 1, 'hpc1')", (n, t))
    c.commit()
    c.close()


def test_a_pi_answers_for_several_at_once(world):  # noqa: F811
    client, who, audit, _, rec_path = world
    _add(rec_path.parent / "combined.db", "cal", "dan")
    r = client.post("/api/v1/lab/check/answers", json={"group": "pmorgan$", "netids": ["cal", "dan"],
                                                       "answer": "left", "data": "ask"})
    assert r.status_code == 200, r.text
    assert [a["netid"] for a in r.json()["answers"]] == ["cal", "dan"]
    assert audit[-1] == ("pmorgan", "lab_check_answers", "2 in pmorgan$")
    v = client.get("/api/v1/lab/check").json()["labs"][0]
    q = {x["netid"]: x for x in v["questions"]}
    assert q["cal"]["answer"] == "left" and q["dan"]["data"] == "ask"
    assert "last_job" in q["cal"] and "quiet" in q["cal"]


def test_all_or_none_and_only_the_lab_s_pi(world):  # noqa: F811
    client, who, audit, _, rec_path = world
    _add(rec_path.parent / "combined.db", "cal")
    r = client.post("/api/v1/lab/check/answers", json={"group": "pmorgan$", "netids": ["cal", "yu"],
                                                       "answer": "left", "data": "ask"})
    assert r.status_code == 400 and not audit                    # yu isn't Morgan's: none kept, nothing logged
    v = client.get("/api/v1/lab/check").json()["labs"][0]
    assert not any(q["answer"] for q in v["questions"])
    r = client.post("/api/v1/lab/check/answers", json={"group": "pmorgan$", "netids": ["Bad Name"],
                                                       "answer": "here"})
    assert r.status_code == 400
    r = client.post("/api/v1/lab/check/answers", json={"group": "tyoung$", "netids": ["yu"], "answer": "here"})
    assert r.status_code == 403 and not audit                    # another PI's lab
    who["v"] = {"username": "olive", "role": "operator"}
    r = client.post("/api/v1/lab/check/answers", json={"group": "pmorgan$", "netids": ["cal"], "answer": "here"})
    assert r.status_code == 403 and not audit


def test_staff_routes_refuse_first(world):  # noqa: F811
    client, who, _, _, _ = world
    assert client.post("/api/v1/lab/check/done", json={}).status_code == 403     # not 422
    assert client.get("/api/v1/lab/check/todo").status_code == 403
    who["v"] = {"username": "olive", "role": "operator"}
    assert client.post("/api/v1/lab/check/done", json={}).status_code == 422     # staff: then the body
