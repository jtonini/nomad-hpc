# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""nomad-gate's backup mode (1.80.0): a lab's own storage server (its NAS)
copies the lab's folders from this cluster every night, reading each one as
the person it belongs to, and can do nothing else.

The NAS holds a key of its own. Its line in the cluster account's
authorized_keys (``nomad-gate install-key KEY --from NAS --backup
/scratch/lab1,/scratch/lab2 --name NAS``) runs

    nomad-gate serve --backup /scratch/lab1,/scratch/lab2 --name NAS [--lead PI]

or, with the NAS's settings in nomad.toml (1.80.1: [nas_backups.NAS],
nomad.storage.nas_backups; `nomad storage nas-backup NAS ...` writes both),

    nomad-gate serve --nas NAS --config /home/hpcadmin/.config/nomad/nomad.toml

and the gate then answers these requests, and only these:

    backup-list --root ROOT     what ROOT holds at its top (each folder's owner,
                                and whom it is read as), listed as the lab's
                                lead: the PI named by --lead, or ROOT's owner
    backup-send --as PERSON -- rsync --server --sender FLAGS . ROOT/@ID/
                                one folder of ROOT sent by rsync, read as
                                PERSON: its owner, or the lead (a folder whose
                                owner can't reach it, one of someone who has
                                left); @files instead of @ID: the files (not
                                folders) at ROOT's top, as the lead
    backup-report               the night's report (JSON on standard input, at
                                most 4 MB), kept for the backup_results collector
    backup-settings             (--nas) the NAS's settings from nomad.toml: where
                                each folder goes on the NAS, what rsync leaves
                                out, when it starts; the NAS takes them only when
                                its root says so (nomad-backup.py fetch --apply)

With ``chosen_by = "lead"`` in the table (1.88.0), backup-list lists only
what the lead chose (their own file, read as them), and backup-send refuses
anything else. A folder they picked once (1.98.0) is listed until a NAS
report kept here says a copy of it went well since; then no longer (the
NAS keeps what it copied). The hub's key asks, for the lead alone (``serve --edit``):
nas-copies (the copies they lead here), nas-folders (a copied folder's
folders, each marked chosen or not) and nas-choose (their choice, written
as them).

A folder is named by an id (@ and 24 of 0-9 a-f: the sha256 of its name),
never by its name, so no name ever passes through a shell. rsync's own
options are checked against a short list that only reads (no -s, which
would let the other side send more arguments, no --remove-source-files,
--log-file or --files-from, no option that follows links out of ROOT): the
NAS reads, as each person, what that person can read, and nothing on the
cluster changes. The gate never deletes anything there or on the NAS: the
NAS's copy script never passes --delete.
"""
try:
    import grp
except ImportError:                 # Windows: no Unix groups (1.86.1)
    grp = None
import hashlib
import json
import os
try:
    import pwd
except ImportError:                 # Windows: no Unix accounts (1.86.1)
    pwd = None
import re
import shlex
import stat
import subprocess
import sys
import time

ROOT_RE = re.compile(r"/[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*")
NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,39}")
TOKEN_RE = re.compile(r"@[0-9a-f]{24}")
FILES = "@files"
MAX_ROOTS = 12
# rsync's single-letter options a sender may be given here: they only shape
# what is read and how it is sent (-v -n -q; -l -o -g -D -t -p -r, as -a
# gives; -H -A -X -S -x -z -c -d -I -W -O -J -C). Not -s (more arguments
# over the connection), -L/-k/-K (links followed out of the folder), -R.
SHORT_OK = frozenset("vnqlogDtprHAXSxzcdIWOJC")
_COMPACT = re.compile(r"-([A-Za-z]*?)(e[.A-Za-z0-9]{0,40})?")
LONG_OK = frozenset({"--numeric-ids", "--ignore-errors"})
LONG_VALUE = {"--timeout": re.compile(r"[0-9]{1,6}"), "--compress-level": re.compile(r"[0-9]"),
              "--bwlimit": re.compile(r"[0-9]{1,9}(?:\.[0-9]{1,3})?[KMGkmg]?"),
              "--info": re.compile(r"[A-Za-z0-9,]{1,80}")}
MAX_FLAGS = 12
MAX_REPORT = 4 * 1024 * 1024
KEEP_REPORTS = 120
LIST_TIMEOUT = 600
MAX_ENTRIES = 20000
RSYNC_PLACES = ("/usr/bin/rsync", "/bin/rsync", "/usr/local/bin/rsync")


def _g():
    from nomad.submit import gate
    return gate


# ── what the key's line says ────────────────────────────────────────────────

def roots_from(text: str) -> list:
    """The folders a NAS may copy (``--backup``): full paths in letters,
    digits and . _ -, comma between, none of them / alone."""
    out = []
    for r in str(text or "").split(","):
        r = r.strip()
        if not ROOT_RE.fullmatch(r) or any(x in (".", "..") for x in r.split("/")[1:]):
            raise ValueError(f"--backup {r[:80]!r}: a full path in letters, digits and . _ - "
                             "(the folder a NAS copies), comma between")
        if r not in out:
            out.append(r)
    if not out or len(out) > MAX_ROOTS:
        raise ValueError(f"--backup: 1 to {MAX_ROOTS} folders, comma between")
    return out


def backup_argv(rest: list):
    """serve's words after `serve`, when they ask for the backup mode:
    {roots, name, lead}; None when they don't; ValueError when they do, wrongly."""
    if "--backup" not in rest:
        return None
    got, i = {}, 0
    while i < len(rest):
        w = rest[i]
        if w not in ("--backup", "--name", "--lead") or w in got or i + 1 >= len(rest):
            raise ValueError(f"serve --backup ROOTS --name NAME [--lead PERSON] ({w[:40]!r} isn't that)")
        got[w] = rest[i + 1]
        i += 2
    if "--name" not in got or not NAME_RE.fullmatch(got["--name"]):
        raise ValueError("serve --backup needs --name, the NAS's name (letters, digits . _ -)")
    lead = got.get("--lead")
    if lead is not None and not _g()._NAME.fullmatch(lead):
        raise ValueError("--lead: a user name")
    return {"roots": roots_from(got["--backup"]), "name": got["--name"], "lead": lead}


