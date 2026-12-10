# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""What staff run from the Console with a button (nomad 1.77.0): make the
account a request asks for, and take someone out of a lab's group (or put
them in) as the lab check's to-do says.

nomad knows nothing of how a site makes accounts: each cluster where the
Console may do it has its own commands in nomad.toml (another school names
its own scripts)::

    [console.labs.accounts.run.hpc1]
    machine = "hpc1"                          # in [console.shell] machines (default: the cluster's name)
    folder = "/usr/local/sw/addusers"         # where they run (default: the account's home)
    login = true                              # through a login shell, for the account's profile (default)
    make = ["python3", "addusers.py", "-f", "{pi}", "-i", "{netid}", "--do-it"]
    make_preview = ["python3", "addusers.py", "-f", "{pi}", "-i", "{netid}"]
    remove = ["sudo", "/usr/sbin/gpasswd", "-d", "{netid}", "{group}"]
    remove_preview = ["id", "-nG", "{netid}"]
    add = ["sudo", "/usr/sbin/gpasswd", "-a", "{netid}", "{group}"]
    check = ["id", "-nG", "{netid}"]          # after each: {group} there (make, add), or gone (remove)

Each command is a list, the program and its arguments, never a line for a
shell to read: ``{netid}``, ``{pi}`` (the lab's PI), ``{group}`` (the lab's
group) and ``{site}`` are filled in, each checked and quoted on its own, and
nothing else is. A kind without its command has no button.

They run as the admin account the Shell opens as on that machine, with the
staff member's own Shell key, which their Console password unlocks for that
one command (nomad.console.app.services.shell): the Console holds no
standing ability to make accounts or change groups. Each run is kept here
(the table staff_runs in lab_check.db: who, what, its output) and in the
Console's audit log.
"""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass, field
from datetime import datetime

from nomad.directory import NETID

KINDS = ("make", "remove", "add")
STEPS = ("preview", "do")
PLACEHOLDERS = ("netid", "pi", "group", "site")
WORDS = {"make": "make the account", "remove": "take them out of the lab's group",
         "add": "put them in the lab's group"}
MOST_ARGS = 40
MOST_ARG = 300
MOST_OUTPUT = 64 * 1024          # kept, and shown
SECONDS = 180                    # a command's time limit
_SITE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_GROUP = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}\$?$")
_FOLDER = re.compile(r"^/[A-Za-z0-9._/+@-]{0,250}$")
_FIELD = re.compile(r"\{([^{}]*)\}")


def words(argv) -> str:
    """A command as written, for reading: a word with a space or a quote in it quoted."""
    return " ".join(a if re.fullmatch(r"[\w@%+=:,./{}$-]+", a) else shlex.quote(a) for a in argv)


@dataclass(frozen=True)
class Recipe:
    site: str
    machine: str
    folder: str = ""
    login: bool = True
    commands: dict = field(default_factory=dict)     # kind -> argv (tuple)
    previews: dict = field(default_factory=dict)     # kind -> argv (tuple)
    check: tuple = ("id", "-nG", "{netid}")

    def kinds(self) -> list:
        return [k for k in KINDS if k in self.commands]

    def public(self) -> dict:
        """What staff see: the machine, and each kind's commands as written."""
        return {"site": self.site, "machine": self.machine, "folder": self.folder or None, "login": self.login,
                "kinds": self.kinds(),
                "commands": {k: words(v) for k, v in self.commands.items()},
                "previews": {k: words(v) for k, v in self.previews.items()},
                "check": words(self.check) if self.check else None}


@dataclass(frozen=True)
class RunSettings:
    sites: dict = field(default_factory=dict)        # site -> Recipe
    problems: tuple = ()

    @property
    def on(self) -> bool:
        return bool(self.sites)


def _argv(value, where: str, problems: list) -> tuple | None:
    """A command as nomad.toml gives it: a list of strings, with only the
    known {fields} in them."""
    if not (isinstance(value, list) and value and len(value) <= MOST_ARGS
            and all(isinstance(a, str) and a and len(a) <= MOST_ARG and "\n" not in a and "\0" not in a
                    for a in value)):
        problems.append(f"{where}: a list of words, the program first "
                        f'(["program", "--option", "{{netid}}"]), at most {MOST_ARGS}')
        return None
    for a in value:
        rest = _FIELD.sub("", a)
        if any(f not in PLACEHOLDERS for f in _FIELD.findall(a)) or "{" in rest or "}" in rest:
            problems.append(f"{where}: {a!r}: only {', '.join('{' + p + '}' for p in PLACEHOLDERS)} are filled in")
            return None
    return tuple(value)


