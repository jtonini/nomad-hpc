# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""`nomad init --web` (1.72.0): setting nomad up in the browser.

    nomad init --web              the browser opens on it (else: the link it prints)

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

What was there before (1.85.0, `earlier`): a lab's settings from an earlier
setup are replaced only by **Write it** (kept beside the new ones), its
database is kept and its people's roles given again; settings that set up
more than a lab (a cluster's, a hub's) stop it before it starts, unless
--force. This account's Console, if it has one, keeps its port: the setup
runs beside it while it is running, and it restarts with the new settings.
The demo (~/nomad-demo) is apart and stays as it is. The browser opens by
itself where one is in front of the person (`open_browser`), through a file
only this account can read, so the key is on no command line.
"""
from __future__ import annotations

import hmac
import os
import re
import secrets
import shlex
import shutil
import socket
import subprocess
import threading
import time
from dataclasses import asdict, dataclass, field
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
# What a lab's setup writes (nomad.pi_lab.config_text): settings with more
# than this are a cluster's, a hub's or a site's, not a lab's.
LAB_SECTIONS = ("general", "database", "collectors", "alerts", "mail", "support", "console")
SLURM_READINGS = ("slurm", "node_state", "job_metrics")
_PORT_ARG = re.compile(r"(?:^|\s)--port[ =](\d{2,5})(?=\s|$)")


class SetupError(ValueError):
    """Something in the answers that can't be used, said plainly."""


@dataclass
class Earlier:
    """What this account had before the setup (1.85.0): what it keeps,
    replaces, or leaves apart."""
    config: str = ""             # "" none; "lab" an earlier lab setup's; "plain" a small one of
                                 # the person's own; "other" more than a lab's (a cluster's, a hub's)
    lab: str = ""                # the lab's name, as its settings show it
    written: str = ""            # when the earlier setup wrote them ("2026-12-01 14:03")
    left_out: list = field(default_factory=list)   # in them, not in the new ones (in words)
    roles: list = field(default_factory=list)      # [(username, role)] given again
    db: str = ""                 # the database they read, when there is one: kept
    db_bytes: int = 0
    db_setting: str = ""         # [database] path for the new settings, so they read it on
    console_port: int | None = None   # this account's Console
    console_how: str = ""        # "systemd" or "crontab": how it starts with the machine; "running"
    console_up: bool = False     # answering now
    demo: str = ""               # the demo's folder, when `nomad demo` made one
    # What the page starts from, beside what it finds (a lab's machines may
    # have been added since, by `nomad lab add-machine`).
    email: str = ""
    machines: list = field(default_factory=list)   # the lab's workstations, by name
    nas: list = field(default_factory=list)        # [[name, type, [folders]]]


def _beyond_a_lab(data: dict) -> list:
    """What these settings set up beyond what a lab's setup writes, in words."""
    out = [f"[{k}]" for k in data if k not in LAB_SECTIONS]
    col = data.get("collectors") if isinstance(data.get("collectors"), dict) else {}
    if any(isinstance(col.get(k), dict) and col[k].get("enabled") for k in SLURM_READINGS):
        out.append("Slurm's readings ([collectors.slurm])")
    console = data.get("console") if isinstance(data.get("console"), dict) else {}
    labs = console.get("labs") if isinstance(console.get("labs"), dict) else {}
    leads = labs.get("leads") if isinstance(labs.get("leads"), dict) else {}
    groups = {g for v in leads.values() if isinstance(v, list) for g in v}
    if len(groups) > 1:
        out.append(f"{len(groups)} labs ([console.labs])")
    return out