def nas_argv(rest: list):
    """serve's words after `serve`, for a NAS whose settings are in nomad.toml
    (1.80.1): {name, config}; None when they don't ask for it."""
    if "--nas" not in rest:
        return None
    if len(rest) != 4 or rest[0] != "--nas" or rest[2] != "--config":
        raise ValueError("serve --nas NAME --config NOMAD-TOML")
    if not NAME_RE.fullmatch(rest[1]):
        raise ValueError("--nas: the NAS's name (letters, digits . _ -)")
    if not ROOT_RE.fullmatch(rest[3]) or any(x in (".", "..") for x in rest[3].split("/")[1:]):
        raise ValueError("--config: nomad.toml's full path, in letters, digits and . _ - /")
    return {"name": rest[1], "config": rest[3]}


def nas_command(gate_path: str, name: str, config: str) -> str:
    nas_argv(["--nas", name, "--config", config])
    return f"{gate_path} serve --nas {name} --config {config}"


def nas_settings(name: str, config: str) -> dict:
    """[nas_backups.NAME] from the nomad.toml the key's line names, read now:
    only one its owner (this account) or root could have written (its
    account's own group may write it: a group no one else is in)."""
    from nomad.storage import nas_backups
    g = _g()
    why = g.unsafe(config, {0, os.getuid()}, g.private_groups(g._account()))
    if why:
        raise g.Refused(f"the settings aren't safe to take ({why})")
    try:
        data = nas_backups.load_toml(config)
    except ImportError:
        raise g.Refused("no TOML reader in this Python (3.11, or nomad's toml package)") from None
    except (OSError, ValueError) as e:
        raise g.Refused(f"{config} can't be read: {str(e)[:200]}") from None
    raw = (data.get("nas_backups") or {}).get(name) if isinstance(data.get("nas_backups"), dict) else None
    if raw is None:
        raise g.Refused(f"no [nas_backups.{name}] in {config}")
    got, problems = nas_backups.one(name, raw)
    if problems:
        raise g.Refused("; ".join(problems)[:600])
    return got


def forced_command(gate_path: str, roots: list, name: str, lead: str | None = None) -> str:
    roots = roots_from(",".join(roots))
    if not NAME_RE.fullmatch(name or ""):
        raise ValueError("--name: the NAS's name (letters, digits . _ -)")
    if lead is not None and not _g()._NAME.fullmatch(lead):
        raise ValueError("--lead: a user name")
    return (f"{gate_path} serve --backup {','.join(roots)} --name {name}"
            + (f" --lead {lead}" if lead else ""))


# ── rsync's words ───────────────────────────────────────────────────────────

def check_flags(flags: list) -> list:
    if len(flags) > MAX_FLAGS:
        raise _g().Refused("too many rsync options")
    compact = 0
    for f in flags:
        if f.startswith("--"):
            key, eq, val = f.partition("=")
            if (eq and key in LONG_VALUE and LONG_VALUE[key].fullmatch(val)) or (not eq and f in LONG_OK):
                continue
            raise _g().Refused(f"rsync {f[:40]}: not an option the gate lets a NAS use")
        m = _COMPACT.fullmatch(f)
        if not m or compact:
            raise _g().Refused(f"rsync {f[:40]}: not an option the gate lets a NAS use")
        compact += 1
        bad = sorted(set(m.group(1)) - SHORT_OK)
        if bad:
            raise _g().Refused(f"rsync -{''.join(bad)}: not an option the gate lets a NAS use "
                               "(only those that read)")
    return list(flags)


