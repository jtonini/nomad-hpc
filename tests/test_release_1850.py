# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""1.85.0: `nomad init --web` with something there before, and the browser.

A second setup kept the lab's readings only by chance, moved its Console to
another port (and, from the crontab, left the old one running), and replaced a
cluster's or a hub's settings with a lab's. The link had to be copied into a
browser by hand.
"""
from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest
from click.testing import CliRunner

from nomad import pi_lab as P
from nomad.setup import web as W


@pytest.fixture(autouse=True)
def _no_console_running_here(monkeypatch, request):
    """A Console the person running the tests has open is not the tests'."""
    if "found_running" not in request.node.name:
        monkeypatch.setattr(W, "running_consoles", lambda: [])


def _lab(**kw):
    base = {"name": "Smith Lab", "group": "smithlab", "pi": "pat", "members": ["pat", "kim"],
            "people": ["kim"], "machines": ["labws2"], "ssh_user": "pat"}
    base.update(kw)
    return P.Lab(**base)


def _no_crontab(cmd, **kw):
    return subprocess.CompletedProcess(cmd, 1, "", "no crontab for pat")


def _written_lab(tmp_path, roles=(), **lab):
    """A lab's settings, as an earlier setup wrote them, and its database."""
    data = tmp_path / ".local" / "share" / "nomad"
    data.mkdir(parents=True)
    cfg = tmp_path / ".config" / "nomad" / "nomad.toml"
    cfg.parent.mkdir(parents=True)
    text, _said = P.config_text(_lab(**lab), data, cfg, "labws1", roles=roles)
    cfg.write_text(text)
    (data / "smithlab.db").write_bytes(b"x" * 3000)
    return cfg, data


# ── What was there ───────────────────────────────────────────────────

def test_nothing_there_before(tmp_path):
    e = W.earlier(tmp_path / "nomad.toml", tmp_path, home=tmp_path, run=_no_crontab)
    assert e == W.Earlier()
    assert W.earlier_lines(e, tmp_path / "nomad.toml") == []


def test_an_earlier_lab_setup(tmp_path):
    cfg, data = _written_lab(tmp_path, roles=[("kim", "operator")])
    e = W.earlier(cfg, data, home=tmp_path, run=_no_crontab)
    assert e.config == "lab" and e.lab == "Smith Lab" and e.left_out == []
    assert e.written and len(e.written) == 16                 # "2026-12-17 03:30"
    assert ("pat", "admin") in e.roles and ("kim", "operator") in e.roles
    assert e.db == str(data / "smithlab.db") and e.db_bytes == 3000 and e.db_setting == "smithlab.db"
    lines = W.earlier_lines(e, cfg)
    assert lines[0].startswith("Smith Lab's settings from ") and "kept beside them" in lines[0]
    assert any("kim (operator)" in x for x in lines) and not any("pat (admin)" in x for x in lines)
    assert any("smithlab.db, 2.9 KB): kept, and read on" in x for x in lines)
    assert e.machines == ["labws1", "labws2"] and e.nas == [] and e.email == ""
    view = W.earlier_view(e)
    assert view["db"] == "smithlab.db" and view["roles"] == [["kim", "operator"]]
    assert "db_setting" not in view and "db_bytes" not in view


def test_the_page_starts_from_the_earlier_lab(tmp_path):
    cfg, data = _written_lab(tmp_path, nas=["nas1"], nas_kinds={"nas1": ["synology", ["/volume1"]]},
                             email="pat@example.edu", mail_host="localhost", mail_port=25, mail_starttls="off")
    e = W.earlier(cfg, data, home=tmp_path, run=_no_crontab)
    assert e.email == "pat@example.edu" and e.nas == [["nas1", "synology", ["/volume1"]]]
    view = W.earlier_view(e)
    assert view["machines"] == ["labws1", "labws2"] and view["nas"] == [["nas1", "synology", ["/volume1"]]]


def test_a_lab_with_more_added_by_hand_says_what_the_new_one_leaves_out(tmp_path):
    cfg, data = _written_lab(tmp_path)
    cfg.write_text(cfg.read_text() + '\n[usernames]\njdoe = { orion = "jd123" }\n')
    e = W.earlier(cfg, data, home=tmp_path, run=_no_crontab)
    assert e.config == "lab" and e.left_out == ["[usernames]"]
    assert any("[usernames]" in x for x in W.earlier_lines(e, cfg))


