"""Fix 83: My Lab > Cluster use, a lab's share of each cluster (nomad 1.30.0).

    python -m pytest -q tests/console/test_console_fix83.py

GET /api/v1/lab/share: a PI's own labs (one by ?group=, never another's),
others' figures resting on fewer than MIN_PEOPLE people left out; staff name
the lab and see every figure; answers kept a few minutes; an older nomad says
what it needs.
"""
import sqlite3
from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nomad.console.app.api.routes import v1
from nomad.console.app.services.access import require_user

CONFIG = {"console": {"labs": {"group_pattern": "{netid}$"}}}
REPORT = """
[report.clusters.hpc1.condos.smith]
owner = "jsmith"

[report.clusters.hpc1.condos.jones_lab]
owner = "rjones"
"""


def _db(path):
    # A PI's window ends at the last midnight (nomad 1.30.0) SETTLE_HOURS ago
    # (in the first hours of a day, the one before): the jobs are before it.
    from nomad.facts.share import SETTLE_HOURS
    now = datetime.combine((datetime.now() - timedelta(hours=SETTLE_HOURS)).date(), datetime.min.time())
    c = sqlite3.connect(path)
    c.executescript("""
    CREATE TABLE node_state (timestamp TEXT, node_name TEXT, state TEXT, cpus_total INTEGER,
        cpus_alloc INTEGER, memory_total_mb INTEGER, partitions TEXT, gres TEXT, source_site TEXT);
    CREATE TABLE jobs (job_id TEXT, user_name TEXT, partition TEXT, node_list TEXT, submit_time TEXT,
        start_time TEXT, end_time TEXT, state TEXT, req_cpus INTEGER, runtime_seconds INTEGER,
        alloc_tres TEXT, pending_reason TEXT, source_site TEXT);
    CREATE TABLE group_membership (username TEXT, group_name TEXT, collected_at TEXT, has_account INTEGER,
        source_site TEXT, cluster TEXT);
    """)
    layout = {"c01": "smith,condos", "c02": "jones_lab,condos", "n01": "basic", "n02": "basic"}
    t = now - timedelta(days=10)
    while t <= datetime.now():
        for n, parts in layout.items():
            c.execute("INSERT INTO node_state VALUES (?, ?, 'MIXED', 32, 0, 256000, ?, NULL, 'hpc1')",
                      (t.isoformat(), n, parts))
        t += timedelta(hours=1)

    def job(jid, user, part, node, start_h, hours, cpus, reason=None, wait_h=0):
        s = now - timedelta(hours=start_h)
        c.execute("INSERT INTO jobs VALUES (?,?,?,?,?,?,?,'COMPLETED',?,?,?,?,'hpc1')",
                  (jid, user, part, node, (s - timedelta(hours=wait_h)).isoformat(), s.isoformat(),
                   (s + timedelta(hours=hours)).isoformat(), cpus, hours * 3600, f"cpu={cpus},node=1", reason))
    job("1", "jsmith", "smith", "c01", 48, 10, 16)
    job("2", "s1", "basic", "n01", 30, 10, 8)
    job("3", "g1", "basic", "n01", 20, 2, 8, "Resources", wait_h=8)
    job("4", "g2", "basic", "n02", 70, 5, 8)
    job("5", "g3", "basic", "n02", 90, 5, 8)
    job("6", "rjones", "jones_lab", "c02", 40, 4, 16)
    job("7", "s1", "condos", "c02", 60, 2, 4)
    for u, g in (("jsmith", "jsmith$"), ("s1", "jsmith$"), ("rjones", "rjones$")):
        c.execute("INSERT INTO group_membership VALUES (?, ?, ?, 1, 'hpc1', 'hpc1')", (u, g, now.isoformat()))
    c.commit()
    c.close()


