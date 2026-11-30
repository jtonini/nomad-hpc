"""Fix 152: the site's own words, from nomad.toml, not one institution's.

    python -m pytest -q tests/console/test_console_fix152.py

What a username is called ([console.branding] username_word: "username" by
default, "NetID" where a university says that) and who looks after the
Console ([console.branding] staff; else [support] team + " staff"; else
"Research Computing staff") reach the pages through /api/branding, which
answers before signing in, and the Console's own messages say them too.
"""
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nomad.console.app.api.routes import branding, lab_check


def _client(monkeypatch, config, user=None):
    monkeypatch.setattr(branding, "_nomad_config", lambda: config)
    app = FastAPI()
    app.include_router(branding.router, prefix="/api/branding")
    app.include_router(lab_check.router, prefix="/api/v1/lab/check")
    if user:
        from nomad.console.app.services import access
        app.dependency_overrides[access.require_user] = lambda: user
    return TestClient(app)


def test_the_defaults_name_no_institution(monkeypatch):
    got = _client(monkeypatch, {}).get("/api/branding").json()
    assert got["words"] == {"username": "username", "staff": "Research Computing staff"}


def test_the_support_team_names_the_staff(monkeypatch):
    got = _client(monkeypatch, {"support": {"team": "HPC"}}).get("/api/branding").json()
    assert got["words"]["staff"] == "HPC staff"


def test_a_sites_own_words(monkeypatch):
    config = {"support": {"team": "HPC"},
              "console": {"branding": {"username_word": "NetID", "staff": " the  HPC\nteam ",
                                       "institution": "Example University"}}}
    c = _client(monkeypatch, config)
    assert c.get("/api/branding").json()["words"] == {"username": "NetID", "staff": "the HPC team"}
    assert branding.words() == {"username": "NetID", "staff": "the HPC team"}
    # too long, or not words: cut, or the default
    monkeypatch.setattr(branding, "_nomad_config", lambda: {"console": {"branding": {
        "username_word": ["NetID"], "staff": "x" * 300}}})
    w = branding.words()
    assert w["username"] == "username" and len(w["staff"]) == branding.MAX_WORD


def test_the_consoles_messages_say_them(monkeypatch):
    viewer = {"sub": "kim", "username": "kim", "role": "viewer"}
    c = _client(monkeypatch, {"console": {"branding": {"staff": "the HPC team"}}}, user=viewer)
    r = c.get("/api/v1/lab/check/todo")
    assert r.status_code == 403 and r.json()["detail"] == "For the HPC team."
