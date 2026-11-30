"""Fix 111: beside what Slurm allocated, what is in use; size advice from jobs that completed (nomad 1.45.0).

    python -m pytest -q tests/console/test_console_fix111.py

Nodes: each node carries its cores busy (from its load) and memory in use
(its total less what Slurm reports free) beside what Slurm allocated. A
node's panel (staff) carries each running job's use from its site's
job_live. Recommendations: each issue says how many of the place's jobs
completed and how many failed; with nomad 1.45.0 a place where most failed
gets a "Jobs that failed" card instead of advice to ask for less.
"""
import sqlite3
from datetime import datetime, timedelta

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from nomad.console.app.api.routes import diagnostics, edu, nodes
from nomad.console.app.services import database
from nomad.console.app.services.access import require_operator, require_user

NOW = datetime.now().replace(microsecond=0)


def _db(path, free=True, live=True):
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE node_state (id INTEGER PRIMARY KEY, timestamp TEXT, node_name TEXT, state TEXT, "
              "cpus_total INTEGER, cpus_alloc INTEGER, cpu_load REAL, memory_total_mb INTEGER, memory_alloc_mb INTEGER, "
              + ("memory_free_mb INTEGER, " if free else "")
              + "cpu_alloc_percent REAL, memory_alloc_percent REAL, cluster TEXT, partitions TEXT, reason TEXT, "
              "features TEXT, gres TEXT, is_healthy INTEGER, source_site TEXT)")
    ts = NOW.isoformat()
    for name, alloc, load, mem_alloc, mem_free in (("cn01", 52, 48.3, 358400, 330000), ("cn02", 0, 0.1, 0, 380000),
                                                   ("cn03", 26, 70.0, 0, 0)):
        cols = ("timestamp, node_name, state, cpus_total, cpus_alloc, cpu_load, memory_total_mb, memory_alloc_mb, "
                + ("memory_free_mb, " if free else "")
                + "cpu_alloc_percent, memory_alloc_percent, cluster, partitions, is_healthy, source_site")
        vals = [ts, name, "ALLOCATED" if alloc == 52 else "MIXED" if alloc else "IDLE", 52, alloc, load, 384000,
                mem_alloc] + ([mem_free] if free else []) + [100 * alloc / 52, 100 * mem_alloc / 384000, "hpc1",
                                                             "basic", 1, "hpc1"]
        c.execute(f"INSERT INTO node_state ({cols}) VALUES ({','.join('?' * len(vals))})", vals)
    c.execute("CREATE TABLE jobs (job_id TEXT, source_site TEXT, user_name TEXT, job_name TEXT, state TEXT, "
              "partition TEXT, submit_time TEXT, start_time TEXT, end_time TEXT, req_cpus INTEGER, req_mem_mb INTEGER, "
              "req_gpus INTEGER, req_time_seconds INTEGER, runtime_seconds INTEGER, node_list TEXT, exit_code INTEGER, "
              "failure_reason TEXT)")
    start = (NOW - timedelta(minutes=37)).isoformat()
    c.execute("INSERT INTO jobs VALUES ('89639', 'hpc1', 'kim', 'opa', 'RUNNING', 'basic', ?, ?, NULL, 52, 358400, 0, "
              "1036800, NULL, 'cn01', NULL, NULL)", (start, start))
    c.execute("INSERT INTO jobs VALUES ('89640', 'hpc1', 'ann', 'md', 'RUNNING', 'basic', ?, ?, NULL, 4, 8192, 0, "
              "3600, NULL, 'cn[01-02]', NULL, NULL)", (start, start))
    for i in range(3):
        end = (NOW - timedelta(days=1, hours=i)).isoformat()
        c.execute("INSERT INTO jobs VALUES (?, 'hpc1', 'kim', 'opa', 'FAILED', 'basic', ?, ?, ?, 52, 358400, 0, "
                  "1036800, 300, 'cn01', 1, NULL)", (str(89000 + i), end, end, end))
    if live:
        c.execute("CREATE TABLE job_live (id INTEGER PRIMARY KEY, job_id TEXT, source_site TEXT, user TEXT, "
                  "sampled_at TEXT, measured INTEGER, busy_now REAL, busy_avg REAL, rss_now_mb REAL, "
                  "peak_rss_mb REAL, elapsed_s INTEGER, start TEXT, tasks INTEGER, steps TEXT, nodes INTEGER, "
                  "held_most_mb REAL, peaks_sum_mb REAL, steps_unseen INTEGER)")
        c.execute("INSERT INTO job_live (job_id, source_site, user, sampled_at, measured, busy_now, busy_avg, rss_now_mb, "
                  "peak_rss_mb, elapsed_s, start, tasks, steps, nodes) VALUES ('89639', 'hpc1', 'kim', ?, 1, 51.6, "
                  "50.2, 41000, 42500, 2220, ?, 1, 'batch', 1)", (NOW.isoformat(), start))
        c.execute("INSERT INTO job_live (job_id, source_site, user, sampled_at, measured, busy_now) "
                  "VALUES ('89640', 'hpc1', 'someone', ?, 1, 3)", (NOW.isoformat(),))   # not its owner: never shown
    c.commit()
    c.close()


