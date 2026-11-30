"""Fix 145: the databases card shows what each site found at its latest
reading (nomad 1.63.0): a database removed since isn't shown from its last
reading before.

    python -m pytest -q tests/console/test_console_fix145.py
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


@pytest.fixture
def client(tmp_path, monkeypatch):
    db = tmp_path / "c.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE db_files (timestamp TEXT, path TEXT, role TEXT, bytes INTEGER, wal_bytes INTEGER, "
              "free_bytes INTEGER, auto_vacuum TEXT, disk_free INTEGER, disk_total INTEGER, modified_at TEXT, "
              "tables INTEGER, note TEXT, source_site TEXT)")
    before, now = (NOW - timedelta(hours=6)).isoformat(), NOW.isoformat()
    rows = [(before, "/d/c1.db", "site", 6_260_000_000, "c1"), (before, "/d/nomad.db", "empty", 0, "c1"),
            (now, "/d/c1.db", "site", 2_590_000_000, "c1"),                  # nomad.db removed since
            (before, "/d/c2.db", "site", 100_000_000, "c2")]                 # c2: its latest is the earlier one
    for t, p, role, b, site in rows:
        c.execute("INSERT INTO db_files VALUES (?, ?, ?, ?, 0, 0, 'none', 1, 2, ?, 1, NULL, ?)", (t, p, role, b, t, site))
    c.commit()
    c.close()
    monkeypatch.setattr(database, "_active_db_path", db)
    app = FastAPI()
    app.include_router(infrastructure.router, prefix="/api/infrastructure", dependencies=[Depends(require_user)])
    app.dependency_overrides[require_user] = lambda: {"username": "olive", "role": "operator"}
    return TestClient(app)


def test_only_what_each_site_found_at_its_latest_reading(client):
    got = client.get("/api/infrastructure/databases").json()["databases"]
    assert [(d["site"], d["name"], d["bytes"]) for d in got] == [("c1", "c1.db", 2_590_000_000),
                                                                ("c2", "c2.db", 100_000_000)]
