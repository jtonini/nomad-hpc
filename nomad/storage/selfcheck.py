"""Check it yourself (1.93.0): for each place of a match of folders in more
than one place (nomad.storage.copies), where a person sees it from a machine
they log in to, and the commands that check the match there with standard
tools, run as themselves, reading only:

* each place's fingerprint, computed as the nightly scan computes it (its
  files' names below it and their sizes, sorted and hashed with md5sum), to
  compare with the one nomad shows: the same number means the same names
  and sizes;
* where one machine sees two places of a match: their names and sizes side
  by side (diff of the two lists), and, slower, every byte (diff -rq).

Where a place is seen comes from the machines' own mounts (the workstation
collector's records: a NAS's export mounted at /home on a lab's machines
puts nas1:/mnt/pool/home/ann at /home/ann there), and from
[console.storage_copies] seen_on for storage a cluster shows at the same
paths (a cluster's storage server, or a cluster scanning its own disks):

    [console.storage_copies]
    seen_on = { stor01 = ["cluster1"], cluster2 = ["cluster2"] }
    addresses = { nas1 = "192.0.2.10" }     # when the mounts name a server by address

A person is offered the machines of the labs they lead, assist or belong to
(the workstations tagged with the lab), and the seen_on machines; staff,
every one. The places are the ones the page already shows them.
"""
from __future__ import annotations

import re
import shlex
import socket
from datetime import datetime, timedelta

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,62}$")
MOUNT_DAYS = 3
AT_MOST = 4                       # machines named for a place; the rest counted

# The scan's own way: regular files below the folder, on its filesystem, each
# name's control characters as "?" (a tab too), "name<TAB>size", sorted as
# bytes, hashed (nomad-storage.sh's SCAN_AWK and FP_AWK; tests check the two
# agree).
_LIST = ("find . -xdev -type f -printf '%s %P\\n' | LC_ALL=C tr '\\001-\\011\\013-\\037\\177' '[?*]' "
         "| LC_ALL=C awk '{s = $1; sub(/^[0-9]+ /, \"\"); print $0 \"\\t\" s}' | LC_ALL=C sort")


def fingerprint_command(path: str) -> str:
    """The folder's fingerprint as nomad's nightly scan takes it."""
    return f"cd {shlex.quote(path)} && {_LIST} | md5sum"


def names_command(a: str, b: str) -> str:
    """Two folders' names and sizes side by side (bash): nothing printed but
    the verdict when they are the same."""
    return (f"diff <(cd {shlex.quote(a)} && {_LIST}) <(cd {shlex.quote(b)} && {_LIST}) > /dev/null "
            "&& echo 'the same names and sizes' || echo 'they differ'")


def bytes_command(a: str, b: str) -> str:
    """Every byte of the two folders (slow: reads both whole)."""
    return (f"diff -rq --no-dereference {shlex.quote(a)} {shlex.quote(b)} > /dev/null "
            "&& echo 'the same files, byte for byte' || echo 'they differ'")


def settings(config: dict | None) -> tuple[dict, dict, list]:
    """(seen_on, addresses, problems) from [console.storage_copies]."""
    raw = ((config or {}).get("console") or {}).get("storage_copies")
    raw = raw if isinstance(raw, dict) else {}
    problems = []
    seen_on, addresses = {}, {}
    s = raw.get("seen_on", {})
    if not isinstance(s, dict) or not all(
            NAME_RE.match(str(k)) and isinstance(v, list) and all(isinstance(m, str) and NAME_RE.match(m) for m in v)
            for k, v in s.items()):
        problems.append("[console.storage_copies] seen_on should map a server to the machines that show its paths "
                        "as they are: { server = [\"machine\"] }")
    else:
        seen_on = {str(k): list(v) for k, v in s.items()}
    a = raw.get("addresses", {})
    if not isinstance(a, dict) or not all(NAME_RE.match(str(k)) and isinstance(v, str) and v for k, v in a.items()):
        problems.append("[console.storage_copies] addresses should map a server to its address: { server = \"192.0.2.10\" }")
    else:
        addresses = {str(k): str(v) for k, v in a.items()}
    return seen_on, addresses, problems


