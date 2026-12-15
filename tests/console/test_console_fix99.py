"""Fix 99: the corridor display, GET /api/display.

    python -m pytest -q tests/console/test_console_fix99.py

The screen reads with its key (while [console.display] enabled is true), an
administrator previews it either way, anyone else is refused; and what it
holds is aggregates any signed-in person already sees: no person, job, node
name or node reason, and no figure resting on MIN_PEOPLE people or fewer.
"""
import json
import sqlite3
from datetime import date, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nomad.console.app.api.routes import display, v1
from nomad.console.app.services import database

KEY = "k" * 40
PEOPLE = ["alice", "bruno", "carla", "dmitri", "erin", "farah"]


def ts(t):
    return t.isoformat()


def make_db(path, now, launch_days=None, hub=False):
    c = sqlite3.connect(path)
    c.executescript("""
        CREATE TABLE sync_sites (name TEXT, synced_at TEXT, last_success TEXT, error TEXT);
        CREATE TABLE node_state (id INTEGER PRIMARY KEY, timestamp TEXT, node_name TEXT, state TEXT,
            cpus_total INTEGER, cpus_alloc INTEGER, memory_total_mb INTEGER, memory_alloc_mb INTEGER,
            gres TEXT, partitions TEXT, reason TEXT, source_site TEXT, cluster TEXT);
        CREATE INDEX ix_ns ON node_state (source_site, timestamp);
        CREATE TABLE jobs (job_id TEXT, user_name TEXT, job_name TEXT, state TEXT, partition TEXT,
            req_cpus INTEGER, req_mem_mb INTEGER, req_gpus INTEGER, runtime_seconds INTEGER,
            submit_time TEXT, start_time TEXT, end_time TEXT, wait_time_seconds INTEGER,
            source_site TEXT, cluster TEXT);
        CREATE TABLE job_summary (job_id TEXT, source_site TEXT, avg_cpu_percent REAL, peak_memory_gb REAL);
    """)
    for s in ("hpc1", "hpc0", "hpc2", "hub1", "oldone"):
        c.execute("INSERT INTO sync_sites VALUES (?, ?, ?, NULL)", (s, ts(now), ts(now)))
    # hpc1: 6 nodes, one down (with a reason naming someone), one drained but running, one idle.
    hpc1 = [("sp-n01", "ALLOCATED", 48, 48, "basic,cpunodes"), ("sp-n02", "MIXED", 48, 20, "cpunodes"),
              ("sp-n03", "IDLE", 48, 0, "basic"), ("sp-n04", "DOWN*", 48, 0, "cpunodes"),
              ("sp-n05", "MIXED+DRAIN", 48, 10, "morgan"), ("sp-n06", "IDLE+DRAIN", 48, 0, "smalluse")]
    hpc0 = [("ar-g1", "MIXED", 32, 16, "gpu"), ("ar-g2", "ALLOCATED", 32, 32, "gpu")]
    i = 0
    for back in range(7 * 24 * 60 - 30, -1, -30):    # every half hour for a week, as collected
        t = now - timedelta(minutes=back)
        for name, state, total, alloc, parts in hpc1:
            i += 1
            c.execute("INSERT INTO node_state VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (i, ts(t), name, state, total, alloc, 256000, 1000, "", parts,
                       "jsmith's job wedged it" if state.startswith("DOWN") else None, "hpc1", "hpc1"))
        for name, state, total, alloc, parts in hpc0:
            i += 1
            c.execute("INSERT INTO node_state VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (i, ts(t), name, state, total, alloc, 512000, 1000, "gpu:a100:4(S:0-1)", parts,
                       None, "hpc0", "hpc0"))
    # hpc2: last heard from 5 hours ago (stale); oldone: a month ago; hub1: no Slurm.
    for name, back in (("ur-1", 5 * 60),):
        i += 1
        c.execute("INSERT INTO node_state VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (i, ts(now - timedelta(minutes=back)), name, "IDLE", 16, 0, 64000, 0, "", "basic",
                   None, "hpc2", "hpc2"))
    i += 1
    c.execute("INSERT INTO node_state VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
              (i, ts(now - timedelta(days=30)), "old-1", "IDLE", 8, 0, 8000, 0, "", "basic", None,
               "oldone", "oldone"))
    n = 0

    def job(site, user, part, state="COMPLETED", ended=None, cpu=50.0, gpus=0, wait=120, cpus=4):
        nonlocal n
        n += 1
        end = ended or now - timedelta(hours=n % 100 + 1)
        start = end - timedelta(hours=1)
        c.execute("INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (str(1000 + n), user, f"secret-job-{user}", state, part, cpus, 4000, gpus, 3600,
                   ts(start - timedelta(seconds=wait)), ts(start),
                   ts(end) if state not in ("RUNNING", "PENDING") else "Unknown", wait, site, site))
        c.execute("INSERT INTO job_summary VALUES (?,?,?,?)", (str(1000 + n), site, cpu, 1.0))
    # hpc1 this week: five people on basic and cpunodes, two on smalluse, the lab's on morgan.
    for k, u in enumerate(PEOPLE[:5]):
        job("hpc1", u, "basic", wait=60 * (k + 1))
        job("hpc1", u, "cpunodes", wait=300)
    job("hpc1", "alice", "smalluse")
    job("hpc1", "bruno", "smalluse")
    job("hpc1", "farah", "morgan")
    job("hpc1", "alice", "basic", state="RUNNING")
    job("hpc1", "bruno", "cpunodes", state="PENDING")
    job("hpc1", "carla", "basic,cpunodes", state="PENDING")
    # hpc0 this week: two people only (their figures are theirs: left out)
    job("hpc0", "erin", "gpu", gpus=2)
    job("hpc0", "farah", "gpu", gpus=1)
    job("hpc0", "erin", "gpu", gpus=4, state="RUNNING")
    if launch_days is not None:
        launch = now - timedelta(days=launch_days)
        # before launch: jobs used a quarter of their cores, and one in four failed
        for k, u in enumerate(PEOPLE[:5]):
            job("hpc1", u, "basic", ended=launch - timedelta(days=3 + k), cpu=25.0)
            job("hpc1", u, "basic", ended=launch - timedelta(days=4 + k), cpu=25.0, state="FAILED")
            job("hpc1", u, "basic", ended=launch - timedelta(days=5 + k), cpu=25.0)
            job("hpc1", u, "basic", ended=launch - timedelta(days=6 + k), cpu=25.0)
    if hub:
        # The hub's own columns (nomad sync): each row's site and its row number there.
        c.executescript("""
            ALTER TABLE node_state ADD COLUMN _sync_site TEXT;
            ALTER TABLE node_state ADD COLUMN _src_rowid INTEGER;
            UPDATE node_state SET _sync_site = source_site, _src_rowid = id;
            CREATE UNIQUE INDEX ix_hub ON node_state (_sync_site, _src_rowid);
        """)
    c.commit()
    c.close()