@pytest.mark.parametrize("text, why", [
    ('[general]\ncluster_name = "primary"\n\n[clusters.primary]\nname = "primary"\n', "[clusters]"),
    ('[hub]\nsites = ["a"]\n', "[hub]"),
    ('[collectors.slurm]\nenabled = true\n', "Slurm's readings"),
    ('[general\nbroken', "can't be read"),
], ids=["cluster", "hub", "slurm", "unreadable"])
def test_settings_for_more_than_a_lab(tmp_path, text, why):
    cfg = tmp_path / "nomad.toml"
    cfg.write_text(text)
    e = W.earlier(cfg, tmp_path, home=tmp_path, run=_no_crontab)
    assert e.config == "other" and any(why in x for x in e.left_out), e.left_out
    assert e.db == ""                                         # not a lab's: not read on


def test_small_settings_of_ones_own(tmp_path):
    cfg = tmp_path / "nomad.toml"
    cfg.write_text('[collectors.disk]\nenabled = true\n')
    assert W.earlier(cfg, tmp_path, home=tmp_path, run=_no_crontab).config == "plain"


def test_the_accounts_console_and_the_demo(tmp_path):
    from nomad.console import serve as S
    unit = tmp_path / ".config" / "systemd" / "user" / S.UNIT
    unit.parent.mkdir(parents=True)
    unit.write_text(S.user_unit(str(tmp_path / "n.toml"), "127.0.0.1", 8005))
    asked = []
    e = W.earlier(tmp_path / "n.toml", tmp_path, home=tmp_path, run=_no_crontab,
                  answers=lambda p: asked.append(p) or True)
    assert (e.console_port, e.console_how, e.console_up) == (8005, "systemd", True) and asked == [8005]
    unit.unlink()
    line = S.cron_line(str(tmp_path / "n.toml"), "127.0.0.1", 8007)

    def crontab(cmd, **kw):
        return subprocess.CompletedProcess(cmd, 0, f"*/5 * * * * nomad collect --once\n{line}\n", "")
    (tmp_path / "nomad-demo").mkdir()
    (tmp_path / "nomad-demo" / "nomad_demo.db").write_bytes(b"")
    e = W.earlier(tmp_path / "n.toml", tmp_path, home=tmp_path, run=crontab, answers=lambda p: False)
    assert (e.console_port, e.console_how, e.console_up) == (8007, "crontab", False)
    assert e.demo == str(tmp_path / "nomad-demo")
    lines = W.earlier_lines(e, tmp_path / "n.toml")
    assert any("starts again with the new settings, on the same port" in x for x in lines)
    assert any("nomad-demo: apart from this" in x for x in lines)


def test_a_console_started_by_hand_is_found_running(tmp_path, monkeypatch):
    code = "import time; time.sleep(60)"
    p = subprocess.Popen([sys.executable, "-c", code, "-c", "n.toml", "console", "serve", "--port", "59993"])
    try:
        time.sleep(0.3)
        assert 59993 in W.running_consoles()
        monkeypatch.setattr(W, "running_consoles", lambda: [59993])
        assert W.console_of(tmp_path, run=_no_crontab) == (59993, "running")
    finally:
        p.kill()
        p.wait()


def test_nothing_answers_on_a_port_nobody_uses():
    assert not W.console_answers(1, timeout=0.5)


# ── The ports ────────────────────────────────────────────────────────