@pytest.fixture
def world(tmp_path, monkeypatch):
    who = {"v": {"username": "olive", "role": "operator"}}

    def make(**kw):
        db = tmp_path / f"c{len(kw)}{kw.get('free', 1)}{kw.get('live', 1)}.db"
        _db(db, **kw)
        monkeypatch.setattr(database, "_active_db_path", db)
        monkeypatch.setattr(diagnostics, "get_db_path", lambda: db)
        app = FastAPI()
        app.include_router(nodes.router, prefix="/api/nodes", dependencies=[Depends(require_user)])
        app.include_router(diagnostics.router, prefix="/api/diagnostics", dependencies=[Depends(require_user)])
        app.dependency_overrides[require_user] = lambda: who["v"]
        app.dependency_overrides[require_operator] = lambda: who["v"]
        return TestClient(app)
    return make, who


def _node(client, name):
    for c in client.get("/api/nodes/").json()["clusters"]:
        for n in c["nodes"]:
            if n["name"] == name:
                return n
    raise AssertionError(name)


def test_each_node_says_what_is_in_use_beside_what_is_allocated(world):
    make, who = world
    client = make()
    n = _node(client, "cn01")
    assert n["cpu_alloc_percent"] == 100 and n["cpu_busy_percent"] == 93           # load 48.3 of 52
    assert n["memory_alloc_percent"] == 93 and n["memory_used_percent"] == 14      # 54,000 of 384,000 MB
    assert _node(client, "cn02")["cpu_busy_percent"] == 0
    assert _node(client, "cn03")["cpu_busy_percent"] == 100                      # a load above its cores: all
    assert _node(client, "cn03")["memory_used_percent"] == 100
    who["v"] = {"username": "ann", "role": "viewer"}
    assert _node(client, "cn01")["cpu_busy_percent"] == 93                       # the machine's, not anyone's


def test_an_older_node_state_has_no_memory_in_use(world):
    make, _ = world
    client = make(free=False)
    n = _node(client, "cn01")
    assert n["memory_used_percent"] is None and n["cpu_busy_percent"] == 93


def test_the_panel_has_each_running_jobs_use(world):
    make, _ = world
    client = make()
    d = client.get("/api/diagnostics/nodes?node_name=cn01").json()["diag"]
    assert d["node"]["memory_free_mb"] == 330000 and d["node"]["memory_alloc_mb"] == 358400
    jobs = {j["job_id"]: j for j in d["running_jobs"]}
    live = jobs["89639"]["live"]
    assert live["busy_now"] == 51.6 and live["peak_rss_mb"] == 42500 and "user" not in live
    assert "live" not in jobs["89640"]                          # the row there is another owner's
    assert jobs["89640"]["nodes"] == 2


def test_the_panel_without_job_live(world):
    make, _ = world
    client = make(live=False)
    d = client.get("/api/diagnostics/nodes?node_name=cn01").json()["diag"]
    assert d["running_jobs"] and all("live" not in j for j in d["running_jobs"])


