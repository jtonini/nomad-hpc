# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""Settings → Condo reports (fix 47): the condo reports' settings in
report.toml, seen and changed from the Console, the way another site would
set them up without a terminal.

Everything goes through nomad's own code (nomad 1.15.3): the settings as
nomad.condo.config reads them, the condos and owner guesses as
`nomad usage-report condos init` finds them (nomad.condo.discover), changes
as `nomad usage-report condos set` makes them (nomad.condo.edit), reports as
`nomad usage-report condos` builds them. Only the writing differs: the
Console runs as the nomad account, which owns report.toml but not the
directory it sits in (/etc/nomad), so the file is rewritten in place, after
a copy is kept in the nomad account's data directory, and read back; if it
doesn't read back as intended, the copy is put back.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import sqlite3
import threading
from dataclasses import replace
from datetime import datetime
from pathlib import Path

NEED = "The condo reports' settings need nomad 1.15.3 or later where the Console runs."

# What the page changes. The rest of [report.labs] and [report.policy] (out_dir,
# formats, owner_patterns, quotas...) is set in report.toml itself or with
# `nomad usage-report condos set`: out_dir, for one, decides where the
# Console writes reports.
LABS = ("mail_domain", "review_to", "summary_to", "send_from", "contact", "institution",
        "name_members", "branding")
POLICY = ("owner_start_minutes", "guest_max_days", "guest_grace_minutes", "use_below")
_NETID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
KEEP_BACKUPS = 20

# One change to report.toml at a time; a change is written only against the
# file it was reviewed on (``base``).
_WRITING = threading.Lock()


class Refused(ValueError):
    """What can't be done, in words for the page."""


def available() -> bool:
    try:
        from nomad.condo import edit  # noqa: F401
    except ImportError:
        return False
    return True


def config_path() -> str | None:
    try:
        from nomad.config import find_config
        found = find_config()
        return str(found) if found else None
    except Exception:
        return None


def report_path() -> Path:
    """Where report.toml is, without reading it: a file that doesn't read
    as condo settings still has a path, and the page says what is wrong."""
    from nomad.usage.config import default_path
    return default_path(config_path())


def digest(path: Path) -> str | None:
    """The file as it is now, to tell later whether it changed."""
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except FileNotFoundError:
        return None


def load_settings():
    """(settings, problem): the settings, or the defaults and why the file
    didn't read."""
    from nomad.condo import config as ccfg
    try:
        return ccfg.load(None, config_path()), None
    except ccfg.CondoConfigError as e:
        return ccfg.Settings(path=report_path()), str(e)


def writable(path: Path) -> tuple[bool, str | None]:
    if path.exists():
        if os.access(path, os.W_OK):
            return True, None
        st = path.stat()
        return False, (f"The Console can't write {path} (owner uid {st.st_uid}, mode "
                       f"{oct(st.st_mode & 0o777)[2:]}). Make it the nomad account's: "
                       f"sudo chown nomad:nomad {path}")
    if os.access(path.parent, os.W_OK):
        return True, None
    return False, (f"There is no {path} yet, and the Console can't create files in {path.parent}. "
                   f"Make an empty one it can write: sudo install -o nomad -g nomad -m 640 /dev/null {path}")


def _quota(q) -> dict:
    return {"soft": q.soft, "hard": q.hard}


