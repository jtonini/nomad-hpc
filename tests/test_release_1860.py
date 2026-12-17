# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""1.86.0: the demo and the Console on Windows, and NØMAÐ's app and icon.

On Windows the demo stopped while making its database (the collectors load
Unix's account and file-lock modules at the top), and the Console didn't
start (Admin > Shell's terminal modules). The app (nomad app, nomad-app from
the icon) is a start page: the demo, the setup of one's own lab, the Console.
"""
from __future__ import annotations

import json
import os
import plistlib
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest
from click.testing import CliRunner

from nomad import app as A
from nomad.app import shortcut as SC

ROOT = Path(__file__).resolve().parents[1]

# What Windows lacks, taken away from every Python started with this on its path
# (the demo's own children too: 1.86.1): Unix's account, group, file-lock and
# terminal modules, and the calls for a process's user and session. Windows
# sets USERNAME, which Python names the account by.
WINDOWS_SITE = textwrap.dedent('''
    import os, sys
    for m in ("pwd", "grp", "fcntl", "termios", "pty", "tty"):
        sys.modules[m] = None
    for f in ("getuid", "geteuid", "getgid", "getegid", "getgroups", "getpgid", "setsid", "killpg", "getloadavg"):
        if hasattr(os, f):
            delattr(os, f)
    os.environ.setdefault("USERNAME", "winuser")
''')

PAGES = textwrap.dedent('''
    import json, os, sys
    from pathlib import Path
    where = Path(sys.argv[1])
    from nomad.demo import console_demo_env
    os.environ.update(console_demo_env(where))
    from fastapi.testclient import TestClient
    from nomad.console.app.main import app
    from nomad.console.app.services import shell
    c = TestClient(app, base_url="http://127.0.0.1:8800")
    out = {"health": c.get("/api/health").json().get("service"), "shell": shell.available()}
    tok = c.post("/api/auth/demo", json={"username": "grace"}).json()["token"]
    for path in ("/api/home", "/api/v1/lab/check", "/api/storage/me", "/api/diagnostics/workstation"):
        out[path] = c.get(path, headers={"Authorization": "Bearer " + tok}).status_code
    print(json.dumps(out))
''')


def _windows_like(tmp_path) -> dict:
    site = tmp_path / "site"
    site.mkdir()
    (site / "sitecustomize.py").write_text(WINDOWS_SITE)
    return {**os.environ, "HOME": str(tmp_path / "home"), "PYTHONIOENCODING": "utf-8",
            "PYTHONPATH": os.pathsep.join([str(site), str(ROOT), os.environ.get("PYTHONPATH", "")])}


def test_the_demo_and_the_console_without_what_windows_lacks(tmp_path):
    env, where = _windows_like(tmp_path), tmp_path / "demo"
    r = subprocess.run([sys.executable, "-m", "nomad.cli", "demo", "--console", str(where), "--days", "2"],
                       capture_output=True, text=True, timeout=600, env=env, cwd="/")
    assert r.returncode == 0 and (where / "nomad_demo.db").is_file(), (r.stdout + r.stderr)[-3000:]
    r = subprocess.run([sys.executable, "-c", PAGES, str(where)], capture_output=True, text=True, timeout=300,
                       env=env, cwd="/")
    assert r.returncode == 0, r.stderr[-2000:]
    out = json.loads(r.stdout.strip().splitlines()[-1])
    assert out["health"] == "nomad-console" and out["shell"] is False
    assert all(out[p] == 200 for p in ("/api/home", "/api/v1/lab/check", "/api/storage/me",
                                       "/api/diagnostics/workstation")), out
    # and served by `nomad demo`, as a person runs it (its Console stopped there, on Windows, in 1.86.0)
    from nomad.setup.look import free_port
    port = free_port(8860, 8879)
    serve = subprocess.Popen([sys.executable, "-m", "nomad.cli", "demo", "--dir", str(where), "--as-is", "--port",
                              str(port)], env=env, cwd="/", stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        up = None
        for _ in range(120):
            up = A._answers(port)
            if up or serve.poll() is not None:
                break
            time.sleep(0.5)
        said = "" if up else (serve.communicate(timeout=10)[0] if serve.poll() is not None else "")
        assert up and up.get("service") == "nomad-console", said[-3000:]
    finally:
        serve.terminate()
        serve.wait(timeout=20)


def test_the_demo_has_a_home_of_its_own_on_windows_too(tmp_path):
    from nomad.demo import console_demo_env
    env = console_demo_env(tmp_path)
    assert env["HOME"] == env["USERPROFILE"] == str(tmp_path.resolve())


def test_this_accounts_processes_by_name_where_there_are_no_uids(monkeypatch):
    from nomad.setup import web as W
    monkeypatch.delattr(os, "getuid")
    monkeypatch.setattr("getpass.getuser", lambda: "pat")
    assert W._owned_attrs() == ["username"]
    assert W._is_mine({"username": "LABWS1\\Pat"}) and W._is_mine({"username": "pat"})
    assert not W._is_mine({"username": "LABWS1\\kim"}) and not W._is_mine({"username": None})


# ── The app ──────────────────────────────────────────────────────────

class _Proc:
    """A program that says LINES, and runs until stopped."""

    def __init__(self, argv, lines=(), **kw):
        import io
        self.argv, self.kw, self.code = argv, kw, None
        self.stdout = io.StringIO("".join(f"{x}\n" for x in lines))

    def poll(self):
        return self.code

    def terminate(self):
        self.code = -15

    def wait(self, timeout=None):
        return self.code

    def kill(self):
        self.code = -9


def _app(tmp_path, lines=(), answers=None, platform="linux"):
    started = []

    def popen(argv, **kw):
        p = _Proc(argv, lines, **kw)
        started.append(p)
        return p
    a = A.App(8781, tmp_path / "data", popen=popen, answers=answers or (lambda port, *a, **k: None),
              home=tmp_path, platform=platform)
    return a, started


def _client(a, tmp_path):
    from fastapi.testclient import TestClient
    web = tmp_path / "web"
    web.mkdir(exist_ok=True)
    (web / "index.html").write_text("the pages")
    return TestClient(A.make_app(a, web=web), base_url=f"http://localhost:{a.port}")


def test_the_app_answers_its_own_page_only(tmp_path, monkeypatch):
    from nomad.setup import web as W
    monkeypatch.setattr(W, "console_of", lambda home, run=None: (None, ""))
    a, _ = _app(tmp_path)
    c = _client(a, tmp_path)
    assert c.get("/app").text == "the pages" and c.get("/elsewhere", follow_redirects=False).status_code == 307
    assert c.get("/api/app/hello").status_code == 403
    assert c.get("/api/app/hello", headers={A.HEADER: "x" * 32}).status_code == 403
    h = c.get("/api/app/hello", headers={A.HEADER: a.key}).json()
    assert h["platform"] == "linux" and h["setup"]["possible"] and h["demo"]["state"] == "off"
    assert h["console"] == {"port": None, "up": False} and h["idle_minutes"] == A.IDLE // 60
    from fastapi.testclient import TestClient
    elsewhere = TestClient(A.make_app(a, web=tmp_path / "web"), base_url="http://evil.example:8781")
    assert elsewhere.get("/api/app/hello", headers={A.HEADER: a.key}).status_code == 421
    assert c.get("/api/app/hello", headers={A.HEADER: a.key, "Origin": "http://evil.example"}).status_code == 403


def test_the_demo_from_the_app(tmp_path):
    up = {"now": False}
    a, started = _app(tmp_path, lines=["  Making the demo in ~/nomad-demo ..."],
                      answers=lambda port, *x, **k: {"service": "nomad-console"} if up["now"] else None)
    s = a.start_demo()
    assert s["state"] == "starting" and started[0].argv[-3:] == ["demo", "--port", str(a.demo_port)]
    assert started[0].argv[:3] == [sys.executable, "-m", "nomad.cli"]
    assert a.start_demo()["state"] == "starting" and len(started) == 1      # not twice
    up["now"] = True
    assert a.demo_state() == {"state": "ready", "url": f"http://localhost:{a.demo_port}/"}
    assert a.stop_demo()["state"] == "stopped"
    time.sleep(0.2)
    assert "Making the demo" in (tmp_path / "data" / "app-demo.log").read_text()


def test_the_setup_from_the_app_and_its_key_kept_out_of_the_log(tmp_path):
    link = "http://localhost:8001/setup#ABCDEFGHIJKLMNOPQRSTUVWX"
    a, started = _app(tmp_path, lines=["  NØMAÐ's setup, in the browser: open this link", f"      {link}"])
    assert a.start_setup()["state"] in ("starting", "ready")
    time.sleep(0.2)
    assert a.setup_state() == {"state": "ready", "link": link}
    assert started[0].argv[-3:] == ["init", "--web", "--no-browser"]
    logged = (tmp_path / "data" / "app-setup.log").read_text()
    assert "ABCDEFGH" not in logged and "http://localhost:8001/setup#…" in logged
    started[0].code = 0
    done = a.setup_state()
    assert done["state"] == "stopped" and not any("ABCDEFGH" in x for x in done["said"])


def test_no_setup_on_windows_it_says_how(tmp_path, monkeypatch):
    from nomad.setup import web as W
    monkeypatch.setattr(W, "console_of", lambda home, run=None: (None, ""))
    a, started = _app(tmp_path, platform="win32")
    assert a.hello()["setup"] == {"state": "off", "possible": False, "why": "windows"}
    with pytest.raises(ValueError, match="Linux machines"):
        a.start_setup()
    c = _client(a, tmp_path)
    assert c.post("/api/app/setup", headers={A.HEADER: a.key}).status_code == 400
    assert started == []


def test_it_stops_by_itself_once_its_page_is_left(tmp_path):
    clock = {"t": 1000.0}
    a = A.App(8781, tmp_path, now=lambda: clock["t"])
    assert not a.idle()
    clock["t"] += A.IDLE + 1
    assert a.idle()
    a.touch()
    assert not a.idle()


def test_one_app_at_a_time(tmp_path):
    a = A.App(8782, tmp_path)
    A._write_note(tmp_path, a)
    note = tmp_path / "app.json"
    assert oct(note.stat().st_mode & 0o777) == "0o600"
    asked = []
    found = A.running_app(tmp_path, answers=lambda port, path, headers=None: asked.append((port, path, headers))
                          or {"demo": {}})
    assert found == a.link() and asked == [(8782, "/api/app/hello", {A.HEADER: a.key})]
    assert A.running_app(tmp_path, answers=lambda *x, **k: None) == ""
    note.write_text("not json")
    assert A.running_app(tmp_path) == ""


def test_a_started_program_is_heard_and_stopped(tmp_path):
    s = A.Started([sys.executable, "-c", "import sys, time; print('hello there', flush=True); time.sleep(30)"],
                  tmp_path / "x.log")
    for _ in range(50):
        if s.lines:
            break
        time.sleep(0.1)
    assert s.lines == ["hello there"] and s.running()
    s.stop()
    assert not s.running()


def test_where_the_app_keeps_its_files():
    assert A.data_dir({"LOCALAPPDATA": "C:\\Users\\pat\\AppData\\Local"}, "win32") == \
        Path("C:\\Users\\pat\\AppData\\Local") / "nomad"
    assert A.data_dir({}, "darwin") == Path.home() / ".local" / "share" / "nomad"
    assert A.platform_name("win32") == "windows" and A.platform_name("darwin") == "macos"


# ── The icon ─────────────────────────────────────────────────────────

def _ico_sizes(path: Path) -> set:
    """The sizes an .ico holds, from its directory (no image library: 1.86.1)."""
    import struct
    data = path.read_bytes()
    reserved, kind, count = struct.unpack_from("<HHH", data, 0)
    assert (reserved, kind) == (0, 1)
    return {(data[6 + 16 * i] or 256, data[7 + 16 * i] or 256) for i in range(count)}


def test_the_icons_are_shipped():
    assert {p.name for p in SC.ICONS.iterdir()} >= {"nomad.ico", "nomad.icns", "nomad.png"}
    assert {(16, 16), (32, 32), (48, 48), (256, 256)} <= _ico_sizes(SC.ICONS / "nomad.ico")
    assert (SC.ICONS / "nomad.icns").read_bytes()[:4] == b"icns"
    assert (SC.ICONS / "nomad.png").read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    py = (ROOT / "pyproject.toml").read_text()
    assert 'nomad-app = "nomad.app:main"' in py and '"app/icons/*"' in py


def test_what_the_icon_runs(tmp_path, monkeypatch):
    monkeypatch.setattr(SC.sysconfig, "get_path", lambda name, scheme=None: str(tmp_path / "nowhere"))
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    py = bin_ / "python3"
    py.write_text("")
    assert SC.launcher("linux", python=str(py)) == [str(py), "-m", "nomad.app"]
    (bin_ / "nomad-app").write_text("")
    assert SC.launcher("linux", python=str(py)) == [str(bin_ / "nomad-app")]
    win = tmp_path / "Scripts"
    win.mkdir()
    (win / "python.exe").write_text("")
    (win / "pythonw.exe").write_text("")
    assert SC.launcher("win32", python=str(win / "python.exe")) == [str(win / "pythonw.exe"), "-m", "nomad.app"]
    (win / "nomad-app.exe").write_text("")
    assert SC.launcher("win32", python=str(win / "python.exe")) == [str(win / "nomad-app.exe")]


def test_the_windows_shortcuts(tmp_path):
    seen = {}

    def run(cmd, env=None, **kw):
        seen.update(cmd=cmd, env=env)
        out = "C:\\Users\\pat\\AppData\\Roaming\\Microsoft\\Windows\\Start Menu\\Programs\\NØMAÐ.lnk\r\n" \
              "C:\\Users\\pat\\Desktop\\NØMAÐ.lnk\r\n"
        return subprocess.CompletedProcess(cmd, 0, out.encode("utf-8"), b"")
    made = SC.windows(run=run, env={"USERPROFILE": "C:\\Users\\pat"},
                      argv=["C:\\Py\\Scripts\\pythonw.exe", "-m", "nomad.app"])
    assert made == ["C:\\Users\\pat\\AppData\\Roaming\\Microsoft\\Windows\\Start Menu\\Programs\\NØMAÐ.lnk",
                    "C:\\Users\\pat\\Desktop\\NØMAÐ.lnk"]
    env, script = seen["env"], seen["cmd"][-1]
    assert seen["cmd"][:2] == ["powershell", "-NoProfile"]
    assert env["NOMAD_TARGET"] == "C:\\Py\\Scripts\\pythonw.exe" and env["NOMAD_ARGS"] == "-m nomad.app"
    assert env["NOMAD_ICON"].endswith("nomad.ico") and env["NOMAD_NAME"] == "NØMAÐ" and env["NOMAD_REMOVE"] == "0"
    assert "pythonw" not in script and "NØMAÐ" not in script          # paths and names only in its environment
    SC.windows(remove=True, run=run, env={}, argv=["x"])
    assert seen["env"]["NOMAD_REMOVE"] == "1"
    with pytest.raises(OSError, match="couldn't make"):
        SC.windows(run=lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, b"", b"denied"), env={}, argv=["x"])


def test_the_macos_app(tmp_path):
    made = SC.macos(home=tmp_path, argv=["/Users/pat/nomad env/bin/nomad-app"], version="1.86.0")
    app = tmp_path / "Applications" / "NØMAÐ.app"
    assert made == [str(app)]
    info = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
    assert info["CFBundleExecutable"] == "nomad-app" and info["CFBundleIconFile"] == "nomad.icns"
    assert info["CFBundleShortVersionString"] == "1.86.0" and info["LSUIElement"] is True
    run_it = app / "Contents" / "MacOS" / "nomad-app"
    assert os.access(run_it, os.X_OK)
    assert "exec '/Users/pat/nomad env/bin/nomad-app' \"$@\"" in run_it.read_text()
    assert (app / "Contents" / "Resources" / "nomad.icns").read_bytes() == (SC.ICONS / "nomad.icns").read_bytes()
    assert SC.macos(home=tmp_path, argv=["/x"])                    # made again: replaced
    assert SC.macos(remove=True, home=tmp_path) == [str(app)] and not app.exists()
    assert SC.macos(remove=True, home=tmp_path) == []


def test_the_linux_menu_entry(tmp_path):
    made = SC.linux(home=tmp_path, argv=["/home/pat/my env/bin/nomad-app"])
    entry = Path(made[0])
    text = entry.read_text()
    assert 'Exec="/home/pat/my env/bin/nomad-app"\n' in text and "Name=NØMAÐ\n" in text
    assert f"Icon={SC.ICONS / 'nomad.png'}\n" in text and "Terminal=false\n" in text
    assert SC._exec_arg('/a"b$c') == '"/a\\"b\\$c"' and SC._exec_arg("/usr/bin/x") == "/usr/bin/x"
    assert SC.linux(remove=True, home=tmp_path) == [str(entry)] and not entry.exists()


def test_the_commands(monkeypatch):
    from nomad.cli import cli
    monkeypatch.setattr(SC, "make", lambda remove=False, platform=None: [f"/somewhere/{'gone' if remove else 'NØMAÐ'}"])
    r = CliRunner().invoke(cli, ["shortcut"])
    assert r.exit_code == 0 and "made: /somewhere/NØMAÐ" in r.output
    r = CliRunner().invoke(cli, ["shortcut", "--remove"])
    assert "removed: /somewhere/gone" in r.output
    asked = {}
    monkeypatch.setattr(A, "run", lambda echo=None, browser=True: asked.update(browser=browser) or 0)
    assert CliRunner().invoke(cli, ["app", "--no-browser"]).exit_code == 0 and asked == {"browser": False}


def test_the_page_is_routed():
    main = (ROOT / "console" / "frontend" / "src" / "main.jsx").read_text()
    assert "window.location.pathname === '/app'" in main and "import('./pages/AppPage')" in main


# ── The demo's nodes never hold more than they have, whatever the hour ──

@pytest.mark.parametrize("at", ["2026-12-17T06:07", "2026-12-17T06:23"],
                         ids=["a job moved back onto a full node", "Slurm's start delay running over"])
def test_the_demos_nodes_hold_no_more_than_they_have(tmp_path, monkeypatch, at):
    # Built at these hours (days=10, seed=5), a node held 33–36 of its 32 cores before 1.86.0:
    # a job that ended after now was moved back onto a full node (demo_cast), and a job started
    # a few seconds after its room was found ran into the next one (demo_schedule).
    import sqlite3
    from collections import defaultdict
    from datetime import datetime

    import nomad.demo as D
    import nomad.demo_cast as C
    import nomad.demo_schedule as SCH
    import nomad.demo_world as DW

    class Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            t = datetime.fromisoformat(at)
            return t if tz is None else t.replace(tzinfo=tz)
    for m in (D, C, SCH, DW):
        monkeypatch.setattr(m, "datetime", Frozen)
    made = D.make_console_demo(tmp_path / "demo", days=10, seed=5)
    caps = {n["name"]: (n["cores"], n["memory_gb"] * 1024, n["gpus"]) for n in SCH.layout()}
    events = defaultdict(list)
    c = sqlite3.connect(made["db"])
    for node, start, end, cpus, mem, gpus in c.execute(
            "SELECT node_list, start_time, end_time, req_cpus, req_mem_mb, req_gpus FROM jobs "
            "WHERE node_list IS NOT NULL AND start_time IS NOT NULL"):
        need = (cpus, mem, gpus or 0)
        events[node].append((start, 1, need))
        if end:
            events[node].append((end, 0, need))
    for node, ev in events.items():
        used = [0, 0, 0]
        for t, starts, need in sorted(ev, key=lambda e: (e[0], e[1])):
            used = [u + (n if starts else -n) for u, n in zip(used, need)]
            assert all(u <= cap for u, cap in zip(used, caps[node])), (node, t, used)