def earlier(config_file: Path, data_dir: Path, home: Path | None = None, run=None,
            answers=None) -> Earlier:
    """What was there before: the settings and their database, this account's
    Console, the demo. Read only. ANSWERS(port) says whether this account's
    Console answers on a port (tests give their own)."""
    from nomad.config.edit import loads
    from nomad.config.roles import LISTS
    run = run or subprocess.run
    home = Path(home or Path.home())
    e = Earlier()
    config_file = Path(config_file)
    if config_file.is_file():
        text = config_file.read_text(errors="replace")
        head = text.splitlines()[:2]
        try:
            data = loads(text)
        except Exception:
            data = None
        if data is None:
            e.config, e.left_out = "other", ["it can't be read as TOML"]
        else:
            e.left_out = _beyond_a_lab(data)
            ours = bool(head) and "(my own lab)" in head[0]
            e.config = "lab" if ours else ("other" if e.left_out else "plain")
            support = data.get("support") if isinstance(data.get("support"), dict) else {}
            console = data.get("console") if isinstance(data.get("console"), dict) else {}
            brand = console.get("branding") if isinstance(console.get("branding"), dict) else {}
            e.lab = str(support.get("team") or brand.get("institution") or "")[:60]
            when = re.match(r"^# (\d{4}-\d{2}-\d{2} \d{2}:\d{2})\.", head[1]) if len(head) > 1 else None
            e.written = when.group(1) if when else ""
            roles = console.get("roles") if isinstance(console.get("roles"), dict) else {}
            e.roles = [(str(u), r) for r in LISTS for u in (roles.get(r) or []) if isinstance(u, str)]
            if e.config != "other":
                _starting_points(e, data)
                from nomad.cli import get_db_path
                try:
                    db = get_db_path(data)
                except Exception:
                    db = None
                if db is not None and db.is_file():
                    e.db, e.db_bytes = str(db), db.stat().st_size
                    inside = db.parent.resolve() == Path(data_dir).expanduser().resolve()
                    e.db_setting = db.name if inside else str(db)
    e.console_port, e.console_how = console_of(home, run)
    if e.console_port:
        e.console_up = (answers or console_answers)(e.console_port)
    if (home / "nomad-demo" / "nomad_demo.db").is_file():
        e.demo = str(home / "nomad-demo")
    return e


def _get(d, *keys):
    for k in keys:
        d = d.get(k) if isinstance(d, dict) else None
    return d


def _starting_points(e: Earlier, data: dict) -> None:
    """The earlier lab's email, machines and storage, for the page to start from."""
    sent = _get(data, "alerts", "email", "recipients")
    email = sent[0] if isinstance(sent, list) and sent else _get(data, "support", "email")
    e.email = email if isinstance(email, str) and _EMAIL.match(email) else ""
    for w in _get(data, "collectors", "workstation", "workstations") or []:
        name = _get(w, "hostname")
        if isinstance(name, str) and LK._HOSTNAME.match(name) and name not in e.machines:
            e.machines.append(name)
    for d in _get(data, "collectors", "storage", "storage_devices") or []:
        name, kind, paths = _get(d, "hostname"), _get(d, "type"), _get(d, "paths")
        if isinstance(name, str) and LK._HOSTNAME.match(name) and kind in NAS_TYPES:
            e.nas.append([name, kind, [x for x in paths or [] if isinstance(x, str) and _PATH.match(x)]
                          if isinstance(paths, list) else []])


def console_of(home: Path, run=None) -> tuple:
    """(port, how) of this account's Console, as its systemd unit or its
    crontab starts it with the machine; (None, "") without one."""
    from nomad.console import serve as S
    run = run or subprocess.run
    unit = Path(home) / ".config" / "systemd" / "user" / S.UNIT
    if unit.is_file():
        for line in unit.read_text(errors="replace").splitlines():
            m = _PORT_ARG.search(line) if line.startswith("ExecStart=") and " console serve" in line else None
            if m:
                return int(m.group(1)), "systemd"
    try:
        r = run(["crontab", "-l"], capture_output=True, text=True, timeout=10)
        lines = r.stdout.splitlines() if r.returncode == 0 else []
    except (OSError, subprocess.TimeoutExpired):
        lines = []
    for line in lines:
        m = _PORT_ARG.search(line) if line.lstrip().startswith("@reboot") and " console serve" in line else None
        if m:
            return int(m.group(1)), "crontab"
    for port in running_consoles():                 # started by hand, or where no crontab was taken
        return port, "running"
    return None, ""


def running_consoles() -> list:
    """The ports of this account's own `nomad console serve` running now
    (none when the processes can't be read here: 1.86.1)."""
    import psutil
    out = []
    try:
        for p in psutil.process_iter(["cmdline", *_owned_attrs()]):
            try:
                cmd = p.info.get("cmdline") or []
                if not _is_mine(p.info) or "console" not in cmd or "serve" not in cmd:
                    continue
                at = cmd.index("--port") if "--port" in cmd else -1
                if 0 <= at < len(cmd) - 1 and cmd[at + 1].isdigit() and int(cmd[at + 1]) not in out:
                    out.append(int(cmd[at + 1]))
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
    except Exception:                    # an account psutil can't name (no Unix accounts module)
        return []
    return sorted(out)


