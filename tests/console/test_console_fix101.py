"""Fix 101: one node over a window, GET /api/v1/node (nomad 1.41.0's facts.node).

    python -m pytest -q tests/console/test_console_fix101.py

Anyone signed in reads a node's machine readings; staff see every job on it
and whose, and Slurm's reasons; anyone else their own jobs, the others counted.
"""
import json
import sqlite3
from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nomad.console.app.api.routes import v1
from nomad.console.app.services.access import require_user

NOW = datetime.now().replace(second=0, microsecond=0)


@pytest.fixture
def world(tmp_path, monkeypatch):
    db = tmp_path / "combined.db"
    c = sqlite3.connect(db)
    c.executescript("""
        CREATE TABLE node_state (timestamp TEXT, node_name TEXT, state TEXT, cpus_total INTEGER, cpus_alloc INTEGER,
            cpu_load REAL, memory_total_mb INTEGER, memory_alloc_mb INTEGER, memory_free_mb INTEGER,
            partitions TEXT, reason TEXT, gres TEXT, source_site TEXT);
        CREATE TABLE jobs (job_id TEXT, user_name TEXT, state TEXT, node_list TEXT, start_time TEXT,
            end_time TEXT, req_cpus INTEGER, source_site TEXT);
    """)
    for k in range(0, 24 * 12):
        t = NOW - timedelta(minutes=5 * k)
        down = 20 <= k < 30
        c.execute("INSERT INTO node_state VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (t.isoformat(), "n012", "DOWN" if down else "MIXED", 48, 0 if down else 12, 10.0, 256000, 0,
                   100000, "basic", "kim's job hung it" if down else None, "", "hpc1"))
    for jid, user, back in (("1", "amy", 5), ("2", "bob", 4)):
        c.execute("INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?)",
                  (jid, user, "COMPLETED", "n[011-012]", (NOW - timedelta(hours=back)).isoformat(),
                   (NOW - timedelta(hours=back - 1)).isoformat(), 4, "hpc1"))
    c.commit()
    c.close()
    monkeypatch.setattr(v1, "get_combined_db_path", lambda: str(db))
    monkeypatch.setattr(v1, "_config", lambda: {})
    v1._NODE_CACHE.clear()
    app = FastAPI()
    app.include_router(v1.router, prefix="/api/v1")
    who = {"username": "amy", "role": "viewer"}
    app.dependency_overrides[require_user] = lambda: dict(who)
    return TestClient(app), who


def test_a_person_sees_the_machine_and_their_own_jobs(world):
    client, who = world
    r = client.get("/api/v1/node", params={"site": "hpc1", "node": "n012", "hours": 24})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["kind"] == "node" and d["scope"] == "person" and d["series"]["cpu_alloc_pct"][0][1] == 25.0
    assert [e["job_id"] for e in d["events"] if e["kind"] == "job"] == ["1", "1"]
    assert d["jobs"]["others"] == {"started": 1, "ended": 1}
    text = json.dumps(d)
    assert "bob" not in text and "kim" not in text


def test_staff_see_whose_and_why(world):
    client, who = world
    who.update(username="ops", role="operator")
    d = client.get("/api/v1/node", params={"site": "hpc1", "node": "n012"}).json()
    assert {e.get("user") for e in d["events"] if e["kind"] == "job"} == {"amy", "bob"}
    down = next(e for e in d["events"] if e["kind"] == "state" and e["condition"] == "down")
    assert down["reason"] == "kim's job hung it"


def test_a_window_by_its_ends(world):
    client, _ = world
    since = (NOW - timedelta(hours=3)).isoformat(timespec="minutes")
    d = client.get("/api/v1/node", params={"site": "hpc1", "node": "n012", "from": since,
                                           "to": NOW.isoformat(timespec="minutes")}).json()
    assert d["window"]["since"].startswith(since) and d["window"]["step_minutes"] == 5


def test_what_is_refused(world):
    client, _ = world
    assert client.get("/api/v1/node", params={"site": "hpc1", "node": "n0;12"}).status_code == 400
    assert client.get("/api/v1/node", params={"site": "hpc1", "node": "n999"}).status_code == 404
    assert client.get("/api/v1/node", params={"site": "hpc1", "node": "n012", "from": "yesterday"}).status_code == 400
    assert client.get("/api/v1/node", params={"site": "hpc1", "node": "n012", "hours": 24 * 100}).status_code == 422