def settings(config: dict | None) -> RunSettings:
    """[console.labs.accounts.run.SITE] as this Console uses it, and what is wrong with it."""
    config = config if isinstance(config, dict) else {}
    raw = (((config.get("console") or {}).get("labs") or {}).get("accounts") or {})
    raw = raw.get("run") if isinstance(raw, dict) else None
    if raw is None:
        return RunSettings()
    problems: list = []
    if not isinstance(raw, dict):
        return RunSettings(problems=("[console.labs.accounts.run] should be a table of clusters",))
    sites = {}
    for site, t in raw.items():
        where = f"[console.labs.accounts.run.{site}]"
        if not isinstance(site, str) or not _SITE.match(site) or not isinstance(t, dict):
            problems.append(f"{where}: a cluster's name, then its table")
            continue
        machine = t.get("machine", site)
        if not isinstance(machine, str) or not _SITE.match(machine):
            problems.append(f"{where} machine: a machine's name in [console.shell] machines")
            continue
        folder = t.get("folder", "")
        if folder and not (isinstance(folder, str) and _FOLDER.match(folder) and ".." not in folder.split("/")):
            problems.append(f"{where} folder: a full path, like /usr/local/sw/tool")
            continue
        login = t.get("login", True)
        if not isinstance(login, bool):
            problems.append(f"{where} login: true or false")
            login = True
        commands, previews = {}, {}
        for kind in KINDS:
            if kind in t:
                got = _argv(t[kind], f"{where} {kind}", problems)
                if got:
                    commands[kind] = got
            if f"{kind}_preview" in t:
                got = _argv(t[f"{kind}_preview"], f"{where} {kind}_preview", problems)
                if got and kind in commands:
                    previews[kind] = got
                elif got:
                    problems.append(f"{where} {kind}_preview: without {kind}, it has nothing to preview")
        check = ("id", "-nG", "{netid}")
        if "check" in t:
            check = () if t["check"] == [] else (_argv(t["check"], f"{where} check", problems) or check)
        unknown = sorted(set(t) - {"machine", "folder", "login", "check"} - set(KINDS)
                         - {f"{k}_preview" for k in KINDS})
        if unknown:
            problems.append(f"{where}: not settings here: {', '.join(unknown)}")
        if not commands:
            problems.append(f"{where}: no command ({', '.join(KINDS)}): nothing to run")
            continue
        sites[site] = Recipe(site=site, machine=machine, folder=folder or "", login=login,
                             commands=commands, previews=previews, check=check)
    return RunSettings(sites=sites, problems=tuple(problems))


class RunError(Exception):
    pass


def values(netid: str, group: str, site: str, pi: str | None = None) -> dict:
    """The fields, each checked: what can't be one is refused, never quoted around."""
    netid = str(netid or "").strip().lower()
    if not NETID.match(netid):
        raise RunError(f"{netid!r} is not a username")
    if not _GROUP.match(str(group or "")):
        raise RunError(f"{group!r} is not a group")
    if not _SITE.match(str(site or "")):
        raise RunError(f"{site!r} is not a cluster")
    out = {"netid": netid, "group": group, "site": site}
    if pi is not None:
        pi = str(pi).strip().lower()
        if not NETID.match(pi):
            raise RunError(f"{pi!r} is not a PI's username")
        out["pi"] = pi
    return out


def fill(argv, given: dict) -> list:
    """The command with its fields filled in (a field without a value: refused)."""
    out = []
    for a in argv:
        missing = [f for f in _FIELD.findall(a) if f not in given]
        if missing:
            raise RunError(f"no {missing[0]} known for this command")
        out.append(_FIELD.sub(lambda m: given[m.group(1)], a))
    return out