def test_the_console_keeps_its_port(monkeypatch):
    monkeypatch.setattr(W.LK, "free_port", lambda first=8000, last=8099: 8001)
    free = {8000: True, 8005: True}.get
    # first setup: the first free port, for both
    assert W.choose_ports(None, W.Earlier(), free=lambda p: True) == (8001, 8001)
    # a Console set up before, stopped: the setup on its port, then the Console there again
    assert W.choose_ports(None, W.Earlier(console_port=8005), free=free) == (8005, 8005)
    # running there: the setup beside it, the Console keeps its port
    running = W.Earlier(console_port=8005, console_up=True)
    assert W.choose_ports(None, running, free=lambda p: False) == (8001, 8005)
    # its port taken by something else meanwhile: another one
    assert W.choose_ports(None, W.Earlier(console_port=8005), free=lambda p: False) == (8001, 8001)
    # --web-port: the Console's, and the setup's while it is free
    assert W.choose_ports(8010, running, free=lambda p: True) == (8010, 8010)
    with pytest.raises(W.SetupError, match="in use"):
        W.choose_ports(8010, running, free=lambda p: False)
    assert W.choose_ports(8005, running, free=lambda p: False) == (8001, 8005)


# ── Written again ────────────────────────────────────────────────────

def test_written_again_keeps_the_readings_and_the_roles(tmp_path):
    from nomad.config.edit import loads
    from nomad.console import invites as I
    cfg, data = _written_lab(tmp_path, roles=[("kim", "operator")])
    before = W.earlier(cfg, data, home=tmp_path, run=_no_crontab)
    home = tmp_path / ".nomad"
    home.mkdir()
    (home / "users.json").write_text(json.dumps({"pat": {"password_hash": "x", "role": "admin"}}))
    s = W.Session(cfg, data, 8001, home=home, console_port=8005, before=before)
    lab = W.lab_from({"name": "Smith Lab", "pi": "pat", "members": ["kim", "jdoe"]}, s, "pat", "labws1")
    assert lab.port == 8005 and lab.db == "smithlab.db"
    crontab = {"text": ""}

    def run(cmd, input=None, **kw):
        if cmd == ["crontab", "-l"]:
            return subprocess.CompletedProcess(cmd, 0, crontab["text"], "")
        crontab["text"] = input
        return subprocess.CompletedProcess(cmd, 0, "", "")
    done = W.write(lab, s, "labws1", "pat", run=run)
    got = loads(cfg.read_text())
    assert got["database"]["path"] == "smithlab.db"
    assert got["console"]["roles"]["operator"] == ["kim"] and got["console"]["roles"]["admin"] == ["pat"]
    assert done["backup"] and Path(done["backup"]).is_file()
    # pat signs in as before: no invitation, and not a problem
    assert done["known"] == ["pat"] and done["pi"] == "pat" and done["problems"] == []
    assert [x["username"] for x in done["links"]] == ["kim", "jdoe"]
    assert all(x["link"].startswith("http://localhost:8005/welcome#") for x in done["links"])
    assert done["port"] == 8005 and I.has_password("pat", home=home) and not I.has_password("kim", home=home)


def test_hello_says_what_was_there(tmp_path):
    from fastapi.testclient import TestClient
    cfg, data = _written_lab(tmp_path)
    before = W.earlier(cfg, data, home=tmp_path, run=_no_crontab)
    before.console_port, before.console_up = 8005, True
    s = W.Session(cfg, data, 8123, home=tmp_path / ".nomad", console_port=8005, before=before)
    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text("the pages")
    c = TestClient(W.make_app(s, web=web), base_url="http://localhost:8123")
    h = c.get("/api/setup/hello", headers={W.HEADER: s.key}).json()
    assert h["port"] == 8123 and h["console_port"] == 8005
    assert h["earlier"]["config"] == "lab" and h["earlier"]["db"] == "smithlab.db"
    assert h["earlier"]["console_up"] is True


# ── The Console, again ───────────────────────────────────────────────