@pytest.fixture
def world(tmp_path, monkeypatch):
    now = datetime.now()
    db = tmp_path / "combined.db"
    state = {"config": {"console": {"display": {"enabled": True, "key": KEY}}}, "db": db, "now": now}
    monkeypatch.setattr(database, "get_combined_db_path", lambda: str(db))
    monkeypatch.setattr(v1, "get_combined_db_path", lambda: str(db))
    monkeypatch.setattr(v1, "_config", lambda: state["config"])
    from nomad.console.app.services import condos
    from nomad.condo import config as ccfg
    lab = ccfg.Condo(name="morgan", cluster="hpc1", owners=["dmorgan"], partition="morgan")
    monkeypatch.setattr(condos, "load_settings", lambda: (ccfg.Settings(clusters={
        "hpc1": ccfg.ClusterCondos(name="hpc1", condos={"morgan": lab})}), None))
    display._KEPT.clear()
    app = FastAPI()
    app.include_router(display.router, prefix="/api/display")
    who = {"role": "admin", "username": "rcadmin"}

    async def fake_user(credentials=None):
        if credentials is None:
            from fastapi import HTTPException
            raise HTTPException(status_code=401, detail="Authentication required")
        return dict(who)
    monkeypatch.setattr(display, "require_user", fake_user)

    def get(headers=None, role="admin", token=True):
        who["role"] = role
        h = dict(headers or {})
        if token:
            h.setdefault("Authorization", "Bearer x")
        return TestClient(app).get("/api/display", headers=h)
    state["get"] = get
    return state


def test_who_may_read_it(world):
    make_db(world["db"], world["now"])
    get = world["get"]
    assert get(token=False).status_code == 401
    assert get(role="viewer").status_code == 403
    assert get(role="operator").status_code == 403
    r = get()
    assert r.status_code == 200 and r.json()["admin"]["enabled"] is True
    tv = get({"X-Display-Key": KEY}, token=False)
    assert tv.status_code == 200 and "admin" not in tv.json()
    assert get({"X-Display-Key": KEY[:-1] + "x"}, token=False).status_code == 401
    # a key header decides alone: a wrong one with an admin's session is refused too
    assert get({"X-Display-Key": "nope"}).status_code == 401
    world["config"]["console"]["display"]["enabled"] = False
    assert get({"X-Display-Key": KEY}, token=False).status_code == 401
    assert get().status_code == 200            # the preview, before it is turned on


