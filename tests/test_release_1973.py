"""1.97.3: a lab's card counts its own storage devices, each once; the
storage collector keeps how it logs in to each server, and where from, for
the plan's by-hand steps."""
import sqlite3
from types import SimpleNamespace


def test_a_labs_own_storage_devices_are_counted_once_and_no_clusters():
    from nomad.console.app.services.access import _whole_servers
    acc = SimpleNamespace(servers={"10.0.0.5": ("nas1", None)},
                          resources={"lab1$": {"storage": ["nas1", "10.0.0.5", "hpc1:/scratch/lab1", "shared1"]},
                                     "lab2$": {"storage": ["hpc1:/scratch/lab2", "shared1"]}})
    entries = acc.resources["lab1$"]["storage"]
    assert _whole_servers(acc, entries, canonical=True) == {"nas1"}
    assert _whole_servers(acc, entries) == {"nas1", "10.0.0.5"}       # every name, as before, for the pages


def test_where_each_server_is_read_from(tmp_path):
    from nomad.collectors.storage_use import SCHEMA
    from nomad.storage import views
    db = tmp_path / "combined.db"
    conn = sqlite3.connect(db)
    conn.executescript(SCHEMA)
    conn.execute("ALTER TABLE storage_reports ADD COLUMN source_site TEXT")
    for server, site, how, t in (("nas1", "ws1", "root@nas1", "2026-12-31T01:00:00"),
                                 ("nas1", "ws1", None, "2026-12-30T01:00:00"),
                                 ("nas2", "ws1", "root@nas2", "2026-12-31T01:00:00"),
                                 ("fs1", "hpc1", None, "2026-12-31T01:00:00")):
        conn.execute("INSERT INTO storage_reports (server, mode, started, reached_as, source_site) "
                     "VALUES (?, 'usage', ?, ?, ?)", (server, t, how, site))
    got = views.reached(conn)
    assert got["nas1"] == {"site": "ws1", "as": "root@nas1"} and got["nas2"]["site"] == "ws1"
    assert got["fs1"] == {"site": "hpc1", "as": None}


def test_the_collector_keeps_how_it_logs_in(tmp_path):
    from tests.test_storage import _collector, _run, _tree
    home = _tree(tmp_path)
    out = tmp_path / "out"
    _run(tmp_path, "-d", str(out), "usage", str(home))
    c, db = _collector(tmp_path, out)
    c.store(c.collect())
    (how,) = sqlite3.connect(db).execute("SELECT reached_as FROM storage_reports").fetchone()
    assert how is None                                   # read here: no login