def mounts(conn, now: datetime | None = None) -> list[dict]:
    """Each machine's mounts of another machine's export, its latest reading
    of the last few days: host, mountpoint, server (as the mount names it),
    export."""
    try:
        since = ((now or datetime.now()) - timedelta(days=MOUNT_DAYS)).date().isoformat()
        rows = conn.execute("SELECT hostname, mountpoint, source, is_mounted, timestamp FROM workstation_mount_state "
                            "WHERE timestamp >= ?", (since,)).fetchall()
    except Exception:                              # noqa: BLE001 -- no mount records: none
        return []
    latest = {}
    for host, mp, src, mounted, when in rows:
        k = (str(host).split(".")[0], mp)
        if k not in latest or str(when) > latest[k][0]:
            latest[k] = (str(when), src, mounted)
    out = []
    for (host, mp), (_, src, mounted) in latest.items():
        if not mounted or not src or ":" not in str(src) or not mp:
            continue
        server, export = str(src).split(":", 1)
        if not export.startswith("/"):
            continue
        out.append({"host": host, "mountpoint": str(mp), "server": server, "export": export})
    return out


def names_of(server: str, addresses: dict, resolve=True) -> set:
    """The names a mount may give a scanned server by: its name, its short
    name, the address nomad.toml gives it, and (resolve) what DNS says."""
    out = {server, server.split(".")[0]}
    if server in addresses:
        out.add(addresses[server])
    if resolve:
        try:
            out.update(socket.gethostbyname_ex(server)[2])
        except OSError:
            pass
    return out


def seen(server: str, where: str, all_mounts: list[dict], seen_on: dict, known: dict) -> list[dict]:
    """The machines that show a place, and its path on each."""
    out = [{"machine": m, "path": where} for m in seen_on.get(server, [])]
    keys = known.get(server) or {server}
    for m in all_mounts:
        if m["server"] not in keys and m["server"].split(".")[0] not in keys:
            continue
        base = m["export"].rstrip("/")                # "" for an export of "/"
        if base and where != base and not where.startswith(base + "/"):
            continue
        local = m["mountpoint"].rstrip("/") + where[len(base):]
        out.append({"machine": m["host"], "path": local or "/"})
    uniq, done = [], set()
    for x in out:
        k = (x["machine"], x["path"])
        if k not in done:
            done.add(k)
            uniq.append(x)
    return uniq


def attach(answer: dict, all_mounts: list[dict], seen_on: dict, known: dict, machines=None) -> dict:
    """Each place of the answer's matches gets "check": the machines that
    show it (only ``machines``, when given: the caller's), the command
    there, and the fingerprint nomad has; each match "together": a machine
    showing two of its places, and the two comparisons there."""
    for g in answer.get("groups", []):
        on_machine: dict[str, list] = {}
        for p in g["places"]:
            where_ = p["where"]
            got = [x for x in seen(p["server"], where_, all_mounts, seen_on, known)
                   if machines is None or x["machine"] in machines]
            for x in got:
                on_machine.setdefault(x["machine"], []).append(x["path"])
            p["check"] = {
                "on": got[:AT_MOST], "more": max(0, len(got) - AT_MOST),
                "command": fingerprint_command(got[0]["path"]) if got else None,
                "fingerprint": p.get("fingerprint"),
            }
        g["together"] = None
        for m, paths in sorted(on_machine.items(), key=lambda kv: (-len(set(kv[1])), kv[0])):
            two = list(dict.fromkeys(paths))
            if len(two) >= 2:
                g["together"] = {"machine": m, "paths": two[:2], "names_command": names_command(two[0], two[1]),
                                 "bytes_command": bytes_command(two[0], two[1])}
                break
    return answer


def lab_machines(conn, groups: set) -> set:
    """The workstations tagged with any of these labs (their latest record)."""
    if not groups:
        return set()
    try:
        rows = conn.execute("SELECT hostname, department, MAX(timestamp) FROM workstation_state GROUP BY hostname")
        return {str(h).split(".")[0] for h, d, _ in rows if isinstance(d, str) and d.strip() in groups}
    except Exception:                              # noqa: BLE001 -- no workstation records: none
        return set()