def test_nothing_a_signed_in_person_would_not_see(world):
    make_db(world["db"], world["now"])
    text = json.dumps(world["get"]({"X-Display-Key": KEY}, token=False).json())
    for secret in PEOPLE + ["dmorgan", "jsmith", "secret-job", "sp-n0", "ar-g", "1001", "morgan"]:
        assert secret not in text, secret
    # the preview says how it is set up, and still names no one
    text = json.dumps(world["get"]().json())
    for secret in PEOPLE + ["jsmith", "secret-job", "sp-n0"]:
        assert secret not in text, secret


@pytest.mark.parametrize("hub", [False, True])
def test_the_clusters_now(world, hub):
    make_db(world["db"], world["now"], hub=hub)
    d = world["get"]({"X-Display-Key": KEY}, token=False).json()
    sites = {s["name"]: s for s in d["now"]["sites"]}
    # Slurm sites read this week, the most cores first; not the hub, not one gone a month
    assert [s["name"] for s in d["now"]["sites"]] == ["hpc1", "hpc0", "hpc2"]
    sp = sites["hpc1"]
    # down, and drained with nothing running: out of service; drained still running: computing
    assert sp["nodes"]["levels"] == [4, 2, 0, "out", 1, "out"]
    assert (sp["nodes"]["busy"], sp["nodes"]["idle"], sp["nodes"]["out"]) == (3, 1, 2)
    assert sp["cores"] == {"in_service": 192, "in_use": 78}
    assert sp["queue"] == {"running": 1, "pending": 2}
    ar = sites["hpc0"]
    assert ar["gpus"]["count"] == 8 and ar["gpus"]["in_use"] == 4
    assert sites["hpc2"]["stale"] is True
    t = d["now"]["totals"]
    assert t["clusters"] == 2 and t["cores"] == 192 + 64 and t["in_use"] == 78 + 48


def test_partitions_name_only_what_many_use(world):
    make_db(world["db"], world["now"])
    d = world["get"]({"X-Display-Key": KEY}, token=False).json()
    sp = {s["name"]: s for s in d["now"]["sites"]}["hpc1"]["partitions"]
    named = {p["name"]: p for p in sp if p["name"]}
    assert set(named) == {"basic", "cpunodes"}
    assert named["basic"]["waiting"] == 1 and named["cpunodes"]["waiting"] == 2
    assert named["cpunodes"]["wait_minutes"] == 5.0
    labs = next(p for p in sp if p.get("kind") == "labs")
    assert labs["labs"] == 1 and labs["wait_minutes"] is None        # one person: no wait
    other = next(p for p in sp if p.get("kind") == "other")
    assert other["partitions"] == 1                                   # smalluse: two people
    ar = {s["name"]: s for s in d["now"]["sites"]}["hpc0"]["partitions"]
    assert [p["name"] for p in ar] == [None]                           # gpu: two people
    # named by nomad.toml instead: those only, the wait still only with enough people
    world["config"]["console"]["display"]["partitions"] = {"hpc1": ["basic", "smalluse"]}
    display._KEPT.clear()
    d = world["get"]({"X-Display-Key": KEY}, token=False).json()
    sp = {s["name"]: s for s in d["now"]["sites"]}["hpc1"]["partitions"]
    named = {p["name"]: p for p in sp if p["name"]}
    assert set(named) == {"basic", "smalluse"} and named["smalluse"]["wait_minutes"] is None


def test_this_week_leaves_out_a_cluster_of_few_people(world):
    make_db(world["db"], world["now"])
    w = world["get"]({"X-Display-Key": KEY}, token=False).json()["week"]
    assert w["finished"] == 13 and w["left_out"] == 1 and w["clusters"] == 1
    assert w["core_hours"] == 13 * 4 and not w["gpu_hours"]           # hpc0's GPUs left out
    assert w["cores_used_pct"] == 50.0
    assert len(w["hours"]) == 168 and w["busiest"]["cores"] == 78 + 48


def test_getting_better_waits_for_thirty_days(world):
    make_db(world["db"], world["now"])
    get = world["get"]
    tv = get({"X-Display-Key": KEY}, token=False).json()["better"]
    assert tv == {"ready": False, "need_days": 30, "days": 0}
    assert "launch is not set" in get().json()["better"]["why"]
    world["config"]["impact"] = {"launch": date.today() - timedelta(days=10)}
    display._KEPT.clear()
    pre = get().json()["better"]
    assert not pre["ready"] and pre["days"] == 10 and "10 of the 30 days" in pre["why"]


def test_getting_better_compares_before_and_after(world):
    make_db(world["db"], world["now"], launch_days=40)
    world["config"]["impact"] = {"launch": date.today() - timedelta(days=40)}
    b = world["get"]({"X-Display-Key": KEY}, token=False).json()["better"]
    assert b["ready"] and "why" not in b
    assert b["before"]["cores_used_pct"] == 25.0 and b["after"]["cores_used_pct"] == 50.0
    assert b["before"]["failed_pct"] == 25.0 and b["after"]["failed_pct"] == 0.0
    assert b["improved"] >= 2