def settings_view(settings, problem: str | None) -> dict:
    d, p = settings.delivery, settings.policy
    path = settings.path or report_path()
    ok, why = writable(Path(path))
    return {
        "path": str(path), "exists": Path(path).exists(), "writable": ok, "why_not": why,
        "problem": problem,
        "delivery": {"mail_domain": d.mail_domain, "send_from": d.send_from, "review_to": d.review_to,
                     "summary_to": d.summary_to, "name_members": d.name_members, "formats": d.formats,
                     "contact": d.contact, "institution": d.institution,
                     "branding": getattr(d, "branding", True),
                     "netid_max_length": getattr(d, "netid_max_length", 8),
                     "reviewing": d.reviewing},
        "policy": {"owner_start_minutes": p.owner_start_minutes, "guest_max_days": p.guest_max_days,
                   "guest_grace_minutes": p.guest_grace_minutes, "use_below": p.use_below,
                   "scratch_path": p.scratch_path, "home_quota_gb": _quota(p.home_quota_gb),
                   "lab_scratch_quota_tb": _quota(p.lab_scratch_quota_tb)},
        "clusters": [
            {"name": name, "label": cc.label, "guest_partitions": cc.guest_partitions,
             "condos": [{"name": c.name, "partition": c.part, "owners": list(c.owners),
                         "confirmed": c.confirmed, "nodes": len(c.nodes) or None,
                         "email": list(c.email), "cc": list(c.cc),
                         "members": c.members if isinstance(c.members, str) else
                         (", ".join(c.members) if c.members else None)}
                        for c in cc.condos.values()]}
            for name, cc in sorted(settings.clusters.items())],
    }


def discover(conn: sqlite3.Connection, settings, nomad_config: dict) -> list[dict]:
    """Each cluster's condos as its nodes say now, with the owner guesses
    and their evidence, and whether report.toml lists them."""
    from nomad.condo import discover as d
    from nomad.config.access import access_from
    acc = access_from(nomad_config or {}, log=False)
    out = []
    for site in d.node_sites(conn):
        name = site if site is not None else d.LOCAL
        cc = settings.cluster(name)
        found = d.find(d.read_nodes(conn, site), cc.guest_partitions)
        listed = {c.part: c for c in cc.condos.values()}
        condos = []
        for part, nodes in found.condos.items():
            g = d.guess_owners(conn, part, acc, site, settings.delivery.owner_patterns,
                               getattr(settings.delivery, "netid_max_length", 8))
            cores = sum(found.nodes[n].cores for n in nodes if n in found.nodes)
            gpus = sum(found.nodes[n].gpus for n in nodes if n in found.nodes)
            condos.append({"partition": part, "nodes": len(nodes),
                           "node_list": d.compress_hostlist(nodes), "cores": cores, "gpus": gpus,
                           "listed": part in listed, "guess": g.owners, "notes": g.notes,
                           "disagree": g.disagree})
        gone = sorted(p for p, c in listed.items() if not c.nodes and p not in found.condos)
        out.append({"name": name, "guest_partitions": found.guest_partitions, "condos": condos,
                    "gone": gone, "read_at": found.when})
    return out


def status_available() -> bool:
    """nomad 1.15.5's list of what is left to set up."""
    try:
        from nomad.condo import status  # noqa: F401
    except ImportError:
        return False
    return True


# The files the list depends on besides the database and report.toml: the
# timer, and whether it is enabled.
TIMER_FILES = ("/etc/systemd/system/nomad-condo-reports.timer",
               "/etc/systemd/system/timers.target.wants/nomad-condo-reports.timer")


def status(conn, settings, nomad_config: dict, problem: str | None) -> dict:
    """What is left to set up (nomad.condo.status), for the page's top."""
    if not status_available():
        return {"available": False, "items": [], "todo": 0}
    from nomad.condo import status as cstatus
    try:
        items = cstatus.check(conn, settings, nomad_config or {}, problem=problem)
    except sqlite3.Error as e:
        return {"available": True, "items": [], "todo": 0,
                "error": f"The database couldn't be read to check the condos ({e})."}
    return {"available": True, "items": [i.as_dict() for i in items], "todo": cstatus.todo_count(items)}


# --- changes ---------------------------------------------------------------------

def _text(v: str, what: str) -> str:
    """Text on one line. Control characters, line and paragraph separators
    (which Python counts as line ends and TOML doesn't) and lone surrogates
    are refused: they would make the file read otherwise than it shows."""
    for ch in v:
        o = ord(ch)
        if o < 32 or 0x7F <= o <= 0x9F or ch in "\u2028\u2029" or 0xD800 <= o <= 0xDFFF:
            raise Refused(f"{what}: one line of text, without control characters")
    return v


