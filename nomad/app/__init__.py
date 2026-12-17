# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""The NØMAÐ app (1.86.0): a start page in the browser, opened by an icon.

    nomad app              the start page (what the icon runs; nomad-app runs it with no window)
    nomad shortcut         the icon: Start menu and desktop (Windows), ~/Applications (macOS),
                           the menu (Linux)

The page offers the demo (made and served on this computer), the setup of
one's own lab (Linux and macOS: `nomad init --web`, opened from here; on
Windows, how to do it on one of the lab's Linux machines), and this
account's Console when it has one. Like the setup, it answers only to this
computer's own address, and only to its key, which reaches the browser
through a file only this account can read (nomad.setup.web.open_browser).
It stops by itself when its page has been closed for a while, and stops
the demo and the setup it started with it: the icon starts it again. A
second start finds the first and opens its page again.
"""
from __future__ import annotations

import hmac
import json
import logging
import os
import re
import secrets
import subprocess
import sys
import threading
import time
from pathlib import Path

HEADER = "X-Nomad-App"
IDLE = 600                      # seconds without its page before it stops
PORTS = (8780, 8799)            # its own: not the Consoles' (8000…) nor the demo's (8800…)
_LINK = re.compile(r"http://localhost:(\d{2,5})/setup#([A-Za-z0-9_-]{16,})")
log = logging.getLogger("nomad.app")


def platform_name(platform: str | None = None) -> str:
    platform = sys.platform if platform is None else platform
    return "windows" if platform.startswith("win") else "macos" if platform == "darwin" else "linux"


def data_dir(env=None, platform: str | None = None) -> Path:
    """Where the app keeps its note and its log: this account's own."""
    env = os.environ if env is None else env
    if platform_name(platform) == "windows" and env.get("LOCALAPPDATA"):
        return Path(env["LOCALAPPDATA"]) / "nomad"
    return Path.home() / ".local" / "share" / "nomad"


def nomad_argv(*args: str) -> list:
    """nomad, as this install runs it (with -m: no script to look for)."""
    return [sys.executable, "-m", "nomad.cli", *args]


def _quiet() -> dict:
    """No window for the programs it starts, on Windows."""
    flag = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return {"creationflags": flag} if flag else {"start_new_session": True}


def _answers(port: int, path: str = "/api/health", headers=None, timeout: float = 2.0):
    """The JSON a local server answers on PORT, or None."""
    import urllib.request
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(f"http://127.0.0.1:{int(port)}{path}", headers=headers or {})
    try:
        with opener.open(req, timeout=timeout) as r:
            return json.load(r)
    except Exception:
        return None


class Started:
    """A program the app started (the demo, the setup), and what it said."""

    def __init__(self, argv, log_path: Path, popen=None, env=None):
        self.log_path = log_path
        self.lines: list = []
        self.proc = (popen or subprocess.Popen)(
            argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, text=True,
            encoding="utf-8", errors="replace", env=env, **_quiet())
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        out = self.proc.stdout
        if out is None:
            return
        with open(self.log_path, "a", encoding="utf-8") as f:
            for line in out:
                line = line.rstrip("\n")
                self.lines = (self.lines + [line])[-200:]
                f.write(_hidden(line) + "\n")
                f.flush()

    def running(self) -> bool:
        return self.proc.poll() is None

    def stop(self, wait: float = 10.0) -> None:
        if not self.running():
            return
        self.proc.terminate()
        try:
            self.proc.wait(timeout=wait)
        except subprocess.TimeoutExpired:
            self.proc.kill()


def _hidden(line: str) -> str:
    """A line for the log: a setup's key left out."""
    return _LINK.sub(lambda m: f"http://localhost:{m.group(1)}/setup#…", line)


