"""Fix 151: inviting someone to set their own Console password.

    python -m pytest -q tests/console/test_console_fix151.py

An administrator invites a username; the one-time link (its token after a
"#") lets that person set their own password, once, within 7 days; the link
is kept only as its hash; only an administrator makes, lists or withdraws
invitations; the new account signs in like any other.
"""
import json
from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nomad.console.app.api.routes import auth, invites


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(auth, "USERS_FILE", tmp_path / "users.json")
    auth._save_users({"pi": {"role": "admin", "created_at": "2026-11-30T09:00:00"}})
    audit = []

    async def log_action(**kw):
        audit.append(kw)
    monkeypatch.setattr("nomad.console.app.models.activity.log_action", log_action)
    who = {"v": {"sub": "pi", "username": "pi", "role": "admin"}}
    app = FastAPI()
    app.include_router(auth.router, prefix="/api/auth")
    app.include_router(invites.router, prefix="/api/auth")
    app.dependency_overrides[auth.get_current_user] = lambda: who["v"]
    return type("W", (), {"c": TestClient(app), "who": who, "audit": audit, "dir": tmp_path})


def test_a_student_sets_their_own_password(world):
    r = world.c.post("/api/auth/invites", json={"username": "kim"})
    assert r.status_code == 200
    a = r.json()
    assert a["username"] == "kim" and a["role"] == "viewer" and a["days"] == 7 and len(a["token"]) >= 32
    kept = json.loads((world.dir / "invites.json").read_text())
    assert a["token"] not in json.dumps(kept) and kept["kim"]["by"] == "pi"     # only its hash is kept
    assert oct((world.dir / "invites.json").stat().st_mode & 0o777) == "0o600"
    assert world.c.post("/api/auth/invite/check", json={"token": a["token"]}).json()["username"] == "kim"
    r = world.c.post("/api/auth/invite/accept", json={"token": a["token"], "password": "short"})
    assert r.status_code == 400 and "12 characters" in r.json()["detail"]
    r = world.c.post("/api/auth/invite/accept", json={"token": a["token"], "password": "a long password 1"})
    assert r.json() == {"status": "created", "username": "kim"}
    users = auth._load_users()
    assert users["kim"]["role"] == "viewer" and users["kim"]["invited_by"] == "pi"
    assert auth._verify_password("a long password 1", users["kim"]["password_hash"], users["kim"]["salt"])
    # once only
    assert world.c.post("/api/auth/invite/check", json={"token": a["token"]}).status_code == 404
    r = world.c.post("/api/auth/invite/accept", json={"token": a["token"], "password": "another long one"})
    assert r.status_code == 404 and "Ask for a new one" in r.json()["detail"]
    assert [x["action"] for x in world.audit] == ["invite_create", "invite_accept"]
    # and she signs in with it
    world.c.app.dependency_overrides.clear()
    r = world.c.post("/api/auth/login", json={"username": "kim", "password": "a long password 1"})
    assert r.status_code == 200 and r.json()["user"]["username"] == "kim"


def test_links_end_and_can_be_withdrawn_or_replaced(world, monkeypatch):
    first = world.c.post("/api/auth/invites", json={"username": "lee"}).json()
    second = world.c.post("/api/auth/invites", json={"username": "lee", "role": "operator"}).json()
    assert second["replaced"] is True
    assert world.c.post("/api/auth/invite/check", json={"token": first["token"]}).status_code == 404
    rows = world.c.get("/api/auth/invites").json()["invites"]
    assert [(r["username"], r["role"], r["open"]) for r in rows] == [("lee", "operator", True)]
    assert "token" not in json.dumps(rows) and "digest" not in json.dumps(rows)
    assert world.c.delete("/api/auth/invites/lee").json()["status"] == "withdrawn"
    assert world.c.post("/api/auth/invite/check", json={"token": second["token"]}).status_code == 404
    assert world.c.delete("/api/auth/invites/lee").status_code == 404
    # a week later, a link ends by itself
    third = world.c.post("/api/auth/invites", json={"username": "lee"}).json()
    later = datetime.now() + timedelta(days=8)
    monkeypatch.setattr(invites, "_now", lambda: later)
    assert world.c.post("/api/auth/invite/check", json={"token": third["token"]}).status_code == 404


def test_what_is_refused(world):
    assert world.c.post("/api/auth/invites", json={"username": "-rf"}).status_code == 400
    assert world.c.post("/api/auth/invites", json={"username": "kim", "role": "root"}).status_code == 400
    auth._save_users({**auth._load_users(), "sam": {"password_hash": "x", "salt": "y", "role": "viewer"}})
    r = world.c.post("/api/auth/invites", json={"username": "sam"})
    assert r.status_code == 409 and "already has a Console password" in r.json()["detail"]
    assert world.c.post("/api/auth/invite/check", json={"token": "made-up"}).status_code == 404
    world.who["v"] = {"sub": "kim", "username": "kim", "role": "viewer"}
    assert world.c.post("/api/auth/invites", json={"username": "lee"}).status_code == 403
    assert world.c.get("/api/auth/invites").status_code == 403
    assert world.c.delete("/api/auth/invites/lee").status_code == 403
    world.who["v"] = {"sub": "op", "username": "op", "role": "operator"}
    assert world.c.post("/api/auth/invites", json={"username": "lee"}).status_code == 403