def test_the_console_before_starts_again(tmp_path, monkeypatch):
    from nomad.console import serve as S
    monkeypatch.setenv("HOME", str(tmp_path))
    stopped = []
    monkeypatch.setattr(S, "install_user_service", lambda *a, **k: True)
    assert W.start_console(tmp_path / "n.toml", 8005, echo=lambda t: None, stop=stopped.append,
                           was=8005) == "systemd"
    assert stopped == [{8005}]
    # from the crontab, on another port before: its line replaced, the one running stopped
    monkeypatch.setattr(S, "install_user_service", lambda *a, **k: False)
    monkeypatch.setattr(W.shutil, "which", lambda name: None)
    old = S.cron_line(str(tmp_path / "n.toml"), "127.0.0.1", 8003)
    crontab = {"text": f"*/5 * * * * nomad collect --once\n{old}\n"}

    def run(cmd, input=None, **kw):
        if cmd == ["crontab", "-l"]:
            return subprocess.CompletedProcess(cmd, 0, crontab["text"], "")
        crontab["text"] = input
        return subprocess.CompletedProcess(cmd, 0, "", "")
    started = []
    assert W.start_console(tmp_path / "n.toml", 8005, echo=lambda t: None, run=run, stop=stopped.append,
                           popen=lambda argv, **kw: started.append(argv), was=8003) == "crontab"
    assert stopped[-1] == {8005, 8003}
    assert crontab["text"].count("@reboot") == 1 and "--port 8005" in crontab["text"]
    assert "--port 8003" not in crontab["text"] and "collect --once" in crontab["text"]
    assert started[0][-2:] == ["--port", "8005"]


def test_only_this_accounts_console_on_that_port_is_stopped(tmp_path):
    code = "import time; time.sleep(60)"
    mine = subprocess.Popen([sys.executable, "-c", code, "console", "serve", "--port", "59991"])
    other = subprocess.Popen([sys.executable, "-c", code, "console", "serve", "--port", "59992"])
    demo = subprocess.Popen([sys.executable, "-c", code, "demo", "--port", "59991"])
    try:
        time.sleep(0.3)
        assert W.stop_consoles({59991, None}, wait=5) == 1
        assert mine.wait(timeout=5) is not None
        assert other.poll() is None and demo.poll() is None
    finally:
        for p in (mine, other, demo):
            p.kill()
            p.wait()


def test_the_user_service_starts_again_with_its_settings(tmp_path, monkeypatch):
    from nomad.console import serve as S
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(S.shutil, "which", lambda name: "/usr/bin/" + name)
    monkeypatch.setattr(S, "lingering", lambda user=None: True)
    calls = []
    monkeypatch.setattr(S.subprocess, "run",
                        lambda cmd, **kw: calls.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", ""))
    assert S.install_user_service(str(tmp_path / "n.toml"), "127.0.0.1", 8005, echo=lambda t: None)
    assert calls == [["systemctl", "--user", "daemon-reload"], ["systemctl", "--user", "enable", S.UNIT],
                     ["systemctl", "--user", "restart", S.UNIT]]


# ── The browser ──────────────────────────────────────────────────────

def test_where_a_browser_is_in_front_of_the_person():
    assert W.browser_why_not({"SSH_CONNECTION": "1 2 3 4"}, "darwin").endswith("over ssh")
    assert W.browser_why_not({}, "linux", "6.1").startswith("this machine shows no desktop")
    assert W.browser_why_not({"DISPLAY": ":0"}, "linux", "6.1") == ""
    assert "WSL" in W.browser_why_not({"DISPLAY": ":0"}, "linux", "5.15.90.1-microsoft-standard-WSL2")
    assert W.browser_why_not({}, "darwin", "24.1") == ""


def _browser(name, result=True):
    class B:
        def __init__(self):
            self.name, self.opened = name, []

        def open(self, url):
            self.opened.append(url)
            return result
    return B()


def test_the_browser_opens_on_a_file_only_this_account_reads(tmp_path):
    link = "http://localhost:8001/setup#SECRETKEY"
    b = _browser("xdg-open")
    opened, why, folder = W.open_browser(link, tmp_path / "data", env={"DISPLAY": ":0"}, platform="linux",
                                         run=_no_crontab, browser=b, home=tmp_path, release="6.1")
    assert opened and why == "" and folder.parent == tmp_path / "data"
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    page = folder / "open.html"
    assert stat.S_IMODE(page.stat().st_mode) == 0o600
    assert b.opened == [page.as_uri()] and "SECRETKEY" not in b.opened[0]   # the key is in the file only
    assert f'window.location.replace("{link}")' in page.read_text()


def test_the_runtime_folder_and_a_snap_browser(tmp_path, monkeypatch):
    def default(name):
        return lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, name + "\n", "")
    monkeypatch.setattr(W.shutil, "which", lambda name: "/usr/bin/" + name)
    runtime = tmp_path / "run"
    runtime.mkdir()
    linux = {"DISPLAY": ":0", "XDG_RUNTIME_DIR": str(runtime)}
    assert W.opener_folder(tmp_path / "d", env=linux, platform="linux", run=default("google-chrome.desktop"),
                           home=tmp_path) == (runtime, "")
    # Ubuntu's Firefox, a snap, reads its own folder of the home only
    snap = tmp_path / "snap" / "firefox" / "common"
    assert W.opener_folder(tmp_path / "d", env=linux, platform="linux", run=default("firefox_firefox.desktop"),
                           home=tmp_path) == (None, "your browser is a snap that can't open the file")
    snap.mkdir(parents=True)
    assert W.opener_folder(tmp_path / "d", env=linux, platform="linux", run=default("firefox_firefox.desktop"),
                           home=tmp_path) == (snap, "")
    none, why = W.opener_folder(tmp_path / "d", env=linux, platform="linux",
                                run=default("org.mozilla.firefox.desktop"), home=tmp_path)
    assert none is None and "Flatpak" in why
    assert W.opener_folder(tmp_path / "d", env={}, platform="darwin", run=default(""),
                           home=tmp_path) == (tmp_path / "d", "")