def rsync_words(words: list, roots: list) -> tuple:
    """(flags, root, id) from `rsync --server --sender FLAGS . ROOT/ID/`."""
    Refused = _g().Refused
    if words[:3] != ["rsync", "--server", "--sender"] or len(words) < 6 or words[-2] != ".":
        raise Refused("backup-send takes rsync --server --sender OPTIONS . ROOT/ID/ (rsync's own request)")
    flags, path = words[3:-2], words[-1]
    check_flags(flags)
    if not path.endswith("/"):
        raise Refused("backup-send: the folder ends in / (its contents)")
    root, _, token = path[:-1].rpartition("/")
    if root not in roots:
        raise Refused("backup-send: not a folder this key may copy")
    if token != FILES and not TOKEN_RE.fullmatch(token):
        raise Refused("backup-send: a folder is named by its id (@ and 24 of 0-9 a-f, from backup-list)")
    return flags, root, token


def token_of(name) -> str:
    raw = name if isinstance(name, bytes) else os.fsencode(name)
    return "@" + hashlib.sha256(raw).hexdigest()[:24]


# ── as the lead or a folder's owner (run) ───────────────────────────────────

def _root_ok(root: str) -> os.stat_result:
    Refused = _g().Refused
    if not ROOT_RE.fullmatch(root or ""):
        raise Refused("--root: a full path in letters, digits and . _ -")
    if os.path.realpath(root) != root:
        raise Refused(f"{root}: has a link in it (give its real path)")
    try:
        st = os.lstat(root)
    except OSError as e:
        raise Refused(f"{root}: {e.strerror}")
    if not stat.S_ISDIR(st.st_mode):
        raise Refused(f"{root}: not a folder")
    return st


def _lead_uid(lead: str) -> int:
    try:
        return pwd.getpwnam(lead).pw_uid
    except (KeyError, TypeError):
        raise _g().Refused(f"--lead: no account {str(lead)[:40]} here") from None


def _a_person(pw) -> bool:
    g = _g()
    return bool(pw and pw.pw_uid >= g.MIN_UID and pw.pw_uid not in g.NOBODY_UIDS
                and pw.pw_name not in g.NEVER and g._NAME.fullmatch(pw.pw_name))


def reaches(pw, st) -> bool:
    """Whether account ``pw`` may list and go through a folder (r and x) by
    its mode: its owner's bits, its group's (a member, or the account's own
    group), or everyone's. (An ACL could say otherwise: the copy script then
    asks again as the lead.)"""
    need_u, need_g, need_o = stat.S_IRUSR | stat.S_IXUSR, stat.S_IRGRP | stat.S_IXGRP, stat.S_IROTH | stat.S_IXOTH
    if pw.pw_uid == st.st_uid:
        return st.st_mode & need_u == need_u
    try:
        members = set(grp.getgrgid(st.st_gid).gr_mem)
    except KeyError:
        members = set()
    if pw.pw_gid == st.st_gid or pw.pw_name in members:
        return st.st_mode & need_g == need_g
    return st.st_mode & need_o == need_o


def list_root(root: str, lead: str) -> dict:
    """ROOT's top, as the lead: each entry's kind, owner, and whom it is read
    as (a folder: its owner, when it is a person who can reach it; else, and
    for files, links and the rest, the lead, in one @files pass)."""
    g = _g()
    st_root = _root_ok(root)
    if g._uid() != _lead_uid(lead):
        raise g.Refused("backup-list is run as the lab's lead")
    rows, more = [], False
    try:
        with os.scandir(root) as it:
            for e in it:
                if len(rows) >= MAX_ENTRIES:
                    more = True
                    break
                try:
                    st = e.stat(follow_symlinks=False)
                except OSError:
                    continue
                kind = ("link" if stat.S_ISLNK(st.st_mode) else "dir" if stat.S_ISDIR(st.st_mode)
                        else "file" if stat.S_ISREG(st.st_mode) else "other")
                try:
                    pw = pwd.getpwuid(st.st_uid)
                except KeyError:
                    pw = None
                owner = pw.pw_name if pw else str(st.st_uid)
                if kind == "dir":
                    as_ = owner if _a_person(pw) and reaches(pw, st_root) else lead
                    token = token_of(e.name)
                else:
                    as_, token = lead, FILES
                rows.append({"name": e.name, "raw": os.fsencode(e.name).hex(), "kind": kind, "owner": owner,
                             "uid": st.st_uid, "as": as_, "id": token, "size": st.st_size if kind != "dir" else None})
    except OSError as e:
        raise g.Refused(f"{root}: {e.strerror}")
    rows.sort(key=lambda r: (r["kind"] != "dir", r["raw"]))
    return {"root": root, "lead": lead, "entries": rows, "more": more}


def _rsync() -> str:
    g = _g()
    for p in RSYNC_PLACES:
        if os.path.isfile(p) and os.access(p, os.X_OK) and not g.unsafe(p, {0}):
            return p
    raise g.Refused("no rsync here that only root could have changed (/usr/bin/rsync)")


