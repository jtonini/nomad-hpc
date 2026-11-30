"""Fix 143: nomad's own databases on Systems and busy times (nomad 1.61.0).

    python -m pytest -q tests/console/test_console_fix143.py

Staff see each site's databases as the sites last read them: size, growth a
day over the last week, free space inside and on the disk, how long until
that disk is full at the database's own growth, old copies, and the tables
writing the most rows a day. Anyone else is refused.
"""
import sqlite3
from datetime import datetime, timedelta

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from nomad.console.app.api.routes import infrastructure
from nomad.console.app.services import database
from nomad.console.app.services.access import require_user

NOW = datetime.now().replace(microsecond=0)


def _db(path, readings=True):
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE jobs (job_id TEXT, source_site TEXT)")
    if readings:
        c.execute("CREATE TABLE db_files (timestamp TEXT, path TEXT, role TEXT, bytes INTEGER, wal_bytes INTEGER, "
                  "free_bytes INTEGER, auto_vacuum TEXT, disk_free INTEGER, disk_total INTEGER, modified_at TEXT, "
                  "tables INTEGER, note TEXT, source_site TEXT)")
        c.execute("CREATE TABLE db_tables (timestamp TEXT, path TEXT, name TEXT, max_rowid INTEGER, "
                  "min_rowid INTEGER, source_site TEXT)")
        for d, b, hi in ((7, 3_000_000_000, 1000), (0, 3_700_000_000, 71000)):
            t = (NOW - timedelta(days=d)).isoformat()
            c.execute("INSERT INTO db_files VALUES (?, '/data/c1.db', 'site', ?, 0, 5000000, 'none', ?, 1000000000000, ?, "
                      "40, NULL, 'c1')", (t, b, 7_000_000_000, t))
            c.execute("INSERT INTO db_tables VALUES (?, '/data/c1.db', 'mpstat_core', ?, 1, 'c1')", (t, hi))
            c.execute("INSERT INTO db_tables VALUES (?, '/data/c1.db', 'jobs', ?, 1, 'c1')", (t, 10 + 7 - d))
        t = NOW.isoformat()
        c.execute("INSERT INTO db_files VALUES (?, '/data/c1.before-x.db', 'old copy', 2000000000, 0, 0, 'none', "
                  "7000000000, 1000000000000, ?, 40, NULL, 'c1')", (t, t))
    c.commit()
    c.close()


@pytest.fixture
def client(tmp_path, monkeypatch):
    db = tmp_path / "c.db"
    _db(db)
    monkeypatch.setattr(database, "_active_db_path", db)
    who = {"v": {"username": "olive", "role": "operator"}}
    app = FastAPI()
    app.include_router(infrastructure.router, prefix="/api/infrastructure", dependencies=[Depends(require_user)])
    app.dependency_overrides[require_user] = lambda: who["v"]
    return TestClient(app), who, tmp_path, monkeypatch


def test_staff_see_every_sites_databases(client):
    c, who, *_ = client
    got = c.get("/api/infrastructure/databases").json()
    assert got["available"] and got["days"] == 7
    site, copy = got["databases"]
    assert site["name"] == "c1.db" and site["role"] == "site" and site["bytes"] == 3_700_000_000
    assert site["grows_per_day"] == 100_000_000 and site["full_in_days"] == 70
    assert site["busiest_tables"][0] == {"name": "mpstat_core", "rows_per_day": 10000}
    assert copy["role"] == "old copy" and copy["grows_per_day"] is None


def test_anyone_else_is_refused(client):
    c, who, *_ = client
    who["v"] = {"username": "kim", "role": "viewer"}
    assert c.get("/api/infrastructure/databases").status_code == 403


def test_before_the_sites_send_readings(client):
    c, who, tmp_path, monkeypatch = client
    db = tmp_path / "bare.db"
    _db(db, readings=False)
    monkeypatch.setattr(database, "_active_db_path", db)
    got = c.get("/api/infrastructure/databases").json()
    assert got["available"] is False and "nomad 1.61.0" in got["why"]