def test_settings_as_read():
    s, notes, key = display.settings_of({"console": {"display": {
        "scenes": ["now", "who", "start", "nope"], "seconds": 2, "key": "short", "enabled": True,
        "link": "nomad.example.edu", "colour": "red"}}})
    assert s["scenes"] == ["now", "start"] and s["seconds"] == 8 and key == ""
    said = " ".join(notes)
    for words in ("Who computes here waits", "'nope' is not a scene", "outside 8 to 120",
                  "shorter than 32", "no key", "should start with https://", "colour is not a setting"):
        assert words in said, words
    s, notes, key = display.settings_of({})
    # 1.84.0: What it is first, for someone who has never used a cluster
    assert s["scenes"] == ["intro", "now", "week", "start"] and not s["enabled"] and notes == []    # better: when listed
    assert s["examples"] == display.EXAMPLES


def test_key_from_a_file(tmp_path):
    f = tmp_path / "display_key"
    f.write_text(KEY + "\n")
    f.chmod(0o600)
    _, notes, key = display.settings_of({"console": {"display": {"enabled": True, "key_file": str(f)}}})
    assert key == KEY and notes == []


def test_what_it_is_says_what_people_here_use_it_for():
    s, notes, _ = display.settings_of({"console": {"display": {
        "examples": ["model rivers", "  ", "x" * 60, "a", "b", "c", "d", "e"]}}})
    assert s["examples"] == ["model rivers", "x" * 40, "a", "b", "c", "d"]
    assert any("at most 6" in n for n in notes)
    s, notes, _ = display.settings_of({"console": {"display": {"examples": "genomes"}}})
    assert s["examples"] == display.EXAMPLES and any("should be a list" in n for n in notes)
    s, notes, _ = display.settings_of({"console": {"display": {"scenes": ["intro", "start"]}}})
    assert s["scenes"] == ["intro", "start"] and notes == []


def test_one_sites_own_database_has_its_week_and_its_kinds_of_nodes(tmp_path):
    """1.84.0: on one site's own database (a demo's: its readings name a
    cluster, the site is None) This week was empty; and each cluster now says
    its kinds of nodes, and the week a typical job, for What a cluster is made of."""
    import sqlite3
    from datetime import datetime, timedelta
    db = tmp_path / "one.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE node_state (timestamp TEXT, node_name TEXT, state TEXT, cpus_total INTEGER, "
              "cpus_alloc INTEGER, memory_total_mb INTEGER, gres TEXT, partitions TEXT, cluster TEXT)")
    c.execute("CREATE TABLE jobs (job_id TEXT, cluster TEXT, user_name TEXT, partition TEXT, state TEXT, "
              "submit_time TEXT, start_time TEXT, end_time TEXT, req_cpus INTEGER, req_mem_mb INTEGER, "
              "req_gpus INTEGER, runtime_seconds INTEGER, wait_time_seconds INTEGER)")
    now = datetime.now().replace(microsecond=0)
    for k in range(6):
        t = (now - timedelta(hours=k)).isoformat()
        for i in range(4):
            gpu = i == 3
            c.execute("INSERT INTO node_state VALUES (?, ?, 'mixed', 32, 16, ?, ?, ?, 'c1')",
                      (t, f"n{i}", 262144 if gpu else 131072, "gpu:a100:4" if gpu else "", "gpu" if gpu else "cpu"))
    for j in range(12):
        end = now - timedelta(hours=j + 1)
        c.execute("INSERT INTO jobs VALUES (?, 'c1', ?, 'cpu', 'COMPLETED', ?, ?, ?, 8, 16384, 0, 7200, 60)",
                  (str(j), f"u{j % 5}", (end - timedelta(hours=2, minutes=1)).isoformat(),
                   (end - timedelta(hours=2)).isoformat(), end.isoformat()))
    c.commit()
    c.row_factory = sqlite3.Row
    s, _notes, _key = display.settings_of({})
    week = display.week_part(c, s, now)
    assert week["finished"] == 12 and week["clusters"] == 1 and week["busiest"]
    assert week["typical"] == {"cores": 8, "minutes": 120.0}
    nowp = display.now_part(c, s, {}, now)
    kinds = nowp["sites"][0]["nodes"]["kinds"]
    assert kinds[0] == {"nodes": 3, "busy": 3, "out": 0, "cores": 32, "memory_gb": 128, "gpus": 0, "gpu_model": ""}
    assert kinds[1]["nodes"] == 1 and kinds[1]["gpus"] == 4 and kinds[1]["memory_gb"] == 256
