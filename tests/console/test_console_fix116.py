"""Fix 116: memory in use from the node itself (nomad 1.47.1), the file cache apart.

    python -m pytest -q tests/console/test_console_fix116.py

Slurm's FreeMem counts the file cache as used: an idle node after a long job
read 82% in use. Where nomad's node_disks collector reads /proc/meminfo
(node_memory), the Nodes page and a node's panel take what programs hold
from it; elsewhere they say the figure counts the cache (memory_from 'free').
"""
import sqlite3
from datetime import timedelta

from test_console_fix111 import NOW, _node, world  # noqa: F401 -- the fixture


def _memory(db, rows):
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE node_memory (timestamp TEXT, node TEXT, total_mb INTEGER, available_mb INTEGER, "
              "free_mb INTEGER, cache_mb INTEGER, used_mb INTEGER, source_site TEXT)")
    c.executemany("INSERT INTO node_memory VALUES (?, ?, 384000, ?, 1000, ?, ?, ?)", rows)
    c.commit()
    c.close()


def test_the_nodes_own_reading_is_in_use(world, tmp_path):
    make, _ = world
    client = make()
    from nomad.console.app.services import database
    db = database._active_db_path
    old = (NOW - timedelta(hours=5)).isoformat()
    _memory(db, [(NOW.isoformat(), "cn02", 371000, 300000, 13000, "hpc1"),       # idle, all cache
                 (old, "cn03", 100000, 0, 284000, "hpc1"),                         # too old: not taken
                 (NOW.isoformat(), "cn01", 300000, 10000, 84000, "elsewhere")])    # another site's cn01
    n2 = _node(client, "cn02")
    assert n2["memory_from"] == "programs" and n2["memory_used_percent"] == 3 and n2["memory_cache_percent"] == 78
    n3 = _node(client, "cn03")
    assert n3["memory_from"] == "free" and n3["memory_cache_percent"] is None
    assert _node(client, "cn01")["memory_from"] == "free"
    d = client.get("/api/diagnostics/nodes?node_name=cn02").json()["diag"]["node"]
    assert d["memory_used_mb"] == 13000 and d["memory_cache_mb"] == 300000


def test_without_the_table_it_is_freemem_said_so(world):
    make, _ = world
    n = _node(make(), "cn01")
    assert n["memory_from"] == "free" and n["memory_used_percent"] == 14
