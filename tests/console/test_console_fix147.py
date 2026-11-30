"""Fix 147: PIs' names for the emails, in the Console.

    python -m pytest -q tests/console/test_console_fix147.py

GET /api/v1/lab/check/names (staff) lists each lab's PIs and how the lab
check's emails and the account request letters greet them; POST
/api/v1/lab/check/name (administrators) sets or takes out a name in
nomad.toml [console.labs.check.names], as `nomad lab check name` does:
only that table changes, with a copy of the file before, in the audit log
first, and only for someone who leads a lab.
"""
import sqlite3
from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nomad.console.app.api.routes import lab_check
from nomad.console.app.services.access import require_user

NOW = datetime.now().replace(microsecond=0)
TOML = """# the hub's settings
[mail]
from = "rc@example.edu"
password_file = "/somewhere/secret"

[console.labs]
group_pattern = "{netid}$"

[console.labs.check]
mail_domain = "example.edu"

[console.labs.check.names]
tchen = "Taylor Chen"
"""


def _hub(path):
    c = sqlite3.connect(path)
    c.executescript("""
        CREATE TABLE group_membership (username TEXT, group_name TEXT, gid INTEGER, cluster TEXT,
            collected_at TEXT, has_account INTEGER, source_site TEXT);
        CREATE TABLE jobs (job_id TEXT, user_name TEXT, partition TEXT, submit_time TEXT, source_site TEXT);""")
    t = (NOW - timedelta(hours=1)).isoformat()
    for u, g in (("rames", "rames$"), ("ann", "rames$"), ("tchen", "tchen$"), ("bo", "tchen$")):
        c.execute("INSERT INTO group_membership VALUES (?, ?, 1, 'hpc1', ?, 1, 'hpc1')", (u, g, t))
    c.commit()
    c.close()


@pytest.fixture
def world(tmp_path, monkeypatch):
    from nomad import lab_check as L
    from nomad.config import read_toml
    monkeypatch.setattr(L.os, "geteuid", lambda: 1000)
    monkeypatch.setattr(L, "_system_name", lambda netid: None)       # no one's account names them here
    _hub(tmp_path / "combined.db")
    toml = tmp_path / "nomad.toml"
    toml.write_text(TOML)

    def context():
        from nomad.facts import open_readonly
        config = read_toml(toml)
        conn = open_readonly(tmp_path / "combined.db")
        return L, config, None, conn, L.settings(config, None), tmp_path / "lab_check.db", None
    monkeypatch.setattr(lab_check, "_context", context)
    monkeypatch.setattr(lab_check, "_config_file", lambda: toml)
    monkeypatch.setattr("nomad.config.load_config", lambda path=None: read_toml(toml))
    audit = []

    async def log_action(user, action, target="", details="{}"):
        audit.append((user, action, target))
    monkeypatch.setattr("nomad.console.app.models.activity.log_action", log_action)
    who = {"v": {"username": "rcadmin", "role": "admin"}}
    app = FastAPI()
    app.include_router(lab_check.router, prefix="/api/v1/lab/check")
    app.dependency_overrides[require_user] = lambda: who["v"]
    return TestClient(app), who, audit, toml


def test_each_pi_and_how_they_are_greeted(world):
    client, _, _, _ = world
    got = client.get("/api/v1/lab/check/names").json()
    by = {p["netid"]: p for p in got["pis"]}
    assert set(by) == {"rames", "tchen"}
    assert by["tchen"]["name"] == "Taylor Chen" and by["tchen"]["from"] == "names"
    assert by["tchen"]["greeting"] == "Dear Dr. Chen,"
    assert by["rames"]["name"] is None and by["rames"]["greeting"] == "Dear colleague,"
    assert by["rames"]["labs"] == [{"group": "rames$", "name": "rames$"}]
    assert got["unnamed"] == "Dear colleague," and got["may_change"]


def test_an_administrator_adds_changes_and_takes_out_a_name(world):
    client, _, audit, toml = world
    before = toml.read_text()
    r = client.post("/api/v1/lab/check/name", json={"netid": "rames", "name": "Robin Ames"})
    assert r.status_code == 200, r.text
    assert r.json()["greeting"] == "Dear Dr. Ames," and r.json()["backup"]
    assert audit[-1] == ("rcadmin", "lab_pi_name", "rames")
    text = toml.read_text()
    assert 'rames = "Robin Ames"' in text and 'password_file = "/somewhere/secret"' in text
    assert text.replace('rames = "Robin Ames"\n', "") == before          # nothing else changed
    from pathlib import Path
    assert Path(r.json()["backup"]).read_text() == before
    # a last name of more than one word
    r = client.post("/api/v1/lab/check/name", json={"netid": "rames", "name": "Robin | de la Ames"})
    assert r.status_code == 200 and r.json()["greeting"] == "Dear Dr. de la Ames,"
    # the same again: nothing to change, no copy
    r = client.post("/api/v1/lab/check/name", json={"netid": "rames", "name": "Robin | de la Ames"})
    assert r.json()["changes"] == [] and r.json()["backup"] is None
    r = client.post("/api/v1/lab/check/name", json={"netid": "rames", "remove": True})
    assert r.status_code == 200 and r.json()["greeting"] == "Dear colleague,"
    assert "rames" not in toml.read_text().split("[console.labs.check.names]")[1]


def test_what_is_refused(world):
    client, who, audit, toml = world
    before = toml.read_text()
    for body, words in (({"netid": "ann", "name": "Ann Example"}, "leads no lab"),
                        ({"netid": "rames", "name": "-"}, "nomad lab hide"),
                        ({"netid": "rames", "name": "R2 D2"}, "Not a name"),
                        ({"netid": "rames"}, "A name, or remove"),
                        ({"netid": "Not one!", "name": "Robin Ames"}, "Not a username")):
        r = client.post("/api/v1/lab/check/name", json=body)
        assert r.status_code == 400 and words in r.json()["detail"], (body, r.text)
    assert toml.read_text() == before and not audit
    # an operator sees the names but changes none; a viewer sees none
    who["v"] = {"username": "rcstaff", "role": "operator"}
    got = client.get("/api/v1/lab/check/names").json()
    assert got["pis"] and not got["may_change"]
    assert client.post("/api/v1/lab/check/name", json={"netid": "rames", "name": "Robin Ames"}).status_code == 403
    who["v"] = {"username": "rames", "role": "viewer"}
    assert client.get("/api/v1/lab/check/names").status_code == 403
    assert toml.read_text() == before


def test_someone_elses_edit_meanwhile_is_kept(world, monkeypatch):
    client, _, _, toml = world
    from nomad.config import edit as E
    real = E.TomlEdit.save

    def save(self, *a, **k):
        toml.write_text(toml.read_text() + "\n# someone else's line\n")
        return real(self, *a, **k)
    monkeypatch.setattr(E.TomlEdit, "save", save)
    r = client.post("/api/v1/lab/check/name", json={"netid": "rames", "name": "Robin Ames"})
    assert r.status_code == 409 and "nothing changed" in r.json()["detail"]
    assert "someone else's line" in toml.read_text() and "Robin Ames" not in toml.read_text()