def send(root: str, token: str, lead: str, flags: list, exec_=None) -> None:
    """rsync's sender for one folder of ROOT (or its loose files), as whoever
    runs this: the folder's owner, or the lead. It replaces this process."""
    g = _g()
    _root_ok(root)
    check_flags(flags)
    me, lead_uid = g._uid(), _lead_uid(lead)
    if token == FILES:
        if me != lead_uid:
            raise g.Refused("the files at the top are read as the lab's lead")
        path = root + "/"
    elif TOKEN_RE.fullmatch(token or ""):
        found = None
        try:
            with os.scandir(root) as it:
                for e in it:
                    if token_of(e.name) == token:
                        found = e
                        break
        except OSError as e:
            raise g.Refused(f"can't list {root} as {g._account()}: {e.strerror}")
        if found is None:
            raise g.Refused(f"no such folder in {root} now (removed or renamed since it was listed)")
        try:
            st = found.stat(follow_symlinks=False)
        except OSError as e:
            raise g.Refused(f"{e.strerror}")
        if not stat.S_ISDIR(st.st_mode):
            raise g.Refused("not a folder (a link, or a file): it goes with the files at the top")
        if st.st_uid != me and me != lead_uid:
            raise g.Refused(f"read as its owner or the lab's lead, not as {g._account()}")
        path = os.path.join(root, found.name) + "/"
    else:
        raise g.Refused("--entry: @files, or a folder's id")
    rsync = _rsync()
    os.chdir("/")
    gentle()
    argv = [b"rsync", b"--server", b"--sender"] + [f.encode() for f in flags] + [b".", os.fsencode(path)]
    (exec_ or os.execve)(rsync, argv, {"PATH": g.TOOL_PATH, "LANG": "C", "LC_ALL": "C"})


# Linux's ioprio_set, by machine: the copy's reads at idle disk priority.
IOPRIO_SET = {"x86_64": 251, "aarch64": 30, "ppc64le": 273}


def gentle() -> list:
    """The copy gives way to anything else on the machine (1.87.4): the
    lowest processor priority, and on Linux the disk's idle time only, so a
    person at a lab's workstation, or on a cluster's head node, comes first.
    What could be set, as words (a failure only leaves it as it was)."""
    done = []
    try:
        os.nice(19 - os.nice(0))
        done.append("nice 19")
    except OSError:
        pass
    nr = IOPRIO_SET.get(os.uname().machine) if sys.platform.startswith("linux") else None
    if nr:
        try:
            import ctypes
            libc = ctypes.CDLL(None, use_errno=True)
            if libc.syscall(nr, 1, 0, 3 << 13) == 0:          # this process, class idle
                done.append("idle disk")
        except (OSError, AttributeError):
            pass
    return done


LIST_USAGE = ("backup-list --root ROOT --lead PERSON [--choice NAS --until nothing|everything] [--people GROUP] "
              "[--all]")


def _list_words(rest: list) -> dict:
    """backup-list --root ROOT --lead PERSON [--choice NAS --until nothing|everything] [--people GROUP] [--all]."""
    from nomad.storage import nas_backups
    g = _g()
    if len(rest) < 4 or rest[0] != "--root" or rest[2] != "--lead":
        raise g.Refused(LIST_USAGE)
    out = {"root": rest[1], "lead": rest[3], "choice": None, "until": None, "people": None, "all": False}
    more = list(rest[4:])
    while more:
        word = more.pop(0)
        if word == "--all" and not out["all"]:
            out["all"] = True
            continue
        value = more.pop(0) if more else None
        if word == "--choice" and out["choice"] is None and value and nas_backups.NAME_RE.fullmatch(value):
            out["choice"] = value
        elif word == "--until" and out["until"] is None and value in nas_backups.UNTIL:
            out["until"] = value
        elif word == "--people" and out["people"] is None and value and nas_backups.GROUP_RE.fullmatch(value):
            out["people"] = value
        else:
            raise g.Refused(LIST_USAGE)
    if (out["choice"] is None) != (out["until"] is None):
        raise g.Refused(LIST_USAGE)
    return out


def listed(rest: list) -> dict:
    """backup-list's answer, as the lead: ROOT's top, and with --choice only
    what they chose (with --all, everything, each marked chosen or not)."""
    from nomad.storage import nas_backups
    g = _g()
    w = _list_words(rest)
    doc = list_root(w["root"], w["lead"])
    if w["people"]:
        # Only the lab's people's folders (1.89.0): a cluster's /home or /scratch holds everyone's.
        seen: dict = {}
        doc["entries"] = [e for e in doc["entries"] if e.get("kind") == "dir"
                          and nas_backups.in_lab(e.get("owner"), w["people"], w["lead"], seen)]
        doc["people"] = w["people"]
    if w["choice"]:
        try:
            choice = nas_backups.read_choice(w["choice"])
        except (OSError, ValueError) as e:
            raise g.Refused(f"the lead's choice can't be taken: {e}") from None
        doc["entries"], files = nas_backups.chosen(doc["entries"], choice, w["until"], w["root"], mark=w["all"])
        doc.update(chose=choice is not None, saved=(choice or {}).get("saved") or None, files=files,
                   until=w["until"])
    return doc


