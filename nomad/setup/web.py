# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""`nomad init --web` (1.72.0): setting nomad up in the browser.

    nomad init --web              then open the link it prints

A small web app on this machine only (127.0.0.1), with the Console's own
pages, walks through the same questions as the terminal's "my own lab", one
screen each, starting from what nomad finds by itself (nomad.setup.look).
Nothing is written before **Write it**: then nomad.toml (the old one kept
beside it), the collection's crontab line and the invitations, exactly as
the terminal wizard makes them (nomad.pi_lab). The setup app then stops and
the Console takes its place, on the same port, so the same address (and the
same ssh tunnel, from another computer) leads to it.

Who may use it: whoever holds the link's key, printed in the terminal of the
account that ran `nomad init --web`. The key travels after the link's "#",
which a browser never sends to a server, and the page then sends it in a
header with each request (X-Nomad-Setup). The app answers only to the names
of this machine's own loopback (a Host header naming anything else is
refused: no page elsewhere can reach it through DNS rebinding), refuses a
request sent from another page (Origin), and ends an hour after it starts.
"""
from __future__ import annotations

import hmac
import re
import secrets
import shlex
import shutil
import socket
import threading
import time
from dataclasses import asdict
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path

from nomad.setup import look as LK

LIFETIME = 3600                 # seconds the link works
MOST_MAILS = 5                  # test emails per setup
HEADER = "X-Nomad-Setup"
_EMAIL = re.compile(r"^[^@\s]{1,64}@[A-Za-z0-9.-]{1,253}\.[A-Za-z]{2,}$")
_PATH = re.compile(r"^/[A-Za-z0-9._/-]{0,255}$")
NAS_TYPES = ("zfs", "synology", "qnap", "nfs", "nas")


class SetupError(ValueError):
    """Something in the answers that can't be used, said plainly."""


class Session:
    """One setup: its key, what was found, what was written."""

    def __init__(self, config_file: Path, data_dir: Path, port: int, home: Path | None = None,
                 now=time.time):
        self.key = secrets.token_urlsafe(24)
        self.now = now
        self.started = now()
        self.config_file, self.data_dir, self.port = Path(config_file), Path(data_dir), int(port)
        self.home = home
        self.lock = threading.Lock()
        self.state = "idle"          # idle | looking | done | failed
        self.progress: list = []
        self.error = ""
        self.found: LK.Found | None = None
        self.written: dict | None = None
        self.lab = None              # the Lab written, for the Console's start
        self.mails = 0
        self.stop = lambda: None     # set by run(): ends the setup app
        self.demo = False            # the demo's walk-through (nomad.setup.tryout): writes nothing

    def expired(self) -> bool:
        return self.now() - self.started > LIFETIME

    def link(self) -> str:
        return f"http://localhost:{self.port}/setup#{self.key}"

    # ── looking around, in the background ─────────────────────────────
    def start_look(self, find=None) -> None:
        with self.lock:
            if self.state == "looking":
                return
            self.state, self.progress, self.error = "looking", [], ""
        find = find or LK.find

        def work():
            try:
                got = find(progress=self.progress.append)
                with self.lock:
                    self.found, self.state = got, "done"
            except Exception as e:                 # said on the page; asking still works
                with self.lock:
                    self.error, self.state = str(e)[:200], "failed"
        threading.Thread(target=work, daemon=True).start()


# ── What the page is sent ────────────────────────────────────────────

def machine_view(m: LK.Machine) -> dict:
    d = asdict(m)
    d["words"] = LK.describe(m)
    d["nas"] = list(LK.nas_kind(m)) if m.kind == "storage" else None
    return d