# --- recommendations: how many completed, how many failed ---------------------------------------

def _insights_db(path, states):
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE jobs (job_id TEXT PRIMARY KEY, cluster TEXT, user_name TEXT, partition TEXT, node_list TEXT, "
              "job_name TEXT, state TEXT, exit_code INTEGER, exit_signal INTEGER, failure_reason TEXT, submit_time TEXT, "
              "start_time TEXT, end_time TEXT, req_cpus INTEGER, req_mem_mb INTEGER, req_gpus INTEGER, "
              "req_time_seconds INTEGER, runtime_seconds INTEGER, wait_time_seconds INTEGER)")
    c.execute("CREATE TABLE job_summary (job_id TEXT PRIMARY KEY, cluster TEXT, peak_cpu_percent REAL, peak_memory_gb REAL, "
              "avg_cpu_percent REAL, avg_memory_gb REAL, avg_io_wait_percent REAL, total_nfs_read_gb REAL, "
              "total_nfs_write_gb REAL, total_local_read_gb REAL, total_local_write_gb REAL, nfs_ratio REAL, "
              "used_gpu INTEGER, avg_gpu_util REAL, health_score REAL)")
    for i, state in enumerate(states):
        jid = str(9000 + i)
        run = 3600 if state == "COMPLETED" else 300
        c.execute("INSERT INTO jobs (job_id, cluster, user_name, partition, state, end_time, req_cpus, req_mem_mb, "
                  "req_gpus, req_time_seconds, runtime_seconds, wait_time_seconds) VALUES (?, 'hpc1', 'pat', 'basic', "
                  "?, datetime('now', ?), 52, 358400, 0, 1036800, ?, 60)", (jid, state, f"-{i + 1} hours", run))
        c.execute("INSERT INTO job_summary (job_id, cluster, peak_cpu_percent, avg_cpu_percent, peak_memory_gb, "
                  "avg_memory_gb, avg_io_wait_percent, nfs_ratio, used_gpu, health_score) VALUES "
                  "(?, 'hpc1', 2, 2, 3, 3, 1, 0.1, 0, 50)", (jid,))
    c.commit()
    c.close()


@pytest.fixture
def recs(tmp_path, monkeypatch):
    pytest.importorskip("nomad.learn")                          # nomad 1.45.0
    from nomad.edu import insights as I
    monkeypatch.setattr(I, "_live_cluster_capacities", lambda *a, **k: [], raising=False)
    calls = []

    async def kept(key, fn, paths=None):
        return fn()

    async def record(*a, **k):
        calls.append(a)
    monkeypatch.setattr(edu, "kept", kept)
    monkeypatch.setattr(edu.advice_log, "record", record)
    monkeypatch.setattr(edu, "_nomad_config", lambda: {})

    def make(states):
        db = tmp_path / f"r{len(states)}.db"
        _insights_db(db, states)
        monkeypatch.setattr(edu, "get_combined_db_path", lambda: db)
        app = FastAPI()
        app.include_router(edu.router, prefix="/api/edu")
        app.dependency_overrides[require_user] = lambda: {"username": "adam", "role": "admin"}
        return TestClient(app)
    return make


def test_advice_says_how_many_completed_and_failed(recs):
    client = recs(["COMPLETED"] * 3 + ["FAILED"] * 3)
    issues = client.get("/api/edu/insights?user_name=pat").json()["issues"]
    by = {i["dimension_key"]: i for i in issues}
    assert issues[0]["dimension_key"] == "failed"                 # it leads its place
    assert by["failed"]["failed_jobs"] == 3 and by["failed"]["completed_jobs"] == 3
    assert by["cpu"]["completed_jobs"] == 3 and by["cpu"]["failed_jobs"] == 3
    assert by["cpu"]["affected_jobs"] == 3 and by["cpu"]["total_applicable"] == 3


def test_failed_jobs_alone_give_no_advice_to_ask_for_less(recs):
    client = recs(["FAILED"] * 3)
    keys = [i["dimension_key"] for i in client.get("/api/edu/insights?user_name=pat").json()["issues"]]
    assert keys == ["failed"]