def choose(rest: list, body: str) -> dict:
    """nas-choose --nas NAS --roots ROOT,ROOT...: the lead's choice
    (JSON on standard input), written as them, for those folders only."""
    from nomad.storage import nas_backups
    g = _g()
    if len(rest) != 4 or rest[0] != "--nas" or rest[2] != "--roots" or not nas_backups.NAME_RE.fullmatch(rest[1]):
        raise g.Refused("nas-choose --nas NAS --roots FOLDER,FOLDER (the choice on standard input)")
    roots = [r for r in rest[3].split(",") if r]
    try:
        doc = json.loads(body or "")
        clean = nas_backups.clean_choice(doc, roots)
        _stamp_once(rest[1], clean)
        saved = nas_backups.write_choice(rest[1], clean)
    except ValueError as e:
        raise g.Refused(f"not a choice nomad takes: {str(e)[:300]}") from None
    except OSError as e:
        raise g.Refused(f"the choice couldn't be written: {e.strerror or e}") from None
    return {"ok": True, "nas": rest[1], "saved": saved,
            "chosen": {r: len(p["folders"]) + (1 if p["files"] else 0) for r, p in clean.items()}}


def _stamp_once(nas: str, clean: dict, now: str | None = None) -> None:
    """When each folder picked once was picked (1.98.0): as before for one
    picked once already (so a copy that went well still counts), now for the
    rest. A when given with the choice is never taken."""
    from nomad.storage import nas_backups
    try:
        prev = (nas_backups.read_choice(nas) or {}).get("roots") or {}
    except (OSError, ValueError):
        prev = {}
    now = now or time.strftime("%Y-%m-%dT%H:%M:%S")
    for root, pick in clean.items():
        if pick.get("once"):
            before = (prev.get(root) or {}).get("once") or {}
            pick["once"] = {i: before.get(i) or now for i in pick["once"]}


# ── folders picked once (1.98.0), as the gate's account ─────────────────────

ONCE_DONE = "once-done.json"
_STAMP = re.compile(r"(\d{4})(\d\d)(\d\d)T(\d\d)(\d\d)(\d\d)")
COPIED = (0, 23, 24)                 # rsync's exits the NAS's copy counts as copied


def _stamp_iso(fname: str) -> str | None:
    m = _STAMP.match(fname)
    return f"{m[1]}-{m[2]}-{m[3]}T{m[4]}:{m[5]}:{m[6]}" if m else None


def once_done(name: str, root: str, once: dict, place: str | None = None) -> dict:
    """{id: when}: the folders of ROOT picked once (``once``: {id: when they
    were picked}) that NAS copy NAME took well since: a report it sent,
    kept here after they were picked, with that folder copied (exit 0, 23
    or 24). What is found is kept beside the reports (once-done.json), so
    that it outlasts them."""
    wanted = {i: w for i, w in (once or {}).items() if isinstance(i, str) and isinstance(w, str) and w}
    if not wanted:
        return {}
    place = place or _report_dir(name)
    path = os.path.join(place, ONCE_DONE)
    try:
        with open(path, encoding="utf-8") as f:
            known = json.load(f)
    except (OSError, ValueError):
        known = {}
    known = known if isinstance(known, dict) else {}
    mine = known.get(root) if isinstance(known.get(root), dict) else {}
    done = {i: mine[i] for i in wanted if isinstance(mine.get(i), str) and mine[i] > wanted[i]}
    todo = {i: w for i, w in wanted.items() if i not in done}
    new = {}
    if todo:
        try:
            names = sorted(x for x in os.listdir(place) if x.endswith(".json") and not x.startswith(".")
                           and x != ONCE_DONE)
        except OSError:
            names = []
        oldest = min(todo.values())
        for fname in reversed(names):                # the newest first
            at = _stamp_iso(fname)
            if not at or at <= oldest:
                break
            try:
                with open(os.path.join(place, fname), encoding="utf-8") as f:
                    doc = json.loads(f.read(MAX_REPORT + 1))
            except (OSError, ValueError):
                continue
            if not isinstance(doc, dict) or doc.get("dry_run") or doc.get("top_only"):
                continue
            for c in doc.get("copies") or []:
                if not isinstance(c, dict) or c.get("root") != root or c.get("kind") != "dir" \
                        or c.get("rc") not in COPIED:
                    continue
                cid = c.get("id") if TOKEN_RE.fullmatch(str(c.get("id") or "")) else (
                    token_of(c["entry"]) if isinstance(c.get("entry"), str) and c["entry"] else None)
                if cid in todo and cid not in new and at > todo[cid]:
                    new[cid] = at
            if len(new) == len(todo):
                break
    if new:
        known[root] = {**mine, **new}
        try:
            tmp = os.path.join(place, f".{ONCE_DONE}.{os.getpid()}.tmp")
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(known, f, sort_keys=True)
            os.replace(tmp, path)
        except OSError:
            pass                                     # found again next time
    return {**done, **new}


