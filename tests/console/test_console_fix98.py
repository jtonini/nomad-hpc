"""Fix 98: Submit offers the clusters that take jobs, not every site the hub reads.

    python -m pytest -q tests/console/test_console_fix98.py

A site with a gate, or whose [[hub.sites]] says submit = "copy", always;
submit = "no", never; otherwise only a site whose Slurm nodes nomad read in
the last LATELY_DAYS. Where the hub's records can't say, every site, as before.
"""
import sqlite3
import types
from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nomad.console.app.api.routes import submit
from nomad.console.app.services import database
from nomad.console.app.services.access import require_user

SITES = [{"name": "hpc0", "submit": "gate"}, {"name": "hpc1", "submit": "gate"},
         {"name": "interactive1"}, {"name": "labhead1"}, {"name": "hub1"},
         {"name": "hpc3", "submit": "gate"}, {"name": "hpc2"}, {"name": "oldone"},
         {"name": "hidden", "submit": "no"}, {"name": "byhand", "submit": "copy"}]


def _db(path):
    now = datetime.now()
    with sqlite3.connect(path) as c:
        c.execute("CREATE TABLE node_state (timestamp TEXT, node_name TEXT, _sync_site TEXT, _src_rowid INTEGER)")
        c.execute("CREATE UNIQUE INDEX ix ON node_state (_sync_site, _src_rowid)")
        rows = [("hpc2", now - timedelta(minutes=5)), ("hidden", now), ("hpc3", now),
                ("oldone", now - timedelta(days=30)), ("oldone", now - timedelta(days=29))]
        for i, (site, t) in enumerate(rows):
            c.execute("INSERT INTO node_state VALUES (?, 'n1', ?, ?)", (t.isoformat(sep=" ", timespec="seconds"), site, i))


@pytest.fixture
def world(tmp_path, monkeypatch):
    from nomad.submit import remote as real
    fake = types.SimpleNamespace(hub_sites=lambda: (SITES, {}), mode=real.mode, site_named=real.site_named)
    monkeypatch.setattr(submit, "_remote", lambda: fake)
    from nomad.console.app.api.routes import auth
    monkeypatch.setattr(auth, "_load_users", lambda: {"amy": {"source": "directory"}})
    db = tmp_path / "combined.db"
    monkeypatch.setattr(database, "get_combined_db_path", lambda: str(db))
    app = FastAPI()
    app.include_router(submit.router, prefix="/api/submit")
    app.dependency_overrides[require_user] = lambda: {"username": "amy", "role": "viewer", "via": "directory"}
    return TestClient(app), db


def test_only_the_clusters_that_take_jobs(world):
    client, db = world
    _db(db)
    got = [(c["name"], c["mode"]) for c in client.get("/api/submit/clusters").json()["clusters"]]
    # the hub, the interactive server and a lab's workstations: no Slurm read there; an old cluster
    # not read for a month; one set to no: not offered. The gates, one read lately, one set by hand: offered.
    assert got == [("hpc0", "gate"), ("hpc1", "gate"), ("hpc3", "gate"), ("hpc2", "copy"),
                   ("byhand", "copy")]


def test_where_the_records_cant_say_as_before(world):
    client, db = world
    names = [c["name"] for c in client.get("/api/submit/clusters").json()["clusters"]]   # no database at all
    assert names == [s["name"] for s in SITES if s["name"] != "hidden"]
    with sqlite3.connect(db) as c:
        c.execute("CREATE TABLE node_state (timestamp TEXT, node_name TEXT)")           # no hub columns
    names = [c["name"] for c in client.get("/api/submit/clusters").json()["clusters"]]
    assert names == [s["name"] for s in SITES if s["name"] != "hidden"]
