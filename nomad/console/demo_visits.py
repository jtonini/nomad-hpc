# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""A hub's /demo (1.87.0): each visitor from campus, a demo of their own.

    [console.demo]
    enabled = true
    unit = "nomad-demo-visit"       # each visit: systemd's nomad-demo-visit@PORT-MINUTES-IDLE.service
    campus = ["192.0.2.0/24"]       # campus's public ranges; private addresses (a VPN's, often) count too
    visitors = 6                    # at once, at most
    minutes = 60                    # each, at most
    idle = 20                       # ended when its visitor has been gone this long

The sign-in page offers it, as one quiet line, to visitors from campus only
(GET /api/auth/demo-offer). /demo/ starts the visitor's own demo
(`nomad demo-visit`, nomad.demo_visit) and sets a cookie that names it
(HttpOnly, path /demo). Every /demo/... request is then passed to that demo
on this machine's 127.0.0.1; the demo's pages keep their own sign-in apart
from the Console's (the pages' lib/base.js). The demo refuses whatever would
reach past it (nomad.console.app.core.demo_guard).

Each visit is a systemd unit of its own, from a template unit that runs it
as an account that holds nothing else (nomad-demo), with no network but
this machine's own; one polkit rule lets the Console's account start those
units and nothing else (docs/console.md). sudo is no way to do it: a
Console's service is set with NoNewPrivileges, which sudo can't run under.
``unit = ""`` runs the visits as the Console's own account instead: for
trying it on one's own computer, not for a hub.
"""
from __future__ import annotations

import ipaddress
import logging
import os
import secrets
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

try:                                       # the routes' annotations name it (postponed: resolved here)
    from fastapi import Request
except ImportError:                        # nomad without the Console's packages
    Request = None

log = logging.getLogger("nomad.console.demo")

COOKIE = "nomad_demo_visit"
PORTS = (8900, 8949)
UNIT = "nomad-demo-visit"
PRIVATE = tuple(ipaddress.ip_network(n) for n in
                ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8", "::1/128", "fc00::/7"))
_HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailers",
        "transfer-encoding", "upgrade", "host", "content-length", "cookie", "forwarded", "x-forwarded-for",
        "x-forwarded-host", "x-forwarded-proto", "x-forwarded-server", "x-real-ip", "x-nomad-proxy-auth",
        "x-remote-user"}


@dataclass
class Settings:
    enabled: bool = False
    unit: str = UNIT
    campus: list = field(default_factory=list)
    visitors: int = 6
    minutes: int = 60
    idle: int = 20
    problems: list = field(default_factory=list)


def settings_from(cfg: dict) -> Settings:
    """[console.demo], read and checked."""
    console = cfg.get("console") if isinstance(cfg.get("console"), dict) else {}
    sec = console.get("demo") if isinstance(console.get("demo"), dict) else {}
    s = Settings(enabled=sec.get("enabled") is True)

    def number(key, lo, hi, default):
        v = sec.get(key, default)
        if isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi:
            return v
        s.problems.append(f"[console.demo] {key} = {v!r}: a whole number from {lo} to {hi} (using {default})")
        return default
    s.visitors = number("visitors", 1, 50, 6)
    s.minutes = number("minutes", 5, 480, 60)
    s.idle = number("idle", 2, 120, 20)
    unit = sec.get("unit", UNIT)
    if isinstance(unit, str) and (unit == "" or _account_name(unit)):
        s.unit = unit
    else:
        s.problems.append(f"[console.demo] unit = {unit!r}: a systemd template unit's name, like {UNIT}")
        s.enabled = False
    for n in sec.get("campus") or []:
        try:
            s.campus.append(ipaddress.ip_network(str(n), strict=False))
        except ValueError:
            s.problems.append(f"[console.demo] campus: {n!r} isn't a network (like 192.0.2.0/24)")
    return s


def current() -> Settings:
    try:
        from nomad.config import load_config
        return settings_from(load_config() or {})
    except Exception as e:                       # an unreadable nomad.toml: no demo
        log.warning("[console.demo] not read: %s", type(e).__name__)
        return Settings()


def on_campus(addr: str, s: Settings) -> bool:
    try:
        ip = ipaddress.ip_address((addr or "").strip())
    except ValueError:
        return False
    return any(ip in n for n in PRIVATE + tuple(s.campus) if n.version == ip.version)


def offered(request, s: Settings | None = None) -> bool:
    """Whether the sign-in page offers the demo to this visitor."""
    s = s or current()
    return s.enabled and on_campus(request.client.host if request.client else "", s)


# ── The visits ───────────────────────────────────────────────────────

@dataclass
class Visit:
    port: int
    proc: object
    started: float


def nomad_script() -> list:
    """This install's nomad, as the sudo rule names it."""
    script = Path(sys.executable).with_name("nomad")
    return [str(script)] if script.is_file() else [sys.executable, "-m", "nomad.cli"]


