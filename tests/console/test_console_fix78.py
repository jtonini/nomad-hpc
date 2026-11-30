"""Fix 78: saving a script on a cluster, as the person (nomad 1.25.3).

    python -m pytest -q tests/console/test_console_fix78.py

Only where the site's [[hub.sites]] says edit = true; only within
CONFIRM_MINUTES of saying it is them (their directory password again, or a
fresh campus sign-in); the text goes as the request's body with its sha256,
audited (the sha256, never the text) before it is sent, one change at a
time. Earlier texts come back through versions and recall.
"""
import hashlib
import time

import pytest

from nomad.console.app.api.routes import auth, submit
from test_console_fix75 import _wait, world  # noqa: F401  (fixture)

OLD_SHA = "d" * 64
TEXT = "#!/bin/bash\n#SBATCH -c 4\necho new\n"


@pytest.fixture
def secret(tmp_path, monkeypatch):
    monkeypatch.setattr(auth, "SECRET_FILE", tmp_path / "secret.key")
    monkeypatch.setattr(auth, "SECRET_KEY", None)
    auth._ENDED_HERE.clear()
    auth._SESSIONS_READ.update(at=0.0, mtime=None, ended={})


def _token(confirmed_ago=None, signed_in_ago=3600):
    now = int(time.time())
    claims = {"sub": "amy", "role": "viewer", "via": "directory", "sid": "s1", "start": now - signed_in_ago}
    if confirmed_ago is not None:
        claims["confirmed"] = now - confirmed_ago
    return auth._session_token(claims)


def _editing(world, on=True):
    fake = submit._remote()
    fake.editing = (lambda s: on and s.get("name") == "hpc1")
    return fake


def test_clusters_say_where_scripts_may_be_saved(world, monkeypatch):  # noqa: F811
    client, who, calls, audit, _ = world
    assert all(c["edit"] is False for c in client.get("/api/submit/clusters").json()["clusters"])
    _editing(world)
    monkeypatch.setattr(auth, "confirm_how", lambda request, record: "password")
    got = {c["name"]: c["edit"] for c in client.get("/api/submit/clusters").json()["clusters"]}
    assert got == {"hpc1": True, "hpc0": False}
    # someone the Console can't ask for their password again isn't offered it (review 4)
    monkeypatch.setattr(auth, "confirm_how", lambda request, record: "none")
    assert all(c["edit"] is False for c in client.get("/api/submit/clusters").json()["clusters"])


def test_a_save_needs_the_site_and_a_recent_confirmation(world, secret, monkeypatch):  # noqa: F811
    client, who, calls, audit, _ = world
    body = {"site": "hpc1", "op": "save", "script": "/scratch/amy/r/job.sh", "sha256": OLD_SHA, "text": TEXT}
    r = client.post("/api/submit/ask", json=body, headers={"Authorization": f"Bearer {_token(confirmed_ago=10)}"})
    assert r.status_code == 403 and "edit = true" in r.json()["detail"]          # not turned on for the site
    _editing(world)
    monkeypatch.setattr(auth, "confirm_how", lambda request, record: "password")
    r = client.post("/api/submit/ask", json=body, headers={"Authorization": f"Bearer {_token()}"})
    assert r.status_code == 428 and r.json()["detail"]["confirm"] == "password"   # an hour since signing in
    r = client.post("/api/submit/ask", json=body,
                    headers={"Authorization": f"Bearer {_token(confirmed_ago=20 * 60)}"})
    assert r.status_code == 428                                                  # confirmed too long ago
    assert calls == [] and audit == []
    r = client.post("/api/submit/ask", json=body, headers={"Authorization": f"Bearer {_token(confirmed_ago=60)}"})
    assert r.status_code == 200, r.text
    _wait(client, r.json()["id"])
    site, op, user, opts = calls[-1]
    assert (site, op, user) == ("hpc1", "save", "amy")
    assert opts == {"script": "/scratch/amy/r/job.sh", "sha256": OLD_SHA, "body": TEXT}
    sha = hashlib.sha256(TEXT.encode()).hexdigest()
    assert [a["action"] for a in audit] == ["gate_save", "gate_save_end"]
    assert sha in audit[0]["details"] and "echo new" not in audit[0]["details"]   # the sha256, not the text
    # nobody to ask: refused before anything is logged or sent (review 4)
    monkeypatch.setattr(auth, "confirm_how", lambda request, record: "none")
    n = len(calls)
    r = client.post("/api/submit/ask", json=body, headers={"Authorization": f"Bearer {_token(confirmed_ago=60)}"})
    assert r.status_code == 403 and "CONFIRM_BY_SIGNIN" in r.json()["detail"] and len(calls) == n
    monkeypatch.setattr(auth, "confirm_how", lambda request, record: "password")
    # a fresh sign-in with a password counts as saying it is them
    r = client.post("/api/submit/ask", json={**body, "sha256": None, "new": True, "script": "/scratch/amy/r/b.sh"},
                    headers={"Authorization": f"Bearer {_token(signed_in_ago=60)}"})
    assert r.status_code == 200, r.text
    _wait(client, r.json()["id"])
    assert calls[-1][3] == {"script": "/scratch/amy/r/b.sh", "new": True, "body": TEXT}


