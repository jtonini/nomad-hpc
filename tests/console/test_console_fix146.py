"""Fix 146: the corridor display shows one site's own database (a demo's).

    python -m pytest -q tests/console/test_console_fix146.py

Its node readings name a cluster ("demo-cluster"), not a site, so the screen
found no site and said "No cluster has reported this week". It is now that
one cluster, with its own jobs whatever cluster they name.
"""
import sqlite3
from datetime import datetime, timedelta

from nomad.console.app.api.routes import display


def one_site(tmp_path):
    db = tmp_path / "nomad_demo.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE node_state (id INTEGER PRIMARY KEY, timestamp TEXT, node_name TEXT, state TEXT, "
              "cpus_total INTEGER, cpus_alloc INTEGER, gres TEXT, partitions TEXT, cluster TEXT)")
    t = (datetime.now() - timedelta(minutes=3)).isoformat(timespec="seconds")
    c.executemany("INSERT INTO node_state (timestamp, node_name, state, cpus_total, cpus_alloc, gres, partitions, "
                  "cluster) VALUES (?,?,?,?,?,?,?,?)",
                  [(t, "node01", "mixed", 32, 16, None, "compute", "demo-cluster"),
                   (t, "node02", "idle", 32, 0, None, "compute", "demo-cluster"),
                   (t, "gpu01", "mixed", 32, 8, "gpu:4", "gpu", "demo-cluster")])
    c.execute("CREATE TABLE jobs (job_id TEXT, state TEXT, partition TEXT, req_gpus INTEGER, cluster TEXT)")
    c.executemany("INSERT INTO jobs VALUES (?,?,?,?,?)",
                  [("1", "RUNNING", "compute", 0, "demo-cluster"), ("2", "RUNNING", "gpu", 2, "demo-cluster"),
                   ("3", "PENDING", "compute", 0, "demo-cluster")])
    c.commit()
    c.row_factory = sqlite3.Row
    return c


def test_one_sites_database_is_that_cluster(tmp_path):
    conn = one_site(tmp_path)
    s, _problems, _ = display.settings_of({})
    out = display.now_part(conn, s, {}, datetime.now())
    assert [e["name"] for e in out["sites"]] == ["this cluster"]
    e = out["sites"][0]
    assert e["nodes"]["total"] == 3 and e["cores"]["in_service"] == 96 and e["cores"]["in_use"] == 24
    assert e["queue"] == {"running": 2, "pending": 1} and e["gpus"]["in_use"] == 2
    assert e["_parts"]["compute"]["waiting"] == 1
    assert out["totals"]["clusters"] == 1