class App:
    """One start of the app: its key, its port, what it started."""

    def __init__(self, port: int, folder: Path, now=time.time, popen=None, answers=None, home=None,
                 platform: str | None = None):
        self.key = secrets.token_urlsafe(24)
        self.port, self.folder, self.now, self.popen = int(port), Path(folder), now, popen
        self.answers = answers or _answers
        self.home = Path(home or Path.home())
        self.platform = platform_name(platform)
        self.seen = now()
        self.lock = threading.Lock()
        self.demo: Started | None = None
        self.demo_port: int | None = None
        self.setup: Started | None = None
        self.stop = lambda: None

    def link(self) -> str:
        return f"http://localhost:{self.port}/app#{self.key}"

    def refused(self, key: str) -> str:
        if not hmac.compare_digest((key or "").encode(), self.key.encode()):
            return "This page isn't the app's: open NØMAÐ from its icon, or run  nomad app"
        return ""

    def touch(self) -> None:
        self.seen = self.now()

    def idle(self) -> bool:
        return self.now() - self.seen > IDLE

    # ── what the page shows ──────────────────────────────────────────
    def hello(self) -> dict:
        from nomad import __version__
        from nomad.setup import web as W
        port, how = W.console_of(self.home)
        demo_made = (self.home / "nomad-demo" / "nomad_demo.db").is_file()
        why = "" if self.platform != "windows" else "windows"
        return {"version": __version__, "platform": self.platform, "user": _user(),
                "host": __import__("socket").gethostname(), "idle_minutes": IDLE // 60,
                "demo": {**self.demo_state(), "made": demo_made, "where": str(self.home / "nomad-demo")},
                "console": {"port": port, "up": bool(port and W.console_answers(port))},
                "setup": {**self.setup_state(), "possible": not why, "why": why}}

    # ── the demo ─────────────────────────────────────────────────────
    def start_demo(self) -> dict:
        from nomad.demo import DEMO_PORTS
        from nomad.setup.look import free_port
        with self.lock:
            if self.demo and self.demo.running():
                return self.demo_state()
            self.demo_port = free_port(DEMO_PORTS[0], DEMO_PORTS[1]) or DEMO_PORTS[0]
            self.folder.mkdir(parents=True, exist_ok=True)
            self.demo = Started(nomad_argv("demo", "--port", str(self.demo_port)), self.folder / "app-demo.log",
                                popen=self.popen, env={**os.environ, "NO_COLOR": "1", "PYTHONIOENCODING": "utf-8"})
        return self.demo_state()

    def demo_state(self) -> dict:
        if self.demo is None:
            return {"state": "off"}
        if not self.demo.running():
            return {"state": "stopped", "said": self.demo.lines[-6:]}
        up = self.answers(self.demo_port) if self.demo_port else None
        if up and up.get("service") == "nomad-console":
            return {"state": "ready", "url": f"http://localhost:{self.demo_port}/"}
        return {"state": "starting", "said": self.demo.lines[-2:]}

    def stop_demo(self) -> dict:
        with self.lock:
            if self.demo:
                self.demo.stop()
        return self.demo_state()

    # ── the setup of one's own lab ───────────────────────────────────
    def start_setup(self) -> dict:
        if self.platform == "windows":
            raise ValueError("On Windows, set your lab up on one of its Linux machines (see this page).")
        with self.lock:
            if not (self.setup and self.setup.running()):
                self.folder.mkdir(parents=True, exist_ok=True)
                self.setup = Started(nomad_argv("init", "--web", "--no-browser"), self.folder / "app-setup.log",
                                     popen=self.popen, env={**os.environ, "NO_COLOR": "1", "PYTHONIOENCODING": "utf-8"})
        return self.setup_state()

    def setup_state(self) -> dict:
        if self.setup is None:
            return {"state": "off"}
        found = next((m for m in map(_LINK.search, self.setup.lines) if m), None)
        if found and self.setup.running():
            return {"state": "ready", "link": found.group(0)}
        if not self.setup.running():
            # it stopped: written (the Console took over), or it stopped before it started
            return {"state": "stopped", "said": [_hidden(x) for x in self.setup.lines[-8:]]}
        return {"state": "starting"}

    def stop_all(self) -> None:
        for started in (self.demo, self.setup):
            if started:
                started.stop()


def _user() -> str:
    import getpass
    try:
        return getpass.getuser()
    except Exception:
        return ""


def make_app(a: App, web: Path | None = None):
    from fastapi import FastAPI, HTTPException, Request
    from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
    from fastapi.staticfiles import StaticFiles

    from nomad.console import serve as SV
    web = Path(web or SV.WEB)
    hosts = {f"localhost:{a.port}", f"127.0.0.1:{a.port}", f"[::1]:{a.port}"}
    origins = {f"http://{h}" for h in hosts}
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def only_here(request: Request, call_next):
        if request.headers.get("host", "") not in hosts:
            return JSONResponse({"detail": "The NØMAÐ app answers on this computer's own address only."},
                                status_code=421)
        if request.url.path.startswith("/api/"):
            origin = request.headers.get("origin")
            if origin and origin not in origins:
                return JSONResponse({"detail": "Not from the app's own page."}, status_code=403)
            why = a.refused(request.headers.get(HEADER, ""))
            if why:
                return JSONResponse({"detail": why}, status_code=403)
            a.touch()
        return await call_next(request)

    @app.get("/api/app/hello")
    def hello():
        return a.hello()

    @app.post("/api/app/ping")
    def ping():
        return {"ok": True}

    @app.post("/api/app/demo")
    def demo():
        return a.start_demo()

    @app.get("/api/app/demo")
    def demo_now():
        return a.demo_state()

    @app.post("/api/app/demo/stop")
    def demo_stop():
        return a.stop_demo()

    @app.post("/api/app/setup")
    def setup():
        try:
            return a.start_setup()
        except ValueError as e:
            raise HTTPException(400, str(e)) from None

    @app.get("/api/app/setup")
    def setup_now():
        return a.setup_state()

    @app.post("/api/app/stop")
    def stop():
        threading.Timer(0.5, a.stop).start()
        return {"ok": True}

    @app.api_route("/api/{rest:path}", methods=["GET", "POST"])
    def nothing(rest: str):
        raise HTTPException(404, "Not Found")

    if (web / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=str(web / "assets")), name="assets")

    @app.get("/{path:path}")
    def page(path: str):
        if path != "app":
            f = (web / path).resolve()
            if path and f.is_relative_to(web.resolve()) and f.is_file() and f.name != "index.html":
                return FileResponse(str(f))
            return RedirectResponse("/app")
        index = web / "index.html"
        if not index.is_file():
            raise HTTPException(503, "The web pages aren't built in this install.")
        return FileResponse(str(index), headers={"Cache-Control": "no-store"})

    return app


