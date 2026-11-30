"""Fix 77: sessions that end by themselves, and Sign out that ends them.

    python -m pytest -q tests/console/test_console_fix77.py

The auth routes alone, with the users file, the secret and the audit log in
a temporary folder: a token lasts IDLE_MINUTES and is renewed only by asking
(/refresh, which the page does while the person uses it); no session goes
past SESSION_HOURS, nor a View as past its own end; Sign out ends that
session for good, Sign out everywhere (and a new password) every one begun
before; a token from before this fix is refused.
"""
import base64
import json
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nomad.console.app.api.routes import auth
from nomad.console.app.core.config import settings


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(auth, "USERS_FILE", tmp_path / "users.json")
    monkeypatch.setattr(auth, "SECRET_FILE", tmp_path / "secret.key")
    monkeypatch.setattr(auth, "SECRET_KEY", None)
    monkeypatch.setattr(settings, "AUTH_VERIFY", "local")
    monkeypatch.setattr(settings, "IDLE_MINUTES", 30)
    monkeypatch.setattr(settings, "SESSION_HOURS", 12)
    said = []

    async def audit(name, action, details):
        said.append((name, action, details))
    monkeypatch.setattr(auth, "_sso_audit", audit)
    auth._ENDED_HERE.clear()
    auth._SESSIONS_READ.update(at=0.0, mtime=None, ended={})
    users = {}
    for name, role in (("amy", "viewer"), ("root1", "admin")):
        h, salt = auth._hash_password("pw-" + name + "-long-enough")
        users[name] = {"role": role, "password_hash": h, "salt": salt, "created_at": "x"}
    auth._save_users(users)
    app = FastAPI()
    app.include_router(auth.router, prefix="/api/auth")
    return TestClient(app), said


def _login(client, name):
    r = client.post("/api/auth/login", json={"username": name, "password": "pw-" + name + "-long-enough"})
    assert r.status_code == 200, r.text
    return r.json()


def _claims(token):
    p = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(p + "=" * (-len(p) % 4)))


def _me(client, token):
    return client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})


def test_a_session_lasts_its_idle_time_and_is_kept_going_by_asking(world):
    client, _ = world
    d = _login(client, "amy")
    c = _claims(d["token"])
    assert c["sid"] and isinstance(c["start"], int) and c["via"] == "local"
    assert 30 * 60 - 5 <= c["exp"] - c["iat"] <= 30 * 60              # IDLE_MINUTES, not a day
    assert {k: v for k, v in d["session"].items() if k != "now"} == {"idle_minutes": 30, "ends": c["start"] + 12 * 3600}
    assert abs(d["session"]["now"] - time.time()) < 5                          # the server's clock, for the page
    me = _me(client, d["token"]).json()
    assert me["user"]["username"] == "amy" and me["session"]["idle_minutes"] == 30
    r = client.post("/api/auth/refresh", headers={"Authorization": f"Bearer {d['token']}"})
    assert r.status_code == 200
    n = _claims(r.json()["token"])
    assert n["sid"] == c["sid"] and n["start"] == c["start"] and n["sub"] == "amy" and n["exp"] >= c["exp"]
    assert client.post("/api/auth/refresh").status_code == 401                # no token, no session


def test_no_session_goes_past_its_end(world, monkeypatch):
    client, _ = world
    now = int(time.time())
    old = auth._session_token({"sub": "amy", "role": "viewer", "via": "local", "sid": "s-old",
                               "start": now - 12 * 3600 + 10})
    assert _claims(old)["exp"] <= now + 10                                     # within its last seconds
    r = client.post("/api/auth/refresh", headers={"Authorization": f"Bearer {old}"})
    assert r.status_code == 401 and "reached its end" in r.json()["detail"]
    monkeypatch.setattr(settings, "IDLE_MINUTES", 1)                          # bounds: at least 5 minutes
    assert auth._session_limits()[0] == 5 * 60


def test_a_token_from_before_sessions_is_refused(world):
    client, _ = world
    legacy = auth._create_token({"sub": "amy", "role": "viewer", "via": "local"})
    assert _me(client, legacy).status_code == 401


def test_sign_out_ends_that_session_only_and_everywhere_ends_them_all(world):
    client, said = world
    a, b = _login(client, "amy")["token"], _login(client, "amy")["token"]
    r = client.post("/api/auth/logout", json={}, headers={"Authorization": f"Bearer {a}"})
    assert r.status_code == 200 and r.json()["everywhere"] is False
    assert _me(client, a).status_code == 401 and _me(client, b).status_code == 200
    assert client.post("/api/auth/refresh", headers={"Authorization": f"Bearer {a}"}).status_code == 401
    auth._ENDED_HERE.clear()                         # another Console process: from the file
    auth._SESSIONS_READ.update(at=0.0, mtime=None, ended={})
    assert _me(client, a).status_code == 401
    c = _login(client, "amy")["token"]
    r = client.post("/api/auth/logout", json={"everywhere": True}, headers={"Authorization": f"Bearer {b}"})
    assert r.status_code == 200 and r.json()["everywhere"] is True
    assert _me(client, b).status_code == 401 and _me(client, c).status_code == 401
    assert _me(client, _login(client, "amy")["token"]).status_code == 200    # signing in again works
    assert ("amy", "logout", {"everywhere": True}) in said