def console_answers(port: int, timeout: float = 2.0) -> bool:
    """Whether a Console answers on this machine's PORT now."""
    import json
    import urllib.request
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://127.0.0.1:{int(port)}/api/health", timeout=timeout) as r:
            return json.load(r).get("service") == "nomad-console"
    except Exception:
        return False


def earlier_lines(e: Earlier, config_file: Path) -> list:
    """What was there, and what happens to it, in words (the terminal's)."""
    out = []
    if e.config == "lab":
        who = f"{e.lab}'s" if e.lab else "your lab's"
        out.append(f"{who} settings{f' from {e.written}' if e.written else ''} ({config_file}): replaced "
                   "only when you write the new ones, and kept beside them")
    elif e.config == "plain":
        out.append(f"your settings ({config_file}): replaced only when you write the new ones, and kept "
                   "beside them")
    elif e.config == "other":
        out.append(f"{config_file}: replaced when you write the new ones (--force), and kept beside them")
    if e.left_out and e.config != "":
        out.append(f"  not in the new ones, so copy them back from the one kept if you need them: "
                   f"{', '.join(e.left_out)}")
    admins = [u for u, r in e.roles if r == "admin"]
    others = [f"{u} ({r})" for u, r in e.roles if not (r == "admin" and len(admins) == 1)]
    if others and e.config in ("lab", "plain"):
        out.append(f"  given again in the new ones: the Console roles of {', '.join(others)}")
    if e.db:
        out.append(f"its readings so far ({Path(e.db).name}, {_size(e.db_bytes)}): kept, and read on")
    if e.console_port:
        out.append(f"its Console, on port {e.console_port}: "
                   + ("it keeps running while you set up, and starts again with the new settings"
                      if e.console_up else "it starts again with the new settings, on the same port"))
    if e.demo:
        out.append(f"the demo in {e.demo}: apart from this, and left as it is; nothing from it reaches "
                   "your lab")
    return out


def earlier_view(e: Earlier) -> dict:
    """What the page shows of it: no roles' names beyond what the terminal
    says, and the database by its file's name."""
    d = asdict(e)
    d["db"] = Path(e.db).name if e.db else ""
    d["db_size"] = _size(e.db_bytes) if e.db else ""
    admins = [u for u, r in e.roles if r == "admin"]
    d["roles"] = [[u, r] for u, r in e.roles if not (r == "admin" and len(admins) == 1)] \
        if e.config in ("lab", "plain") else []
    d.pop("db_bytes", None)
    d.pop("db_setting", None)
    return d


def _size(n: int) -> str:
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "bytes" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


class Session:
    """One setup: its key, what was found, what was written."""

    def __init__(self, config_file: Path, data_dir: Path, port: int, home: Path | None = None,
                 now=time.time, console_port: int | None = None, before: Earlier | None = None):
        self.key = secrets.token_urlsafe(24)
        self.now = now
        self.started = now()
        self.config_file, self.data_dir, self.port = Path(config_file), Path(data_dir), int(port)
        # The Console's port: this setup's own, unless the account has a
        # Console already, which keeps its own (1.85.0).
        self.console_port = int(console_port or port)
        self.before = before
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
                 mail_starttls=starttls, port=s.console_port, condo_host=condo_host, condo_account=account,
                 condo_partition=partition, gpu=gpu, usernames=usernames,
                 db=s.before.db_setting if s.before and s.before.config in ("lab", "plain") else "")


def settings_text(lab, s: Session, here: str) -> tuple:
    """The new nomad.toml, as written and as previewed: the roles the earlier
    settings gave others given again (1.85.0)."""
    from nomad import pi_lab as P
    before = s.before if s.before and s.before.config in ("lab", "plain") else None
    return P.config_text(lab, s.data_dir, s.config_file, here, roles=before.roles if before else ())


# ── Writing it, as the terminal wizard does ──────────────────────────