def test_what_a_save_never_takes(world, secret, monkeypatch):  # noqa: F811
    client, who, calls, audit, _ = world
    _editing(world)
    monkeypatch.setattr(auth, "confirm_how", lambda request, record: "password")
    ok = {"Authorization": f"Bearer {_token(confirmed_ago=5)}"}
    for body, code in (
            ({"site": "hpc1", "op": "save", "script": "/x/j.sh", "sha256": OLD_SHA}, 400),            # no text
            ({"site": "hpc1", "op": "save", "script": "/x/j.sh", "text": TEXT}, 400),                 # neither
            ({"site": "hpc1", "op": "save", "script": "/x/j.sh", "text": TEXT, "new": True, "sha256": OLD_SHA}, 400),
            ({"site": "hpc1", "op": "jobs", "text": TEXT}, 400),                                      # text elsewhere
            ({"site": "hpc1", "op": "save", "script": "j.sh", "text": TEXT, "new": True}, 400),
            ({"site": "hpc1", "op": "save", "script": "/x/j.sh", "text": "é" * 140000, "new": True}, 413)):
        r = client.post("/api/submit/ask", json=body, headers=ok)
        assert r.status_code == code, (body.get("script"), r.status_code, r.text[:200])
    assert calls == [] and audit == []


def test_earlier_texts_are_reads(world):  # noqa: F811
    client, who, calls, audit, _ = world
    # fix 79 (nomad 1.25.4): only where the site may be edited from here, as save (the gate: serve --edit)
    assert client.post("/api/submit/ask", json={"site": "hpc1", "op": "versions",
                                                "script": "/x/j.sh"}).status_code == 403
    submit._remote().editing = lambda s: s.get("name") == "hpc1"
    for body in ({"site": "hpc1", "op": "versions", "script": "/x/j.sh"},
                 {"site": "hpc1", "op": "recall", "script": "/x/j.sh", "id": "20261102T140501-0123456789ab"}):
        r = client.post("/api/submit/ask", json=body)
        assert r.status_code == 200, r.text
        _wait(client, r.json()["id"])
    assert [c[1] for c in calls] == ["versions", "recall"] and audit == []
    assert client.post("/api/submit/ask", json={"site": "hpc1", "op": "recall", "script": "/x/j.sh",
                                                "id": "nope"}).status_code == 400


def test_saying_it_is_you_again(secret, tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from nomad.console.app.core.config import settings
    from nomad.console.app.services import auth_providers
    monkeypatch.setattr(auth, "USERS_FILE", tmp_path / "users.json")
    auth._save_users({"amy": {"role": "viewer", "password_hash": None, "source": "directory"},
                      "loc": {"role": "viewer", "password_hash": "x", "salt": "y"}})
    monkeypatch.setattr(settings, "AUTH_VERIFY", "kerberos")
    monkeypatch.setattr(auth.sso, "password_allowed", lambda request: "on")
    monkeypatch.setattr(auth_providers, "verify_password", lambda name, pw: pw == "right")

    async def quiet(*a, **k):
        return None
    monkeypatch.setattr(auth, "_sso_audit", quiet)
    monkeypatch.setattr(auth, "_record_failure", quiet)
    app = FastAPI()
    app.include_router(auth.router, prefix="/api/auth")
    c = TestClient(app)
    tok = _token()
    r = c.post("/api/auth/confirm", json={"password": "wrong"}, headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 403                                      # not 401: the session goes on
    r = c.post("/api/auth/confirm", json={"password": "right"}, headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 200
    payload = auth._verify_token(r.json()["token"])
    assert payload["sid"] == "s1" and auth.recently_confirmed(payload)
    assert not auth.recently_confirmed(auth._verify_token(tok))
    # a Console that takes no passwords here: nobody to ask, unless the site says its campus
    # sign-in asks for the password again (review 4)
    monkeypatch.setattr(auth.sso, "password_allowed", lambda request: "off")
    r = c.post("/api/auth/confirm", json={"password": "right"}, headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 403
    monkeypatch.setattr(settings, "SSO", True)
    monkeypatch.setattr(settings, "CONFIRM_BY_SIGNIN", True)
    r = c.post("/api/auth/confirm", json={"password": "right"}, headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 409
    # a local account: its own password, not the directory's
    hashed, salt = auth._hash_password("its-own")
    auth._save_users({**auth._load_users(), "loc": {"role": "viewer", "password_hash": hashed, "salt": salt}})
    monkeypatch.setattr(auth.sso, "password_allowed", lambda request: "local")
    now = int(time.time())
    loc = auth._session_token({"sub": "loc", "role": "viewer", "via": "local", "sid": "s2", "start": now - 3600})
    r = c.post("/api/auth/confirm", json={"password": "right"}, headers={"Authorization": f"Bearer {loc}"})
    assert r.status_code == 403
    r = c.post("/api/auth/confirm", json={"password": "its-own"}, headers={"Authorization": f"Bearer {loc}"})
    assert r.status_code == 200 and auth.recently_confirmed(auth._verify_token(r.json()["token"]))


def test_a_campus_sign_in_counts_only_where_it_asks_again(monkeypatch):
    """Signing in counts as saying it is you where it asked for a password;
    a campus sign-in only where the site says its identity provider asks
    again (review 4)."""
    from nomad.console.app.core.config import settings
    now = time.time()
    fresh = {"sub": "amy", "sid": "s", "start": int(now) - 60}
    assert auth.recently_confirmed({**fresh, "via": "directory"}, now)
    assert not auth.recently_confirmed({**fresh, "via": "sso"}, now)
    assert auth.recently_confirmed({**fresh, "via": "sso", "confirmed": int(now) - 30}, now)
    monkeypatch.setattr(settings, "CONFIRM_BY_SIGNIN", True)
    assert auth.recently_confirmed({**fresh, "via": "sso"}, now)
