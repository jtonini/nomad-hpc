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

import os
import re

NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,39}")
ROOT_RE = re.compile(r"/[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*")
USER_RE = re.compile(r"[a-z_][a-z0-9_.-]{0,31}")
AT_RE = re.compile(r"([01]?[0-9]|2[0-3]):([0-5][0-9])")
FROM_RE = re.compile(r"[A-Za-z0-9.:*?/!,-]{1,200}")
PLACE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}:/[A-Za-z0-9._/-]*")
MAX_COPIES = 12
DEFAULT_AT = "23:40"
DEFAULT_EXCLUDES = [".nfs*"]                 # NFS's own placeholders: never anyone's data
DEFAULT_GATE = "/usr/local/sw/nomad/bin/nomad-gate"
KEYS = ("nas_key", "nas_address", "copies", "lead", "on", "at", "excludes", "late_hours", "gate")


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
    if problems:
        return None, problems
    return {"name": name, "nas_key": key, "nas_address": addr, "copies": dict(copies), "lead": lead, "on": on,
            "at": at, "excludes": list(excludes), "late_hours": late, "gate": gate}, []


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
