# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""nomad 1.72.0: my own lab's setup in the browser (nomad init --web), and
what the look around learned from two real machines (a plain Linux file
server; machines past the limit; an account that answers nothing). Every
machine, person and answer here is made up."""
from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

import pytest
from click.testing import CliRunner

from nomad.setup import look as LK

ROOT = Path(__file__).resolve().parents[1]

WORKSTATION = "look=1\nkernel=Linux\nhost=labws2\ncores=32\nmem_kb=131072000\ngpus=1\n"
SYNOLOGY = "look=1\nkernel=Linux\nhost=nas1\nnas=synology\ncores=4\nmem_kb=8000000\nvolume=/volume1 15032385536\n"
FILESERVER = "look=1\nkernel=Linux\nhost=stor1\ncores=52\nmem_kb=196000000\nexport=/export/home\nexport=/export/scratch\n"
LOGIN = ("look=1\nkernel=Linux\nhost=login1\nslurm_ClusterName=orion\npartition=smith 2 (null)\n"
         "assoc=smithlab|smith\naccount_size=smithlab 3\ncoord_of=smithlab\n"
         "member=smithlab|jd123|Jane Doe\nmember=smithlab|psmith|Pat Smith\n")


# ── What the look learned on real machines ───────────────────────────

def test_a_plain_linux_file_server_is_storage():
    m = LK.machine_from("stor1", LK.parse_probe(FILESERVER))
    assert (m.kind, m.storage, m.exports) == ("storage", "nfs", ["/export/home", "/export/scratch"])
    assert LK.nas_kind(m) == ("nfs", ["/export/home", "/export/scratch"])
    assert "a Linux file server (NFS)" in LK.describe(m) and "/export/home" in LK.describe(m)
    assert "2 exports" in LK.describe(m, counts=True) and "/export" not in LK.describe(m, counts=True)
    # its exports unreadable, but it is the server behind this machine's network drives
    bare = "look=1\nkernel=Linux\nhost=stor2\ncores=52\n"
    assert LK.machine_from("stor2", LK.parse_probe(bare), ["network drive"]).kind == "storage"
    assert LK.machine_from("stor2", LK.parse_probe(bare), ["known hosts"]).kind == "workstation"
    # a workstation with GPUs that exports a folder is still a workstation
    assert LK.machine_from("ws", LK.parse_probe(WORKSTATION + "export=/data\n")).kind == "workstation"


def test_the_probe_reads_exports(tmp_path):
    assert "/etc/exports" in LK.PROBE and "export=" in LK.PROBE


def test_machines_past_the_limit_are_counted(tmp_path, monkeypatch):
    (tmp_path / ".ssh").mkdir()
    (tmp_path / ".ssh" / "known_hosts").write_text(
        "".join(f"ws{i:03d} ssh-ed25519 AAAA\n" for i in range(LK.MOST_MACHINES + 7)))
    here = LK.Here(user="pat", host="labws1", fqdn="labws1")
    monkeypatch.setattr(LK, "look_here", lambda *a, **k: here)
    tried = []
    monkeypatch.setattr(LK, "probe_machine", lambda m, run=None: tried.append(m.name) or m)
    f = LK.find(home=tmp_path)
    assert len(tried) == LK.MOST_MACHINES and f.left_out == 7
    assert f"7 more this account knows weren't tried: the first {LK.MOST_MACHINES} were" in \
        "\n".join(LK.report(f))


def test_an_account_that_answers_nothing():
    m = LK.Machine("legit", state="not_unix")
    assert "limited to one command" in LK.describe(m)


# ── The setup in the browser ─────────────────────────────────────────

PORT = 8123
BASE = f"http://localhost:{PORT}"


def _found():
    login = LK.machine_from("login1", LK.parse_probe(LOGIN))
    login.user = "psmith"
    return LK.Found(
        here=LK.Here(user="pat", host="labws1", port=PORT, cores=8, memory_gb=16.0,
                     groups=[("smithlab", ["pat", "kim", "jdoe"])],
                     names={"pat": "Pat Smith", "kim": "Kim Song", "jdoe": "Jane Doe"},
                     mail={"host": "localhost", "port": 25, "starttls": "off"},
                     mounts=[LK.Mount("/data", "xfs", "/dev/sdb1", size_gb=7000.0)]),
        machines=[LK.machine_from("labws2", LK.parse_probe(WORKSTATION)),
                  LK.machine_from("nas1", LK.parse_probe(SYNOLOGY)), login,
                  LK.Machine("labws3", state="needs_key")],
        lab_name="Smith Lab",
        matches=[("jdoe", "login1", "jd123", "Jane Doe")])


@pytest.fixture
def setup(tmp_path, monkeypatch):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from nomad.setup import web as W
    web = tmp_path / "web"
    (web / "assets").mkdir(parents=True)
    (web / "index.html").write_text("<html>the pages</html>")
    (web / "assets" / "app.js").write_text("x")
    (web / "icon.svg").write_text("<svg/>")
    monkeypatch.setenv("HOME", str(tmp_path))
    crontab = {"text": ""}

    class Done:
        def __init__(self, code, out=""):
            self.returncode, self.stdout, self.stderr = code, out, ""

    def run(cmd, input=None, **kw):
        if cmd == ["crontab", "-l"]:
            return Done(0, crontab["text"]) if crontab["text"] else Done(1)
        crontab["text"] = input
        return Done(0)
    clock = {"now": 1000.0}
    s = W.Session(tmp_path / ".config" / "nomad" / "nomad.toml", tmp_path / "data", PORT,
                  home=tmp_path / ".nomad", now=lambda: clock["now"])
    stopped = []
    s.stop = lambda: stopped.append(True)

    class NowTimer:                       # the stop, at once
        def __init__(self, _t, fn):
            self.fn = fn

        def start(self):
            self.fn()
    monkeypatch.setattr(W.threading, "Timer", NowTimer)
    tried = []

    def probe(m):
        tried.append(m.name)
        return LK.machine_from(m.name, LK.parse_probe(WORKSTATION)) if m.name == "labws3" \
            else LK.Machine(m.name, state="needs_key")
    sent = []
    app = W.make_app(s, web=web, run=run, find=lambda progress=None: (progress("one"), _found())[1],
                     probe=probe, send=lambda msg, cfg: sent.append((msg["To"], cfg["host"])))
    c = TestClient(app, base_url=BASE)
    c.headers.update({W.HEADER: s.key})
    return {"c": c, "s": s, "W": W, "clock": clock, "stopped": stopped, "crontab": crontab,
            "tried": tried, "sent": sent, "tmp": tmp_path, "TestClient": TestClient, "app": app}


def _looked(c):
    assert c.post("/api/setup/look").status_code == 200
    for _ in range(100):
        got = c.get("/api/setup/look").json()
        if got["state"] == "done":
            return got
        time.sleep(0.02)
    raise AssertionError(got)


def test_who_may_open_the_setup(setup):
    c, s, W = setup["c"], setup["s"], setup["W"]
    page = c.get("/setup")
    assert page.status_code == 200 and "the pages" in page.text
    assert page.headers["cache-control"] == "no-store"
    assert c.get("/", follow_redirects=False).headers["location"] == "/setup"
    assert c.get("/icon.svg").text == "<svg/>"
    assert c.get("/assets/app.js").text == "x"
    assert c.get("/api/setup/hello").json()["user"]
    # another name for the machine (DNS rebinding), no key, a wrong key, another page, too late
    other = setup["TestClient"](setup["app"], base_url="http://evil.example:8123")
    assert other.get("/setup").status_code == 421
    assert other.get("/api/setup/hello", headers={W.HEADER: s.key}).status_code == 421
    assert c.get("/api/setup/hello", headers={W.HEADER: ""}).status_code == 403
    assert c.get("/api/setup/hello", headers={W.HEADER: s.key + "x"}).status_code == 403
    assert c.post("/api/setup/look", headers={"Origin": "http://evil.example"}).status_code == 403
    assert c.get("/api/setup/nothing").status_code == 404
    assert c.get("/api/health").status_code == 404           # the Console's, once it runs
    assert c.get("/api/health", headers={W.HEADER: ""}).status_code == 404   # without the key too
    setup["clock"]["now"] += W.LIFETIME + 1
    r = c.get("/api/setup/hello")
    assert r.status_code == 403 and "expired" in r.json()["detail"]
    assert s.link() == f"http://localhost:{PORT}/setup#{s.key}"


def test_a_lab_set_up_from_the_browser(setup):
    from nomad.config.edit import loads
    c, s = setup["c"], setup["s"]
    got = _looked(c)
    assert got["progress"] == ["one"] and got["lab_name"] == "Smith Lab"
    d = got["defaults"]
    assert d["machines"] == ["labws2"] and d["nas"] == ["nas1"] and d["other"] == ["labws3"]
    assert d["nas_kinds"] == {"nas1": ["synology", ["/volume1"]]}
    assert d["condo_host"] == "psmith@login1" and got["attached"] == ["/data"]
    words = {m["name"]: m["words"] for m in got["machines"]}
    assert "Synology" in words["nas1"] and "ssh-copy-id labws3" in words["labws3"]
    # the PI runs ssh-copy-id, then tries it again
    again = c.post("/api/setup/try", json={"name": "labws3"}).json()
    assert again["state"] == "signs_in" and again["kind"] == "workstation" and setup["tried"] == ["labws3"]
    assert c.post("/api/setup/try", json={"name": "a b; rm"}).status_code == 400

    answers = {"name": "Smith Lab", "pi": "pat", "group": "smithlab", "machines": ["labws2", "labws3"],
               "nas": ["nas1"], "nas_kinds": {"nas1": ["synology", ["/volume1"]]}, "attached": ["/data"],
               "condo_host": "psmith@login1", "condo_account": "smithlab", "condo_partition": "smith",
               "usernames": [["jdoe", "orion", "jd123"]], "email": "pat@example.edu",
               "mail_host": "localhost", "mail_port": 25, "mail_starttls": "off"}
    pre = c.post("/api/setup/preview", json={"answers": answers}).json()
    assert pre["people"] == ["kim", "jdoe"] and "Smith Lab" in pre["text"]
    assert pre["condo_check"] == "nomad lab condo-check psmith@login1 --account smithlab --partition smith"
    assert not s.config_file.exists()                       # nothing written before Write it
    for bad, why in ((dict(answers, name=" "), "needs a name"),
                     (dict(answers, group="staff"), "isn't one of your groups"),
                     (dict(answers, machines=["ok", "x;y"]), "isn't one"),
                     (dict(answers, nas_kinds={"nas1": ["ceph", []]}), "kind"),
                     (dict(answers, email="pat"), "isn't an email address"),
                     (dict(answers, condo_host="login1; rm"), "login node")):
        r = c.post("/api/setup/preview", json={"answers": bad})
        assert r.status_code == 400 and why in r.json()["detail"], (bad, r.json())

    w = c.post("/api/setup/write", json={"answers": answers})
    assert w.status_code == 200, w.text
    done = w.json()
    data = loads(s.config_file.read_text())
    ws = {x["hostname"] for x in data["collectors"]["workstation"]["workstations"]}
    assert {"labws2", "labws3"} <= ws and len(ws) == 3          # and this machine, as it names itself
    assert data["collectors"]["storage"]["storage_devices"] == [
        {"hostname": "nas1", "type": "synology", "paths": ["/volume1"]}]
    assert data["mail"]["starttls"] == "off" and data["alerts"]["email"]["recipients"] == ["pat@example.edu"]
    assert data["console"]["labs"]["leads"] == {"pat": ["smithlab"]}
    assert setup["crontab"]["text"].count("collect --once") == 1
    assert done["cron"]["ok"] and "collect --once" in done["cron"]["line"]
    assert [(x["username"], x["role"]) for x in done["links"]] == [("pat", "admin"), ("kim", "viewer"),
                                                                   ("jdoe", "viewer")]
    assert all(x["link"].startswith(f"http://localhost:{PORT}/welcome#") for x in done["links"])
    assert done["links"][1]["tunnel"].startswith(f"ssh -N -L {PORT}:localhost:{PORT} kim@")
    invites = json.loads((setup["tmp"] / ".nomad" / "invites.json").read_text())
    assert set(invites) == {"pat", "kim", "jdoe"}
    assert done["usernames"] == ['jdoe = { orion = "jd123" }']
    assert done["tunnel"].startswith(f"ssh -N -L {PORT}:localhost:{PORT} pat@")
    assert setup["stopped"] == [True] and s.lab.port == PORT
    # once only
    assert c.post("/api/setup/write", json={"answers": answers}).status_code == 409
    assert c.post("/api/setup/look").status_code == 409
    assert c.get("/api/setup/hello").json()["written"]["config_file"] == str(s.config_file)


def test_a_test_email_and_the_condo_check(setup, monkeypatch):
    c, W = setup["c"], setup["W"]
    r = c.post("/api/setup/test-mail", json={"to": "pat@example.edu", "host": "localhost", "port": 25})
    assert r.json() == {"sent": True} and setup["sent"] == [("pat@example.edu", "localhost")]
    assert c.post("/api/setup/test-mail", json={"to": "pat", "host": "localhost"}).status_code == 400
    for _ in range(W.MOST_MAILS - 1):
        c.post("/api/setup/test-mail", json={"to": "pat@example.edu", "host": "localhost"})
    r = c.post("/api/setup/test-mail", json={"to": "pat@example.edu", "host": "localhost"})
    assert r.status_code == 400 and "most" in r.json()["detail"]

    from nomad.condo import access_check as C
    res = C.Result("login1", True, {"host": "login1", "slurm": "yes", "done": "yes"}, "smithlab", None)
    asked = []
    monkeypatch.setattr(C, "run_check", lambda *a, **k: asked.append((a, k)) or res)
    lines = c.post("/api/setup/condo-check", json={"host": "psmith@login1", "account": "smithlab"}).json()["lines"]
    assert any("login1" in x for x in lines)
    assert asked[0][0] == ("psmith@login1", "smithlab", None) and asked[0][1]["ask"] is None
    monkeypatch.setattr(C, "run_check", lambda *a, **k: (_ for _ in ()).throw(C.CheckError("not a host")))
    assert c.post("/api/setup/condo-check", json={"host": "x;y"}).status_code == 400


def test_a_test_email_that_fails_says_why(tmp_path):
    from nomad.setup import web as W
    s = W.Session(tmp_path / "n.toml", tmp_path, PORT)

    def refuse(msg, cfg):
        import smtplib
        raise smtplib.SMTPRecipientsRefused({"pat@example.edu": (550, b"no")})
    got = W.test_mail(s, {"to": "pat@example.edu", "host": "smtp.example.edu", "port": 587}, send=refuse)
    assert got == {"sent": False, "why": "recipient refused by mail server"}


def test_the_console_takes_the_port(tmp_path, monkeypatch):
    from nomad.console import serve as S
    from nomad.setup import web as W
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(W, "stop_consoles", lambda ports, wait=10.0: 0)      # none running (1.85.0)
    monkeypatch.setattr(S, "install_user_service", lambda *a, **k: True)
    assert W.start_console(tmp_path / "n.toml", PORT, echo=lambda t: None) == "systemd"
    # no lingering: the crontab's @reboot line, and a Console started now on its own
    monkeypatch.setattr(S, "install_user_service", lambda *a, **k: False)
    monkeypatch.setattr(W.shutil, "which", lambda name: "/usr/bin/" + name)
    calls, started = [], []
    crontab = {"text": "*/5 * * * * nomad collect --once\n"}

    def run(cmd, input=None, **kw):
        calls.append(cmd)
        if cmd == ["crontab", "-l"]:
            return subprocess.CompletedProcess(cmd, 0, crontab["text"], "")
        if cmd == ["crontab", "-"]:
            crontab["text"] = input
        return subprocess.CompletedProcess(cmd, 0, "", "")
    unit = tmp_path / ".config" / "systemd" / "user" / S.UNIT
    unit.parent.mkdir(parents=True)
    unit.write_text("[Unit]")
    how = W.start_console(tmp_path / "n.toml", PORT, echo=lambda t: None, run=run,
                          popen=lambda argv, **kw: started.append((argv, kw)))
    assert how == "crontab"
    assert not unit.exists() and unit.with_name(S.UNIT + ".bak").exists()   # no second Console one day
    assert ["systemctl", "--user", "disable", "--now", S.UNIT] in calls
    assert crontab["text"].startswith("*/5 * * * * nomad collect --once\n@reboot ")
    assert "console serve" in crontab["text"] and f"--port {PORT}" in crontab["text"]
    argv, kw = started[0]
    assert argv[-4:] == ["--host", "127.0.0.1", "--port", str(PORT)] and kw["start_new_session"]
    # again: the line isn't added twice
    W.start_console(tmp_path / "n.toml", PORT, echo=lambda t: None, run=run, popen=lambda *a, **k: None)
    assert crontab["text"].count("@reboot") == 1
    # no crontab here at all: started now, and the line to add said
    said = []

    def no_crontab(cmd, input=None, **kw):
        if cmd[0] == "crontab":
            raise FileNotFoundError("crontab")
        return subprocess.CompletedProcess(cmd, 0, "", "")
    assert W.start_console(tmp_path / "n.toml", PORT, echo=said.append, run=no_crontab,
                           popen=lambda *a, **k: None) == "now"
    assert any("@reboot" in x for x in said)


def test_nomad_init_web(tmp_path, monkeypatch):
    from nomad.cli import cli
    from nomad.setup import web as W
    monkeypatch.setenv("HOME", str(tmp_path))
    r = CliRunner().invoke(cli, ["init", "--web", "--system"])
    assert r.exit_code != 0 and "without --system" in r.output
    asked = {}
    monkeypatch.setattr(W, "run", lambda cfg, data, port, echo=None, **kw: asked.update(cfg=cfg, port=port) or 0)
    r = CliRunner().invoke(cli, ["init", "--web", "--web-port", "8123"])
    assert r.exit_code == 0, r.output
    assert asked == {"cfg": tmp_path / ".config" / "nomad" / "nomad.toml", "port": 8123}


def test_without_the_consoles_packages_it_says_what_to_install(tmp_path, monkeypatch):
    from nomad.console import serve as S
    from nomad.setup import web as W
    said = []
    monkeypatch.setattr(S, "missing_packages", lambda: ["fastapi"])
    assert W.run(tmp_path / "n.toml", tmp_path, None, echo=said.append) == 1
    assert any('pip install "nomad-hpc[console]"' in x for x in said)


def test_the_page_is_routed_before_the_console():
    main = (ROOT / "console" / "frontend" / "src" / "main.jsx").read_text()
    # route(): the path under /demo too (1.87.0)
    assert ("pathname === '/setup'" in main or "route() === '/setup'" in main) and "SetupPage" in main
    page = (ROOT / "console" / "frontend" / "src" / "pages" / "SetupPage.jsx").read_text()
    assert "X-Nomad-Setup" in page
    assert "replaceState(null, '', '/setup')" in page or "replaceState(null, '', here('/setup'))" in page