def without_done_once(name: str, root: str, entries: list) -> tuple[list, dict]:
    """(entries, done): a lead's list without the folders picked once that
    a copy took well since (they stay on the NAS, no longer updated)."""
    once = {e["id"]: e["once"] for e in entries or [] if isinstance(e, dict) and e.get("once")
            and e.get("id") != FILES}
    done = once_done(name, root, once) if once else {}
    return [e for e in entries or [] if not (isinstance(e, dict) and e.get("id") in done)], done


def run(words: list, me: str, exec_=None) -> int:
    """The run side: `nomad-gate run backup-list ...` / `backup-send ...` /
    `nas-choose ...` (1.88.0), as a person."""
    g = _g()
    op, rest = words[0], words[1:]
    try:
        if g._uid() < g.MIN_UID:
            raise g.Refused("run is for a person's own account")
        if op == "backup-list":
            return g.answer({"ok": True, **listed(rest)})
        if op == "nas-choose":
            body = sys.stdin.read(nas_backups_max() + 1)
            return g.answer(choose(rest, body))
        if len(rest) < 7 or rest[0] != "--root" or rest[2] != "--entry" or rest[4] != "--lead" or rest[6] != "--":
            raise g.Refused("backup-send --root ROOT --entry ID --lead PERSON -- RSYNC-OPTIONS")
        send(rest[1], rest[3], rest[5], rest[7:], exec_=exec_)
    except g.Refused as e:
        if op in ("backup-list", "nas-choose"):
            return g.refuse(str(e))
        sys.stderr.write(f"nomad-gate: {g.clean(str(e))}\n")
        return 2
    return 2


def nas_backups_max() -> int:
    from nomad.storage import nas_backups
    return nas_backups.MAX_CHOICE


# ── serve: as the cluster's account, for the NAS's key ──────────────────────

def _lead(root: str, lead: str | None):
    g = _g()
    if lead:
        return g.person(lead)
    try:
        st = os.stat(root)
    except OSError as e:
        raise g.Refused(f"{root}: {e.strerror}")
    try:
        name = pwd.getpwuid(st.st_uid).pw_name
    except KeyError:
        raise g.Refused(f"{root} belongs to no account here: the key's line needs --lead PERSON") from None
    try:
        return g.person(name)
    except g.Refused:
        raise g.Refused(f"{root} belongs to {name}, not a person: the key's line needs --lead PERSON") from None


def _choice_words(settings: dict | None, name: str) -> list:
    """backup-list's words for the lead's choice and the lab's people, when
    the table says so (none: everything, as before 1.88.0)."""
    words = []
    if settings and settings.get("chosen_by") == "lead":
        words += ["--choice", name, "--until", settings.get("until_chosen") or "nothing"]
    if settings and settings.get("people"):
        words += ["--people", settings["people"]]
    return words


def _chosen_ids(run_, sudo, me, root, lead, settings, name, plain) -> set | None:
    """The ids the lead's list gives (@files among them when the files at
    the top are chosen); None when it couldn't be had."""
    g = _g()
    try:
        r = run_([sudo, "-n", "-u", lead, me, "run", "backup-list", "--root", root, "--lead", lead]
                 + _choice_words(settings, name), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                 stderr=subprocess.PIPE, text=True, errors="replace", timeout=LIST_TIMEOUT, env=plain)
    except (OSError, subprocess.TimeoutExpired):
        return None
    for line in reversed((r.stdout or "").strip().splitlines()):
        try:
            doc = json.loads(line)
        except ValueError:
            continue
        if isinstance(doc, dict) and doc.get("ok"):
            entries, _done = without_done_once(name, root, doc.get("entries") or [])
            return {e.get("id") for e in entries if isinstance(e, dict)}
        break
    g._log(f"backup {name}: the lead's list of {root} failed")
    return None


# ── what the hub's key may ask for the lead (1.88.0, serve --edit) ──────────

def account_config() -> str:
    """This account's nomad.toml, where its [nas_backups] are."""
    return os.path.expanduser(os.environ.get("NOMAD_GATE_CONFIG") or "~/.config/nomad/nomad.toml")


def led_copies(user: str, config: str | None = None) -> list:
    """The NAS copies here whose folders USER picks (chosen_by = "lead",
    lead = USER): name, the folders it takes, when, and before a choice. A
    table that doesn't read leaves it out; no file, none."""
    from nomad.storage import nas_backups
    g = _g()
    config = config or account_config()
    if not os.path.exists(config):
        return []
    why = g.unsafe(config, {0, os.getuid()}, g.private_groups(g._account()))
    if why:
        raise g.Refused(f"this account's settings aren't safe to take ({why})")
    try:
        data = nas_backups.load_toml(config)
    except (ImportError, OSError, ValueError) as e:
        raise g.Refused(f"this account's settings can't be read: {str(e)[:200]}") from None
    got, _problems = nas_backups.from_config(data)
    return [{"name": n["name"], "to": n.get("to") or n["name"], "roots": sorted(n["copies"]), "at": n["at"],
             "until_chosen": n["until_chosen"], "once": True,
             "on": n["on"], "people": bool(n.get("people")), "group": n.get("people")}
            for n in got if n.get("chosen_by") == "lead" and n.get("lead") == user]