def instance(s: Settings, port: int) -> str:
    """A visit's unit's instance: PORT-MINUTES-IDLE (`nomad demo-visit --instance`)."""
    return f"{int(port)}-{s.minutes}-{s.idle}"


def unit_name(s: Settings, port: int) -> str:
    return f"{s.unit}@{instance(s, port)}.service"


def command(s: Settings, port: int) -> list:
    if s.unit:
        return ["systemctl", "--no-ask-password", "start", unit_name(s, port)]
    return [*nomad_script(), "demo-visit", "--port", str(port), "--minutes", str(s.minutes), "--idle", str(s.idle)]


# The units' instances, as the polkit rule lets them be started: a port
# (1024-65535), minutes (5-480) and idle minutes (2-120).
INSTANCE_RE = "[0-9]{4,5}-[0-9]{1,3}-[0-9]{1,3}"


def command_line(argv) -> str:
    """A command for a unit's ExecStart, each word quoted where it needs it."""
    if isinstance(argv, str):
        return argv
    return " ".join(f'"{a}"' if any(c.isspace() for c in a) else a for a in argv)


def unit_file(nomad, account: str = "nomad-demo", home: str | None = None) -> str:
    """The template unit each visit runs as (/etc/systemd/system/UNIT@.service).
    NOMAD: this install's nomad, as nomad_script() gives it (its script, or
    its Python with -m nomad.cli where pip put the script elsewhere)."""
    nomad = command_line(nomad)
    home = home or f"/var/lib/{account}"
    hidden = not home.startswith(("/home/", "/root", "/run/user"))
    return "\n".join([
        "# NØMAÐ (1.87.0, `nomad console demo-files`): a visitor's demo, for the Console's /demo.",
        f"# The Console starts {UNIT}@PORT-MINUTES-IDLE.service, as polkit lets it.",
        "[Unit]",
        "Description=NØMAÐ: a visitor's demo (port-minutes-idle %i)",
        "CollectMode=inactive-or-failed",
        "",
        "[Service]",
        "Type=simple",
        f"User={account}",
        f"WorkingDirectory={home}",
        f"ExecStart={nomad} demo-visit --instance %i",
        "RuntimeMaxSec=9h",
        "UMask=0077",
        "# Made-up people and machines: nothing to reach but this machine's own",
        "# 127.0.0.1, where the Console passes the visitor's requests on.",
        "IPAddressDeny=any",
        "IPAddressAllow=localhost",
        "NoNewPrivileges=yes",
        "ProtectSystem=strict",
        f"ReadWritePaths={home}",
        *(["ProtectHome=yes"] if hidden else []),
        "PrivateTmp=yes",
        "PrivateDevices=yes",
        "ProtectKernelTunables=yes",
        "ProtectKernelModules=yes",
        "ProtectControlGroups=yes",
        "RestrictSUIDSGID=yes",
        "MemoryMax=2G",
        "TasksMax=256",
        "CPUWeight=20",
        "Nice=10",
        "",
    ])


def polkit_rule(console_account: str, unit: str = UNIT) -> str:
    """The rule that lets the Console's account start a visit's unit, and
    nothing else (/etc/polkit-1/rules.d/50-nomad-demo.rules)."""
    return "\n".join([
        "// NØMAÐ (1.87.0, `nomad console demo-files`): the Console's account may start a",
        f"// visitor's demo, {unit}@PORT-MINUTES-IDLE.service, and nothing else.",
        "polkit.addRule(function(action, subject) {",
        '    if (action.id == "org.freedesktop.systemd1.manage-units" &&',
        f'        subject.user == "{console_account}" &&',
        '        action.lookup("verb") == "start" &&',
        f'        /^{unit}@{INSTANCE_RE}\\.service$/.test(String(action.lookup("unit")))) {{',
        "        return polkit.Result.YES;",
        "    }",
        "});",
        "",
    ])


def _account_name(name: str) -> bool:
    return bool(name) and name[0].isalpha() and name.replace("-", "").replace("_", "").isalnum()