@pytest.fixture
def world(tmp_path, monkeypatch):
    from nomad.condo import config as ccfg
    db = tmp_path / "combined.db"
    _db(db)
    rt = tmp_path / "report.toml"
    rt.write_text(REPORT)
    settings = ccfg.load(rt)
    monkeypatch.setattr(v1, "get_combined_db_path", lambda: db)
    monkeypatch.setattr(v1, "_config", lambda: CONFIG)
    import nomad.console.app.services.condos as sc
    monkeypatch.setattr(sc, "load_settings", lambda: (settings, None))
    v1._SHARE_CACHE.clear()
    v1._SHARE_SLOTS = None
    who = {"v": {"username": "jsmith", "role": "viewer"}}
    app = FastAPI()
    app.include_router(v1.router, prefix="/api/v1")
    app.dependency_overrides[require_user] = lambda: who["v"]
    return TestClient(app), who


def test_a_pi_gets_their_labs_share_with_few_others_left_out(world):
    client, who = world
    r = client.get("/api/v1/lab/share", params={"days": 20})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["kind"] == "lab_share" and d["window"]["days"] == 30 and d["min_others"] == v1.MIN_PEOPLE
    assert d["window"]["whole_days"] and d["window"]["until"].endswith("T00:00:00")
    lab, = d["labs"]
    assert lab["group"] == "jsmith$" and lab["as"] == "pi"
    hpc1, = lab["clusters"]
    rows = {x["where"]: x for x in hpc1["rows"]}
    assert rows["own_condo"]["lab_core_hours"] == 160
    # g1, g2 and g3 each alone on the shared nodes the day they ran: those days left out of others'
    assert rows["shared"]["lab_core_hours"] == 80 and rows["shared"]["others_core_hours"] == 0
    assert rows["shared"]["others_left_out_days"] == 3 and rows["shared"]["idle_pct"] is None
    assert rows["other_condos"]["lab_core_hours"] == 8
    assert rows["other_condos"]["others_core_hours"] == 0 and rows["other_condos"]["others_left_out_days"] == 1
    assert hpc1["total"]["others_left_out_days"] == 4 and hpc1["total"]["idle_pct"] is None
    # g1 waited behind the lab, alone that day: left out
    assert hpc1["waits"]["others"]["jobs"] == 0 and hpc1["waits"]["others"]["left_out_days"] == 1
    assert "owners" not in str(hpc1["own_condos"])


def test_a_lab_by_group_never_another(world):
    client, who = world
    assert client.get("/api/v1/lab/share", params={"group": "jsmith$"}).status_code == 200
    r = client.get("/api/v1/lab/share", params={"group": "rjones$"})
    assert r.status_code == 403
    assert client.get("/api/v1/lab/share", params={"group": "a b"}).status_code == 400
    who["v"] = {"username": "nobody", "role": "viewer"}
    assert client.get("/api/v1/lab/share").json()["labs"] == []


def test_staff_name_the_lab_and_see_every_figure(world):
    client, who = world
    who["v"] = {"username": "adm", "role": "admin"}
    assert client.get("/api/v1/lab/share").status_code == 400
    d = client.get("/api/v1/lab/share", params={"group": "jsmith$", "days": 20}).json()
    assert d["window"]["days"] == 20 and d["min_others"] == 0 and not d["window"]["whole_days"]
    rows = {x["where"]: x for x in d["labs"][0]["clusters"][0]["rows"]}
    assert rows["other_condos"]["others_core_hours"] == 64
    assert d["labs"][0]["clusters"][0]["waits"]["behind_lab"]["jobs"] == 1


def test_an_answer_is_kept_a_few_minutes(world, monkeypatch):
    client, who = world
    from nomad import facts
    real, asked = facts.share, []

    def counted(*a, **kw):
        asked.append(kw.get("days"))
        return real(*a, **kw)
    monkeypatch.setattr(facts, "share", counted)
    for _ in range(3):
        assert client.get("/api/v1/lab/share", params={"days": 30}).status_code == 200
    client.get("/api/v1/lab/share", params={"days": 90})
    assert asked == [30, 90]


def test_an_older_nomad_says_what_it_needs(world, monkeypatch):
    client, who = world
    from nomad import facts
    monkeypatch.delattr(facts, "share")
    r = client.get("/api/v1/lab/share")
    assert r.status_code == 503 and "1.30.0" in r.json()["detail"]