def _plain(v, what: str):
    """A value the page may send: text, a number, true/false, or a list of text."""
    if isinstance(v, (bool, int, float)):
        return v
    if isinstance(v, str):
        return _text(v, what)
    if isinstance(v, list) and all(isinstance(x, str) for x in v):
        return [_text(x.strip(), what) for x in v if x.strip()]
    raise Refused(f"{what}: text, a number, true/false or a list of text")


def changes_from(body: dict):
    from nomad.condo import edit
    if not isinstance(body, dict):
        raise Refused("send the changes as an object")
    from nomad.condo import config as ccfg
    unknown = set(body) - {"labs", "policy", "confirm", "unconfirm", "owners"}
    if unknown:
        raise Refused(f"unknown parts: {', '.join(sorted(unknown))}")

    def table(key):
        t = body.get(key) or {}
        if not isinstance(t, dict):
            raise Refused(f"{key}: an object of setting: value")
        known, mine = ((ccfg._LABS_KEYS, LABS) if key == "labs" else (ccfg._POLICY_KEYS, POLICY))
        out = {}
        for k, v in t.items():
            if k not in known:
                raise Refused(f"[report.{key}] has no setting {k!r}")
            if k not in mine:
                raise Refused(f"{k} isn't changed from the Console: set it in report.toml, "
                              f"or with `nomad usage-report condos set --{key} {k}=...`")
            v = _plain(v, f"{key}.{k}")
            if isinstance(v, str) and k in edit.LISTS:
                v = edit.parse_value(k, v)
            out[str(k)] = v
        return out

    def names(key):
        v = body.get(key) or []
        if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
            raise Refused(f"{key}: a list of condo names")
        return [_text(x.strip(), key) for x in v if x.strip()]
    owners = body.get("owners") or {}
    if not isinstance(owners, dict):
        raise Refused("owners: an object of condo: [NetID, ...]")
    own = {}
    for condo, people in owners.items():
        if isinstance(people, str):
            people = [p for p in people.replace(" ", ",").split(",")]
        if not isinstance(people, list) or not all(isinstance(p, str) for p in people):
            raise Refused(f"owners.{condo}: a list of NetIDs")
        people = [p.strip() for p in people if p.strip()]
        bad = [p for p in people if not _NETID.match(p)]
        if bad:
            raise Refused(f"owners of {_text(str(condo), 'owners')}: {bad[0][:40]!r} isn't a NetID")
        if not people:
            raise Refused(f"owners of {_text(str(condo), 'owners')}: at least one NetID")
        own[str(condo)] = people
    return edit.Changes(labs=table("labs"), policy=table("policy"), confirm=names("confirm"),
                        unconfirm=names("unconfirm"), owners=own)


def plan(body: dict):
    from nomad.condo import edit
    changes = changes_from(body)
    if changes.empty():
        raise Refused("nothing to change")
    try:
        return edit.plan(report_path(), changes)
    except edit.EditError as e:
        raise Refused(str(e)) from None


def _backup_dir() -> Path:
    from nomad.console.app.services.database import get_combined_db_path
    return Path(str(get_combined_db_path())).parent / "backups"


def write_in_place(path: Path, text: str, check) -> Path | None:
    """Rewrite ``path`` with ``text`` (its owner and mode stay as they are),
    a copy of the old file kept first; read back with ``check``, and the
    copy put back if that fails. The copy's path (None for a new file)."""
    from nomad.config.edit import loads
    ok, why = writable(path)
    if not ok:
        raise Refused(why)
    backup = None
    if path.exists():
        folder = _backup_dir()
        try:
            folder.mkdir(parents=True, exist_ok=True, mode=0o700)
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            backup = folder / f"{path.name}.bak-console-{stamp}"
            n = 1
            while backup.exists():
                n += 1
                backup = folder / f"{path.name}.bak-console-{stamp}-{n}"
            shutil.copyfile(path, backup)
            os.chmod(backup, 0o600)
        except OSError as e:
            raise Refused(f"A copy of {path} couldn't be kept in {folder} ({e}), "
                          f"so nothing was written.") from None
        _prune(folder, path.name)
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    try:
        # The write is inside: a write cut short (a full disk) is put back too.
        # (No rename: the Console can't create files beside report.toml.)
        fd = os.open(path, flags, 0o640)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        back = path.read_text(encoding="utf-8")
        if back != text:
            raise ValueError("it doesn't read back as written")
        if not check(loads(back)):
            raise ValueError("it didn't read back as intended")
    except Exception as e:
        try:
            if backup is not None:
                shutil.copyfile(backup, path)
            else:
                path.unlink(missing_ok=True)
        except OSError as again:
            raise Refused(f"{path} couldn't be written ({e}) nor put back ({again}); "
                          f"the old file is {backup}") from None
        raise Refused(f"{path} was put back as it was: {e}") from None
    return backup


