"""Fix 95: a person's own heavy use of a login node, on My activity and Home (nomad 1.38).

    python -m pytest -q tests/console/test_console_fix95.py

GET /api/edu/me answers login_node: what a login node's monitoring caught of
the caller's own work lately ({days, findings, more}), from nomad's
login_node module; the caller's only (the route names no one). Shown advice
goes to the advice log. With a nomad older than 1.38 it is null and the page
is as before.
"""
import sqlite3
import sys
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nomad.console.app.api.routes import edu
from nomad.console.app.services import answers
from nomad.console.app.services.access import require_user

L = pytest.importorskip("nomad.edu.login_node")


def utc(t):
    return t.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _db(path):
    from nomad.db.migrations import ensure_database
    ensure_database(path)
    end = datetime.now(timezone.utc) - timedelta(hours=2)
    with sqlite3.connect(path) as c:
        c.execute("ALTER TABLE per_user_alert ADD COLUMN source_site TEXT")
        for i, (user, rule, rtype, threshold, held, command) in enumerate((
                ("amy", "cpu_50pct_2min", "cpu", 50.0, 3600, "python3"),
                ("amy", "cpu_10pct_5min", "cpu", 10.0, 7200, "pip"),           # never told
                ("amy", "cpu_50pct_2min", "cpu", 50.0, 7200, "scp"),           # moving data: never told
                ("bob", "cpu_50pct_2min", "cpu", 50.0, 3600, "Rscript"))):     # someone else's
            c.execute("INSERT INTO per_user_alert (fired_at, hostname, role, username, uid, pid, process_session_id, "
                      "rule_id, rule_type, severity, threshold_value, threshold_unit, sustained_for_seconds, command, "
                      "cmdline, peak_cpu_percent, dedup_key, occurrences, last_seen, source_site) "
                      "VALUES (?, 'hpc1.cluster', 'headnode', ?, 5000, ?, ?, ?, ?, 'actionable', ?, 'percent', ?, ?, "
                      "?, 140.0, ?, 1, ?, 'hpc1')",
                      (utc(end), user, 100 + i, f"s{i}", rule, rtype, threshold, held, command,
                       f"{command} work.py", f"k{i}", utc(end)))


@pytest.fixture
def world(tmp_path, monkeypatch):
    db = tmp_path / "combined.db"
    _db(db)
    monkeypatch.setattr(edu, "get_combined_db_path", lambda: db)
    monkeypatch.setattr(edu, "_nomad_config", lambda: {})
    answers._kept.clear()
    shown = []

    async def record(username, page, advice, now=None):
        shown.append((username, page, advice))
    monkeypatch.setattr(edu.advice_log, "record", record)
    app = FastAPI()
    app.include_router(edu.router, prefix="/api/edu")
    app.dependency_overrides[require_user] = lambda: {"username": "amy", "role": "viewer"}
    yield TestClient(app), shown, monkeypatch
    answers._kept.clear()


def test_my_own_login_node_use(world):
    client, shown, _ = world
    r = client.get("/api/edu/me")
    assert r.status_code == 200
    got = r.json()["login_node"]
    assert got["days"] == 30 and got["more"] == 0
    assert [(f["program"], f["site"], f["kind"], f["minutes"]) for f in got["findings"]] == [
        ("python3", "hpc1", "cpu", 60)]
    f = got["findings"][0]
    assert f["command"] == "python3 work.py" and "srun --pty" in " ".join(f["better"])
    # noted as shown, once a day, with the other advice of the page
    (user, page, advice), = shown
    assert (user, page) == ("amy", "my_activity")
    assert {"site": "hpc1", "dimension": "login_node:cpu", "directive": "python3"} in advice


def test_none_with_an_older_nomad_or_when_it_cannot_be_read(world):
    client, shown, mp = world
    import nomad.edu
    with mp.context() as m:                                       # as if it weren't there
        m.setitem(sys.modules, "nomad.edu.login_node", None)
        m.delattr(nomad.edu, "login_node")
        answers._kept.clear()
        assert client.get("/api/edu/me").json()["login_node"] is None
    mp.setattr(L, "findings", lambda *a, **k: 1 / 0)
    answers._kept.clear()
    assert client.get("/api/edu/me").json()["login_node"] is None
    assert edu._login_advice(None) == [] and edu._login_advice({"findings": []}) == []


def test_switched_off_in_nomad_toml(world):
    client, _, mp = world
    mp.setattr(edu, "_nomad_config", lambda: {"notices": {"login_node": {"show": False}}})
    answers._kept.clear()
    assert client.get("/api/edu/me").json()["login_node"]["findings"] == []
