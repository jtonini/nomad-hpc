"""Fix 79: where a job would start soonest (nomad 1.25.4).

    python -m pytest -q tests/console/test_console_fix79.py

The hub sorts the cluster's partitions (nomad.submit.where) and asks the
gate, as the person, when Slurm would start that very text in each; the
Console answers with the rows, the recommended one and the one "Fastest
start" takes. A read: nothing is logged or sent beyond the gate's starts.
"""
import sqlite3

import pytest

from nomad.console.app.api.routes import submit
from test_console_fix75 import _wait, world  # noqa: F401  (fixture)

SHA = "c" * 64


@pytest.fixture
def hubdb(tmp_path, monkeypatch):
    db = tmp_path / "combined.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE partition_settings (cluster TEXT, partition TEXT, nodes TEXT, is_default INTEGER, "
                 "source_site TEXT, settings TEXT, gone_at TEXT)")
    for p, n, d in (("basic", "cn[01-08]", 1), ("medium", "cn[09-13]", 0), ("all_768", "cn[09-13]", 0),
                    ("condos", "cn[50-61]", 0), ("morgan", "cn[55-58]", 0)):
        conn.execute("INSERT INTO partition_settings VALUES ('hpc1', ?, ?, ?, 'hpc1', '{}', NULL)", (p, n, d))
    conn.execute("CREATE TABLE node_state (node_name TEXT, memory_total_mb INTEGER, gres TEXT, timestamp TEXT, "
                 "source_site TEXT, partitions TEXT)")
    for i in range(1, 14):
        conn.execute("INSERT INTO node_state VALUES (?, ?, '', '2026-11-02T22:00:00', 'hpc1', '')",
                     (f"cn{i:02d}", 384000 if i <= 8 else 768000))
    for i in range(50, 62):
        conn.execute("INSERT INTO node_state VALUES (?, 384000, '', '2026-11-02T22:00:00', 'hpc1', '')",
                     (f"cn{i}",))
    conn.commit()
    conn.close()
    from nomad.console.app.services import database
    monkeypatch.setattr(database, "get_combined_db_path", lambda: db)
    from nomad.condo import config as ccfg
    report = ccfg.from_dict({"report": {"clusters": {"hpc1": {"guest_partitions": ["condos"], "condos": {
        "morgan": {"owner": "pmorgan", "partition": "morgan"}}}}}})
    monkeypatch.setattr(ccfg, "load", lambda path, config_target=None: report)
    import nomad.actions.remote as nr
    monkeypatch.setattr(nr, "_config", lambda path=None: {"submit": {"where": {"reserve_nodes": 1}}})
    return db


def test_where_asks_the_gate_for_the_sorted_partitions(world, hubdb):  # noqa: F811
    client, who, calls, audit, _ = world
    starts = {"ok": True, "now": "2026-11-02T22:40:00", "nodes": {"medium": {"idle": 3}},
              "starts": [{"partition": "basic", "start": "2026-11-03T04:00:00", "soon": False},
                         {"partition": "condos", "start": "2026-11-02T22:40:30", "soon": True},
                         {"partition": "medium", "start": "2026-11-02T22:40:30", "soon": True}]}
    fake = submit._remote()
    real_call = fake.call

    def call(site, op, user=None, hub=None, **opts):
        if op == "starts":
            calls.append((site["name"], op, user, opts))
            return starts
        return real_call(site, op, user, hub, **opts)
    fake.call = call
    r = client.post("/api/submit/ask", json={"site": "hpc1", "op": "where", "script": "/scratch/amy/r/job.sh",
                                             "sha256": SHA, "cpus": 4, "mem": "8G", "time": "4:00:00"})
    assert r.status_code == 200, r.text
    a = _wait(client, r.json()["id"])["answer"]
    assert a["ok"], a
    site, op, user, opts = calls[-1]
    assert (site, op, user) == ("hpc1", "starts", "amy")
    assert opts == {"partitions": "basic,condos,medium", "script": "/scratch/amy/r/job.sh", "sha256": SHA,
                    "cpus": 4, "mem": "8G", "time": "4:00:00"}
    assert [(x["partition"], x["role"], x["allowed"]) for x in a["rows"]] == [
        ("basic", "shared", True), ("condos", "guest", True), ("medium", "overflow", True)]
    assert a["recommended"] == "condos" and a["fastest"] == "medium" and audit == []


