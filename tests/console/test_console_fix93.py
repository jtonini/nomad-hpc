"""Fix 93: a site in declared maintenance is shown as such (nomad 1.37.0).

    python -m pytest -q tests/console/test_console_fix93.py

GET /api/maintenance answers what is declared on the hub: the windows
running, just over (alerts still held) and coming, for anyone signed in;
who declared one, for staff only. Nothing declared, or a nomad older than
1.37 here: an empty list, and the pages are as before.
"""
from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nomad.console.app.api.routes import maintenance as route
from nomad.console.app.services import maintenance as svc
from nomad.console.app.services.access import require_user

M = pytest.importorskip("nomad.maintenance")


def client(role):
    app = FastAPI()
    app.include_router(route.router, prefix="/api/maintenance")
    app.dependency_overrides[require_user] = lambda: {"username": "amy", "role": role}
    return TestClient(app)


@pytest.fixture
def declared(tmp_path, monkeypatch):
    f = tmp_path / "maintenance.json"
    cfg = {"hub": {"maintenance_file": str(f)}}
    monkeypatch.setattr(svc, "_config", lambda: cfg)
    svc.forget()
    now = datetime.now()
    M.declare("hpc1", now + timedelta(hours=4), "OS patches", by="rcadmin", config=cfg, now=now)
    M.declare("hub", now + timedelta(days=1, hours=2), "new disk", start=now + timedelta(days=1), by="rcadmin",
              config=cfg, now=now)
    M.declare("hpc0", now + timedelta(minutes=30), "over soon", config=cfg, now=now - timedelta(hours=2))
    M.end("hpc0", config=cfg, now=now - timedelta(hours=1))               # ended by hand: over, not shown
    yield cfg
    svc.forget()


def test_what_is_declared_for_anyone_signed_in(declared):
    r = client("viewer").get("/api/maintenance")
    assert r.status_code == 200
    got = r.json()
    assert got["available"] is True
    assert [(w["site"], w["status"], w["reason"]) for w in got["windows"]] == [
        ("hpc1", "now", "OS patches"), ("hub", "coming", "new disk")]
    assert all("by" not in w for w in got["windows"])                          # who declared it: staff only
    assert set(got["windows"][0]) == {"site", "status", "start", "until", "ends", "held_until", "reason"}
    staff = client("operator").get("/api/maintenance").json()
    assert [w["by"] for w in staff["windows"]] == ["rcadmin", "rcadmin"]
    assert client("admin").get("/api/maintenance").json()["windows"][0]["by"] == "rcadmin"


def test_a_window_just_over_is_still_said(declared):
    cfg = declared
    now = datetime.now()
    M.declare("interactive1", now + timedelta(minutes=5), "reboot", config=cfg, now=now - timedelta(hours=1))
    # five minutes from its end: running; its grace is read by nomad's own clock, so only the shape is checked here
    svc.forget()
    sites = {w["site"]: w for w in svc.windows()}
    assert sites["interactive1"]["status"] == "now" and sites["interactive1"]["held_until"] > sites["interactive1"]["until"]


def test_kept_a_little_and_nothing_declared(tmp_path, monkeypatch):
    f = tmp_path / "maintenance.json"
    cfg = {"hub": {"maintenance_file": str(f)}}
    monkeypatch.setattr(svc, "_config", lambda: cfg)
    svc.forget()
    assert client("viewer").get("/api/maintenance").json() == {"available": True, "windows": []}
    now = datetime.now()
    M.declare("hpc1", now + timedelta(hours=1), "x", config=cfg, now=now)
    assert [w["site"] for w in svc.windows()] == ["hpc1"]                    # declared meanwhile: read at once
    rows = svc.windows()
    rows[0]["site"] = "changed"
    assert svc.windows()[0]["site"] == "hpc1"                                # the kept answer isn't the caller's to change
    # kept KEEP_S while the file is as it was: a page full of sites reads it once
    calls = []
    real = M.listing
    monkeypatch.setattr(M, "listing", lambda *a, **k: calls.append(1) or real(*a, **k))
    assert len(svc.windows()) == 1 and len(svc.windows()) == 1 and calls == []
    M.end("hpc1", config=cfg)
    assert svc.windows() == [] and calls == [1]                                # ended meanwhile: read at once
    monkeypatch.setattr(svc, "KEEP_S", 0)
    svc.windows()
    assert calls == [1, 1]                                                     # and again when it is old
    f.write_text("{broken")
    assert svc.windows() == []
    svc.forget()


def test_an_older_nomad_here(monkeypatch):
    monkeypatch.setattr(svc, "_mod", lambda: None)
    svc.forget()
    assert svc.windows() == [] and svc.available() is False
    assert client("admin").get("/api/maintenance").json() == {"available": False, "windows": []}


def test_the_file_beside_the_database_this_console_reads(tmp_path, monkeypatch):
    """The Console's account is not always the one nomad syncs as: nomad's settings as this account
    reads them may name no file that exists, and the windows are beside the combined database."""
    from nomad.console.app.services import database
    hub = tmp_path / "hub"
    hub.mkdir()
    (hub / "combined.db").write_bytes(b"")
    link = tmp_path / "console" / "combined.db"
    link.parent.mkdir()
    link.symlink_to(hub / "combined.db")                                       # read through a link, too
    monkeypatch.setattr(database, "get_combined_db_path", lambda: link)
    monkeypatch.setattr(svc, "_config", lambda: {"hub": {"output_db": str(tmp_path / "elsewhere" / "combined.db")}})
    svc.forget()
    assert svc.windows() == []
    now = datetime.now()
    M.declare("hpc1", now + timedelta(hours=1), "x", now=now, path=hub / "maintenance.json")
    svc.forget()
    assert [w["site"] for w in svc.windows()] == ["hpc1"]
    # nomad's own place wins when there is a file there
    own = tmp_path / "elsewhere" / "maintenance.json"
    M.declare("hpc0", now + timedelta(hours=1), "y", now=now, path=own)
    svc.forget()
    assert [w["site"] for w in svc.windows()] == ["hpc0"]
    svc.forget()