def test_a_new_password_ends_the_other_sessions(world):
    client, said = world
    other = _login(client, "amy")["token"]
    mine = _login(client, "amy")["token"]
    r = client.post("/api/auth/change-password", headers={"Authorization": f"Bearer {mine}"},
                    json={"old_password": "pw-amy-long-enough", "new_password": "a-new-one-long-enough"})
    assert r.status_code == 200 and r.json()["token"]
    assert _me(client, other).status_code == 401 and _me(client, mine).status_code == 401
    assert _me(client, r.json()["token"]).status_code == 200                 # this page goes on, as a new session


def test_view_as_lives_within_the_administrators_session(world, monkeypatch):
    client, _ = world
    admin = _login(client, "root1")["token"]
    monkeypatch.setattr(auth, "_leads", lambda name: _none())
    r = client.post("/api/auth/view-as", json={"username": "amy"}, headers={"Authorization": f"Bearer {admin}"})
    assert r.status_code == 200, r.text
    v = r.json()["token"]
    vc, ac = _claims(v), _claims(admin)
    assert vc["sid"] == ac["sid"] and vc["until"] <= int(time.time()) + auth.VIEW_AS_MINUTES * 60
    assert vc["act"] == {"sub": "root1"} and vc["exp"] <= vc["until"]
    r = client.post("/api/auth/refresh", headers={"Authorization": f"Bearer {v}"})
    assert r.status_code == 200 and _claims(r.json()["token"])["exp"] <= vc["until"]   # never past its end
    assert _me(client, v).json()["user"]["view_as_by"] == "root1"
    # signing out while viewing as someone signs the administrator out
    client.post("/api/auth/logout", json={}, headers={"Authorization": f"Bearer {v}"})
    assert _me(client, v).status_code == 401 and _me(client, admin).status_code == 401
    r = client.post("/api/auth/logout", json={"everywhere": True}, headers={"Authorization": f"Bearer {v}"})
    assert r.status_code == 401


async def _none():
    return []


def test_the_view_as_read_only_gate_lets_a_session_go_on_and_end():
    from nomad.console.app import main
    assert {"/api/auth/refresh", "/api/auth/logout", "/api/auth/view-as/stop"} <= main._SESSION_ONLY


def test_view_as_is_its_administrators_session(world, monkeypatch):
    client, _ = world
    monkeypatch.setattr(auth, "_leads", lambda name: _none())
    admin = _login(client, "root1")["token"]
    elsewhere = _login(client, "root1")["token"]
    v = client.post("/api/auth/view-as", json={"username": "amy"}, headers={"Authorization": f"Bearer {admin}"}).json()["token"]
    # the person viewed signing out everywhere ends nothing of the administrator's
    amy = _login(client, "amy")["token"]
    client.post("/api/auth/logout", json={"everywhere": True}, headers={"Authorization": f"Bearer {amy}"})
    assert _me(client, amy).status_code == 401 and _me(client, v).status_code == 200
    # the administrator signing out everywhere (on another computer) ends the View as too
    client.post("/api/auth/logout", json={"everywhere": True}, headers={"Authorization": f"Bearer {elsewhere}"})
    assert _me(client, v).status_code == 401 and _me(client, admin).status_code == 401
    assert client.post("/api/auth/refresh", headers={"Authorization": f"Bearer {v}"}).status_code == 401


def test_signing_out_is_remembered_until_the_session_itself_ends(world, monkeypatch):
    client, _ = world
    monkeypatch.setattr(auth, "_leads", lambda name: _none())
    admin = _login(client, "root1")["token"]
    v = client.post("/api/auth/view-as", json={"username": "amy"}, headers={"Authorization": f"Bearer {admin}"}).json()["token"]
    client.post("/api/auth/logout", json={}, headers={"Authorization": f"Bearer {v}"})
    ended = auth._view_as_ended()
    start = _claims(admin)["start"]
    assert ended[_claims(admin)["sid"]] == start + 12 * 3600                    # not the View as's half hour
    assert ended[_claims(v)["jti"]] == start + 12 * 3600


def test_a_sign_in_right_after_signing_out_everywhere_stands(world):
    client, _ = world
    for _ in range(3):                                                           # the same second, over and over
        old = _login(client, "amy")["token"]
        client.post("/api/auth/logout", json={"everywhere": True}, headers={"Authorization": f"Bearer {old}"})
        new = _login(client, "amy")["token"]
        assert _me(client, old).status_code == 401 and _me(client, new).status_code == 200