def write(lab, s: Session, here: str, me: str, run=None) -> dict:
    """nomad.toml (the one before kept beside it), the collection's crontab
    line, the invitations. What was done, for the page."""
    from nomad import pi_lab as P
    from nomad.console import invites as I
    from nomad.console import serve as S
    run = run or subprocess.run
    text, said = settings_text(lab, s, here)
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
    links, problems, known = [], [], []
    for who, role in [(lab.pi, "admin")] + [(p, "viewer") for p in lab.people]:
        if I.has_password(who, home=s.home):      # set up before: they sign in as they did
            known.append(who)
            continue
        try:
            got = I.make(who, role, by=me, home=s.home)
        except I.InviteError as e:
            problems.append(f"{who}: {e}")
            continue
        links.append({"username": who, "role": role, "link": I.link(base, got["token"]),
                      "expires": got["expires"], "tunnel": P.tunnel_line(who, here_fqdn(), lab.port)})
    usernames = ([f'{h} = {{ {w} = "{t}" }}' for h, w, t in lab.usernames] if lab.usernames else [])
    return {"config_file": str(s.config_file), "backup": backup, "said": said, "cron": cron,
            "links": links, "problems": problems, "known": known, "pi": lab.pi,
            "tunnel": P.tunnel_line(lab.pi, here_fqdn(), lab.port), "port": lab.port,
            "condo_check": condo_line(lab), "usernames": usernames, "db": lab.db}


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
        before = s.before if s.before and not s.demo else None
        return {"user": me, "host": here, "fqdn": fqdn, "port": s.port, "console_port": s.console_port,
                # The demo's file is made up: never looked for (1.87.2: a visitor's
                # demo can't see /home, where looking raises rather than answers).
                "config_file": str(s.config_file), "exists": (not s.demo) and s.config_file.exists(),
                "left_s": max(0, int(LIFETIME - (s.now() - s.started))), "written": s.written,
                "demo": s.demo, "earlier": earlier_view(before) if before else None}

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
        try:
            lab = lab_from(body.get("answers"), s, me, here)
            text, said = settings_text(lab, s, here)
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

def _owned_attrs() -> list:
    """What psutil reads to tell this account's processes: uids on a Unix,
    the user's name on Windows (which has no uids: 1.86.0)."""
    return ["uids"] if hasattr(os, "getuid") else ["username"]


def _is_mine(info: dict) -> bool:
    if hasattr(os, "getuid"):
        uids = info.get("uids")
        return uids is not None and uids.real == os.getuid()
    import getpass
    name = str(info.get("username") or "")
    return bool(name) and name.split("\\")[-1].lower() == getpass.getuser().lower()


def stop_consoles(ports, wait: float = 10.0) -> int:
    """This account's own `nomad console serve` on these PORTS, stopped (an
    earlier setup's, or the crontab's): they read their settings when they
    start, so new settings need a new start. How many."""
    import psutil
    wanted = {str(p) for p in ports if p}
    gone = []
    for p in psutil.process_iter(["pid", "cmdline", *_owned_attrs()]):
        try:
            cmd = p.info.get("cmdline") or []
            if p.pid == os.getpid() or not cmd or not _is_mine(p.info):
                continue
            at = cmd.index("--port") if "--port" in cmd else -1
            if "console" in cmd and "serve" in cmd and 0 <= at < len(cmd) - 1 and cmd[at + 1] in wanted:
                p.terminate()
                gone.append(p)
        except (psutil.NoSuchProcess, psutil.AccessDenied, ValueError):
            continue
    if gone:
        _done, alive = psutil.wait_procs(gone, timeout=wait)
        for p in alive:
            try:
                p.kill()
            except psutil.NoSuchProcess:
                pass
    return len(gone)


def start_console(config_file: Path, port: int, echo=print, popen=None, run=None, stop=None,
                  was: int | None = None) -> str:
    """The Console on ``port`` now and at each start of the machine: systemd's
    user service where it keeps running without a sign-in, else the crontab's
    @reboot line and a Console started now, on its own. One already running
    (on ``port``, or on ``was`` before) starts again, with the new settings."""
    from nomad.console import serve as S
    run = run or subprocess.run
    (stop or stop_consoles)({port, was})          # the one before, wherever it was started from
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
        # The line before goes (another port, other settings): one Console starts with the machine.
        keep = [x for x in have.splitlines() if not (x.lstrip().startswith("@reboot") and " console serve" in x)]
        want = "\n".join(keep + [line]) + "\n"
        if want.strip() != have.strip():
            w = run(["crontab", "-"], input=want, capture_output=True, text=True, timeout=10)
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


