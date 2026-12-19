# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""1.87.2: the setup's walk-through in a hub's visitor demo, and the sign-in
page's line to the demo.

A visitor's demo runs with /home hidden (its unit's ProtectHome=yes), where
looking for a file raises PermissionError instead of answering "not there".
The walk-through's made-up nomad.toml is under /home/grace: 1.87.0 looked
for it on its first screen and on its review, and answered HTTP 500 there.
"""
from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PAGES = ROOT / "console" / "frontend" / "src"
# What the walk-through's review sends, clicked through on the demo's made-up lab.
PREVIEW = {"answers": {"name": "Grace Lab", "pi": "grace", "group": "grace$", "members": [],
                       "machines": ["chem-ws04", "grace-gpu01"], "ssh_user": "grace", "nas": ["nas-02"],
                       "nas_kinds": {"nas-02": ["zfs", []]}, "attached": ["/scratch"],
                       "condo_host": "grace@login.partner.example", "condo_account": "grace_lab",
                       "condo_partition": "grace-condo", "usernames": [], "email": "", "mail_host": "",
                       "mail_port": 25, "mail_starttls": "off", "mail_from": ""}}


@pytest.fixture
def home_hidden(monkeypatch):
    """/home/grace as a visitor's demo sees it: looking there raises. Both
    os.stat and Path.stat: Python 3.10's pathlib holds its own os.stat, from
    before any test, and looks through that (1.87.3)."""
    real_stat, real_path_stat = os.stat, Path.stat

    def hidden(path):
        if str(path).startswith("/home/grace"):
            raise PermissionError(13, "Permission denied", str(path))

    def stat(path, *a, **k):
        hidden(path)
        return real_stat(path, *a, **k)

    def path_stat(self, *a, **k):
        hidden(self)
        return real_path_stat(self, *a, **k)
    monkeypatch.setattr(os, "stat", stat)
    monkeypatch.setattr(Path, "stat", path_stat)


def _walk_through():
    pytest.importorskip("fastapi")
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from nomad.setup import tryout as T
    app = FastAPI()
    T.add_to(app)
    key = T.link().split("#", 1)[1]
    return TestClient(app), {"X-Nomad-Setup": key, "X-Nomad-Session": "1"}


def test_the_stand_in_hides_home_as_the_unit_does(home_hidden):
    with pytest.raises(PermissionError):
        Path("/home/grace/.config/nomad/nomad.toml").exists()


def test_its_first_screen_and_its_review_with_home_hidden(home_hidden):
    c, head = _walk_through()
    r = c.get("/api/setup/hello", headers=head)
    assert r.status_code == 200 and r.json()["demo"] is True and r.json()["exists"] is False
    c.post("/api/setup/look", headers=head)                    # a look around first, as the page does
    for _ in range(100):
        if c.get("/api/setup/look", headers=head).json()["state"] in ("done", "failed"):
            break
        time.sleep(0.1)
    assert c.get("/api/setup/look", headers=head).json()["state"] == "done"
    r = c.post("/api/setup/preview", headers=head, json=PREVIEW)
    assert r.status_code == 200, r.text
    assert "[console" in r.json()["text"] and r.json()["pi"] == "grace"


def test_the_lab_text_reads_no_file(tmp_path):
    from nomad.config.edit import TomlEdit
    from nomad.pi_lab import Lab, config_text
    there = tmp_path / "nomad.toml"
    there.write_text("[general]\nsomething_of_theirs = 1\n")
    e = TomlEdit.blank(there)
    assert e.raw is None and e.text == "" and e.path == there
    lab = Lab(name="Grace Lab", pi="grace", group="grace$", people=["alice"], machines=["ws04"])
    text, _ = config_text(lab, tmp_path / "data", there, "ws03")
    assert "something_of_theirs" not in text and "Grace Lab" in text   # made whole, as before


def test_the_walk_through_s_links_stay_in_the_demo():
    page = (PAGES / "pages" / "SetupPage.jsx").read_text()
    assert 'href="/login"' not in page and page.count("here('/login')") == 3
    timeline = (PAGES / "pages" / "NodeTimelinePage.jsx").read_text()
    assert "${here('/nodes/timeline')}" in timeline
    invites = (PAGES / "components" / "Invites.jsx").read_text()
    assert "inviteLink(window.location.origin + BASE, d.token)" in invites


def test_the_sign_in_page_s_demo_line_shows_its_link():
    page = (PAGES / "pages" / "LoginPage.jsx").read_text()
    line = page[page.index("Curious?"):page.index("with made-up people.")]
    assert "text-brand-400" in line and " underline " in line          # the Console's link colour, underlined
    assert "text-muted-foreground/70" not in page[page.index("Curious?") - 200:page.index("Curious?")]