def look_view(s: Session) -> dict:
    out = {"state": s.state, "progress": list(s.progress), "error": s.error}
    f = s.found
    if s.state != "done" or not f:
        return out
    here = asdict(f.here)
    d = LK.wizard_defaults(f)
    d["other"] = [m.name for m in d.get("other", [])]
    d["nas_kinds"] = {k: list(v) for k, v in d.get("nas_kinds", {}).items()}
    out.update(here=here, machines=[machine_view(m) for m in f.machines], lab_name=f.lab_name,
               matches=[list(x) for x in f.matches], defaults=d,
               attached=[m.path for m in f.here.mounts if not m.network],
               report=LK.report(f))
    return out


# ── The answers, checked, as the terminal wizard's Lab ───────────────

def _names(values, what: str, rx) -> list:
    if not isinstance(values, list):
        raise SetupError(f"{what}: a list is expected")
    out = []
    for v in values:
        if not isinstance(v, str) or not rx.match(v):
            raise SetupError(f"{what}: {str(v)[:40]!r} isn't one")
        if v not in out:
            out.append(v)
    return out


def _text(answers: dict, key: str, limit: int = 200) -> str:
    v = answers.get(key, "")
    if v is None:
        return ""
    if not isinstance(v, (str, int)):
        raise SetupError(f"{key}: text is expected")
    return str(v).strip()[:limit]


