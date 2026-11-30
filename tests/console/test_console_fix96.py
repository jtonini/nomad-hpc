"""Fix 96: "Email me about my own use" (nomad 1.39).

    python -m pytest -q tests/console/test_console_fix96.py

GET /api/notices/me: the caller's own choice (on by default), how often at
most, when they last had one, and whether emails go to people yet. PUT: the
caller's choice, kept in nomad's record (what `nomad notices` reads) and in
the audit log; refused under View as. No parameter names anyone.
"""
import sys

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nomad.console.app.api.routes import notices as route
from nomad.console.app.services.access import require_user

N = pytest.importorskip("nomad.notices")


@pytest.fixture
def world(tmp_path, monkeypatch):
    cfg = {"notices": {"review_to": [], "db": str(tmp_path / "notices.db"), "every_days": 7}}
    import nomad.config
    monkeypatch.setattr(nomad.config, "load_config", lambda *a, **k: cfg)
    logged = []

    async def log_action(**kw):
        logged.append(kw)
    monkeypatch.setattr(route, "log_action", log_action)
    who = {"username": "amy", "role": "viewer"}
    app = FastAPI()
    app.include_router(route.router, prefix="/api/notices")
    app.dependency_overrides[require_user] = lambda: who
    return TestClient(app), who, cfg, logged, tmp_path


def test_my_own_choice(world):
    client, who, cfg, logged, tmp = world
    got = client.get("/api/notices/me").json()
    assert got == {"available": True, "on": True, "every_days": 7, "last": None, "sending": "people",
                   "kinds": ["login_node", "jobs"]}
    r = client.put("/api/notices/me", json={"on": False})
    assert r.status_code == 200 and r.json()["on"] is False
    # kept where `nomad notices` reads it, with who chose
    rec = N.open_db(tmp / "notices.db")
    assert not N.wants_email(rec, "amy") and N.choices(rec)["amy"][2] == "amy"
    assert logged == [{"user": "amy", "action": "notices_email", "target": "amy", "details": '{"on": false}'}]
    assert client.get("/api/notices/me").json()["on"] is False
    assert client.put("/api/notices/me", json={"on": True}).json()["on"] is True
    assert client.put("/api/notices/me", json={"on": "maybe"}).status_code == 422
    # someone else's choice is theirs: the route has no name to give
    who["username"] = "ben"
    assert client.get("/api/notices/me").json()["on"] is True


def test_read_only_under_view_as(world):
    client, who, _, logged, tmp = world
    who["view_as_by"] = "rcadmin"
    assert client.get("/api/notices/me").json()["on"] is True
    r = client.put("/api/notices/me", json={"on": False})
    assert r.status_code == 403 and logged == []
    assert N.wants_email(N.open_db(tmp / "notices.db", write=True), "amy")


def test_not_sent_yet_and_an_older_nomad(world, monkeypatch):
    client, _, cfg, _, _ = world
    cfg["notices"]["review_to"] = ["rc@example.edu"]
    assert client.get("/api/notices/me").json()["sending"] == "review"
    del cfg["notices"]["review_to"]
    assert client.get("/api/notices/me").json()["sending"] == "held"
    import nomad
    with monkeypatch.context() as m:
        m.setitem(sys.modules, "nomad.notices", None)
        m.delattr(nomad, "notices", raising=False)
        assert client.get("/api/notices/me").json() == {"available": False}
        assert client.put("/api/notices/me", json={"on": False}).status_code == 409
