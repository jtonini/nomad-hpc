"""Fix 103: the corridor display, touched: a node's day, a partition's, a day of the week.

    python -m pytest -q tests/console/test_console_fix103.py

GET /api/display/more answers the screen (its key) and an administrator,
as GET /api/display does, by the same rules: no person, job or node reason;
a node unnamed unless node_names is set; job counts and waits only where
more than MIN_PEOPLE people's jobs make them.
"""
import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from nomad.console.app.api.routes import display
from test_console_fix99 import KEY, PEOPLE, make_db, world  # noqa: F401  (the fixture)


def with_nodes(db, people_on_n01=5):
    """Each job's nodes: hpc1's basic jobs on sp-n01 (``people_on_n01`` people's), hpc0's on ar-g1."""
    c = sqlite3.connect(db)
    c.execute("ALTER TABLE jobs ADD COLUMN node_list TEXT")
    c.execute("UPDATE jobs SET node_list = 'sp-n02' WHERE source_site = 'hpc1'")
    for u in PEOPLE[:people_on_n01]:
        c.execute("UPDATE jobs SET node_list = 'sp-n01' WHERE source_site = 'hpc1' AND partition = 'basic' "
                  "AND user_name = ?", (u,))
    c.execute("UPDATE jobs SET node_list = 'ar-g1' WHERE source_site = 'hpc0'")
    c.commit()
    c.close()


@pytest.fixture
def more(world, monkeypatch):  # noqa: F811
    display._MORE.clear()

    def get(params, headers=None, role="admin", token=True):
        from nomad.console.app.api.routes import display as d
        app = TestClient(d.router)
        world["get"](role=role)                 # who is signed in, for the request below
        h = dict(headers or {})
        if token:
            h.setdefault("Authorization", "Bearer x")
        from fastapi import FastAPI
        a = FastAPI()
        a.include_router(d.router, prefix="/api/display")
        return TestClient(a).get("/api/display/more", params=params, headers=h)
    world["more"] = get
    return world


def test_a_node_touched(more):
    make_db(more["db"], more["now"])
    with_nodes(more["db"])
    r = more["more"]({"what": "node", "site": "hpc1", "i": 0, "n": 6}, {"X-Display-Key": KEY}, token=False)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["name"] is None and d["kind"] == "cpu" and d["cores"] == 48 and d["memory_gb"] == 250.0
    assert d["now"] == {"in_use": 48, "out": False, "level": 4}
    assert d["busy_pct"] == 100 and d["core_hours"] >= 48 * 23 and d["series"]["cpu_alloc_pct"]
    assert d["partitions"] == ["basic", "cpunodes"]          # named on the screen (more than 3 people)
    assert d["jobs"]["started"] >= 5 and d["jobs"]["ended"] >= 5 and not d["spans"]
    text = json.dumps(d)
    for secret in PEOPLE + ["jsmith", "secret-job", "sp-n0", "1001"]:
        assert secret not in text, secret


def test_few_peoples_jobs_are_not_counted(more):
    make_db(more["db"], more["now"])
    with_nodes(more["db"], people_on_n01=2)
    d = more["more"]({"what": "node", "site": "hpc1", "i": 0, "n": 6}).json()
    assert d["jobs"] == {"few": True}


def test_a_node_out_of_service_and_a_lab_node(more):
    make_db(more["db"], more["now"])
    with_nodes(more["db"])
    d = more["more"]({"what": "node", "site": "hpc1", "i": 3, "n": 6}).json()
    assert d["now"]["out"] is True and d["spans"] and d["spans"][0]["what"] == "down"
    assert "jsmith" not in json.dumps(d) and "wedged" not in json.dumps(d)       # Slurm's reason: never
    lab = more["more"]({"what": "node", "site": "hpc1", "i": 4, "n": 6}).json()
    assert lab["kind"] == "lab" and lab["partitions"] == [] and "morgan" not in json.dumps(lab)


def test_a_gpu_node_and_names_when_set(more):
    make_db(more["db"], more["now"])
    with_nodes(more["db"])
    d = more["more"]({"what": "node", "site": "hpc0", "i": 0, "n": 2}).json()
    assert d["kind"] == "gpu" and d["gpus"] == 4 and d["gpu_model"] == "A100"
    assert d["jobs"] == {"few": True}                       # two people: not counted
    more["config"]["console"]["display"]["node_names"] = True
    display._MORE.clear()
    assert more["more"]({"what": "node", "site": "hpc0", "i": 0, "n": 2}).json()["name"] == "ar-g1"


def test_what_is_refused(more):
    make_db(more["db"], more["now"])
    m = more["more"]
    assert m({"what": "node", "site": "hpc1", "i": 0, "n": 7}).status_code == 409   # the screen's nodes moved on
    assert m({"what": "node", "site": "hpc1", "i": 9, "n": 6}).status_code == 404
    assert m({"what": "node", "site": "hub1", "i": 0, "n": 1}).status_code == 404    # not on the screen
    assert m({"what": "node", "site": "-x", "i": 0, "n": 1}).status_code == 400
    assert m({"what": "job", "site": "hpc1"}).status_code == 422
    assert m({"what": "node", "site": "hpc1", "i": 0, "n": 6}, role="viewer").status_code == 403
    assert m({"what": "node", "site": "hpc1", "i": 0, "n": 6}, token=False).status_code == 401
    more["config"]["console"]["display"]["touch"] = False
    display._MORE.clear()
    assert m({"what": "node", "site": "hpc1", "i": 0, "n": 6}, {"X-Display-Key": KEY}, token=False).status_code == 403
    assert m({"what": "node", "site": "hpc1", "i": 0, "n": 6}).status_code == 200    # the preview still opens it


def test_a_partition_touched(more):
    make_db(more["db"], more["now"])
    m = more["more"]
    d = m({"what": "partition", "site": "hpc1", "name": "basic"}).json()
    assert d["nodes"] == 2 and d["cores"] == 96 and d["in_use"] == 48 and len(d["hours"]) == 25
    assert d["hours"][-1]["cores"] == 48
    w = d["week"]
    assert w["people"] == 5 and w["jobs"] >= 5 and w["wait_median"] == 3.0 and w["run_median"] == 60.0
    assert m({"what": "partition", "site": "hpc1", "name": "smalluse"}).status_code == 404   # two people: not named
    labs = m({"what": "partition", "site": "hpc1", "labs": 1}).json()
    assert labs["labs"] == 1 and labs["name"] is None and labs["nodes"] == 1 and labs["week"] == {"few": True}
    assert "morgan" not in json.dumps(labs) and "farah" not in json.dumps(labs)


def test_the_days_of_the_week(world):  # noqa: F811
    make_db(world["db"], world["now"])
    w = world["get"]({"X-Display-Key": KEY}, token=False).json()["week"]
    assert len(w["days"]) == 7 and sum(d["finished"] for d in w["days"]) == w["finished"]
    busy = [d for d in w["days"] if d["finished"]]
    assert busy and all(d["clusters"] == [{"name": "hpc1", "pct": 100}] for d in busy)   # hpc0 left out
    assert sum(d["core_hours"] for d in w["days"]) == round(w["core_hours"])
