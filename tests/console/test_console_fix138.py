"""Fix 138: Write to them (nomad 1.57.0's letter about data unchanged for a year).

    python -m pytest -q tests/console/test_console_fix138.py

Staff open the email a person would get about their data on the list --
to them, a copy to their faculty sponsor and to Research Computing -- change
it, and send it; it is in the audit log before it goes, their cases move to
"contacted", and the list says whom to write to again. Anyone else is
refused, View as is read only, and nothing goes without Send. Made-up names.
"""
import sqlite3
from datetime import datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nomad.console.app.api.routes import storage_cold

cold_mod = pytest.importorskip("nomad.storage.cold")
if not hasattr(cold_mod, "draft"):
    pytest.skip("needs nomad 1.57.0", allow_module_level=True)
TB = int(1e12)
WHEN = datetime.now().replace(microsecond=0).isoformat()
CONFIG = {"console": {"labs": {"group_pattern": "{netid}$", "accounts": {"notify": ["hpc@example.edu"]},
                               "check": {"mail_domain": "example.edu", "send_from": "RC <rc@example.edu>",
                                         "signature": ["Research Computing"]}},
                      "cold_data": {"min_tb": 1, "storage_link": "https://nomad.example.edu/storage"}}}


def _hub(path):
    from nomad.collectors.storage_use import SCHEMA as STORAGE
    c = sqlite3.connect(path)
    c.executescript(STORAGE)
    c.executescript("""
        CREATE TABLE jobs (job_id TEXT, user_name TEXT, submit_time TEXT);
        CREATE TABLE group_membership (username TEXT, group_name TEXT, gid INTEGER, cluster TEXT,
            collected_at TEXT, has_account INTEGER, source_site TEXT);""")
    c.execute("INSERT INTO storage_reports (server, mode, started, finished) VALUES ('fs1', 'usage', ?, ?)", (WHEN, WHEN))
    c.execute("INSERT INTO storage_paths (timestamp, server, path, total_bytes, used_bytes) VALUES (?, 'fs1', '/scratch', ?, ?)",
              (WHEN, 500 * TB, 100 * TB))
    for owner, size, old in (("kim", 15.3, 12.5), ("pat", 4, 2)):
        c.execute("INSERT INTO storage_tops (scanned_at, server, path, top, top_owner, bytes, files, newest, "
                  "older1_bytes, older2_bytes, age1_days, age2_days, complete) VALUES (?, 'fs1', '/scratch', ?, ?, ?, 9, "
                  "'2026-07-19T00:00:00', ?, ?, 180, 365, 1)",
                  (WHEN, f"/scratch/{owner}", owner, int(size * TB), int(old * TB), int(old * TB)))
    for user in ("kim", "pat"):
        c.execute("INSERT INTO group_membership VALUES (?, 'pat$', 1, 'c1', ?, 1, 'c1')", (user, WHEN))
    c.commit()
    c.close()


@pytest.fixture
def world(tmp_path, monkeypatch):
    from nomad import lab_check as L
    from nomad import mail
    from nomad.facts import open_readonly
    C = cold_mod
    monkeypatch.setattr(L.os, "geteuid", lambda: 1000)
    monkeypatch.setattr(C, "first_names", lambda config, netids: {"kim": "Kim"})
    _hub(tmp_path / "combined.db")
    rec_path = tmp_path / "lab_check.db"
    monkeypatch.setattr(storage_cold, "_context", lambda: (C, CONFIG, C.settings(CONFIG),
                                                           open_readonly(tmp_path / "combined.db"), rec_path))
    monkeypatch.setattr(storage_cold, "_check_settings", lambda config: L.settings(config, None))
    sent = []
    monkeypatch.setattr(mail, "send", lambda msg, cfg, timeout=15: sent.append(msg))
    audit = []

    async def log_action(user, action, target="", details="{}"):
        audit.append((user, action, target, details))
    monkeypatch.setattr("nomad.console.app.models.activity.log_action", log_action)
    who = {"v": {"username": "olive", "role": "operator"}}
    from nomad.console.app.services.access import require_user
    app = FastAPI()
    app.include_router(storage_cold.router, prefix="/api/diagnostics/cold-data")
    app.dependency_overrides[require_user] = lambda: who["v"]
    return TestClient(app), who, audit, sent


def test_the_draft_names_them_their_sponsor_and_the_center(world):
    client, who, audit, sent = world
    d = client.get("/api/diagnostics/cold-data/letter", params={"person": "kim"}).json()
    assert d["to"] == ["kim@example.edu"] and d["cc"] == ["pat@example.edu", "hpc@example.edu"]
    assert d["reply_to"] == ["olive@example.edu", "hpc@example.edu"] and d["sponsors"] == ["pat"]
    assert d["text"].startswith("Dear Kim,") and "12.5 TB of the 15.3 TB you hold there" in d["text"]
    assert "https://nomad.example.edu/storage" in d["text"] and d["again"] is None and d["letters"] == []
    assert not sent and not audit
    assert client.get("/api/diagnostics/cold-data/letter", params={"person": "zed"}).status_code == 404


def test_sent_as_written_after_the_audit_log(world):
    client, who, audit, sent = world
    body = {"person": "kim", "to": "kim", "cc": "pat@example.edu, hpc@example.edu", "subject": "About your data",
            "text": "Dear Kim,\n\nPlease have a look.\n"}
    r = client.post("/api/diagnostics/cold-data/letter", json=body)
    assert r.status_code == 200, r.text
    assert r.json()["cases"] == ["REQ-0001"] and r.json()["to"] == ["kim@example.edu"]
    assert audit[-1][:3] == ("olive", "cold_data_letter", "kim") and len(sent) == 1
    assert sent[0]["Reply-To"] == "olive@example.edu, hpc@example.edu"
    got = client.get("/api/diagnostics/cold-data").json()
    kim = next(x for x in got["rows"] if x["person"] == "kim")
    assert kim["case"]["state"] == "contacted" and kim["last_letter"]["by"] == "olive" and got["letters"] is True
    d = client.get("/api/diagnostics/cold-data/letter", params={"person": "kim"}).json()
    assert d["letters"][0]["subject"] == "About your data" and d["last_letter"]["by"] == "olive"
    n = len(audit)
    for bad in ({**body, "to": "not an address!"}, {**body, "subject": " "}, {**body, "person": "zed"}):
        assert client.post("/api/diagnostics/cold-data/letter", json=bad).status_code == 400, bad
    assert len(audit) == n and len(sent) == 1                       # refused before the audit log, nothing sent


def test_only_staff_and_never_under_view_as(world):
    client, who, audit, sent = world
    body = {"person": "kim", "to": "kim", "cc": "", "subject": "S", "text": "T"}
    for role in ("viewer", None):
        who["v"] = {"username": "kim", "role": role}
        assert client.get("/api/diagnostics/cold-data/letter", params={"person": "kim"}).status_code == 403
        assert client.post("/api/diagnostics/cold-data/letter", json=body).status_code == 403
    who["v"] = {"username": "olive", "role": "operator", "view_as_by": "amy"}
    assert client.post("/api/diagnostics/cold-data/letter", json=body).status_code == 403
    assert not sent and not audit