def lab_from(answers: dict, s: Session, me: str, here: str):
    """pi_lab.Lab from the page's answers, checked as the terminal's are."""
    from nomad import pi_lab as P
    if not isinstance(answers, dict):
        raise SetupError("the answers are missing")
    name = " ".join(_text(answers, "name", 120).split())[:60]
    if not name:
        raise SetupError("The lab needs a name")
    pi = _text(answers, "pi", 64) or me
    if not P._NAME.match(pi):
        raise SetupError(f"{pi!r} isn't a username")
    groups = dict(s.found.here.groups) if s.found else {}
    group = _text(answers, "group", 64)
    members: list = []
    if group:
        if group not in groups:
            raise SetupError(f"{group!r} isn't one of your groups here")
        people = [p for p in groups[group] if p != pi]
    else:
        typed = [m for m in _names(answers.get("members") or [], "The lab's people", P._NAME) if m != pi]
        people = list(typed)
        group = P.slug(name)
        members = [pi] + typed
    machines = [m for m in _names(answers.get("machines") or [], "Machines", P._HOST)
                if m.split(".")[0] != here.split(".")[0]]
    nas = _names(answers.get("nas") or [], "Storage servers", P._HOST)
    kinds = {}
    for host, val in (answers.get("nas_kinds") or {}).items():
        if host not in nas:
            continue
        if not (isinstance(val, list) and len(val) == 2 and val[0] in NAS_TYPES
                and isinstance(val[1], list)):
            raise SetupError(f"{host}: its kind isn't one nomad reads")
        kinds[host] = [val[0], _names(val[1], f"{host}'s folders", _PATH)]
    attached = _names(answers.get("attached") or [], "Storage attached here", _PATH)
    condo_host = _text(answers, "condo_host", 300)
    if condo_host and not P._USER_HOST.match(condo_host):
        raise SetupError(f"{condo_host!r} isn't a login node (USER@HOST)")
    account, partition = _text(answers, "condo_account", 64), _text(answers, "condo_partition", 64)
    for v in (account, partition):
        if v and not P._NAME.match(v):
            raise SetupError(f"{v!r} isn't a Slurm name")
    usernames = []
    for row in answers.get("usernames") or []:
        if not (isinstance(row, list) and len(row) == 3 and all(isinstance(x, str) for x in row)
                and P._NAME.match(row[0]) and P._NAME.match(row[2])
                and re.match(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$", row[1])):
            raise SetupError("a username to match isn't one")
        usernames.append(tuple(row))
    email = _text(answers, "email", 254)
    if email and not _EMAIL.match(email):
        raise SetupError(f"{email!r} isn't an email address")
    mail_host = _text(answers, "mail_host", 253) if email else ""
    if mail_host and not P._HOST.match(mail_host):
        raise SetupError(f"{mail_host!r} isn't a mail server's name")
    try:
        mail_port = int(answers.get("mail_port") or (25 if mail_host in ("localhost", "127.0.0.1") else 587))
    except (TypeError, ValueError):
        raise SetupError("the mail server's port is a number") from None
    if not 1 <= mail_port <= 65535:
        raise SetupError("the mail server's port is between 1 and 65535")
    starttls = _text(answers, "mail_starttls", 20) or ("off" if mail_host in ("localhost", "127.0.0.1")
                                                         else "required")
    if starttls not in ("required", "if-offered", "off"):
        raise SetupError("starttls is required, if-offered or off")
    mail_from = _text(answers, "mail_from", 254) or email
    if mail_from and not _EMAIL.match(mail_from):
        raise SetupError(f"{mail_from!r} isn't an email address")
    gpu = bool(s.found and s.found.here.gpus)
    return P.Lab(name=name, group=group, pi=pi, members=members, people=people, machines=machines,
                 ssh_user=(_text(answers, "ssh_user", 64) or me) if machines else "", nas=nas,
                 nas_kinds=kinds, attached=attached, email=email, mail_host=mail_host,
                 mail_port=mail_port, mail_from=mail_from if mail_host else "",
                 mail_starttls=starttls, port=s.port, condo_host=condo_host, condo_account=account,
                 condo_partition=partition, gpu=gpu, usernames=usernames)


# ── Writing it, as the terminal wizard does ──────────────────────────

def write(lab, s: Session, here: str, me: str, run=None) -> dict:
    """nomad.toml (the one before kept beside it), the collection's crontab
    line, the invitations. What was done, for the page."""
    import subprocess

    from nomad import pi_lab as P
    from nomad.console import invites as I
    from nomad.console import serve as S
    run = run or subprocess.run
    text, said = P.config_text(lab, s.data_dir, s.config_file, here)
    s.config_file.parent.mkdir(parents=True, exist_ok=True)
    backup = ""
    if s.config_file.exists():
        b = s.config_file.with_name(s.config_file.name + f".bak-init-{datetime.now():%Y%m%d%H%M%S}")
        b.write_bytes(s.config_file.read_bytes())
        backup = str(b)
    s.config_file.write_text(text)
    nomad = " ".join(shlex.quote(c) for c in S.nomad_command())
    line = P.collect_line(nomad)
    said_cron = P.add_cron(line, run=run)
    cron = {"ok": "yourself" not in said_cron and "didn't take" not in said_cron,
            "said": said_cron.split(":")[0] if "yourself" in said_cron or "didn't take" in said_cron
            else said_cron, "line": line}
    base = f"http://localhost:{lab.port}"
    links, problems = [], []
    for who, role in [(lab.pi, "admin")] + [(p, "viewer") for p in lab.people]:
        try:
            got = I.make(who, role, by=me, home=s.home)
        except I.InviteError as e:
            problems.append(f"{who}: {e}")
            continue
        links.append({"username": who, "role": role, "link": I.link(base, got["token"]),
                      "expires": got["expires"], "tunnel": P.tunnel_line(who, here_fqdn(), lab.port)})
    usernames = ([f'{h} = {{ {w} = "{t}" }}' for h, w, t in lab.usernames] if lab.usernames else [])
    return {"config_file": str(s.config_file), "backup": backup, "said": said, "cron": cron,
            "links": links, "problems": problems, "tunnel": P.tunnel_line(lab.pi, here_fqdn(), lab.port),
            "port": lab.port, "condo_check": condo_line(lab), "usernames": usernames}


def here_fqdn() -> str:
    return socket.getfqdn() or socket.gethostname()


def condo_line(lab) -> str:
    if not lab.condo_host:
        return ""
    cmd = f"nomad lab condo-check {lab.condo_host}"
    if lab.condo_account:
        cmd += f" --account {lab.condo_account}"
    if lab.condo_partition:
        cmd += f" --partition {lab.condo_partition}"
    return cmd


def test_mail(s: Session, body: dict, send=None) -> dict:
    """One email to the address typed, through the server typed: does it go?"""
    from nomad import mail as M
    if s.mails >= MOST_MAILS:
        raise SetupError(f"{MOST_MAILS} test emails is the most for one setup")
    to = str(body.get("to") or "").strip()
    if not _EMAIL.match(to):
        raise SetupError(f"{to[:60]!r} isn't an email address")
    host = str(body.get("host") or "").strip()
    if not host or not re.match(r"^[A-Za-z0-9][A-Za-z0-9.-]{0,252}$", host):
        raise SetupError("the mail server's name is missing")
    sender = str(body.get("from") or to).strip()
    if not _EMAIL.match(sender):
        raise SetupError(f"{sender[:60]!r} isn't an email address")
    try:
        cfg = M.settings(None, {"host": host, "port": int(body.get("port") or 25),
                                "starttls": str(body.get("starttls") or ""), "from": sender})
    except (TypeError, ValueError) as e:
        raise SetupError(str(e)) from None
    if s.demo:                                   # the walk-through sends nothing
        return {"sent": False, "why": "this is the demo, which sends no email"}
    msg = EmailMessage()
    msg["To"], msg["Subject"] = to, "NØMAÐ: a test from its setup"
    msg.set_content(f"This is a test from nomad init --web on {here_fqdn()}.\n"
                    "If it reached you, the lab's alerts will too.\n")
    s.mails += 1
    try:
        (send or M.send)(msg, cfg)
    except Exception as e:                       # why, safely: no password is in it
        return {"sent": False, "why": M.failure_label(e)}
    return {"sent": True}


# ── The app ──────────────────────────────────────────────────────────

def make_app(s: Session, web: Path | None = None, run=None, find=None, probe=None, condo=None,
             send=None):
    from fastapi import FastAPI, HTTPException, Request
    from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
    from fastapi.staticfiles import StaticFiles

    from nomad.console import serve as SV
    web = Path(web or SV.WEB)
    hosts = {f"localhost:{s.port}", f"127.0.0.1:{s.port}", f"[::1]:{s.port}"}
    origins = {f"http://{h}" for h in hosts}
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    me, here = __import__("getpass").getuser(), socket.gethostname()

    @app.middleware("http")
    async def only_here(request: Request, call_next):
        if request.headers.get("host", "") not in hosts:
            return JSONResponse({"detail": "This setup answers on this machine's own address only."},
                                status_code=421)
        if request.url.path.startswith("/api/"):
            origin = request.headers.get("origin")
            if origin and origin not in origins:
                return JSONResponse({"detail": "Not from the setup's own page."}, status_code=403)
        if request.url.path.startswith("/api/setup/"):
            why = refused(s, request.headers.get(HEADER, ""))
            if why:
                return JSONResponse({"detail": why}, status_code=403)
        return await call_next(request)

    add_routes(app, s, me, here, here_fqdn(), run=run, find=find, probe=probe, condo=condo, send=send)

    @app.api_route("/api/{rest:path}", methods=["GET", "POST"])
    def nothing(rest: str):
        raise HTTPException(404, "Not Found")

    if (web / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=str(web / "assets")), name="assets")

    @app.get("/{path:path}")
    def page(path: str):
        if path != "setup":
            # the pages' own files (an icon, a font), else the setup page
            f = (web / path).resolve()
            if path and f.is_relative_to(web.resolve()) and f.is_file() and f.name != "index.html":
                return FileResponse(str(f))
            return RedirectResponse("/setup")
        index = web / "index.html"
        if not index.is_file():
            raise HTTPException(503, "The web pages aren't built in this install: use `nomad init`.")
        return FileResponse(str(index), headers={"Cache-Control": "no-store"})

    return app


def refused(s: Session, key: str) -> str:
    """Why a request with this key isn't answered ("" when it is)."""
    if not hmac.compare_digest(key.encode(), s.key.encode()):
        return "This setup link isn't right: open the whole link `nomad init --web` printed."
    if s.expired():
        return "This setup link has expired: run nomad init --web again."
    return ""


def add_routes(app, s: Session, me: str, here: str, fqdn: str, run=None, find=None, probe=None,
               condo=None, send=None, writer=None, dependencies=()):
    """The setup's /api/setup/* on APP: the setup app's own (make_app), and
    the demo's walk-through in the demo's Console (nomad.setup.tryout, with
    its own machines and a WRITER that writes nothing)."""
    from fastapi import APIRouter, Body, HTTPException

    router = APIRouter(prefix="/api/setup", dependencies=list(dependencies))
    writer = writer or write

    def _bad(e: Exception):
        raise HTTPException(status_code=400, detail=str(e))

    @router.get("/hello")
    def hello():
        return {"user": me, "host": here, "fqdn": fqdn, "port": s.port,
                "config_file": str(s.config_file), "exists": s.config_file.exists() and not s.demo,
                "left_s": max(0, int(LIFETIME - (s.now() - s.started))), "written": s.written,
                "demo": s.demo}

    @router.post("/look")
    def look_start():
        if s.written:
            raise HTTPException(409, "Set up already")
        s.start_look(find)
        return look_view(s)

    @router.get("/look")
    def look_now():
        return look_view(s)

    @router.post("/try")
    def try_one(body: dict = Body(...)):
        name = str(body.get("name") or "").strip()
        user = str(body.get("user") or "").strip()
        if not LK._HOSTNAME.match(name) or (user and not re.match(r"^[A-Za-z0-9_][A-Za-z0-9._-]{0,63}$", user)):
            raise HTTPException(400, f"{name[:60]!r} isn't a machine's name")
        old = next((m for m in (s.found.machines if s.found else []) if m.name == name), None)
        m = LK.Machine(name=name, sources=(old.sources if old else ["typed"]),
                       user=user or (old.user if old else ""))
        got = (probe or LK.probe_machine)(m)
        if s.found is not None:
            s.found.machines = [x for x in s.found.machines if x.name != name] + [got]
        return machine_view(got)

    @router.post("/condo-check")
    def condo_check(body: dict = Body(...)):
        from nomad.condo import access_check as C
        host = str(body.get("host") or "").strip()
        account = str(body.get("account") or "").strip() or None
        partition = str(body.get("partition") or "").strip() or None
        try:
            r = (condo or C.run_check)(host, account, partition, here=False, ask=None)
        except C.CheckError as e:
            _bad(e)
        return {"lines": C.report(r) + [""] + C.advice(r)}

    @router.post("/test-mail")
    def mail(body: dict = Body(...)):
        try:
            return test_mail(s, body, send)
        except SetupError as e:
            _bad(e)

    @router.post("/preview")
    def preview(body: dict = Body(...)):
        from nomad import pi_lab as P
        try:
            lab = lab_from(body.get("answers"), s, me, here)
            text, said = P.config_text(lab, s.data_dir, s.config_file, here)
        except (SetupError, ValueError) as e:
            _bad(e)
        return {"text": text, "said": said, "people": lab.people, "pi": lab.pi,
                "condo_check": condo_line(lab)}

    @router.post("/write")
    def write_it(body: dict = Body(...)):
        with s.lock:
            if s.written:
                raise HTTPException(409, "Set up already")
            try:
                lab = lab_from(body.get("answers"), s, me, here)
                done = writer(lab, s, here, me, run=run)
            except (SetupError, ValueError) as e:
                _bad(e)
            if s.demo:                        # the walk-through: written nowhere, kept by no one
                return done
            s.written, s.lab = done, lab
        threading.Timer(1.5, s.stop).start()      # then the Console takes the port
        return s.written

    app.include_router(router)
    return router


# ── Running it, then the Console ─────────────────────────────────────

def start_console(config_file: Path, port: int, echo=print, popen=None, run=None) -> str:
    """The Console on ``port`` now and at each start of the machine: systemd's
    user service where it keeps running without a sign-in, else the crontab's
    @reboot line and a Console started now, on its own."""
    import subprocess

    from nomad.console import serve as S
    run = run or subprocess.run
    if S.install_user_service(str(config_file), "127.0.0.1", port, echo=echo):
        return "systemd"
    # Without lingering, a user service stops at sign-out: the crontab instead,
    # and no unit left to start a second Console one day.
    if shutil.which("systemctl"):
        run(["systemctl", "--user", "disable", "--now", S.UNIT], capture_output=True, text=True)
    unit = Path.home() / ".config" / "systemd" / "user" / S.UNIT
    if unit.exists():
        unit.replace(unit.with_name(S.UNIT + ".bak"))
    line = S.cron_line(str(config_file), "127.0.0.1", port)
    how = "crontab"
    try:
        now = run(["crontab", "-l"], capture_output=True, text=True, timeout=10)
        have = now.stdout if now.returncode == 0 else ""
        if "console serve" not in have:
            w = run(["crontab", "-"], input=(have.rstrip("\n") + "\n" if have.strip() else "") + line + "\n",
                    capture_output=True, text=True, timeout=10)
            if w.returncode != 0:
                raise OSError(w.stderr)
    except (OSError, subprocess.TimeoutExpired):
        echo(f"  add this line to your crontab (crontab -e), so the Console starts with the machine:\n"
             f"      {line}")
        how = "now"
    log = Path.home() / ".local" / "share" / "nomad" / "console.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "ab") as out:
        (popen or subprocess.Popen)(S.serve_command(str(config_file), "127.0.0.1", port),
                                    stdout=out, stderr=out, stdin=subprocess.DEVNULL,
                                    start_new_session=True)
    return how


def run(config_file: Path, data_dir: Path, port: int | None, echo=print) -> int:
    """`nomad init --web`: the setup app until it is written (or Ctrl-C),
    then the Console in its place."""
    import uvicorn

    from nomad.console import serve as S
    gone = S.missing_packages()
    if gone:
        echo(f"  The setup in the browser needs the Console's packages ({', '.join(gone)}):")
        echo(f"      {S.EXTRA}")
        echo("  or answer in the terminal:  nomad init")
        return 1
    if not S.web_built():
        echo("  The web pages aren't built in this install (a source checkout?): use  nomad init")
        return 1
    port = port or LK.free_port() or 8000
    s = Session(config_file, data_dir, port)
    app = make_app(s)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    s.stop = lambda: setattr(server, "should_exit", True)
    me, here = __import__("getpass").getuser(), here_fqdn()
    echo("")
    echo("  NØMAÐ's setup, in the browser: open this link (it works for an hour, on this machine):")
    echo("")
    echo(f"      {s.link()}")
    echo("")
    echo("  From another computer, first, in a terminal there:")
    echo(f"      ssh -N -L {port}:localhost:{port} {me}@{here}")
    echo("  then the same link in that computer's browser. Ctrl-C here stops the setup.")
    echo("")
    server.run()
    if not s.written:
        echo("  Stopped: nothing was written.")
        return 0
    echo(f"  Written: {s.written['config_file']}")
    how = start_console(s.config_file, s.lab.port, echo=echo)
    echo({"systemd": "  The Console is starting on the same address (and with the machine, as a "
                     "service of yours): the page in the browser leads on.",
          "crontab": "  The Console is starting on the same address (and with the machine, from "
                     "your crontab): the page in the browser leads on.",
          "now": "  The Console is starting on the same address: the page in the browser leads on. "
                 "It starts with the machine once the line above is in your crontab."}[how])
    return 0