def _prune(folder: Path, name: str) -> None:
    """Keep the newest KEEP_BACKUPS copies the Console made."""
    try:
        old = sorted(folder.glob(f"{name}.bak-console-*"), key=lambda p: p.stat().st_mtime)
        for p in old[:-KEEP_BACKUPS]:
            p.unlink()
    except OSError:
        pass


CHANGED = ("report.toml changed since this was reviewed (another admin, or a terminal); "
           "review the change again.")


def plan_view(body: dict) -> dict:
    p = plan(body)
    return {"changed": p.changed, "diff": p.diff, "base": digest(Path(p.path))}


def apply(body: dict) -> dict:
    """The change in ``body``, written only if report.toml is still the file
    it was reviewed on (``body["base"]``, from plan_view)."""
    from nomad.condo import config as ccfg
    body = dict(body) if isinstance(body, dict) else body
    base = body.pop("base", None) if isinstance(body, dict) else None
    with _WRITING:
        p = plan(body)
        if base is not None and digest(Path(p.path)) != base:
            raise Refused(CHANGED)
        if not p.changed:
            return {"changed": False, "backup": None}
        backup = write_in_place(Path(p.path), p.edit.text, lambda d: ccfg.from_dict(d) is not None)
    return {"changed": True, "backup": str(backup) if backup else None, "diff": p.diff}


def draft(conn, settings, nomad_config: dict) -> tuple[str, list[str]]:
    """What `nomad usage-report condos init` would add to report.toml."""
    from nomad.condo import discover as d
    from nomad.config.access import access_from
    from nomad.config.edit import DecodeError, loads
    acc = access_from(nomad_config or {}, log=False)
    path = Path(settings.path or report_path())
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    try:
        existing = loads(text) if text else {}
    except DecodeError as e:
        raise Refused(f"{path} doesn't read as TOML ({e})") from None
    layouts = []
    for site in d.node_sites(conn):
        name = site if site is not None else d.LOCAL
        cc = settings.cluster(name)
        found = d.find(d.read_nodes(conn, site), cc.guest_partitions)
        condos = [(part, d.guess_owners(conn, part, acc, site, settings.delivery.owner_patterns,
                                        getattr(settings.delivery, "netid_max_length", 8)))
                  for part in found.condos]
        layouts.append((name, found, condos))
    return d.draft(text, existing, layouts, settings)


def apply_draft(conn, settings, nomad_config: dict, base: str | None = None) -> dict:
    from nomad.condo import config as ccfg
    from nomad.config.edit import loads
    path = Path(settings.path or report_path())
    with _WRITING:
        if base is not None and digest(path) != base:
            raise Refused(CHANGED)
        old = path.read_text(encoding="utf-8") if path.exists() else ""
        text, said = draft(conn, settings, nomad_config)
        if not said:
            return {"added": [], "backup": None}
        new = (old + text) if old else text.lstrip("\n")
        try:
            ccfg.from_dict(loads(new))
        except Exception as e:
            raise Refused(f"the draft wouldn't read ({e}); report.toml is unchanged") from None
        backup = write_in_place(path, new, lambda d: ccfg.from_dict(d) is not None)
    return {"added": said, "backup": str(backup) if backup else None}


# --- reports ---------------------------------------------------------------------

def last_month() -> str:
    from nomad.condo.figures import previous_month
    return previous_month(datetime.now())