def test_no_browser_when_it_would_not_be_seen(tmp_path):
    b = _browser("lynx")
    assert W.open_browser("http://localhost:1/setup#k", tmp_path, env={"DISPLAY": ":0"}, platform="linux",
                          run=_no_crontab, browser=b, home=tmp_path, release="6.1") == \
        (False, "the only browser here works in the terminal", None)
    assert b.opened == []
    shy = _browser("firefox", result=False)
    opened, why, folder = W.open_browser("http://localhost:1/setup#k", tmp_path, env={}, platform="darwin",
                                         run=_no_crontab, browser=shy, home=tmp_path, release="24")
    assert (opened, why, folder) == (False, "the browser didn't start", None)
    assert not list(tmp_path.glob("nomad-setup-*"))          # its file went with it
    assert W.open_browser("x", tmp_path, env={"SSH_TTY": "/dev/pts/1"}, platform="darwin")[:2] == \
        (False, "you are signed in to this machine over ssh")


# ── nomad init --web ─────────────────────────────────────────────────

def test_a_clusters_settings_stop_it_before_it_starts(tmp_path, monkeypatch):
    from nomad.console import serve as S
    monkeypatch.setattr(S, "missing_packages", lambda: [])
    monkeypatch.setattr(S, "web_built", lambda web=None: True)
    cfg = tmp_path / "nomad.toml"
    cfg.write_text('[hub]\nsites = ["a"]\n')
    said = []
    before = W.earlier(cfg, tmp_path, home=tmp_path, run=_no_crontab)
    assert W.run(cfg, tmp_path, None, echo=said.append, before=before) == 1
    text = "\n".join(said)
    assert "sets up more than a lab: [hub]" in text and "nothing was changed" in text
    assert "nomad init --web --force" in text
    assert cfg.read_text() == '[hub]\nsites = ["a"]\n'


def test_nomad_init_web_options(tmp_path, monkeypatch):
    from nomad.cli import cli
    monkeypatch.setenv("HOME", str(tmp_path))
    asked = {}
    monkeypatch.setattr(W, "run", lambda cfg, data, port, echo=None, force=False, browser=True:
                        asked.update(port=port, force=force, browser=browser) or 0)
    r = CliRunner().invoke(cli, ["init", "--web", "--no-browser", "--force"])
    assert r.exit_code == 0, r.output
    assert asked == {"port": None, "force": True, "browser": False}
    r = CliRunner().invoke(cli, ["init", "--web"])
    assert asked == {"port": None, "force": False, "browser": True}


def test_the_page_says_it():
    root = Path(__file__).resolve().parents[1]
    page = (root / "console" / "frontend" / "src" / "pages" / "SetupPage.jsx").read_text()
    assert "Already here" in page and "earlierLines(hello.earlier" in page
    assert "consoleAt(window.location.origin, written.port)" in page and "mode: 'no-cors'" in page
    assert "Sign in, with your password" in page
    assert os.path.exists(root / "console" / "frontend" / "src" / "lib" / "setup.js")