def for_lead(op: str, got: dict, user: str, config: str | None = None):
    """nas-copies: the copies USER leads here. nas-folders and nas-choose:
    the words the run side gets, as USER, once the copy is theirs to pick
    and the folder one it takes; else Refused."""
    g = _g()
    copies = led_copies(user, config)
    if op == "nas-copies":
        return [{k: v for k, v in c.items() if k != "group"} for c in copies]
    mine = next((c for c in copies if c["name"] == got.get("--nas")), None)
    if mine is None:
        raise g.Refused(f"{got.get('--nas')}: not a NAS copy here whose folders {user} picks")
    if op == "nas-folders":
        if got.get("--root") not in mine["roots"]:
            raise g.Refused(f"{got.get('--root')}: not one of the folders {mine['name']} takes")
        return (["backup-list", "--root", got["--root"], "--lead", user, "--choice", mine["name"],
                 "--until", mine["until_chosen"]] + (["--people", mine["group"]] if mine.get("group") else [])
                + ["--all"])
    return ["nas-choose", "--nas", mine["name"], "--roots", ",".join(mine["roots"])]


def _report_dir(name: str) -> str:
    return os.path.join(_g().state_dir(), "backups", name)


def keep_report(name: str, data: bytes, now: float | None = None) -> str:
    """The night's report, kept as this account (0600) for the collector;
    the newest KEEP_REPORTS kept."""
    g = _g()
    if len(data) > MAX_REPORT:
        raise g.Refused(f"the report is over {MAX_REPORT // (1024 * 1024)} MB")
    try:
        doc = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise g.Refused("the report isn't JSON") from None
    if not isinstance(doc, dict) or doc.get("nomad_backup") != 1:
        raise g.Refused("not a nomad backup report (nomad_backup: 1)")
    place = _report_dir(name)
    os.makedirs(place, mode=0o700, exist_ok=True)
    stamp = time.strftime("%Y%m%dT%H%M%S", time.localtime(now or time.time()))
    final = os.path.join(place, f"{stamp}.json")
    n = 0
    while os.path.exists(final):
        n += 1
        final = os.path.join(place, f"{stamp}-{n}.json")
    tmp = os.path.join(place, f".{stamp}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.replace(tmp, final)
    kept = sorted(x for x in os.listdir(place) if x.endswith(".json") and not x.startswith("."))
    for old in kept[:-KEEP_REPORTS]:
        try:
            os.unlink(os.path.join(place, old))
        except OSError:
            pass
    return os.path.basename(final)


def _fail(why: str, code: int = 2) -> int:
    """A refusal said where rsync shows it (its standard error): standard
    output is rsync's own stream."""
    sys.stderr.write(f"nomad-gate: {_g().clean(why)}\n")
    sys.stderr.flush()
    return code


def serve(me: str, roots: list | None, name: str, lead: str | None = None, env=None, run_=None, exec_=None,
          check_=None, stdin=None, config: str | None = None) -> int:
    """``config`` (1.80.1, serve --nas): the folders and the lead are read
    from [nas_backups.NAME] there at each request; ``roots`` is then None."""
    g = _g()
    env = os.environ if env is None else env
    run_ = run_ or subprocess.run
    original = env.get("SSH_ORIGINAL_COMMAND")
    if original is None:
        return g.refuse("serve is for sshd (the NAS key's authorized_keys command=)")
    try:
        words = shlex.split(original)
    except ValueError:
        return g.refuse("the request's quotes don't close")
    if words and os.path.basename(words[0]) == g.GATE:
        words = words[1:]
    op = words[0] if words else ""
    plain = {"PATH": g.TOOL_PATH, "LANG": "C", "LC_ALL": "C"}
    settings = None
    if config is not None:
        try:
            settings = nas_settings(name, config)
        except g.Refused as e:
            g._log(f"backup {name}: refused: {e}")
            return _fail(str(e)) if op == "backup-send" else g.refuse(str(e))
        roots, lead = list(settings["copies"]), settings["lead"]
    if op == "version" and len(words) == 1:
        return g.answer({**g._version(), "backup": True, "roots": roots, "name": name})
    if op == "backup-settings" and len(words) == 1:
        if settings is None:
            return g.refuse("this key's settings aren't in nomad.toml (its line says serve --backup, not --nas)")
        return g.answer({"ok": True, **{k: settings[k] for k in ("name", "copies", "excludes", "at", "lead")}})
    if op == "backup-report":
        if len(words) != 1:
            return g.refuse("backup-report takes nothing but the report (on standard input)")
        stream = stdin if stdin is not None else sys.stdin.buffer
        data = stream.read(MAX_REPORT + 1) or b""
        if isinstance(data, str):
            data = data.encode("utf-8", errors="surrogateescape")
        try:
            kept = keep_report(name, data)
        except g.Refused as e:
            g._log(f"backup {name}: report refused: {e}")
            return g.refuse(str(e))
        except OSError as e:
            return g.refuse(f"the report couldn't be kept: {e.strerror or e}", 4)
        g._log(f"backup {name}: report kept ({len(data)} bytes)")
        return g.answer({"ok": True, "kept": kept})
    if op == "backup-list":
        if len(words) != 3 or words[1] != "--root" or words[2] not in roots:
            g._log(f"backup {name}: refused: {original[:200]}")
            return g.refuse("backup-list --root ROOT, ROOT one of the folders this key may copy")
        root = words[2]
        try:
            pw = _lead(root, lead)
            sudo = g._sudo()
        except g.Refused as e:
            return g.refuse(str(e))
        why = check_(me) if check_ else g.checked(me, g.state_dir())
        if why:
            g._log(f"refused (unsafe install): {why}")
            return g.refuse(f"the gate won't serve as it is installed: {why}", 3)
        try:
            pre = run_([sudo, "-n", "-l", "-u", pw.pw_name, me, "run"], stdin=subprocess.DEVNULL,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace",
                       timeout=g.PREFLIGHT_TIMEOUT, env=plain)
            if pre.returncode != 0:
                return g.refuse(f"this account may not act as {pw.pw_name} here (sudo)", 5)
            r = run_([sudo, "-n", "-u", pw.pw_name, me, "run", "backup-list", "--root", root, "--lead", pw.pw_name]
                     + _choice_words(settings, name),
                     stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                     errors="replace", timeout=LIST_TIMEOUT, env=plain)
        except subprocess.TimeoutExpired:
            return g.refuse(f"no list of {root} within {LIST_TIMEOUT} s", 4)
        except OSError as e:
            return g.refuse(f"sudo could not run: {e}", 4)
        doc = None
        for line in reversed((r.stdout or "").strip().splitlines()):
            try:
                doc = json.loads(line)
            except ValueError:
                continue
            if isinstance(doc, dict):
                break
            doc = None
        if doc is None:
            return g.refuse(f"the gate as {pw.pw_name} ended with exit {r.returncode}: "
                            f"{(r.stderr or '').strip()[-300:] or 'nothing said'}", 4)
        if doc.get("ok") and _choice_words(settings, name):
            # picked once (1.98.0): no longer listed once a copy of it went well
            doc["entries"], done = without_done_once(name, root, doc.get("entries") or [])
            if done:
                doc["once_done"] = len(done)
                g._log(f"backup {name}: {root}: {len(done)} folder(s) picked once already copied, not listed")
        g._log(f"backup {name}: listed {root} as {pw.pw_name}: "
               f"{len(doc.get('entries') or [])} entries" if doc.get("ok") else f"backup {name}: {root}: not listed")
        return g.answer(doc, r.returncode)
    if op == "backup-send":
        try:
            if len(words) < 5 or words[1] != "--as" or words[3] != "--":
                raise g.Refused("backup-send --as PERSON -- rsync ... (the copy script's --rsync-path)")
            who = g.person(words[2])
            flags, root, token = rsync_words(words[4:], roots)
            pw = _lead(root, lead)
            sudo = g._sudo()
        except g.Refused as e:
            g._log(f"backup {name}: refused: {e} ({original[:200]})")
            return _fail(str(e))
        why = check_(me) if check_ else g.checked(me, g.state_dir())
        if why:
            g._log(f"refused (unsafe install): {why}")
            return _fail(f"the gate won't serve as it is installed: {why}", 3)
        try:
            pre = run_([sudo, "-n", "-l", "-u", who.pw_name, me, "run"], stdin=subprocess.DEVNULL,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace",
                       timeout=g.PREFLIGHT_TIMEOUT, env=plain)
        except (OSError, subprocess.TimeoutExpired) as e:
            return _fail(f"sudo could not be asked: {e}", 4)
        if pre.returncode != 0:
            return _fail(f"this account may not act as {who.pw_name} here (sudo)", 5)
        if _choice_words(settings, name):
            # Only what the lead chose (1.88.0): their list, as them, names this folder (or the files).
            ids = _chosen_ids(run_, sudo, me, root, pw.pw_name, settings, name, plain)
            if ids is None:
                return _fail("the lead's choice couldn't be read: nothing is sent", 4)
            if token not in ids:
                g._log(f"backup {name}: refused: {root}/{token} isn't chosen")
                return _fail("not one of the folders the lead chose to copy")
        g._log(f"backup {name}: user={who.pw_name} {root}/{token}")
        argv = [sudo, "-n", "-u", who.pw_name, me, "run", "backup-send", "--root", root, "--entry", token,
                "--lead", pw.pw_name, "--"] + flags
        try:
            (exec_ or os.execve)(sudo, argv, plain)
        except OSError as e:
            return _fail(f"sudo could not run: {e}", 4)
        return 0                                    # only when exec_ is a test's
    g._log(f"backup {name}: refused: {original[:200]}")
    return g.refuse(f"not something this key may ask: {op[:40] or '(nothing)'} (backup-list, backup-send, "
                    "backup-report, backup-settings)")
