"""Fix 119: staff see the Console as a lower role sees it.

    python -m pytest -q tests/console/test_console_fix119.py

The auth routes and a page for each role, with the users file, the secret
and the audit log in a temporary folder: an administrator switches to an
operator's or a viewer's view, an operator to a viewer's; it is their own
session as that role (never more than their own role gives, not read only,
nobody else's), kept going like any session, and ended for good by going
back, while their own session goes on.
"""
import base64
import json

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from nomad.console.app.api.routes import auth
from nomad.console.app.core.config import settings
from nomad.console.app.services.access import require_admin, require_operator, require_user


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

    async def log_action(user, action, target="", details="{}"):
        said.append((user, action, json.loads(details)))
    from nomad.console.app.models import activity
    monkeypatch.setattr(activity, "log_action", log_action)

    async def none(name):
        return []
    monkeypatch.setattr(auth, "_leads", none)
    auth._ENDED_HERE.clear()
    auth._SESSIONS_READ.update(at=0.0, mtime=None, ended={})
    users = {}
    for name, role in (("kim", "viewer"), ("olive", "operator"), ("root1", "admin")):
        h, salt = auth._hash_password("pw-" + name + "-long-enough")
        users[name] = {"role": role, "password_hash": h, "salt": salt, "created_at": "x"}
    auth._save_users(users)
    app = FastAPI()
    app.include_router(auth.router, prefix="/api/auth")

    @app.get("/staff")
    def staff(caller: dict = Depends(require_operator)):
        return {"ok": True}

    @app.get("/admins")
    def admins(caller: dict = Depends(require_admin)):
        return {"ok": True}

    @app.get("/anyone")
    def anyone(caller: dict = Depends(require_user)):
        return caller
    return TestClient(app), said


def _login(client, name):
    r = client.post("/api/auth/login", json={"username": name, "password": "pw-" + name + "-long-enough"})
    assert r.status_code == 200, r.text
    return r.json()["token"]


def _claims(token):
    p = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(p + "=" * (-len(p) % 4)))


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def _as(client, token, role):
    return client.post("/api/auth/role-view", json={"role": role}, headers=_h(token))


def test_an_administrator_sees_it_as_a_viewer_as_themselves(world):
    client, said = world
    admin = _login(client, "root1")
    r = _as(client, admin, "viewer")
    assert r.status_code == 200, r.text
    v = r.json()["token"]
    assert r.json()["user"] == {"username": "root1", "role": "viewer", "role_view": "viewer"}
    me = client.get("/api/auth/me", headers=_h(v)).json()["user"]
    assert me["username"] == "root1" and me["role"] == "viewer" and me["role_from"] == "role view"
    assert me["role_view"] == "viewer" and "view_as_by" not in me and "read_only" not in me
    # nobody else's session, and not read only: no "act" for the read-only gate
    c = _claims(v)
    assert "act" not in c and c["sub"] == "root1" and c["sid"] == _claims(admin)["sid"]
    assert client.get("/staff", headers=_h(v)).status_code == 403
    assert client.get("/admins", headers=_h(v)).status_code == 403
    assert client.get("/anyone", headers=_h(v)).json()["role"] == "viewer"
    # their own view meanwhile is untouched
    assert client.get("/admins", headers=_h(admin)).status_code == 200
    assert said[-1][:2] == ("root1", "role_view") and said[-1][2]["as"] == "viewer" and said[-1][2]["minutes"] > 0


def test_an_administrator_sees_it_as_an_operator(world):
    client, _ = world
    admin = _login(client, "root1")
    v = _as(client, admin, "operator").json()["token"]
    assert client.get("/staff", headers=_h(v)).status_code == 200
    assert client.get("/admins", headers=_h(v)).status_code == 403


def test_only_a_role_below_ones_own(world):
    client, _ = world
    admin, op, viewer = _login(client, "root1"), _login(client, "olive"), _login(client, "kim")
    assert _as(client, admin, "admin").status_code == 400
    assert _as(client, admin, "root").status_code == 400
    assert _as(client, op, "operator").status_code == 400
    assert _as(client, op, "viewer").status_code == 200
    assert _as(client, viewer, "viewer").status_code == 403


def test_from_a_role_view_nothing_else_starts(world):
    client, _ = world
    admin = _login(client, "root1")
    v = _as(client, admin, "operator").json()["token"]
    assert _as(client, v, "viewer").status_code == 403
    assert client.post("/api/auth/pi-view", headers=_h(v)).status_code == 403
    assert client.post("/api/auth/view-as", json={"username": "kim"}, headers=_h(v)).status_code == 403


def test_it_is_kept_going_and_ends_for_good_on_going_back(world):
    client, said = world
    admin = _login(client, "root1")
    v = _as(client, admin, "viewer").json()["token"]
    r = client.post("/api/auth/refresh", headers=_h(v))
    assert r.status_code == 200
    v2 = r.json()["token"]
    assert client.get("/api/auth/me", headers=_h(v2)).json()["user"]["role"] == "viewer"
    assert client.post("/api/auth/view-as/stop", headers=_h(v2)).status_code == 200
    assert said[-1] == ("root1", "role_view_end", {"as": "viewer"})
    assert client.get("/api/auth/me", headers=_h(v2)).status_code == 401
    assert client.get("/api/auth/me", headers=_h(admin)).status_code == 200


def test_never_more_than_their_own_role_now(world):
    client, _ = world
    admin = _login(client, "root1")
    v = _as(client, admin, "operator").json()["token"]
    users = auth._load_users()
    users["root1"]["role"] = "viewer"
    auth._save_users(users)
    assert client.get("/api/auth/me", headers=_h(v)).json()["user"]["role"] == "viewer"
    assert client.get("/staff", headers=_h(v)).status_code == 403


def test_a_role_view_naming_another_role_is_nobody(world):
    client, _ = world
    admin = _login(client, "root1")
    c = {k: x for k, x in _claims(admin).items() if k not in ("exp", "iat")}
    for bad in ("admin", "root", True):
        forged = auth._session_token({**c, "role_view": bad, "jti": "x" + str(bad)})
        assert client.get("/api/auth/me", headers=_h(forged)).status_code == 401
    # nor with View as's "act"
    forged = auth._session_token({**c, "role_view": "viewer", "act": {"sub": "root1"}, "jti": "y"})
    assert client.get("/api/auth/me", headers=_h(forged)).status_code == 401
