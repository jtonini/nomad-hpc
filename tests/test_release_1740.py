# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""nomad 1.74.0: the setup's walk-through in the demo (nomad.setup.tryout):
`nomad init --web`'s pages on the demo's made-up machines, writing nothing;
and the setup app's routes, shared with it (nomad.setup.web.add_routes)."""
from __future__ import annotations

import time

import pytest

from nomad.setup import look as LK
from nomad.setup import tryout as T
from nomad.setup import web as W


def test_what_the_walk_through_finds_starts_the_pages_as_a_real_look_would():
    f = T.found()
    d = LK.wizard_defaults(f)
    assert d["machines"] == ["chem-ws04"] and d["nas"] == ["nas-02"]
    assert d["nas_kinds"] == {"nas-02": ("zfs", [])}
    assert (d["condo_host"], d["condo_account"], d["condo_partition"]) == \
        (f"grace@{T.CONDO}", "grace_lab", "grace-condo")
    assert f.matches == [("alice", T.CONDO, "as2918", "Alice Moreau")]     # one student, two usernames
    states = {m.name: m.state for m in f.machines}
    assert states["grace-gpu01"] == "needs_key" and states["old-ws1"] == "no_answer"
    assert T.probe(LK.Machine("grace-gpu01")).state == "signs_in"         # Try again, after the fix
    assert T.probe(LK.Machine("elsewhere")).state == "no_answer"


@pytest.fixture()
def client(monkeypatch):
    pytest.importorskip("fastapi")
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    monkeypatch.setattr(T, "_session", None)
    monkeypatch.setattr(T.time, "sleep", lambda s: None)
    app = FastAPI()
    T.add_to(app)
    c = TestClient(app)
    c.headers[W.HEADER] = T.link().split("#", 1)[1]
    return c


def _looked(c):
    assert c.post("/api/setup/look").status_code == 200
    for _ in range(100):
        got = c.get("/api/setup/look").json()
        if got["state"] == "done":
            return got
        time.sleep(0.05)
    raise AssertionError(got)


def _answers(look):
    d = look["defaults"]
    return {"name": d["lab_name"], "group": "grace$", "machines": d["machines"], "nas": d["nas"],
            "nas_kinds": d["nas_kinds"], "condo_host": d["condo_host"], "condo_account": d["condo_account"],
            "condo_partition": d["condo_partition"], "usernames": [list(look["matches"][0][:3])],
            "email": "grace@demo.example", "mail_host": "localhost"}


def test_only_the_demos_sign_in_page_opens_it(client):
    from fastapi.testclient import TestClient
    bare = TestClient(client.app)
    assert bare.get("/api/setup/hello").status_code == 403
    hello = client.get("/api/setup/hello").json()
    assert hello["demo"] and (hello["user"], hello["host"]) == (T.ME, T.HERE) and not hello["exists"]


def test_it_walks_through_and_writes_nothing(client, tmp_path):
    look = _looked(client)
    assert {m["name"] for m in look["machines"]} >= {"chem-ws04", "nas-02", T.CONDO, "grace-mbp"}
    lines = client.post("/api/setup/condo-check", json={"host": f"grace@{T.CONDO}", "account": "grace_lab",
                                                         "partition": "grace-condo"}).json()["lines"]
    assert any("grace-condo: 2 nodes" in x for x in lines)
    assert client.post("/api/setup/condo-check", json={"host": "grace@elsewhere.example"}).status_code == 400
    sent = client.post("/api/setup/test-mail", json={"to": "grace@demo.example", "host": "localhost"}).json()
    assert sent == {"sent": False, "why": "this is the demo, which sends no email"}
    preview = client.post("/api/setup/preview", json={"answers": _answers(look)}).json()
    assert "[general]" in preview["text"] and preview["people"] == ["alice", "charlie", "eve"]
    for _ in range(2):                                        # and again: a walk-through keeps nothing
        done = client.post("/api/setup/write", json={"answers": _answers(look)}).json()
        assert done["demo"] and done["text"] == preview["text"]
        assert done["usernames"] == ['alice = { login.partner.example = "as2918" }']
        assert done["condo_check"].endswith("--account grace_lab --partition grace-condo")
    assert not T.HOME.exists() or not (T.HOME / ".config" / "nomad" / "nomad.toml").exists()
    assert client.get("/api/setup/hello").json()["written"] is None


def test_a_console_that_isnt_a_demo_has_no_walk_through():
    pytest.importorskip("fastapi")
    from nomad.console.app.core.config import settings
    from nomad.console.app.main import app
    assert not settings.DEMO
    assert not [p for p in app.openapi().get("paths", {}) if p.startswith("/api/setup")]


def test_the_setup_app_itself_still_asks_for_its_key_and_says_it_isnt_the_demo(tmp_path):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    s = W.Session(tmp_path / "nomad.toml", tmp_path / "data", 8099)
    app = W.make_app(s, web=tmp_path, find=lambda progress=None, **k: T.found())
    c = TestClient(app, base_url="http://localhost:8099")
    assert c.get("/api/setup/hello").status_code == 403                       # no key
    c.headers[W.HEADER] = s.key
    assert c.get("/api/setup/hello").json()["demo"] is False
    assert _looked(c)["defaults"]["machines"] == ["chem-ws04"]
    assert c.get("/api/elsewhere").status_code == 404
