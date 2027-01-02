# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""A lab's NAS copying folders of this cluster each night (1.80.1): its
settings, all of them, in this cluster's nomad.toml.

    [nas_backups.nas1]
    nas_key = "ssh-ed25519 AAAA... nomad-backup@nas1"   # the NAS's key (nomad-backup.py setup prints it)
    nas_address = "10.0.0.9"            # where the NAS connects from (sshd's from=)
    copies = { "/scratch/lab1" = "/mnt/pool/lab1", "/scratch/lab2" = "/mnt/pool/lab2" }
    lead = "pi1"                        # whom the folders are listed as, and read as when their
                                        #   owner can't (default: each folder's owner)
    on = "fs1:/scratch"                 # where those folders are, as the storage scans name it
    at = "23:40"                        # when the NAS starts its copy each night
    excludes = ["Rtmp*/", ".nfs*"]      # what rsync leaves out
    # late_hours = 30                   # no report this long: said, and a warning
    # gate = "/usr/local/sw/nomad/bin/nomad-gate"   # nomad-gate here
    # chosen_by = "lead"                # (1.88.0) only the folders the lead picks in the Console
    # until_chosen = "nothing"          #   ... and before they pick: "nothing", or "everything"
    # people = "pi1$"                   # (1.89.0) only the folders of this group's people (and the lead's)
    # nas = "nas1"                      # (1.96.0) the NAS it lands on, as the storage scans name it, when
                                        #   the table's name isn't that (a second copy to one NAS, from
                                        #   another place, takes a name of its own: [nas_backups.nas1-home])
    # set_aside_days = 30               # (1.99.0) a folder set aside is emptied after this many days
    # bring_back = true                 # (1.100.0) the lead may have a folder the NAS holds brought back:
                                        #   written as its owner into a new folder beside where it was