# ── One app at a time ────────────────────────────────────────────────

def _note(folder: Path) -> Path:
    return folder / "app.json"


def running_app(folder: Path, answers=None) -> str:
    """The link of this account's app already running, else ""."""
    answers = answers or _answers
    try:
        note = json.loads(_note(folder).read_text())
        port, key = int(note["port"]), str(note["key"])
    except (OSError, ValueError, KeyError, TypeError):
        return ""
    hi = answers(port, "/api/app/hello", headers={HEADER: key})
    return f"http://localhost:{port}/app#{key}" if hi and "demo" in hi else ""


def _write_note(folder: Path, a: App) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    path = _note(folder)
    path.unlink(missing_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"port": a.port, "key": a.key, "pid": os.getpid()}, f)


# ── nomad app ────────────────────────────────────────────────────────

def run(echo=print, browser: bool = True, folder: Path | None = None, opener=None) -> int:
    """The start page until it is stopped, or left for IDLE seconds."""
    from nomad.console import serve as S
    from nomad.setup import web as W
    from nomad.setup.look import free_port
    folder = folder or data_dir()
    opener = opener or W.open_browser
    gone = S.missing_packages()
    if gone:
        echo(f"NØMAÐ's app needs the Console's packages ({', '.join(gone)}): {S.EXTRA}")
        return 1
    if not S.web_built():
        echo("The web pages aren't built in this install (a source checkout?).")
        return 1
    there = running_app(folder)
    if there:                                    # started before: its page again
        opened, why, _f = opener(there, folder) if browser else (False, "", None)
        echo("NØMAÐ is running already" + (": its page is opening in your browser." if opened else
                                             f". Its page: {there}"))
        return 0
    port = free_port(*PORTS)
    if not port:
        echo(f"No free port between {PORTS[0]} and {PORTS[1]} for NØMAÐ's app.")
        return 1
    import uvicorn
    a = App(port, folder)
    server = uvicorn.Server(uvicorn.Config(make_app(a), host="127.0.0.1", port=port, log_config=None,
                                           access_log=False, log_level="warning"))
    a.stop = lambda: setattr(server, "should_exit", True)

    def watch():
        while not server.should_exit:
            time.sleep(15)
            if a.idle():
                log.info("its page has been closed for %d minutes: stopping", IDLE // 60)
                a.stop()
    threading.Thread(target=watch, daemon=True).start()
    _write_note(folder, a)
    opened, why, page_folder = opener(a.link(), folder) if browser else (False, "", None)
    echo("NØMAÐ's page is opening in your browser." if opened else f"NØMAÐ's page: {a.link()}")
    if why:
        echo(f"(Not opened here: {why}.)")
    echo(f"It stops by itself {IDLE // 60} minutes after its page is closed.")
    try:
        server.run()
    finally:
        a.stop_all()
        _note(folder).unlink(missing_ok=True)
        if page_folder is not None:
            import shutil
            shutil.rmtree(page_folder, ignore_errors=True)
    return 0


def tell(text: str, platform: str | None = None, run=None) -> None:
    """A message in a window, for the app started from its icon (no terminal)."""
    run = run or subprocess.run
    name = platform_name(platform)
    try:
        if name == "windows":
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, text, "NØMAÐ", 0x40)
        elif name == "macos":
            run(["osascript", "-e", "on run argv", "-e",
                 'display dialog (item 1 of argv) with title "NØMAÐ" buttons {"OK"} default button 1',
                 "-e", "end run", text], capture_output=True, timeout=300)
        else:
            import shutil
            if shutil.which("zenity"):
                run(["zenity", "--info", "--title=NØMAÐ", "--no-markup", f"--text={text}"],
                    capture_output=True, timeout=300)
    except Exception:
        pass


def main() -> None:
    """nomad-app: the app from its icon, with no terminal (pythonw on Windows)."""
    folder = data_dir()
    folder.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=str(folder / "app.log"), level=logging.INFO, encoding="utf-8",
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    said: list = []

    def echo(text: str) -> None:
        log.info("%s", _hidden(text))
        said.append(text)
        if sys.stdout is not None:
            try:
                print(text, flush=True)
            except Exception:
                pass
    try:
        rc = run(echo=echo, folder=folder)
    except Exception:
        log.exception("the app stopped")
        rc = 1
        said.append(f"NØMAÐ's app stopped with an error: see {folder / 'app.log'}")
    if rc and sys.stdout is None:
        tell("\n".join(said[-3:]) or "NØMAÐ's app couldn't start.")
    sys.exit(rc)


if __name__ == "__main__":
    main()
