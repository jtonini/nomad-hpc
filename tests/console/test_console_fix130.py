"""Fix 130: Alerts > Now, what nomad sent (with nomad 1.49.0).

    python -m pytest -q tests/console/test_console_fix130.py

GET /api/alerts/sent: each condition nomad raised in the last days, once:
how often it was mailed, how often it passed within its wait unmailed, and
whether it is still seen. For operators, as all of /api/alerts.
"""
import json
import sqlite3
from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nomad.console.app.api.routes import alerts
from nomad.console.app.services import database

NOW = datetime.now().replace(microsecond=0)


def iso(**kw):
    return (NOW - timedelta(**kw)).isoformat(timespec="seconds")


@pytest.fixture
def hub(tmp_path, monkeypatch):
    db = tmp_path / "combined.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE alerts (id INTEGER PRIMARY KEY, timestamp TEXT, severity TEXT, category TEXT, "
              "source TEXT, message TEXT, details TEXT, dedup_key TEXT, source_site TEXT)")
    c.execute("CREATE TABLE alert_state (key TEXT, source TEXT, host TEXT, subject TEXT, severity TEXT, "
              "first_seen TEXT, last_seen TEXT, raised_count INTEGER, source_site TEXT)")
    c.execute("CREATE TABLE alert_episodes (id INTEGER PRIMARY KEY, key TEXT, source TEXT, host TEXT, "
              "subject TEXT, site TEXT, severity TEXT, first_seen TEXT, last_seen TEXT, raised_count INTEGER, "
              "wait_minutes REAL, message TEXT, source_site TEXT)")
    clock = "clock|cn52|cpu clock"
    # cn52's clock: three episodes this week, the third mailed (it came back), the others passed
    for (a, b, n) in (((5, 0), (4, 30), 0), ((4, 0), (3, 30), 0), ((2, 0), (1, 0), 1)):
        c.execute("INSERT INTO alert_episodes (key, source, host, subject, site, severity, first_seen, last_seen, "
                  "raised_count, wait_minutes, message, source_site) VALUES (?, 'clock', 'cn52', 'cpu clock', "
                  "'hpc1', 'warning', ?, ?, ?, 60, ?, 'hpc1')",
                  (clock, iso(days=a[0], minutes=a[1] * 10), iso(days=b[0], minutes=b[1] * 10), n,
                   "cn52: its CPU runs at 1432 MHz. In the Console: https://nomad.example.edu/nodes/timeline"))
    c.execute("INSERT INTO alerts (timestamp, severity, category, source, message, details, dedup_key, source_site) "
              "VALUES (?, 'warning', 'clock', 'cn52', 'cn52: its CPU runs at 1432 MHz. The 3rd time in 7 days.', "
              "?, ?, 'hpc1')", (iso(days=2), json.dumps({"site": "hpc1", "subject": "cpu clock"}), clock))
    # labhead1's listener: mailed daily, still seen; before 1.49.0, so no episodes of it
    lst = "policy_watch|labhead1|listening:f3"
    for d in range(7):
        c.execute("INSERT INTO alerts (timestamp, severity, category, source, message, details, dedup_key, "
                  "source_site) VALUES (?, 'warning', 'policy_watch', 'labhead1', "
                  "'labhead1: a program listening on a port open to the network.', ?, ?, 'labhead1')",
                  (iso(days=d, hours=1), json.dumps({"site": "labhead1", "subject": "listening:f3"}), lst))
    c.execute("INSERT INTO alert_state VALUES (?, 'policy_watch', 'labhead1', 'listening:f3', 'warning', ?, ?, "
              "18, 'labhead1')", (lst, iso(days=17), iso(minutes=10)))
    # an old one, outside the week
    c.execute("INSERT INTO alerts (timestamp, severity, category, source, message, details, dedup_key, source_site) "
              "VALUES (?, 'critical', 'disk', 'hpc1', 'Disk /home at 96%', '{}', 'disk|hpc1|/home', 'hpc1')",
              (iso(days=9),))
    c.commit()
    c.close()
    monkeypatch.setattr(database, "_active_db_path", db)
    app = FastAPI()
    app.include_router(alerts.router, prefix="/api/alerts")
    return TestClient(app)


def test_what_nomad_sent_this_week(hub):
    got = hub.get("/api/alerts/sent").json()
    assert got["days"] == 7 and got["episodes_kept"] and got["still_minutes"] == 60
    rows = got["conditions"]
    assert [(r["site"], r["source"], r["host"]) for r in rows] == [
        ("labhead1", "policy_watch", "labhead1"), ("hpc1", "clock", "cn52")]
    lst, clk = rows
    assert lst["now"] and lst["mails"] == 7 and lst["episodes"] is None and lst["first_seen"] == iso(days=17)
    assert not clk["now"] and clk["mails"] == 1 and clk["episodes"] == 3 and clk["passed"] == 2
    assert clk["minutes"] == 24 * 60 and clk["first_seen"] == iso(days=2)     # its latest episode
    assert clk["message"] == "cn52: its CPU runs at 1432 MHz. The 3rd time in 7 days."
    assert clk["wait_minutes"] == 60
    assert "key" not in clk


def test_a_longer_window_and_none(hub, tmp_path, monkeypatch):
    rows = hub.get("/api/alerts/sent?days=14").json()["conditions"]
    assert ("hpc1", "disk") in {(r["site"], r["source"]) for r in rows}
    assert hub.get("/api/alerts/sent?days=99").status_code == 422
    empty = tmp_path / "empty.db"
    sqlite3.connect(empty).close()
    monkeypatch.setattr(database, "_active_db_path", empty)
    got = hub.get("/api/alerts/sent").json()
    assert got["conditions"] == [] and not got["episodes_kept"]