def preview(conn, settings, nomad_config: dict, month: str, cluster: str | None,
            condo: str | None) -> str:
    """One report as its owner would get it (``condo`` None: the summary)."""
    from nomad.condo import branding, figures, run
    data = figures.build(conn, settings, month, nomad_config=nomad_config,
                         clusters=[cluster] if cluster else None, only=[condo] if condo else None)
    brand = branding.read(nomad_config, getattr(settings.delivery, "branding", True))
    owners, summary = run.build_all(data, settings, ["html"], brand)
    if condo is None:
        return summary.html
    for b in owners:
        if b.facts["condo"]["name"] == condo and (cluster is None or b.facts["cluster"]["name"] == cluster):
            return b.html
    raise Refused(f"no condo {condo}" + (f" on {cluster}" if cluster else ""))


def review_settings(settings):
    """The settings a review send uses: while review_to is set, the summary
    goes there too, like every report (summary_to may be someone who should
    get only a reviewed summary)."""
    d = settings.delivery
    if not d.reviewing:
        raise Refused("review_to is not set, so these would go to the owners. The Console sends "
                      "only to review_to; owners get theirs from the timer or "
                      "`nomad usage-report condos --send`.")
    return replace(settings, delivery=replace(d, summary_to=list(d.review_to)))


def send_review(conn, settings, nomad_config: dict, month: str, resend: bool) -> list[dict]:
    """Every report of ``month``, and the summary, to review_to only."""
    from nomad.condo import branding, figures, run
    real_summary = settings.delivery.summary_recipients()
    settings = review_settings(settings)
    data = figures.build(conn, settings, month, nomad_config=nomad_config)
    brand = branding.read(nomad_config, getattr(settings.delivery, "branding", True))
    fmts = list(settings.delivery.formats)
    owners, summary = run.build_all(data, settings, fmts, brand)
    out = run.default_out(settings, nomad_config)
    run.write(out, month, owners, summary, fmts)
    try:
        results = run.send(owners, summary, settings, nomad_config, month, out, resend=resend)
    except ValueError as e:
        raise Refused(str(e)) from None
    rows = []
    for r in results:
        would = r.get("review_of")
        if r["key"] == "summary" and real_summary != list(settings.delivery.review_to):
            would = ", ".join(real_summary)
        rows.append({"report": r["key"], "status": r["status"], "to": r["to"],
                     "would_go_to": would, "why": r.get("skip") or r.get("error")})
    return rows


# A send builds every report and mails each in turn: minutes, longer than a
# request may wait behind the web server. It runs on its own, one at a time,
# and the page asks how it is going.
_SEND = {"running": False, "month": None, "started": None, "finished": None,
         "results": None, "error": None}
_SEND_LOCK = threading.Lock()


def send_state() -> dict:
    with _SEND_LOCK:
        return dict(_SEND)


def start_send_review(open_conn, nomad_config: dict, month: str, resend: bool) -> dict:
    """Start sending ``month`` to review_to; refused at once when review_to
    isn't set or a send is running."""
    settings, problem = load_settings()
    if problem:
        raise Refused(f"report.toml doesn't read: {problem}")
    review_settings(settings)
    with _SEND_LOCK:
        if _SEND["running"]:
            raise Refused(f"A send of {_SEND['month']} is running; wait for it to finish.")
        _SEND.update(running=True, month=month, started=datetime.now().isoformat(timespec="seconds"),
                     finished=None, results=None, error=None)

    def work():
        results, error = None, None
        try:
            conn = open_conn()
            try:
                results = send_review(conn, settings, nomad_config, month, resend)
            finally:
                conn.close()
        except Refused as e:
            error = str(e)
        except Exception as e:        # noqa: BLE001 -- the page says what went wrong
            error = f"The send stopped: {type(e).__name__}: {e}"
        with _SEND_LOCK:
            _SEND.update(running=False, finished=datetime.now().isoformat(timespec="seconds"),
                         results=results, error=error)
    t = threading.Thread(target=work, name="condo-send-review", daemon=True)
    t.start()
    return send_state()
