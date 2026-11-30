"""Fix 137: Licenses (nomad 1.56.0's nomad.licenses).

    python -m pytest -q tests/console/test_console_fix137.py

Staff see every license as the hub last read it, soonest end first, with
when the center was last reminded; anyone else is refused; with an older
nomad the page says what to upgrade. Made-up names only.
"""
import sqlite3
from datetime import date, timedelta

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from nomad.console.app.api.routes import licenses as lic
from nomad.console.app.services.access import require_operator, require_user

L = pytest.importorskip("nomad.licenses")


def _hub(path):
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE license_status (id INTEGER PRIMARY KEY, name TEXT, kind TEXT, about TEXT, renew INTEGER, "
              "remind_days TEXT, ends TEXT, never INTEGER, detail TEXT, source TEXT, problem TEXT, problem_since TEXT, "
              "read_at TEXT, ok_at TEXT, host TEXT, source_site TEXT, _sync_site TEXT, _src_rowid INTEGER)")
    soon = (date.today() + timedelta(days=5)).isoformat()
    later = (date.today() + timedelta(days=200)).isoformat()
    ago = (date.today() - timedelta(days=360)).isoformat()
    now = date.today().isoformat() + "T06:00:00"
    for site, name, ends, renew, problem in (("kimweb", "Workbench", soon + "T08:00", 1, None),
                                             ("kimweb", "Connect", ago, 0, None),
                                             ("patlab", "Solver", later, 1, None),
                                             ("patlab", "Math", None, 1, "no date in what it printed (exit 1)")):
        c.execute("INSERT INTO license_status (name, kind, renew, ends, never, detail, source, problem, problem_since, "
                  "read_at, ok_at, source_site) VALUES (?, 'date', ?, ?, 0, 'as read', '/opt/x', ?, ?, ?, ?, ?)",
                  (name, renew, ends, problem, now if problem else None, now, None if problem else now, site))
    c.commit()
    c.close()


@pytest.fixture
def client(tmp_path, monkeypatch):
    _hub(tmp_path / "combined.db")
    monkeypatch.setattr("nomad.console.app.services.database.get_combined_db_path", lambda: tmp_path / "combined.db")
    monkeypatch.setattr("nomad.config.load_config", lambda *a, **k: {
        "support": {"email": "rc@example.edu"}, "licenses": {"db": str(tmp_path / "licenses.db")}})
    rec = L.open_record(tmp_path / "licenses.db", write=True)
    rec.execute("INSERT INTO license_told VALUES ('kimweb', 'Workbench', 'ends:x', '7', '2026-11-18T08:20:00')")
    rec.execute("INSERT INTO license_mail (at, sent_to, subject, notes) VALUES ('2026-11-18T08:20:00', 'rc@example.edu', "
                "'NOMAD: Workbench (kimweb) ends in 5 days', 1)")
    rec.commit()
    rec.close()
    app = FastAPI()
    who = {"username": "ann", "role": "operator"}
    app.dependency_overrides[require_user] = lambda: who
    app.include_router(lic.router, prefix="/api/licenses", dependencies=[Depends(require_operator)])
    return TestClient(app), who


def test_staff_see_every_license_soonest_first(client):
    c, _ = client
    d = c.get("/api/licenses").json()
    assert d["available"] is True
    names = [(r["site"], r["name"], r["state"]) for r in d["licenses"]]
    assert names == [("kimweb", "Workbench", "soon"), ("patlab", "Math", "unknown"), ("patlab", "Solver", "ok"),
                     ("kimweb", "Connect", "not renewing")]
    w = d["licenses"][0]
    assert w["days"] == 5 and w["ends_words"].endswith("in 5 days") and w["reminded"] == "2026-11-18T08:20:00"
    assert d["counts"] == {"ended": 0, "soon": 1, "problems": 1, "all": 4}
    assert d["to"] == ["rc@example.edu"] and d["remind_days"] == [60, 30, 14, 7, 1]
    assert d["last_mail"]["subject"].startswith("NOMAD: Workbench")


def test_anyone_else_is_refused(client):
    c, who = client
    who["role"] = "viewer"
    assert c.get("/api/licenses").status_code == 403


def test_an_older_nomad_says_what_to_upgrade(client, monkeypatch):
    c, _ = client
    monkeypatch.setattr(lic, "_mod", lambda: None)
    d = c.get("/api/licenses").json()
    assert d["available"] is False and "1.56.0" in d["why"]
