"""Fix 122: Submit a job open to staff only, unless nomad.toml opens it.

    python -m pytest -q tests/console/test_console_fix122.py

[console] submit in nomad.toml: "staff" (the default) or "everyone". With
"staff", a student is told so where Submit a job opens and is refused when
sending, while staff (and View as, as before) are unchanged; /api/submit/open
tells the menu. Built on fix 75's stand-ins (test_console_fix75.world).
"""
import pytest

import test_console_fix75 as T
from nomad.console.app.api.routes import submit

world = T.world


@pytest.fixture
def toml(monkeypatch):
    cfg = {}
    import nomad.config
    monkeypatch.setattr(nomad.config, "load_config", lambda *a, **k: cfg)
    return cfg


def test_the_default_is_staff(world, toml):
    client, who, calls, _, _ = world
    assert submit.submit_open() == "staff"
    assert client.get("/api/submit/open").json() == {"open": "staff", "me": False}
    d = client.get("/api/submit/clusters").json()
    assert d["may"] is False and "open to staff" in d["why"]
    r = client.post("/api/submit/ask", json={"site": "hpc1", "op": "submit", "script": "/home/amy/a.sh",
                                             "sha256": T.H})
    assert r.status_code in (400, 403) and not calls
    # staff, signed in with the campus sign-in, as before
    who["v"] = {"username": "sam", "role": "operator", "via": "directory"}
    assert client.get("/api/submit/open").json() == {"open": "staff", "me": True}
    assert client.get("/api/submit/clusters").json()["may"] is True


def test_everyone_opens_it(world, toml):
    client, who, _, _, _ = world
    toml["console"] = {"submit": "Everyone "}
    assert client.get("/api/submit/open").json() == {"open": "everyone", "me": True}
    assert client.get("/api/submit/clusters").json()["may"] is True


def test_anything_else_is_the_default(world, toml):
    for bad in ("all", "", 1, ["everyone"], None):
        toml["console"] = {"submit": bad}
        assert submit.submit_open() == "staff"
    toml["console"] = "submit = everyone"
    assert submit.submit_open() == "staff"


def test_an_unreadable_nomad_toml_is_the_default(world, monkeypatch):
    import nomad.config

    def broken(*a, **k):
        raise ValueError("bad toml")
    monkeypatch.setattr(nomad.config, "load_config", broken)
    assert submit.submit_open() == "staff"
