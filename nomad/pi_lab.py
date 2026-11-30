# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""`nomad init`, "my own lab": NØMAÐ run by a lab's PI for their lab (1.68.0).

One of the lab's machines, as a normal account, reads the lab's other
machines and its storage over ssh every 5 minutes, keeps the readings, and
serves the Console for the lab: the PI sees the whole lab, each person their
own work. Nothing is installed on the other machines and nothing needs root.
The computing center's part (a cluster's Slurm) stays theirs: a condo node is
reached through what the PI's own account may do there, which
`nomad lab condo-check` finds out.

The wizard asks for the lab's name, the PI's username, who is in the lab (a
group on this machine, or usernames typed in), the lab's other machines, its
storage, a condo node if there is one, and where alerts go. It then writes
nomad.toml (the lab, its machines and storage through `nomad lab`'s own
functions; the PI an administrator of the Console), adds the collection's
crontab line, starts the Console with the machine, and makes the invitation
links: the PI's own first, then one for each person in the lab.

`ask` holds the questions, `config_text` the file, `finish` what is done
after; each takes what it uses (the prompts, the machine's answers) so that
it can be tried without a terminal.
"""
from __future__ import annotations

import getpass
import json
import re
import shlex
import shutil
import socket
import subprocess
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from nomad.config.edit import TomlEdit, loads

_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._-]{0,63}$")
_HOST = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._-]{0,252}$")
_USER_HOST = re.compile(r"^([A-Za-z0-9_][A-Za-z0-9._-]{0,63}@)?[A-Za-z0-9][A-Za-z0-9.-]{0,252}$")
DEFAULT_PORT = 8000
STAFF = "the lab's administrators"
STATE_KEY = "pi_lab"


@dataclass
class Lab:
    name: str                                   # how the lab is shown: "Smith Lab"
    group: str                                  # the lab's group: one here, or made from its name
    pi: str                                     # the PI's username here
    members: list = field(default_factory=list)  # typed in ([collectors.groups] lists); [] for a group here
    people: list = field(default_factory=list)   # everyone to invite (the PI apart)
    machines: list = field(default_factory=list)  # the lab's other machines
    ssh_user: str = ""                          # how this machine signs in to them
    nas: list = field(default_factory=list)      # storage servers (ZFS), read over ssh
    attached: list = field(default_factory=list)  # folders on storage attached to this machine
    email: str = ""                             # alerts by email, to the PI
    mail_host: str = ""
    mail_port: int = 587
    mail_from: str = ""
    port: int = DEFAULT_PORT                    # the Console's
    condo_host: str = ""                        # USER@login node, or ""
    condo_account: str = ""
    condo_partition: str = ""
    gpu: bool = False


class Look:
    """What the wizard asks this machine. Tests give their own."""

    def whoami(self) -> str:
        return getpass.getuser()

    def hostname(self) -> str:
        return socket.gethostname()

    def fqdn(self) -> str:
        """This machine's full name, as people's computers reach it."""
        return socket.getfqdn() or socket.gethostname()

    def _out(self, cmd, timeout=15) -> str | None:
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return r.stdout if r.returncode == 0 else None

    def groups_of(self, user: str) -> list:
        """[(group, [members])]: the groups ``user`` is in here that list
        people (at GID 1000 or above), the largest first."""
        names = (self._out(["id", "-Gn", user]) or "").split()
        found = []
        for g in names:
            line = (self._out(["getent", "group", g]) or "").strip()
            parts = line.split(":")
            if len(parts) < 4:
                continue
            try:
                gid = int(parts[2])
            except ValueError:
                continue
            members = [m for m in parts[3].split(",") if m]
            if gid >= 1000 and members:
                found.append((g, members))
        return sorted(found, key=lambda x: (-len(x[1]), x[0]))

    def ssh_ok(self, user: str, host: str) -> bool:
        target = f"{user}@{host}" if user else host
        return self._out(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
                          "-o", "StrictHostKeyChecking=accept-new", target, "true"], timeout=20) is not None

    def mounts(self) -> list:
        """Folders that look like storage attached here (not the system's)."""
        out = self._out(["df", "--output=target"]) or ""
        skip = ("/", "/boot", "/boot/efi", "/home", "/tmp", "/var", "/usr", "/opt", "/snap")
        found = []
        for line in out.splitlines()[1:]:
            p = line.strip()
            if (p and p not in skip and not p.startswith(("/sys", "/proc", "/dev", "/run", "/snap/",
                                                          "/var/", "/boot/")) and p not in found):
                found.append(p)
        return found

    def has_gpu(self) -> bool:
        return shutil.which("nvidia-smi") is not None


def slug(name: str) -> str:
    """A group's name from the lab's: "Smith Lab" -> "smith-lab"."""
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return (s or "lab")[:32]


def _words(text: str) -> list:
    return [w for w in re.split(r"[\s,]+", text or "") if w]


def _names(text: str, what: str, rx=_NAME) -> tuple[list, list]:
    good, bad = [], []
    for w in _words(text):
        (good if rx.match(w) else bad).append(w)
    return list(dict.fromkeys(good)), bad


# ── The questions ────────────────────────────────────────────────────

def ask(prompt, confirm, echo, look: Look, saved: dict | None = None) -> Lab:
    """The lab, as the PI describes it. prompt/confirm/echo as click's."""
    head = lambda t: (echo(""), echo(f"  ━━ {t} ━━"), echo(""))  # noqa: E731
    me = look.whoami()
    here = look.hostname()
    echo("")
    echo(f"  NØMAÐ will run here, on {here}, as {me}: it reads the lab's machines")
    echo("  and storage every 5 minutes and serves the Console for the lab. Leave")
    echo("  this machine on: readings stop while it is off. Nothing is installed")
    echo("  on the other machines, and nothing here needs root.")

    head("1. The lab")
    name = ""
    while not name.strip():
        name = prompt("  The lab's name, as people should see it (e.g. Smith Lab)")
    name = " ".join(name.split())[:60]
    pi = ""
    while not _NAME.match(pi):
        pi = prompt("  Your username on the lab's machines (you lead the lab)", default=me).strip()

    head("2. Who is in the lab")
    groups = look.groups_of(pi)
    members, people, group = [], [], ""
    if groups:
        echo("  Groups on this machine that you are in:")
        for i, (g, ms) in enumerate(groups[:9], 1):
            echo(f"    {i}) {g}  ({len(ms)} {'person' if len(ms) == 1 else 'people'})")
        other = min(len(groups), 9) + 1
        echo(f"    {other}) none of these: I'll type the lab's usernames")
        echo("")
        pick = prompt("  The lab's group", type=int, default=1)
        if 1 <= pick < other:
            group, people = groups[pick - 1][0], [p for p in groups[pick - 1][1] if p != pi]
    if not group:
        echo("  The lab's people by their usernames on the lab's machines, separated by")
        echo("  spaces or commas. You can add more later (nomad.toml, [collectors.groups]).")
        while True:
            members, bad = _names(prompt("  Usernames", default="", show_default=False), "username")
            if not bad:
                break
            echo(f"  Not usernames: {', '.join(bad)}")
        members = [m for m in members if m != pi]
        people = list(members)
        group = slug(name)
        members = [pi] + members                # the PI is in their own lab too

    head("3. The lab's other machines")
    echo(f"  This machine ({here}) is one of them already. The others, by the names this")
    echo("  machine reaches them over ssh, separated by spaces (Enter for none):")
    while True:
        machines, bad = _names(prompt("  Machines", default="", show_default=False), "machine", _HOST)
        if not bad:
            break
        echo(f"  Not machine names: {', '.join(bad)}")
    machines = [m for m in machines if m.split(".")[0] != here.split(".")[0]]
    ssh_user = ""
    if machines:
        ssh_user = prompt("  The username this machine signs in to them with", default=me).strip()
        for host in machines:
            ok = look.ssh_ok(ssh_user, host)
            echo(f"    {host}: " + ("✓ a key signs in" if ok else
                                    f"✗ no key sign-in yet: run  ssh-copy-id {ssh_user}@{host}"))

    head("4. The lab's storage")
    while True:
        nas, bad = _names(prompt("  A storage server (NAS) the lab uses, read over ssh (Enter for none)",
                                 default="", show_default=False), "server", _HOST)
        if not bad:
            break
        echo(f"  Not machine names: {', '.join(bad)}")
    for host in nas:
        ok = look.ssh_ok(ssh_user or me, host)
        echo(f"    {host}: " + ("✓ a key signs in" if ok else
                                f"✗ no key sign-in yet: run  ssh-copy-id {ssh_user or me}@{host}"))
    found = look.mounts()
    attached_default = " ".join(found)
    echo("  Storage attached to this machine is read here directly: how full it is,")
    echo("  and alerts when it fills.")
    said = prompt("  Its folders (Enter for these, or none)" if found else "  Its folders (Enter for none)",
                  default=attached_default, show_default=bool(found))
    attached = [] if said.strip().lower() in ("none", "-") else [
        p for p in _words(said) if p.startswith("/") and re.match(r"^/[A-Za-z0-9._/-]*$", p)]

    head("5. A condo node")
    condo_host = condo_account = condo_partition = ""
    if confirm("  Does the lab have a node of its own on a cluster (a condo)?", default=False):
        echo("  NØMAÐ checks what your account sees there before anything is set up:")
        while not _USER_HOST.match(condo_host):
            condo_host = prompt("  The cluster's login node, as you sign in to it (USER@HOST)").strip()
        condo_account = prompt("  The lab's Slurm account there (Enter if you don't know)",
                               default="", show_default=False).strip()
        if condo_account and not _NAME.match(condo_account):
            condo_account = ""
        condo_partition = prompt("  The condo's partition (Enter if you don't know)",
                                 default="", show_default=False).strip()
        if condo_partition and not _NAME.match(condo_partition):
            condo_partition = ""

    head("6. Alerts")
    echo("  The Console shows every alert. By email too, through a mail server this")
    echo("  machine may send through (your department's, say).")
    email = prompt("  Your email address (Enter: the Console only)", default="", show_default=False).strip()
    mail_host, mail_port, mail_from = "", 587, ""
    if email and "@" in email:
        mail_host = prompt("  The mail server (Enter: none, the Console only)", default="",
                           show_default=False).strip()
        if mail_host:
            mail_port = prompt("  Its port", type=int, default=587)
            mail_from = prompt("  The address alerts come from", default=email).strip()
    else:
        email = ""

    head("7. The Console")
    echo("  It listens on this machine only. People open it through ssh (shown at the end).")
    port = prompt("  Its port", type=int, default=DEFAULT_PORT)

    return Lab(name=name, group=group, pi=pi, members=members, people=people, machines=machines,
               ssh_user=ssh_user, nas=nas, attached=attached, email=email, mail_host=mail_host,
               mail_port=int(mail_port), mail_from=mail_from, port=int(port), condo_host=condo_host,
               condo_account=condo_account, condo_partition=condo_partition, gpu=look.has_gpu())


# ── The file ─────────────────────────────────────────────────────────

def _q(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def _list(values) -> str:
    return "[" + ", ".join(_q(v) for v in values) + "]"


def base_text(lab: Lab, data_dir: Path, now: datetime | None = None) -> str:
    """nomad.toml before the lab's own entries (config_text adds them)."""
    now = now or datetime.now()
    filesystems = ["/", "/home"] + [p for p in lab.attached if p not in ("/", "/home")]
    out = [
        f"# NØMAÐ for {lab.name}, run by its PI: written by `nomad init` (my own lab),",
        f"# {now:%Y-%m-%d %H:%M}. Every option: nomad.toml.example. The lab's machines and",
        "# storage: `nomad lab show`, `nomad lab add-machine`, `nomad lab add-nas`.",
        "",
        "[general]",
        'log_level = "info"',
        f"data_dir = {_q(str(data_dir))}",
        f"cluster_name = {_q(lab.group)}",
        "",
        "[database]",
        f"path = {_q(lab.group + '.db')}",
        "",
        "[collectors]",
        "interval = 60",
        "",
        "[collectors.disk]",
        "enabled = true",
        f"filesystems = {_list(filesystems)}",
        "",
        "[collectors.slurm]",
        "enabled = false",
        "",
        "[collectors.node_state]",
        "enabled = false",
        "",
        "[collectors.job_metrics]",
        "enabled = false",
        "",
        "[collectors.iostat]",
        "enabled = true",
        "",
        "[collectors.vmstat]",
        "enabled = true",
        "",
        "[collectors.mpstat]",
        "enabled = true",
        "",
        "[collectors.gpu]",
        f"enabled = {str(lab.gpu).lower()}",
        "",
        "[collectors.groups]",
        "enabled = true",
    ]
    if lab.members:
        out += ["# The lab's people, as its PI named them (the lab's machines have no group of its own).",
                "[collectors.groups.lists]",
                f"{_q(lab.group)} = {_list(lab.members)}"]
    out += ["", "[collectors.workstation]", "enabled = true"]
    if lab.ssh_user:
        out.append(f"ssh_user = {_q(lab.ssh_user)}")
    out += [
        "",
        "[alerts]",
        "enabled = true",
        'min_severity = "warning"',
        "cooldown_minutes = 15",
        "",
        "[alerts.thresholds.disk]",
        "used_percent_warning = 80",
        "used_percent_critical = 95",
        "",
    ]
    if lab.email and lab.mail_host:
        out += [
            "[mail]",
            f"host = {_q(lab.mail_host)}",
            f"port = {lab.mail_port}",
            'starttls = "required"',
            f"from = {_q(lab.mail_from or lab.email)}",
            '# username = ""        # only if the server needs a login',
            '# password_file = ""   # a file holding its password (chmod 600)',
            "",
            "[alerts.email]",
            "enabled = true",
            f"recipients = {_list([lab.email])}",
            "",
        ]
    out += [
        "# The lab's own words in the Console (see the docs: Configuration).",
        "[support]",
        f"team = {_q(lab.name)}",
    ]
    if lab.email:
        out.append(f"email = {_q(lab.email)}")
    out += [
        "",
        "[console.branding]",
        f"institution = {_q(lab.name)}",
        f"staff = {_q(STAFF)}",
        "",
    ]
    return "\n".join(out) + "\n"


def config_text(lab: Lab, data_dir: Path, path: Path, here: str, now: datetime | None = None) -> tuple:
    """(nomad.toml's text, what the lab's entries are, in words): the base,
    then the lab through `nomad lab`'s and `nomad console role`'s own
    functions, so the file reads as theirs would write it."""
    from nomad.config import labs as L
    from nomad.config.roles import set_role
    edit = TomlEdit(path)
    edit.text = base_text(lab, data_dir, now)
    said = []
    said += L.set_name(edit, lab.group, lab.name)
    for host in [here] + lab.machines:          # this one as it names itself: read here, no ssh
        said += L.add_machine(edit, lab.group, host)
    for host in lab.nas:
        said += L.add_nas(edit, lab.group, host)
    said += L.set_lead(edit, lab.group, lab.pi)
    said += set_role(edit, lab.pi, "admin")
    data = loads(edit.text)                     # it must read back
    from nomad.config.access import access_from
    if lab.group not in access_from(data, log=False).lab_groups(lab.pi, lambda g: True):
        raise ValueError(f"{lab.pi} would not lead {lab.group}: nothing written")
    return edit.text, said


# ── After the file ───────────────────────────────────────────────────

def collect_line(nomad: str) -> str:
    return f"*/5 * * * * {nomad} collect --once >/dev/null 2>&1"


def add_cron(line: str, run=subprocess.run) -> str:
    """The collection's crontab line, once: what was done, in words."""
    try:
        r = run(["crontab", "-l"], capture_output=True, text=True, timeout=10)
        now = r.stdout if r.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return f"crontab couldn't be read here: add this line yourself (crontab -e):\n      {line}"
    if "collect --once" in now:
        return "your crontab runs `nomad collect --once` already: left as it is"
    text = (now.rstrip("\n") + "\n" if now.strip() else "") + line + "\n"
    try:
        w = run(["crontab", "-"], input=text, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        w = None
    if w is None or w.returncode != 0:
        return f"crontab didn't take it: add this line yourself (crontab -e):\n      {line}"
    return "collection every 5 minutes: added to your crontab"


def tunnel_line(me: str, here: str, port: int) -> str:
    return f"ssh -N -L {port}:localhost:{port} {me}@{here}"


def finish(lab: Lab, config_file: Path, echo, confirm, here: str, me: str, act: bool = True,
           run=subprocess.run, home: Path | None = None) -> list:
    """After the file: collection, the Console, the invitations. The links
    made, as [(username, role, link)] (none when act is False)."""
    from nomad.console import invites as I
    from nomad.console import serve as S
    nomad = " ".join(shlex.quote(c) for c in S.nomad_command())
    echo("")
    echo("  ━━ Setting it going ━━")
    echo("")
    if act:
        echo("  " + add_cron(collect_line(nomad), run=run))
    else:
        echo(f"  would add to your crontab:  {collect_line(nomad)}")
    missing = S.missing_packages()
    started = False
    if missing:
        echo(f"  The Console needs its packages first ({', '.join(missing)}):")
        echo('      pip install "nomad-hpc[console]"')
        echo(f"  then:  nomad console service --port {lab.port} --apply")
    elif act and confirm(f"  Start the Console now, on port {lab.port}, and whenever this machine starts?",
                         default=True):
        started = S.install_user_service(str(config_file), "127.0.0.1", lab.port, echo=echo)
        if not started:
            echo("  Add this line to your crontab (crontab -e) so it starts with the machine:")
            echo(f"      {S.cron_line(str(config_file), '127.0.0.1', lab.port)}")
    else:
        echo(f"  To start the Console:  nomad console service --port {lab.port} --apply")
    links = []
    base = f"http://localhost:{lab.port}"
    if act:
        for who, role in [(lab.pi, "admin")] + [(p, "viewer") for p in lab.people]:
            try:
                got = I.make(who, role, by=me, home=home)
            except I.InviteError as e:
                echo(f"  {who}: {e}")
                continue
            links.append((who, role, I.link(base, got["token"])))
    return links


def closing(lab: Lab, links: list, echo, here: str, me: str) -> None:
    """The end: how to open the Console, each link, and the condo check."""
    echo("")
    echo(f"  ✓ NØMAÐ for {lab.name} is set up.")
    echo("")
    echo("  Opening the Console: on your own computer, in a terminal,")
    echo(f"      {tunnel_line(lab.pi, here, lab.port)}")
    echo(f"  then, while it runs, open  http://localhost:{lab.port}  in the browser.")
    echo("  Everyone in the lab does the same, with their own username. You are the")
    echo("  Console's administrator and see all of it; the lab as its PI sees it is")
    echo("  My PI view, under your name at the top right.")
    if links:
        echo("")
        echo("  Invitations: each link lets one person set their own Console password,")
        echo("  once, within a week (through the ssh line above). Yours first:")
        for who, role, link in links:
            echo(f"    {who} ({role}):  {link}")
        echo("  Send each to its person however you like. More later:  nomad console invite USERNAME")
    if lab.condo_host:
        echo("")
        echo("  The condo: first see what your account can do there (read only):")
        cmd = f"nomad lab condo-check {lab.condo_host}"
        if lab.condo_account:
            cmd += f" --account {lab.condo_account}"
        if lab.condo_partition:
            cmd += f" --partition {lab.condo_partition}"
        echo(f"      {cmd}")
        echo("  It says which way the condo's data can reach the lab.")
    echo("")
    echo("  Then:  nomad syscheck   (is everything readable)   ·   nomad lab show   (the lab)")
    echo("")


def wizard(config_file: Path, data_dir: Path, dry_run: bool, prompt, confirm, echo,
           look: Look | None = None, run=subprocess.run) -> bool:
    """The whole route; True when nomad.toml was written."""
    look = look or Look()
    me, here = look.whoami(), look.hostname()
    lab = ask(prompt, confirm, echo, look)
    reach = getattr(look, "fqdn", look.hostname)()
    text, said = config_text(lab, data_dir, config_file, here)
    echo("")
    echo("  The lab, in nomad.toml:")
    for line in said:
        echo(f"    + {line}")
    if dry_run:
        echo("")
        echo("  ── Preview (--dry-run): nothing written ──")
        echo("")
        echo(text)
        finish(lab, config_file, echo, confirm, here, me, act=False, run=run)
        return False
    config_file.parent.mkdir(parents=True, exist_ok=True)
    if config_file.exists():
        backup = config_file.with_name(config_file.name + f".bak-init-{datetime.now():%Y%m%d%H%M%S}")
        backup.write_bytes(config_file.read_bytes())
        echo(f"  The file there before: {backup}")
    config_file.write_text(text)
    echo(f"  Written: {config_file}")
    links = finish(lab, config_file, echo, confirm, here, me, act=True, run=run)
    closing(lab, links, echo, reach, me)
    return True


__all__ = ["Lab", "Look", "ask", "base_text", "config_text", "finish", "closing", "wizard", "slug",
           "collect_line", "add_cron", "tunnel_line", "STATE_KEY", "asdict"]