# ── The browser ──────────────────────────────────────────────────────

_SNAP = re.compile(r"^([a-z0-9][a-z0-9-]*)_[A-Za-z0-9._-]+\.desktop$")
_FLATPAK = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*(\.[A-Za-z0-9_-]+){2,}\.desktop$")
TEXT_BROWSERS = ("lynx", "w3m", "links", "links2", "elinks", "www-browser", "browsh")


def browser_why_not(env=None, platform: str | None = None, release: str | None = None) -> str:
    """"" where a browser opened here is in front of the person; else why
    not, in words."""
    import platform as _platform
    import sys

    from nomad.console.launch import browser_here
    env = os.environ if env is None else env
    platform = sys.platform if platform is None else platform
    if env.get("SSH_CONNECTION") or env.get("SSH_TTY"):
        return "you are signed in to this machine over ssh"
    if not browser_here(env, platform):
        return "this machine shows no desktop here"
    release = _platform.release() if release is None else release
    if platform.startswith("linux") and "microsoft" in release.lower():
        return "Windows' browser can't open this machine's files (WSL)"
    return ""


def _default_browser(run, platform: str) -> str:
    """The desktop's default browser, as xdg-settings names it (Linux)."""
    if not platform.startswith("linux") or not shutil.which("xdg-settings"):
        return ""
    try:
        r = run(["xdg-settings", "get", "default-web-browser"], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return (r.stdout or "").strip() if r.returncode == 0 else ""


def opener_folder(data_dir: Path, env=None, platform: str | None = None, run=None,
                  home: Path | None = None) -> tuple:
    """(folder, why): where the file that opens the setup can go, for this
    desktop's browser to read it; (None, why) where it can't. A snap's
    browser (Ubuntu's Firefox) reads only its own folder of the home."""
    import sys
    env = os.environ if env is None else env
    platform = sys.platform if platform is None else platform
    home = Path(home or Path.home())
    name = _default_browser(run or subprocess.run, platform)
    snap = _SNAP.match(name)
    if snap:
        mine = home / "snap" / snap.group(1) / "common"
        return (mine, "") if mine.is_dir() else (None, "your browser is a snap that can't open the file")
    if _FLATPAK.match(name):
        return None, "your browser runs in a sandbox (Flatpak) that can't open the file"
    runtime = env.get("XDG_RUNTIME_DIR")
    if platform.startswith("linux") and runtime and Path(runtime).is_dir():
        return Path(runtime), ""
    return Path(data_dir), ""


def opener_page(link: str) -> str:
    """The page that leads to the setup: the key is in this file only."""
    import html
    import json
    return ("<!doctype html>\n<html><head><meta charset=\"utf-8\">"
            f"<meta http-equiv=\"refresh\" content=\"1;url={html.escape(link, quote=True)}\">"
            "<title>NØMAÐ's setup</title></head>\n<body><p>Opening "
            f"<a href=\"{html.escape(link, quote=True)}\">NØMAÐ's setup</a>…</p>\n"
            f"<script>window.location.replace({json.dumps(link)})</script></body></html>\n")


def open_browser(link: str, data_dir: Path, env=None, platform: str | None = None, run=None,
                 browser=None, home: Path | None = None, release: str | None = None) -> tuple:
    """(opened, why, folder): the browser here opened on LINK, through a
    page in a folder only this account can read, so the key is on no command
    line (where everyone on the machine could read it). FOLDER goes when the
    setup ends."""
    import tempfile
    import webbrowser
    why = browser_why_not(env, platform, release)
    if why:
        return False, why, None
    base, why = opener_folder(data_dir, env=env, platform=platform, run=run, home=home)
    if base is None:
        return False, why, None
    try:
        b = browser or webbrowser.get()
    except webbrowser.Error:
        return False, "no browser is set up here", None
    if Path(str(getattr(b, "name", "") or "")).name in TEXT_BROWSERS:
        return False, "the only browser here works in the terminal", None
    try:
        base.mkdir(parents=True, exist_ok=True)
        folder = Path(tempfile.mkdtemp(prefix="nomad-setup-", dir=str(base)))      # 0700
        page = folder / "open.html"
        fd = os.open(page, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(opener_page(link))
    except OSError as e:
        return False, f"the file that opens it couldn't be written ({e.strerror or e})", None
    try:
        opened = bool(b.open(page.as_uri()))
    except Exception:
        opened = False
    if not opened:
        shutil.rmtree(folder, ignore_errors=True)
        return False, "the browser didn't start", None
    return True, "", folder


# ── `nomad init --web` ───────────────────────────────────────────────

def choose_ports(port: int | None, before: Earlier, free=None) -> tuple:
    """(the setup's port, the Console's): the Console keeps the port it has
    (1.85.0), and the setup runs on it while it is free, beside it while
    the Console runs there. PORT (--web-port) is the Console's."""
    free = free or (lambda p: LK.free_port(p, p) == p)
    console_port = port or before.console_port
    ours = bool(before.console_up and console_port and console_port == before.console_port)
    if port and not free(port) and not ours:
        raise SetupError(f"Port {port} is in use here: choose another with --web-port, or leave it out.")
    if not port and console_port and not ours and not free(console_port):
        console_port = None                      # something else has it now: the Console gets another
    setup_port = console_port if console_port and free(console_port) else (LK.free_port() or 8000)
    return setup_port, console_port or setup_port


def run(config_file: Path, data_dir: Path, port: int | None, echo=print, force: bool = False,
        browser: bool = True, before: Earlier | None = None, opener=None) -> int:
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
    before = before or earlier(config_file, data_dir)
    if before.config == "other" and not force:
        echo("")
        echo(f"  {config_file} sets up more than a lab: {', '.join(before.left_out)}.")
        echo("  The setup in the browser writes a lab's settings in its place, so it stops here: "
             "nothing was changed.")
        echo("  To write a lab's settings anyway (that file kept beside them):  nomad init --web --force")
        return 1
    try:
        setup_port, console_port = choose_ports(port, before)
    except SetupError as e:
        echo(f"  {e}")
        return 1
    s = Session(config_file, data_dir, setup_port, console_port=console_port, before=before)
    app = make_app(s)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=setup_port, log_level="warning"))
    s.stop = lambda: setattr(server, "should_exit", True)
    me, here = __import__("getpass").getuser(), here_fqdn()
    echo("")
    lines = earlier_lines(before, config_file)
    if lines:
        echo("  Already here:")
        for line in lines:
            echo(f"    {line}" if line.startswith("  ") else f"  - {line}")
        echo("")
    opened, why, folder = (opener or open_browser)(s.link(), data_dir) if browser else (False, "", None)
    if opened:
        echo("  NØMAÐ's setup is opening in your browser. If it doesn't show, open this link")
        echo("  (it works for an hour, on this machine):")
    else:
        echo("  NØMAÐ's setup, in the browser: open this link (it works for an hour, on this machine):")
    echo("")
    echo(f"      {s.link()}")
    echo("")
    if why:
        echo(f"  (Not opened here: {why}.)")
    if not opened:
        echo("  From another computer, first, in a terminal there:")
        echo(f"      ssh -N -L {setup_port}:localhost:{setup_port} {me}@{here}")
        echo("  then the same link in that computer's browser.")
    echo("  Ctrl-C here stops the setup.")
    echo("")
    try:
        server.run()
    finally:
        if folder is not None:
            shutil.rmtree(folder, ignore_errors=True)
    if not s.written:
        echo("  Stopped: nothing was written.")
        return 0
    echo(f"  Written: {s.written['config_file']}")
    how = start_console(s.config_file, s.lab.port, echo=echo, was=before.console_port)
    where = ("on the same address" if s.lab.port == setup_port
             else f"at http://localhost:{s.lab.port}/, its own address")
    echo({"systemd": f"  The Console is starting {where} (and with the machine, as a "
                     "service of yours): the page in the browser leads on.",
          "crontab": f"  The Console is starting {where} (and with the machine, from "
                     "your crontab): the page in the browser leads on.",
          "now": f"  The Console is starting {where}: the page in the browser leads on. "
                 "It starts with the machine once the line above is in your crontab."}[how])
    return 0