With ``people`` (a group, the lab's), a copied folder that holds everyone's
folders (a cluster's /home or /scratch) offers and sends only the folders
owned by that group's members and by the lead: the gate lists nothing
else, sends nothing else, and leaves the loose files at its top alone.

With ``chosen_by = "lead"`` the lead (the PI) picks, in the Console, which
folders of each copied folder go to the NAS, and the files at its top or
not. A folder may be picked once (1.98.0): the next night's copy takes it,
and after a copy of it went well it is no longer listed to the NAS, which
keeps what it copied (the gate knows from the NAS's reports, kept here). The choice is a file of the lead's own (``~/.config/nomad/nas-copies/
NAME.json`` on this machine), written as them through the gate and read as
them each night: the gate lists the NAS nothing else, and refuses to send
anything else. Where each folder goes on the NAS stays the NAS's own say.

`nomad storage nas-backup NAME ...` writes the table and the NAS key's line
in this account's authorized_keys (``nomad-gate serve --nas NAME --config
THIS-FILE``): the gate then reads the folders and the lead from here, the
backup_results collector reads the NAS's reports as a system of format
``nomad``, and the NAS takes the rest (where each folder goes, what is left
out, when) when root there runs ``nomad-backup.py fetch --apply``.

Everything here is read with the standard library alone (the gate may run
where nomad's other libraries aren't installed).
"""
from __future__ import annotations

import json
import os
import re
import stat
import tempfile
import time

NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,39}")
ROOT_RE = re.compile(r"/[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*")
USER_RE = re.compile(r"[a-z_][a-z0-9_.-]{0,31}")
AT_RE = re.compile(r"([01]?[0-9]|2[0-3]):([0-5][0-9])")
FROM_RE = re.compile(r"[A-Za-z0-9.:*?/!,-]{1,200}")
PLACE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}:/[A-Za-z0-9._/-]*")
SERVER_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
MAX_COPIES = 12
DEFAULT_AT = "23:40"
DEFAULT_EXCLUDES = [".nfs*"]                 # NFS's own placeholders: never anyone's data
DEFAULT_GATE = "/usr/local/sw/nomad/bin/nomad-gate"
KEYS = ("nas_key", "nas_address", "copies", "lead", "on", "at", "excludes", "late_hours", "gate", "chosen_by",
        "until_chosen", "people", "nas", "set_aside_days", "bring_back")
SET_ASIDE_DAYS = 30                          # how long a folder set aside waits before it is emptied (1.99.0)
# bring_back = true (1.100.0): the lab's PI may have a folder this NAS holds brought back to the cluster,
# written as its owner into a new folder beside where it was. Off unless the table says so: the NAS's key
# then writes on the cluster, where without it it only reads.
GROUP_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.$-]{0,63}")      # a lab's group (pi1$, lab_kim, ...)
CHOSEN_BY = ("lead",)
UNTIL = ("nothing", "everything")
TOKEN_RE = re.compile(r"@[0-9a-f]{24}")      # a folder's id (gate_backup.token_of)
MAX_CHOICE = 512 * 1024                      # a choice file, at most
MAX_CHOSEN = 5000                            # folders chosen in one copied folder, at most
SAVED_RE = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d")   # when a folder was picked once


def _plain_path(p: str) -> bool:
    return bool(ROOT_RE.fullmatch(p or "")) and not any(x in (".", "..") for x in p.split("/")[1:])


def one(name: str, raw) -> tuple[dict | None, list]:
    """[nas_backups.NAME], checked: (settings, problems)."""
    where = f"[nas_backups.{name}]"
    if not NAME_RE.fullmatch(str(name)):
        return None, [f"{where}: the NAS's name in letters, digits and . _ -"]
    if not isinstance(raw, dict):
        return None, [f"{where}: a table"]
    problems = [f"{where}: {k} isn't a setting here ({', '.join(KEYS)})" for k in raw if k not in KEYS]
    copies = raw.get("copies")
    if not isinstance(copies, dict) or not copies or len(copies) > MAX_COPIES:
        problems.append(f"{where}: copies, a table of 1 to {MAX_COPIES} "
                        "\"CLUSTER-FOLDER\" = \"NAS-FOLDER\" (full paths)")
        copies = {}
    for src, dst in copies.items():
        if not _plain_path(str(src)) or not isinstance(dst, str) or not _plain_path(dst):
            problems.append(f"{where}: copies {str(src)[:80]!r}: both full paths in letters, digits and . _ - /")
    if len(set(copies.values())) != len(copies):
        problems.append(f"{where}: copies: each NAS folder once")
    lead = raw.get("lead")
    if lead is not None and not (isinstance(lead, str) and USER_RE.fullmatch(lead)):
        problems.append(f"{where}: lead, a user name")
    at = str(raw.get("at", DEFAULT_AT))
    if not AT_RE.fullmatch(at):
        problems.append(f"{where}: at, HH:MM (24 hours)")
    excludes = raw.get("excludes", DEFAULT_EXCLUDES)
    if not isinstance(excludes, list) or len(excludes) > 20 or not all(
            isinstance(x, str) and x and len(x) <= 200 and not re.search(r"[\x00-\x1f]", x) for x in excludes):
        problems.append(f"{where}: excludes, a list of rsync patterns")
        excludes = []
    addr = raw.get("nas_address")
    if addr is not None and not (isinstance(addr, str) and FROM_RE.fullmatch(addr)):
        problems.append(f"{where}: nas_address, the NAS's address (sshd's from= pattern)")
    key = raw.get("nas_key")
    if key is not None and not (isinstance(key, str) and re.fullmatch(r"[a-z0-9@.-]+ [A-Za-z0-9+/=]+( \S+)?", key.strip())):
        problems.append(f"{where}: nas_key, the NAS's public key line")
    to = raw.get("nas", name)          # the NAS it lands on, as the storage scans name it (1.96.0)
    if not (isinstance(to, str) and SERVER_RE.fullmatch(to)):
        problems.append(f"{where}: nas, the NAS's name as the storage scans name it (when the table's name isn't)")
    on = raw.get("on")
    if on is not None and not (isinstance(on, str) and PLACE_RE.fullmatch(on)):
        problems.append(f"{where}: on, the place as the storage scans name it (server:/path)")
    gate = str(raw.get("gate", DEFAULT_GATE))
    if not _plain_path(gate) or os.path.basename(gate) != "nomad-gate":
        problems.append(f"{where}: gate, nomad-gate's full path here")
    try:
        late = float(raw.get("late_hours", 30))
    except (TypeError, ValueError):
        problems.append(f"{where}: late_hours, hours")
        late = 30.0
    chosen_by = raw.get("chosen_by")
    if chosen_by is not None and chosen_by not in CHOSEN_BY:
        problems.append(f"{where}: chosen_by, \"lead\" (the lead picks the folders in the Console)")
    if chosen_by == "lead" and lead is None:
        problems.append(f"{where}: chosen_by = \"lead\" needs lead (whose choice it is)")
    until = raw.get("until_chosen", "nothing")
    if until not in UNTIL:
        problems.append(f"{where}: until_chosen, \"nothing\" or \"everything\" (before the lead picks)")
    people = raw.get("people")
    if people is not None and (not isinstance(people, str) or not GROUP_RE.fullmatch(people)):
        problems.append(f"{where}: people, a group's name (the lab's: its people's folders alone are copied)")
    if people is not None and lead is None:
        problems.append(f"{where}: people needs lead (the lab's PI, whose folders come too)")
    days = raw.get("set_aside_days", SET_ASIDE_DAYS)
    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= 365:
        problems.append(f"{where}: set_aside_days, 1 to 365 (days a folder set aside waits before it is emptied)")
        days = SET_ASIDE_DAYS
    bring = raw.get("bring_back", False)
    if not isinstance(bring, bool):
        problems.append(f"{where}: bring_back, true or false (whether the PI may have folders brought back)")
    if bring is True and chosen_by != "lead":
        problems.append(f"{where}: bring_back needs chosen_by = \"lead\" (the PI asks for it)")
    if problems:
        return None, problems
    return {"name": name, "to": to, "nas_key": key, "nas_address": addr, "copies": dict(copies), "lead": lead, "on": on,
            "at": at, "excludes": list(excludes), "late_hours": late, "gate": gate, "chosen_by": chosen_by,
            "until_chosen": until, "people": people, "set_aside_days": days, "bring_back": bring is True}, []


def from_config(config: dict) -> tuple[list, list]:
    """Every [nas_backups.NAME], checked: (settings, problems)."""
    raw = (config or {}).get("nas_backups") or {}
    if not isinstance(raw, dict):
        return [], ["[nas_backups]: tables, one per NAS ([nas_backups.NAME])"]
    out, problems = [], []
    for name, body in sorted(raw.items()):
        got, why = one(name, body)
        problems += why
        if got:
            out.append(got)
    return out, problems


def reports(name: str, home: str | None = None) -> str:
    """Where nomad-gate keeps a NAS's nightly reports, in its account's home."""
    return os.path.join(home or os.path.expanduser("~"), ".local", "state", "nomad-gate", "backups", name, "*.json")


def load_toml(path: str) -> dict:
    """A nomad.toml, read with what this Python has (tomllib, else toml)."""
    try:
        import tomllib as parser
    except ModuleNotFoundError:                       # Python 3.10
        import toml as parser                         # nomad's own dependency there
    with open(path, encoding="utf-8") as f:
        return parser.loads(f.read())


# ── the lead's choice (1.88.0) ──────────────────────────────────────────────

def choice_path(name: str, home: str | None = None) -> str:
    """The lead's choice for NAS copy NAME, in their own home."""
    return os.path.join(home or os.path.expanduser("~"), ".config", "nomad", "nas-copies", f"{name}.json")


def clean_choice(doc, roots=None) -> dict:
    """A choice, checked: {root: {"files": bool, "folders": [ids]}} for
    roots among ``roots`` (when given); else ValueError, saying why. A
    root's "once" (1.98.0), the folders among its folders copied once, as a
    list of ids or {id: when it was picked once}, comes out as {id: when}
    ("" for a when still to be given); ids not among its folders are left
    out, and so is an empty "once"."""
    if not isinstance(doc, dict) or not isinstance(doc.get("roots"), dict):
        raise ValueError("a choice is {\"roots\": {FOLDER: {\"files\": true or false, \"folders\": [ids]}}}")
    out = {}
    if len(doc["roots"]) > MAX_COPIES:
        raise ValueError(f"at most {MAX_COPIES} folders")
    for root, pick in doc["roots"].items():
        if not _plain_path(str(root)) or (roots is not None and root not in roots):
            raise ValueError(f"{str(root)[:80]!r} isn't one of the folders this copy takes")
        if not isinstance(pick, dict) or not isinstance(pick.get("files", False), bool) \
                or not isinstance(pick.get("folders", []), list):
            raise ValueError(f"{root}: {{\"files\": true or false, \"folders\": [ids]}}")
        ids = pick.get("folders") or []
        if len(ids) > MAX_CHOSEN or not all(isinstance(i, str) and TOKEN_RE.fullmatch(i) for i in ids):
            raise ValueError(f"{root}: folders, at most {MAX_CHOSEN} ids (@ and 24 of 0-9 a-f)")
        out[root] = {"files": bool(pick.get("files", False)), "folders": sorted(set(ids))}
        once = pick.get("once")
        if once is None:
            continue
        if isinstance(once, list):
            if not all(isinstance(i, str) for i in once):
                raise ValueError(f"{root}: once, the ids of folders copied once (among its folders)")
            once = dict.fromkeys(once, "")
        if not isinstance(once, dict) or len(once) > MAX_CHOSEN or not all(
                isinstance(i, str) and TOKEN_RE.fullmatch(i) and isinstance(w, str) and (not w or SAVED_RE.fullmatch(w))
                for i, w in once.items()):
            raise ValueError(f"{root}: once, the ids of folders copied once (among its folders)")
        kept = {i: w for i, w in sorted(once.items()) if i in out[root]["folders"]}
        if kept:
            out[root]["once"] = kept
    return out


def read_choice(name: str, home: str | None = None) -> dict | None:
    """The lead's choice, as clean_choice gives it, with "saved"; None when
    they haven't chosen. Run as the lead: a file that isn't theirs alone (a
    link, someone else's, writable by others) is refused (ValueError)."""
    path = choice_path(name, home)
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o022:
        raise ValueError(f"{path} isn't a file of yours alone (a link, another's, or writable by others)")
    with open(path, encoding="utf-8") as f:
        text = f.read(MAX_CHOICE + 1)
    if len(text) > MAX_CHOICE:
        raise ValueError(f"{path} is too long for a choice")
    try:
        doc = json.loads(text)
    except ValueError:
        raise ValueError(f"{path} isn't a choice nomad wrote") from None
    return {"roots": clean_choice(doc), "saved": str(doc.get("saved") or "")[:32]}


def write_choice(name: str, roots: dict, home: str | None = None) -> str:
    """The lead's choice written (0600, in a folder of theirs, 0700), in
    place at once; when it was saved."""
    path = choice_path(name, home)
    folder = os.path.dirname(path)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    st = os.lstat(folder)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():
        raise ValueError(f"{folder} isn't a folder of yours")
    saved = time.strftime("%Y-%m-%dT%H:%M:%S")
    data = json.dumps({"nomad_nas_choice": 1, "nas": name, "saved": saved, "roots": clean_choice({"roots": roots})},
                      indent=1, sort_keys=True)
    fd, tmp = tempfile.mkstemp(prefix=".choice-", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(data + "\n")
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return saved


def chosen(entries: list, choice: dict | None, until: str, root: str, mark: bool = False) -> tuple[list, bool]:
    """(entries, files) of ROOT's listing as the lead chose: before they
    choose, all or none (``until``); then their folders, and the files at
    the top only when they said so. ``mark``: every entry kept, each with
    "chosen" (for the Console's picker). A folder picked once carries
    "once": when (1.98.0)."""
    if choice is None:
        everything = until == "everything"
        pick = {"files": everything, "folders": None if everything else []}
    else:
        pick = choice["roots"].get(root) or {"files": False, "folders": []}
    ids = None if pick["folders"] is None else set(pick["folders"])
    once = pick.get("once") or {}
    out = []
    for e in entries:
        yes = pick["files"] if e.get("id") == "@files" else (ids is None or e.get("id") in ids)
        # picked once (1.98.0): when, for the gate to tell whether a copy of it went well since
        more = {"once": once[e["id"]]} if yes and e.get("id") in once else {}
        if mark:
            out.append({**e, "chosen": bool(yes), **more})
        elif yes:
            out.append({**e, **more})
    return out, bool(pick["files"])


def in_lab(owner: str, group: str, lead: str, _cache: dict | None = None) -> bool:
    """Whether OWNER is one of the lab's people: the lead, a member of GROUP,
    or someone whose own group it is. A group that doesn't exist here: the
    lead alone."""
    import grp
    import pwd
    if not owner:
        return False
    if owner == lead:
        return True
    cache = _cache if _cache is not None else {}
    if group not in cache:
        try:
            g = grp.getgrnam(group)
            cache[group] = (set(g.gr_mem), g.gr_gid)
        except KeyError:
            cache[group] = (set(), None)
    members, gid = cache[group]
    if owner in members:
        return True
    if gid is None:
        return False
    try:
        return pwd.getpwnam(owner).pw_gid == gid
    except KeyError:
        return False