class UnitRun:
    """A visit started as a systemd unit: running while its unit is (asked
    again at most every few seconds)."""

    def __init__(self, name: str, run=subprocess.run, now=time.monotonic, every: float = 5.0):
        self.name, self.run, self.now, self.every = name, run, now, every
        self.asked, self.code = now(), None

    def poll(self):
        if self.code is None and self.now() - self.asked >= self.every:
            self.asked = self.now()
            try:
                r = self.run(["systemctl", "is-active", "--quiet", self.name], timeout=10,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                if r.returncode != 0:
                    self.code = r.returncode
            except Exception:                  # unsure: still running (it ends by itself)
                pass
        return self.code


class Visits:
    def __init__(self, popen=None, now=time.time, free=None, run=None):
        self.popen, self.now = popen or subprocess.Popen, now
        self.run = run or subprocess.run
        self.free = free
        self.lock = threading.Lock()
        self.by_id: dict = {}

    def prune(self) -> None:
        for vid in [v for v, x in self.by_id.items() if x.proc.poll() is not None]:
            del self.by_id[vid]

    def get(self, vid: str | None) -> Visit | None:
        with self.lock:
            self.prune()
            return self.by_id.get(vid or "")

    def end(self, vid: str | None, ask=None) -> bool:
        """That visit's demo, asked to stop now (its copy goes with it). The
        demo runs as another account, so it is asked, not signalled; it is
        forgotten here once it has stopped."""
        v = self.get(vid)
        if v is None:
            return False
        (ask or ask_to_end)(v.port)
        return True

    def start(self, s: Settings) -> tuple:
        """(id, visit); or (None, "full") when as many visitors are in as may
        be, (None, "failed") when it couldn't be started (the log says why)."""
        from nomad.setup.look import free_port
        with self.lock:
            self.prune()
            if len(self.by_id) >= s.visitors:
                return None, "full"
            taken = {x.port for x in self.by_id.values()}
            port = next((p for p in range(PORTS[0], PORTS[1] + 1)
                         if p not in taken and (self.free or (lambda q: free_port(q, q) == q))(p)), None)
            if port is None:
                return None, "full"
            if s.unit:
                try:
                    r = self.run(command(s, port), capture_output=True, text=True, timeout=60,
                                 stdin=subprocess.DEVNULL)
                    said = (r.stderr or r.stdout or "").strip()
                    ok = r.returncode == 0
                except Exception as e:
                    said, ok = type(e).__name__, False
                if not ok:
                    log.warning("[console.demo] %s didn't start: %s", unit_name(s, port), said[-400:])
                    return None, "failed"
                proc = UnitRun(unit_name(s, port), run=self.run)
            else:
                out = Path.home() / ".local" / "share" / "nomad" / "demo-visits.log"
                out.parent.mkdir(parents=True, exist_ok=True)
                with open(out, "ab") as f:
                    proc = self.popen(command(s, port), stdout=f, stderr=subprocess.STDOUT,
                                      stdin=subprocess.DEVNULL, start_new_session=True, cwd="/")
            vid = secrets.token_urlsafe(18)
            self.by_id[vid] = Visit(port, proc, self.now())
            return vid, self.by_id[vid]


VISITS = Visits()


def answers(port: int, timeout: float = 1.5) -> bool:
    import json
    import urllib.request
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://127.0.0.1:{port}/api/health", timeout=timeout) as r:
            return json.load(r).get("service") == "nomad-console"
    except Exception:
        return False


def ask_to_end(port: int) -> bool:
    import urllib.request

    from nomad.demo_visit import END
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(urllib.request.Request(f"http://127.0.0.1:{port}{END}", data=b"", method="POST"),
                         timeout=5) as r:
            return r.status == 204
    except Exception:
        return False


# ── Passing a request on ─────────────────────────────────────────────

def _forward(port: int, method: str, path: str, query: str, headers: dict, body: bytes) -> tuple:
    """(status, headers, body) of the visitor's demo, for this request.
    Redirects are passed back, kept under /demo."""
    import urllib.error
    import urllib.request

    class Stay(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), Stay)
    url = f"http://127.0.0.1:{port}/{path}" + (f"?{query}" if query else "")
    req = urllib.request.Request(url, data=body if method not in ("GET", "HEAD") else None, method=method,
                                 headers={k: v for k, v in headers.items() if k.lower() not in _HOP})
    try:
        with opener.open(req, timeout=60) as r:
            status, hdrs, data = r.status, list(r.headers.items()), r.read()
    except urllib.error.HTTPError as e:
        status, hdrs, data = e.code, list(e.headers.items()), e.read()
    kept = []
    for k, v in hdrs:
        if k.lower() in _HOP or k.lower() == "set-cookie":
            continue
        if k.lower() == "location" and v.startswith("/") and not v.startswith("//"):
            v = "/demo" + v
        elif k.lower() == "location" and v.startswith(f"http://127.0.0.1:{port}/"):
            v = "/demo/" + v.split("/", 3)[3]
        kept.append((k, v))
    return status, kept, data