def command(recipe: Recipe, argv: list) -> tuple[str, str]:
    """(what the machine runs, what staff are shown): each word quoted, in the
    recipe's folder, through a login shell when it says so."""
    inner = " ".join(shlex.quote(a) for a in argv)
    shown = (f"cd {shlex.quote(recipe.folder)} && " if recipe.folder else "") + inner
    run = (f"cd {shlex.quote(recipe.folder)} && " if recipe.folder else "") + "exec " + inner
    if recipe.login:
        run = "exec bash -lc " + shlex.quote(run)
    return run, shown


def plan(recipe: Recipe, kind: str, step: str, given: dict) -> tuple[str, str]:
    """The command for one kind and step ("preview" or "do"), filled in: (run, shown)."""
    if kind not in recipe.commands:
        raise RunError(f"{recipe.site} has no command to {WORDS.get(kind, kind)}")
    if step == "preview":
        argv = recipe.previews.get(kind)
        if argv is None:
            raise RunError(f"{recipe.site} has no preview to {WORDS[kind]}")
    elif step == "do":
        argv = recipe.commands[kind]
    else:
        raise RunError(f"{step!r}: preview or do")
    return command(recipe, fill(argv, given))


def checked(kind: str, group: str, rc: int | None, output: str) -> bool | None:
    """Whether the check's output shows it done: {group} among its words after
    make or add, not after remove; None when the check didn't answer."""
    if rc != 0 or not (output or "").strip():
        return None
    words = set(re.split(r"[\s,:]+", output))
    return (group not in words) if kind == "remove" else (group in words)


def clip(output: str) -> str:
    output = output or ""
    if len(output) <= MOST_OUTPUT:
        return output
    return output[:MOST_OUTPUT // 2] + "\n… (cut: too long) …\n" + output[-MOST_OUTPUT // 2:]


SCHEMA = """
CREATE TABLE IF NOT EXISTS staff_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL, step TEXT NOT NULL, site TEXT NOT NULL, machine TEXT NOT NULL,
    netid TEXT NOT NULL, lab TEXT NOT NULL, request INTEGER, round TEXT,
    by TEXT NOT NULL, at TEXT NOT NULL, command TEXT NOT NULL,
    rc INTEGER, output TEXT, check_rc INTEGER, check_output TEXT, check_ok INTEGER, said TEXT);
CREATE INDEX IF NOT EXISTS staff_runs_netid ON staff_runs (netid);
CREATE INDEX IF NOT EXISTS staff_runs_request ON staff_runs (request);
"""


def open_records(path, write: bool = False):
    """lab_check.db, with this table too when written."""
    from nomad import account_requests as A
    rec = A.open_records(path, write)
    if rec is not None and write:
        rec.executescript(SCHEMA)
    return rec


def keep(rec, row: dict) -> dict:
    """One run, as it went: kept with who and when."""
    row = {**row, "at": row.get("at") or datetime.now().isoformat(timespec="seconds"),
           "output": clip(row.get("output") or ""), "check_output": clip(row.get("check_output") or "")}
    cols = ("kind", "step", "site", "machine", "netid", "lab", "request", "round", "by", "at", "command",
            "rc", "output", "check_rc", "check_output", "check_ok", "said")
    with rec:
        cur = rec.execute(f"INSERT INTO staff_runs ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                          tuple(None if row.get(c) is None else (int(row[c]) if c == "check_ok" else row[c])
                                for c in cols))
    return {**row, "id": cur.lastrowid}


def runs(rec, netid: str | None = None, request: int | None = None, most: int = 50) -> list[dict]:
    """The runs kept, newest first (a person's, or a request's)."""
    from nomad import account_requests as A
    where, args = [], []
    if netid:
        where.append("netid = ?")
        args.append(netid)
    if request is not None:
        where.append("request = ?")
        args.append(int(request))
    sql = "SELECT * FROM staff_runs" + (" WHERE " + " AND ".join(where) if where else "") + \
          " ORDER BY id DESC LIMIT ?"
    return A._rows(rec, sql, args + [int(most)])


__all__ = ["KINDS", "STEPS", "PLACEHOLDERS", "WORDS", "SECONDS", "words", "Recipe", "RunSettings", "RunError",
           "settings", "values", "fill", "command", "plan", "checked", "clip", "open_records", "keep", "runs"]