def test_where_refuses_what_the_gate_would(world, hubdb):  # noqa: F811
    client, who, calls, audit, _ = world
    for body, code in (({"site": "hpc1", "op": "where", "script": "/x/j.sh"}, 400),             # no sha256
                       ({"site": "hpc1", "op": "where", "script": "j.sh", "sha256": SHA}, 400),
                       ({"site": "hpc0", "op": "where", "script": "/x/j.sh", "sha256": SHA}, 409)):
        assert client.post("/api/submit/ask", json=body).status_code == code, body
    who["v"] = {"username": "amy", "role": "viewer", "via": "directory", "view_as_by": "admin", "read_only": True}
    assert client.post("/api/submit/ask", json={"site": "hpc1", "op": "where", "script": "/x/j.sh",
                                                "sha256": SHA}).status_code == 403
    assert calls == []


def test_a_text_file_is_read_only_where_editing_is_on(world):  # noqa: F811
    client, who, calls, audit, _ = world
    body = {"site": "hpc1", "op": "read", "path": "/scratch/amy/r/analysis.py"}
    r = client.post("/api/submit/ask", json=body)
    assert r.status_code == 403 and "isn't turned on" in r.json()["detail"] and calls == []
    fake = submit._remote()
    fake.editing = lambda s: s.get("name") == "hpc1"
    r = client.post("/api/submit/ask", json=body)
    assert r.status_code == 200, r.text
    _wait(client, r.json()["id"])
    assert calls[-1][:3] == ("hpc1", "read", "amy") and calls[-1][3] == {"path": "/scratch/amy/r/analysis.py"}
    assert audit == []                                                  # a read
    for bad in ("relative.py", "/x/../etc/passwd"):
        assert client.post("/api/submit/ask", json={**body, "path": bad}).status_code == 400


def test_one_where_at_a_time_and_a_job_sent_again(world, hubdb, monkeypatch):  # noqa: F811
    import threading
    from nomad.console.app.api.routes import auth
    from test_console_fix75 import USERS
    monkeypatch.setattr(auth, "_load_users", lambda: {**USERS, "cy": {"source": "directory"}})
    client, who, calls, audit, _ = world
    fake = submit._remote()
    real_call = fake.call
    held = threading.Event()

    def call(site, op, user=None, hub=None, **opts):
        if op == "starts":
            calls.append((site["name"], op, user, opts))
            held.wait(5)
            return {"ok": True, "now": "2026-11-02T22:40:00", "nodes": {}, "starts": []}
        return real_call(site, op, user, hub, **opts)
    fake.call = call
    body = {"site": "hpc1", "op": "where", "job": "4815162", "sha256": SHA, "time": "1:00:00"}
    r = client.post("/api/submit/ask", json=body)
    assert r.status_code == 200, r.text
    second = client.post("/api/submit/ask", json=body)
    assert second.status_code == 429 and "still asking" in second.json()["detail"]
    # and at most WHERE_IN_ALL of everyone's at once (the gate answers two at a time)
    who["v"] = {"username": "sam", "role": "viewer", "via": "sso"}
    r2 = client.post("/api/submit/ask", json=body)
    assert r2.status_code == 200, r2.text
    who["v"] = {"username": "cy", "role": "viewer", "via": "directory"}
    third = client.post("/api/submit/ask", json=body)
    assert third.status_code == 429 and "Others are asking" in third.json()["detail"]
    held.set()
    who["v"] = {"username": "sam", "role": "viewer", "via": "sso"}       # an answer is its asker's only
    _wait(client, r2.json()["id"])
    who["v"] = {"username": "amy", "role": "viewer", "via": "directory"}
    _wait(client, r.json()["id"])
    site, op, user, opts = calls[-1]
    assert op == "starts" and opts["job"] == "4815162" and "script" not in opts
    assert client.post("/api/submit/ask", json={**body, "script": "/x/j.sh"}).status_code == 400   # one of them


def test_an_older_gate_is_said_as_such(world):  # noqa: F811
    client, who, calls, audit, _ = world
    fake = submit._remote()
    fake.editing = lambda s: True
    fake.call = lambda site, op, user=None, hub=None, **o: {"ok": False, "error": f"not something the gate does: {op}"}
    r = client.post("/api/submit/ask", json={"site": "hpc1", "op": "read", "path": "/scratch/amy/a.py"})
    a = _wait(client, r.json()["id"])["answer"]
    assert "older than 1.25.4" in a["error"]