WAITING = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><meta http-equiv="refresh" content="2">
<title>NØMAÐ's demo</title><style>
body{{margin:0;min-height:100vh;display:grid;place-items:center;background:#0d0d1a;color:#e5e7eb;
font:16px/1.5 system-ui,sans-serif}} main{{max-width:30rem;padding:2rem;text-align:center}}
h1{{font-weight:300;letter-spacing:.3em;margin:0 0 .5rem}} p{{color:#9ca3af}} a{{color:#00BACF}}</style></head>
<body><main><h1>NØMAÐ</h1><p>{text}</p></main></body></html>"""


def making(s: Settings) -> str:
    span = "an hour" if s.minutes == 60 else (f"{s.minutes // 60} hours" if s.minutes % 60 == 0
                                             else f"{s.minutes} minutes")
    return (f"Making your demo: made-up people and machines, yours for {span}. "
            "It takes a moment (half a minute when it is made afresh).")


def page(text: str, status: int = 200):
    import html

    from fastapi.responses import HTMLResponse
    return HTMLResponse(WAITING.format(text=html.escape(text)), status_code=status,
                        headers={"Cache-Control": "no-store"})


def router(visits: Visits | None = None, settings=None, ready=None):
    """The /demo routes, for the Console's app (before its pages' catch-all)."""
    from fastapi import APIRouter
    from fastapi.responses import JSONResponse, RedirectResponse, Response
    from starlette.concurrency import run_in_threadpool
    visits = visits or VISITS
    settings = settings or current
    ready = ready or answers
    r = APIRouter()

    @r.get("/api/auth/demo-offer")
    def offer(request: Request):
        """Whether the sign-in page shows its quiet line to the demo: from campus, when it is on."""
        return {"offer": offered(request, settings()), "url": "/demo/"}

    @r.get("/demo")
    def to_demo():
        return RedirectResponse("/demo/", status_code=307)

    @r.post("/demo/_end")
    def end(request: Request):                    # a plain def: FastAPI runs it off the event loop
        """Ends the visitor's own demo now (it ends by itself too)."""
        ended = visits.end(request.cookies.get(COOKIE))
        resp = JSONResponse({"ended": ended})
        resp.delete_cookie(COOKIE, path="/demo")
        return resp

    async def through(path: str, request: Request):
        s = settings()
        api = path.startswith("api/")
        if not s.enabled:
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        if not on_campus(request.client.host if request.client else "", s):
            return (JSONResponse({"detail": "The demo is open from campus."}, status_code=403) if api else
                    page("NØMAÐ's demo is open from campus, and its VPN.", 403))
        visit = await run_in_threadpool(visits.get, request.cookies.get(COOKIE))
        if visit is None:
            if api:
                return JSONResponse({"detail": "This demo has ended: open it again from the sign-in page."},
                                    status_code=410)
            if path:                              # a page of an ended demo: a new one, from its start
                return RedirectResponse("/demo/", status_code=303)
            vid, visit = await run_in_threadpool(visits.start, s)
            if visit == "full":
                return page("The demo is full just now: everyone's copy is in use. Try again in a few minutes.",
                            503)
            if vid is None:
                return page("The demo can't start just now. The Console's log says why, for its staff.", 503)
            resp = page(making(s))
            resp.set_cookie(COOKIE, vid, path="/demo", httponly=True, samesite="lax",
                            secure=request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https",
                            max_age=s.minutes * 60)
            return resp
        if not await run_in_threadpool(ready, visit.port):
            return (JSONResponse({"detail": "The demo is starting."}, status_code=503) if api else
                    page(making(s)))
        body = await request.body()
        status, headers, data = await run_in_threadpool(
            _forward, visit.port, request.method, path, request.url.query, dict(request.headers), body)
        return Response(content=data, status_code=status, headers=dict(headers))

    # One route for each method, each with an id of its own (the schema's).
    for method in ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"):
        r.add_api_route("/demo/{path:path}", through, methods=[method], operation_id=f"demo_visit_{method.lower()}")
    return r
