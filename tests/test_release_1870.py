# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""1.87.0: a hub's /demo, offered by one quiet line on the sign-in page.

Each visitor from campus gets a demo of their own (`nomad demo-visit`, run
as an account that holds nothing else), passed through /demo on the hub's
own address; and a demo never reaches past its made-up world
(core/demo_guard.py).
"""
from __future__ import annotations

import asyncio
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from click.testing import CliRunner

from nomad import demo_visit as V
from nomad.console import demo_visits as D
from nomad.console.app.core.demo_guard import NOT_IN_DEMO, refused

CAMPUS = "192.0.2.0/24"            # documentation ranges: no real campus
OUTSIDE = "198.51.100.7"


# ── What a demo refuses ──────────────────────────────────────────────

@pytest.mark.parametrize("method,path,no", [
    ("POST", "/api/actions/run", True),
    ("POST", "/api/actions/runs/abc/cancel", True),
    ("GET", "/api/actions/files/x", True),
    ("GET", "/api/files/ls", True),
    ("POST", "/api/files/copy", True),
    ("GET", "/api/submit/status", True),
    ("POST", "/api/clusters", True),
    ("DELETE", "/api/clusters/demo-cluster", True),
    ("POST", "/api/condos/apply", True),
    ("POST", "/api/issue/support", True),
    ("POST", "/api/ml/train", True),
    ("GET", "/api/admin/shell/sessions", True),
    ("POST", "/api/x/../files/ls", True),          # however the path is spelled
    ("POST", "//api//actions/run", True),
    ("post", "/api/actions/run/", True),
    ("GET", "/api/files/config", False),           # what the demo's pages draw themselves with
    ("GET", "/api/submit/clusters", False),
    ("GET", "/api/submit/templates", False),
    ("GET", "/api/clusters", False),
    ("GET", "/api/actions/runs", False),
    ("POST", "/api/accounts/request", False),      # the stories: asking for an account, approving it
    ("GET", "/api/filesystem", False),             # only the prefix's own path and below
    ("GET", "/api/home", False),
])
def test_what_a_demo_refuses(method, path, no):
    assert refused(method, path) is no


def test_a_demo_console_refuses_them_before_any_route(monkeypatch):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from nomad.console.app.core.config import settings
    from nomad.console.app.main import app
    c = TestClient(app, base_url="http://127.0.0.1:8800")
    assert c.post("/api/actions/run", json={}).json().get("detail") != NOT_IN_DEMO
    monkeypatch.setattr(settings, "DEMO", True)
    r = c.post("/api/actions/run", json={})
    assert r.status_code == 403 and r.json()["detail"] == NOT_IN_DEMO
    assert c.get("/api/files/ls?path=/").status_code == 403
    assert c.get("/api/health").status_code == 200
    from starlette.websockets import WebSocketDisconnect
    with pytest.raises(WebSocketDisconnect) as e:            # the Shell: refused at the handshake
        with c.websocket_connect("/api/admin/shell/ws", headers={"Origin": "http://127.0.0.1:8800"}):
            pass
    assert e.value.code == 1008


def test_the_console_asks_whether_to_offer_the_demo():
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from nomad.console.app.main import app
    c = TestClient(app, base_url="http://127.0.0.1:8800", follow_redirects=False)
    r = c.get("/api/auth/demo-offer")
    assert r.status_code == 200 and set(r.json()) == {"offer", "url"} and r.json()["url"] == "/demo/"
    assert c.get("/demo").headers["location"] == "/demo/"


# ── [console.demo] ───────────────────────────────────────────────────

def test_its_settings():
    s = D.settings_from({"console": {"demo": {"enabled": True, "campus": [CAMPUS, "10.1.2.3"], "visitors": 3}}})
    assert s.enabled and s.unit == "nomad-demo-visit" and (s.visitors, s.minutes, s.idle) == (3, 60, 20)
    assert [str(n) for n in s.campus] == [CAMPUS, "10.1.2.3/32"] and not s.problems
    off = D.settings_from({})
    assert not off.enabled and off.campus == []
    odd = D.settings_from({"console": {"demo": {"enabled": "yes", "visitors": 0, "minutes": True,
                                                "campus": ["campus"], "idle": 500}}})
    assert not odd.enabled and (odd.visitors, odd.minutes, odd.idle) == (6, 60, 20)
    assert len(odd.problems) == 4
    bad = D.settings_from({"console": {"demo": {"enabled": True, "unit": "x; rm"}}})
    assert not bad.enabled and bad.problems
    assert D.settings_from({"console": {"demo": {"enabled": True, "unit": ""}}}).unit == ""


def test_from_campus_only():
    s = D.settings_from({"console": {"demo": {"enabled": True, "campus": [CAMPUS]}}})
    assert D.on_campus("192.0.2.40", s) and D.on_campus("10.9.8.7", s) and D.on_campus("127.0.0.1", s)
    assert not D.on_campus(OUTSIDE, s) and not D.on_campus("", s) and not D.on_campus("testclient", s)
    assert not D.on_campus("2001:db8::1", s) and D.on_campus("::1", s)


def test_each_visit_is_a_unit_of_its_own():
    s = D.Settings(enabled=True, minutes=30, idle=10)
    assert D.command(s, 8901) == ["systemctl", "--no-ask-password", "start", "nomad-demo-visit@8901-30-10.service"]
    here = D.command(D.Settings(unit="", minutes=30, idle=10), 8901)
    assert here[0] != "systemctl" and here[-7:] == ["demo-visit", "--port", "8901", "--minutes", "30", "--idle", "10"]
    assert V.parse_instance(D.instance(s, 8901)) == (8901, 30, 10)
    assert "Making your demo" in D.making(s) and "30 minutes" in D.making(s)
    assert "an hour" in D.making(D.Settings()) and "2 hours" in D.making(D.Settings(minutes=120))


def test_its_unit_and_the_one_rule_that_lets_the_console_start_it():
    import re
    unit = D.unit_file("/opt/nomad/venv/bin/nomad")
    assert "User=nomad-demo\n" in unit and "ExecStart=/opt/nomad/venv/bin/nomad demo-visit --instance %i\n" in unit
    for line in ("IPAddressDeny=any", "IPAddressAllow=localhost", "NoNewPrivileges=yes", "ProtectSystem=strict",
                 "ReadWritePaths=/var/lib/nomad-demo", "ProtectHome=yes", "PrivateTmp=yes"):
        assert line + "\n" in unit
    assert "ProtectHome" not in D.unit_file("/x/nomad", "guest", home="/home/guest")   # its home would vanish
    rule = D.polkit_rule("nomad")
    assert 'subject.user == "nomad"' in rule and 'action.lookup("verb") == "start"' in rule
    js = re.search(r"/\^(.*)\$/\.test", rule).group(1)
    for s in (D.Settings(), D.Settings(minutes=5, idle=2), D.Settings(minutes=480, idle=120)):
        for port in (D.PORTS[0], D.PORTS[1], 65535, 1024):
            assert re.fullmatch(js, D.unit_name(s, port))
    for other in ("nomad-console.service", "nomad-demo-visit@8900-60-20.service.d", "nomad-demo-visit@../x.service",
                  "nomad-demo-visit@8900.service", "xnomad-demo-visit@8900-60-20.service"):
        assert not re.fullmatch(js, other)


def test_its_instance_is_checked():
    assert V.parse_instance("8900-60-20") == (8900, 60, 20)
    for bad in ("8900", "8900-60", "80-60-20", "8900-1-20", "8900-60-500", "8900--60-20", "a-b-c", "", "8900-60-20-1"):
        with pytest.raises(ValueError):
            V.parse_instance(bad)


def test_a_unit_runs_while_systemd_says_so():
    said, clock = {"code": 0}, {"t": 0.0}
    asked = []

    def run(argv, **kw):
        asked.append(argv)
        return type("R", (), {"returncode": said["code"]})()
    u = D.UnitRun("nomad-demo-visit@8900-60-20.service", run=run, now=lambda: clock["t"])
    assert u.poll() is None and asked == []                  # not asked again within a few seconds
    clock["t"] = 6
    assert u.poll() is None and asked[-1] == ["systemctl", "is-active", "--quiet", "nomad-demo-visit@8900-60-20.service"]
    said["code"] = 3
    clock["t"] = 8
    assert u.poll() is None and len(asked) == 1
    clock["t"] = 12
    assert u.poll() == 3 and u.poll() == 3 and len(asked) == 2


class Proc:
    def __init__(self, argv, **kw):
        self.argv, self.kw, self.code = argv, kw, None

    def poll(self):
        return self.code


def _visits(tmp_path, monkeypatch, free=lambda p: True, run=None):
    monkeypatch.setenv("HOME", str(tmp_path))
    made = []

    def popen(argv, **kw):
        made.append(Proc(argv, **kw))
        return made[-1]
    return D.Visits(popen=popen, free=free, run=run), made


def test_as_many_visitors_as_it_says(tmp_path, monkeypatch):
    vs, made = _visits(tmp_path, monkeypatch)
    s = D.Settings(enabled=True, unit="", visitors=2)
    a, va = vs.start(s)
    b, vb = vs.start(s)
    assert a != b and va.port == D.PORTS[0] and vb.port == D.PORTS[0] + 1
    assert vs.start(s) == (None, "full")
    assert made[0].kw["cwd"] == "/" and made[0].kw["start_new_session"]
    assert (tmp_path / ".local" / "share" / "nomad" / "demo-visits.log").exists()
    made[0].code = 0                                     # A's demo ended: its place is free
    assert vs.get(a) is None
    c, vc = vs.start(s)
    assert c and vc.port == D.PORTS[0]
    asked = []
    assert vs.end(b, ask=asked.append) and asked == [vb.port]
    assert not vs.end("nobody", ask=asked.append) and asked == [vb.port]


def test_no_port_free_is_full_too(tmp_path, monkeypatch):
    vs, _ = _visits(tmp_path, monkeypatch, free=lambda p: False)
    assert vs.start(D.Settings(enabled=True, unit="")) == (None, "full")


def test_as_units(tmp_path, monkeypatch, caplog):
    ran = []
    answer = {"code": 0}

    def run(argv, **kw):
        ran.append(argv)
        return type("R", (), {"returncode": answer["code"], "stderr": "Access denied", "stdout": ""})()
    vs, made = _visits(tmp_path, monkeypatch, run=run)
    s = D.Settings(enabled=True)
    vid, v = vs.start(s)
    assert vid and ran == [D.command(s, D.PORTS[0])] and made == [] and isinstance(v.proc, D.UnitRun)
    answer["code"] = 1                                    # polkit said no, say
    assert vs.start(s) == (None, "failed") and "Access denied" in caplog.text


# ── /demo, passed on ─────────────────────────────────────────────────

class _Demo(BaseHTTPRequestHandler):
    seen: list = []

    def _answer(self):
        n = int(self.headers.get("Content-Length") or 0)
        _Demo.seen.append({"path": self.path, "method": self.command, "headers": dict(self.headers),
                           "body": self.rfile.read(n).decode()})
        if self.path == "/old":
            self.send_response(302)
            self.send_header("Location", "/home")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        body = json.dumps({"here": self.path}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Set-Cookie", "theirs=1")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = _answer

    def log_message(self, *a):
        pass


@pytest.fixture
def demo_server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Demo)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    _Demo.seen = []
    yield srv.server_address[1]
    srv.shutdown()


def _from(app, addr):
    async def at(scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            scope = dict(scope, client=(addr, 4000))
        await app(scope, receive, send)
    return at


def _hub(tmp_path, monkeypatch, addr="192.0.2.40", enabled=True, ready=lambda port: True, visitors=6):
    pytest.importorskip("fastapi")
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    vs, made = _visits(tmp_path, monkeypatch)
    s = D.settings_from({"console": {"demo": {"enabled": enabled, "unit": "", "campus": [CAMPUS],
                                              "visitors": visitors}}})
    app = FastAPI()
    app.include_router(D.router(visits=vs, settings=lambda: s, ready=ready))
    return TestClient(_from(app, addr), base_url="http://hub.example", follow_redirects=False), vs, made


def test_offered_from_campus_only(tmp_path, monkeypatch):
    on, _, _ = _hub(tmp_path, monkeypatch)
    assert on.get("/api/auth/demo-offer").json()["offer"] is True
    away, _, _ = _hub(tmp_path, monkeypatch, addr=OUTSIDE)
    assert away.get("/api/auth/demo-offer").json()["offer"] is False
    r = away.get("/demo/")
    assert r.status_code == 403 and "from campus" in r.text
    assert away.get("/demo/api/home").status_code == 403
    off, _, _ = _hub(tmp_path, monkeypatch, enabled=False)
    assert off.get("/api/auth/demo-offer").json()["offer"] is False
    assert off.get("/demo/").status_code == 404


def test_a_visit_from_its_start(tmp_path, monkeypatch, demo_server):
    monkeypatch.setattr(D, "PORTS", (demo_server, demo_server))
    up = {"now": False}
    c, vs, made = _hub(tmp_path, monkeypatch, ready=lambda port: up["now"])
    assert c.get("/demo/api/home").status_code == 410       # no demo yet: none to pass on to
    assert c.get("/demo/home").headers["location"] == "/demo/"
    r = c.get("/demo/")
    assert r.status_code == 200 and "Making your demo" in r.text and len(made) == 1
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "path=/demo" in cookie and "samesite=lax" in cookie
    assert made[0].argv[-7:-5] == ["demo-visit", "--port"] and made[0].argv[-5] == str(demo_server)
    assert c.get("/demo/").status_code == 200 and len(made) == 1   # still starting: the same one
    assert c.get("/demo/api/home").status_code == 503
    up["now"] = True
    r = c.get("/demo/api/home?x=1", headers={"X-Remote-User": "someone", "X-Forwarded-For": "192.0.2.9",
                                              "X-Nomad-Proxy-Auth": "s", "Accept": "application/json"})
    assert r.status_code == 200 and r.json() == {"here": "/api/home?x=1"}
    assert "set-cookie" not in r.headers                 # the demo's cookies stay with it
    seen = {k.lower(): v for k, v in _Demo.seen[-1]["headers"].items()}
    assert seen["accept"] == "application/json"
    assert not {"cookie", "x-remote-user", "x-forwarded-for", "x-nomad-proxy-auth"} & set(seen)
    r = c.post("/demo/api/auth/demo", json={"username": "grace"})
    assert r.status_code == 200 and json.loads(_Demo.seen[-1]["body"]) == {"username": "grace"}
    r = c.get("/demo/old")
    assert r.status_code == 302 and r.headers["location"] == "/demo/home"
    asked = []
    monkeypatch.setattr(D, "ask_to_end", lambda port: asked.append(port))
    r = c.post("/demo/_end")
    assert r.json() == {"ended": True} and asked == [demo_server]
    assert 'nomad_demo_visit=""' in r.headers["set-cookie"] or "max-age=0" in r.headers["set-cookie"].lower()


def test_when_the_demo_is_full(tmp_path, monkeypatch):
    c, vs, made = _hub(tmp_path, monkeypatch, visitors=1)
    assert c.get("/demo/").status_code == 200
    c.cookies.clear()                                     # another visitor
    r = c.get("/demo/")
    assert r.status_code == 503 and "full" in r.text and len(made) == 1


# ── nomad demo-visit ─────────────────────────────────────────────────

def test_each_visitor_gets_a_copy_of_one_fresh_template(tmp_path):
    clock = {"t": 1_000_000.0}
    makes = []

    def make(where):
        makes.append(where)
        where.mkdir(parents=True)
        (where / "nomad_demo.db").write_text(f"demo {len(makes)}")
    a = V.copy_of_template(tmp_path, now=lambda: clock["t"], make=make, echo=lambda *_: None)
    b = V.copy_of_template(tmp_path, now=lambda: clock["t"], make=make, echo=lambda *_: None)
    assert len(makes) == 1 and a != b and a.parent == b.parent == tmp_path / "visits"
    assert (a / "nomad_demo.db").read_text() == (b / "nomad_demo.db").read_text() == "demo 1"
    clock["t"] += V.TEMPLATE_AGE + 1                        # older: its machines would look silent
    c = V.copy_of_template(tmp_path, now=lambda: clock["t"], make=make, echo=lambda *_: None)
    assert len(makes) == 2 and (c / "nomad_demo.db").read_text() == "demo 2"
    assert not (tmp_path / "demo-template.new").exists()
    assert (a / "nomad_demo.db").read_text() == "demo 1"    # a visit's copy is its own


def test_copies_left_behind_are_cleared(tmp_path):
    (tmp_path / "visits" / "old").mkdir(parents=True)
    (tmp_path / "visits" / "new").mkdir()
    long_ago = time.time() - 3 * 3600
    os.utime(tmp_path / "visits" / "old", (long_ago, long_ago))
    assert V.clear_old(tmp_path, older=90 * 60) == 1
    assert [p.name for p in (tmp_path / "visits").iterdir()] == ["new"]
    assert V.clear_old(tmp_path / "nowhere", older=60) == 0


def test_when_a_visit_is_over():
    assert not V.over(0, 0, 60, minutes=60, idle=20)
    assert V.over(0, 0, 20 * 60 + 1, minutes=60, idle=20)              # its visitor has gone
    assert not V.over(0, 59 * 60, 60 * 60 - 1, minutes=60, idle=20)
    assert V.over(0, 60 * 60, 60 * 60 + 1, minutes=60, idle=20)        # its hour is up


def test_a_visit_watches_for_its_visitor_and_its_end():
    calls, sent = [], []
    clock = {"t": 5.0}

    async def app(scope, receive, send):
        calls.append(scope["path"])

    async def send(m):
        sent.append(m)

    w = V.Watched(app, now=lambda: clock["t"])
    clock["t"] = 9.0
    asyncio.run(w({"type": "http", "path": "/api/home", "method": "GET"}, None, send))
    assert w.last == 9.0 and calls == ["/api/home"] and not w.ended
    asyncio.run(w({"type": "http", "path": V.END, "method": "GET"}, None, send))
    assert not w.ended and calls[-1] == V.END
    asyncio.run(w({"type": "http", "path": V.END, "method": "POST"}, None, send))
    assert w.ended and calls[-1] == V.END and len(calls) == 2 and sent[0]["status"] == 204


def test_the_command_is_there_but_not_listed(monkeypatch):
    from nomad.cli import cli
    assert "demo-visit" not in CliRunner().invoke(cli, ["--help"]).output
    r = CliRunner().invoke(cli, ["demo-visit", "--help"])
    assert r.exit_code == 0 and "--port" in r.output and "--instance" in r.output
    assert CliRunner().invoke(cli, ["demo-visit"]).exit_code != 0          # its port is required
    assert CliRunner().invoke(cli, ["demo-visit", "--port", "80"]).exit_code != 0
    assert CliRunner().invoke(cli, ["demo-visit", "--instance", "8900-60-999"]).exit_code != 0
    seen = []
    monkeypatch.setattr(V, "visit", lambda port, **k: seen.append((port, k["minutes"], k["idle"])) or 0)
    assert CliRunner().invoke(cli, ["demo-visit", "--instance", "8902-30-10"]).exit_code == 0
    assert seen == [(8902, 30, 10)]


def test_nomad_console_demo_files():
    from nomad.cli import cli
    r = CliRunner().invoke(cli, ["console", "demo-files", "--console-account", "nomad"])
    assert r.exit_code == 0 and "useradd --system" in r.output and "50-nomad-demo.rules" in r.output
    assert "nomad-demo-visit@.service" in r.output and 'subject.user == "nomad"' in r.output
    r = CliRunner().invoke(cli, ["console", "demo-files", "--console-account", "nomad", "--print", "polkit"])
    assert r.output.startswith("// NØMAÐ") and "useradd" not in r.output
    r = CliRunner().invoke(cli, ["console", "demo-files", "--print", "unit", "--account", "guest"])
    assert r.output.startswith("# NØMAÐ") and "User=guest\n" in r.output
    assert CliRunner().invoke(cli, ["console", "demo-files", "--account", "a b"]).exit_code != 0


def test_a_visit_never_reads_the_hubs_settings(tmp_path, monkeypatch):
    from nomad.cli import cli
    hubs = tmp_path / "nomad.toml"
    hubs.write_text("[console\nthis isn't toml")
    monkeypatch.setenv("NOMAD_CONFIG", str(hubs))
    seen = []
    monkeypatch.setattr(V, "visit", lambda port, **k: seen.append((port, k["minutes"], k["idle"])) or 0)
    r = CliRunner().invoke(cli, ["demo-visit", "--port", "8901", "--idle", "5"])
    assert r.exit_code == 0 and seen == [(8901, 60, 5)]
    assert "nomad.toml" not in r.output


# ── The demo's jobs: no two start at the same second ─────────────────

@pytest.mark.parametrize("at", ["2026-12-17T16:08", "2026-12-17T11:00", "2026-12-17T15:00"])
def test_no_two_demo_jobs_start_together(tmp_path, monkeypatch, at):
    # Built at these times (days=10, seed=5), two jobs started at the same second and hit
    # the same time limit together, before 1.87.0: both waited for the same room on one node
    # (16:08, 11:00), or each found room at that second on a node of its own (15:00).
    import sqlite3
    from datetime import datetime

    import nomad.demo as DM
    import nomad.demo_cast as C
    import nomad.demo_schedule as SCH
    import nomad.demo_world as DW

    class Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            t = datetime.fromisoformat(at)
            return t if tz is None else t.replace(tzinfo=tz)
    for m in (DM, C, SCH, DW):
        monkeypatch.setattr(m, "datetime", Frozen)
    made = DM.make_console_demo(tmp_path / "demo", days=10, seed=5)
    c = sqlite3.connect(made["db"])
    starts = [r[0] for r in c.execute("SELECT start_time FROM jobs WHERE start_time IS NOT NULL "
                                      "AND state NOT IN ('RUNNING', 'PENDING')")]
    assert starts and len(set(starts)) == len(starts)
    rows = c.execute("SELECT start_time, end_time FROM jobs WHERE state = 'TIMEOUT'").fetchall()
    assert rows and len(set(rows)) == len(rows)
