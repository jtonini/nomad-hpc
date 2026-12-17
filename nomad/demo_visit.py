# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""`nomad demo-visit` (1.87.0): one visitor's demo, for a hub's /demo.

The hub's Console (nomad.console.demo_visits) starts one for each visitor
from campus who follows the sign-in page's quiet link, as a systemd unit of
its own that runs it as an account that holds nothing else (nomad-demo):

    systemctl start nomad-demo-visit@8900-60-20.service
    ExecStart=/opt/nomad/venv/bin/nomad demo-visit --instance %i

In that account's home: a template demo (`nomad demo`'s), made afresh when
it is older than TEMPLATE_AGE (a demo is "now" as it was made: older, its
machines would look silent), under a lock so that visitors arriving
together make it once; then the visitor's own copy of it, served on this
machine's 127.0.0.1:PORT only, until the visitor has been gone IDLE minutes,
has left (POST END), or MINUTES have passed; then the copy is removed.
Copies left by a visit that ended badly are removed by the next.
"""
from __future__ import annotations

import os
import secrets
import shutil
import signal
import threading
import time
from pathlib import Path

TEMPLATE_AGE = 45 * 60          # seconds
STAMP = "made"                  # the template's time of making, in seconds


def _fresh(t: Path, now: float) -> bool:
    try:
        return now - float((t / STAMP).read_text().strip()) < TEMPLATE_AGE
    except (OSError, ValueError):
        return False


def copy_of_template(home: Path, now=time.time, make=None, echo=print) -> Path:
    """The visitor's own copy of a fresh template, in HOME/visits."""
    from nomad.filelock import hold, let_go
    home = Path(home)
    t, visits = home / "demo-template", home / "visits"
    visits.mkdir(mode=0o700, exist_ok=True)
    lock = open(home / "demo-template.lock", "a")
    try:
        hold(lock)
        if not _fresh(t, now()):
            echo("  making the demo afresh (about half a minute)")
            new = home / "demo-template.new"
            shutil.rmtree(new, ignore_errors=True)
            if make is None:
                from nomad.demo import make_console_demo
                make_console_demo(new)
            else:
                make(new)
            (new / STAMP).write_text(f"{now():.0f}\n")
            shutil.rmtree(t, ignore_errors=True)
            new.rename(t)
        mine = visits / secrets.token_hex(8)
        shutil.copytree(t, mine)
    finally:
        let_go(lock)
        lock.close()
    return mine


def clear_old(home: Path, older: float, now=time.time) -> int:
    """Visits' copies older than OLDER seconds, removed (a visit that ended
    badly leaves its own)."""
    gone = 0
    for d in (Path(home) / "visits").glob("*"):
        try:
            if d.is_dir() and now() - d.stat().st_mtime > older:
                shutil.rmtree(d, ignore_errors=True)
                gone += 1
        except OSError:
            continue
    return gone


END = "/_visit/end"                # POST here ends the visit now (its visitor left)


class Watched:
    """The Console, with the time of its last request kept: the visit ends
    when its visitor has gone, or says they are done (POST END)."""

    def __init__(self, app, now=time.time):
        self.app, self.now = app, now
        self.last = now()
        self.ended = False

    async def __call__(self, scope, receive, send):
        if scope.get("type") in ("http", "websocket"):
            self.last = self.now()
        if scope.get("type") == "http" and scope.get("path") == END and scope.get("method") == "POST":
            self.ended = True
            await send({"type": "http.response.start", "status": 204, "headers": []})
            await send({"type": "http.response.body", "body": b""})
            return
        await self.app(scope, receive, send)


def parse_instance(text: str) -> tuple:
    """PORT-MINUTES-IDLE (a systemd unit's instance), each in its range."""
    parts = (text or "").split("-")
    if len(parts) != 3 or not all(p.isdigit() and len(p) <= 5 for p in parts):
        raise ValueError(f"{text!r}: PORT-MINUTES-IDLE, like 8900-60-20")
    port, minutes, idle = (int(p) for p in parts)
    for what, v, lo, hi in (("port", port, 1024, 65535), ("minutes", minutes, 5, 480), ("idle", idle, 2, 120)):
        if not lo <= v <= hi:
            raise ValueError(f"{text!r}: its {what} is from {lo} to {hi}")
    return port, minutes, idle


def over(started: float, last: float, now: float, minutes: int, idle: int) -> bool:
    return now - last > idle * 60 or now - started > minutes * 60


def _stop(signum, frame):
    raise SystemExit(0)


def visit(port: int, minutes: int = 60, idle: int = 20, home: Path | None = None, echo=print) -> int:
    """One visitor's demo, until it is over; its copy removed after."""
    home = Path(home or Path.home())
    clear_old(home, older=(minutes + 30) * 60)
    mine = copy_of_template(home, echo=echo)
    try:
        from nomad.console import serve as S
        from nomad.demo import console_demo_env
        from nomad.config import load_config
        toml = mine / ".config" / "nomad" / "nomad.toml"
        env, _said = S.environment(str(toml), load_config(toml) or {}, "127.0.0.1", port)
        os.environ.update({k: v for k, v in env.items() if k.startswith(("NOMAD_CONSOLE_", "NOMAD_CONFIG"))})
        os.environ.update(console_demo_env(mine))
        import uvicorn

        from nomad.console.app.main import app
        watched = Watched(app)
        server = uvicorn.Server(uvicorn.Config(watched, host="127.0.0.1", port=int(port), log_level="warning"))
        started = time.time()

        def watch():
            while not server.should_exit:
                time.sleep(2)
                if watched.ended or over(started, watched.last, time.time(), minutes, idle):
                    server.should_exit = True
        threading.Thread(target=watch, daemon=True).start()
        # Stopped by a signal (the hub's Console restarted), uvicorn ends
        # serving and then raises the signal again: met here, so that the
        # copy is still removed below.
        for name in ("SIGTERM", "SIGINT", "SIGHUP"):
            if hasattr(signal, name):
                signal.signal(getattr(signal, name), _stop)
        echo(f"  a visitor's demo on 127.0.0.1:{port}, for up to {minutes} minutes")
        server.run()
    finally:
        shutil.rmtree(mine, ignore_errors=True)
    return 0
