# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""A plan for a lab's storage (1.97.0): what NØMAÐ found, what the lab's PI
or research assistant can do about it by hand, step by step, and how NØMAÐ
reached it. Nothing in it runs by itself.

Three kinds of step, each from checks NØMAÐ runs on its own (read only):

- **repeats**: the extra copies of the same files in the lab's people's
  folders on a cluster's storage (nomad-repeats.py), where the filesystem
  can share their blocks: ``nomad-repeats.py share`` frees their space
  without changing a file.
- **older-copy**: a backup copy on the lab's own storage that is no longer
  kept up to date, next to one that is (nomad-copycheck.py's lists, compared
  file by file): keep what is only in it, then retire it.
- **room**: where the lab's big folders on each shared place (a cluster's
  /scratch or /home, a shared home server) could go on its own storage:
  each device's room, and how much the lab's data there shrinks (ZFS
  compression). One step a place (1.97.2).

Settings (all optional), under ``[storage.plan]``::

    set_aside_days = 30        # an older copy is set aside (read only) this long before it goes
    stale_days = 14            # a check older than this is said to be
    repeats_min_gb = 50        # a place's repeats worth a step
    big_folder_tb = 1.0        # a folder line this big or bigger is placed in its place's "room" step
    big_folders = 8            # at most this many placed in each place's step (1.97.2)
"""
from __future__ import annotations

import os
import posixpath
import shlex
from datetime import datetime, timedelta

TB, GB = 1e12, 1e9


def settings(config: dict | None) -> dict:
    s = ((config or {}).get("storage") or {}).get("plan") or {}

    def num(k, d):
        try:
            v = float(s.get(k, d))
        except (TypeError, ValueError):
            return d
        return v if v >= 0 else d
    return {"set_aside_days": int(num("set_aside_days", 30)), "stale_days": int(num("stale_days", 14)),
            "repeats_min_bytes": num("repeats_min_gb", 50) * GB, "big_bytes": num("big_folder_tb", 1.0) * TB,
            "big_folders": int(num("big_folders", 8))}


def size(b) -> str:
    b = b or 0
    if b >= TB:
        return f"{b / TB:.1f} TB"
    if b >= GB:
        return f"{b / GB:.1f} GB"
    return f"{b / 1e6:.0f} MB"


def day(t) -> str:
    return str(t)[:10] if t else "an unknown day"


def q(x) -> str:
    return shlex.quote(str(x))


def _when(t) -> datetime | None:
    try:
        return datetime.fromisoformat(str(t)[:19]) if t else None
    except ValueError:
        return None


def _stale(t, now: datetime, s: dict) -> str | None:
    w = _when(t)
    if w is not None and now - w > timedelta(days=s["stale_days"]):
        return (f"These figures are from {day(t)}, more than {s['stale_days']} days ago: the weekly check "
                "should have run since. The first step below makes them fresh.")
    return None


def _newest(conn, server: str, path: str) -> str | None:
    from nomad.storage import views
    got = [r["newest"] for r in views.folders_by_owner(conn, server, path).values() if r.get("newest")]
    return max(got) if got else None


def _dataset(conn, server: str, path: str) -> dict | None:
    from nomad.storage import views
    for d in views.datasets(conn, server, path):
        if d.get("mountpoint") == path:
            return d
    return None


def _ratio(conn, server: str, paths: list[str]) -> float | None:
    """How much less room the lab's own data takes on a server than its
    size: ZFS's data before compression over the space it takes, over its
    datasets there (1.97.0 readings); None until it has said."""
    logical = used = 0
    seen = set()
    from nomad.storage import views
    for path in paths:
        for d in views.datasets(conn, server, path):
            if d["dataset"] in seen or d.get("logical_bytes") is None or not d.get("referenced_bytes"):
                continue
            seen.add(d["dataset"])
            logical += d["logical_bytes"]
            used += d["referenced_bytes"]
    return logical / used if used and logical else None


def _out_of(list_file: str | None) -> str | None:
    """nomad-copycheck's --out, from one of its lists (OUT/copies/KEY.list)."""
    if not list_file or "/copies/" not in list_file:
        return None
    return list_file.rsplit("/copies/", 1)[0]


# -- repeated files on a cluster ------------------------------------------------------

def _repeats_steps(out: dict, s: dict, now: datetime) -> list[dict]:
    by_place: dict[tuple, list[dict]] = {}
    for r in out.get("rows") or []:
        x = r.get("repeats")
        if r.get("own") or not x or not x.get("sharing") or not (x.get("extra_bytes") or 0) > 0:
            continue
        by_place.setdefault((r["server"], r["path"]), []).append(r)
    steps = []
    for (server, path), rows in sorted(by_place.items()):
        extra = sum(r["repeats"]["extra_bytes"] for r in rows)
        if extra < s["repeats_min_bytes"]:
            continue
        rows.sort(key=lambda r: -r["repeats"]["extra_bytes"])
        files = sum(r["repeats"]["extra_files"] for r in rows)
        when = min(r["repeats"]["measured_at"] for r in rows)
        found = [f"The repeats scan read your lab's people's folders on {server}:{path} on {day(when)}: "
                 f"{size(extra)} of them are extra copies of the same files ({files:,} files)."]
        for r in rows[:8]:
            x = r["repeats"]
            tops = [t for t, b in sorted(x.get("folders", {}).items(), key=lambda kv: -kv[1]) if b > 0]
            found.append(f"{r['person']}'s own folder: {size(x['extra_bytes'])}." if tops == [r["person"]] else
                         f"{r['person']}: {size(x['extra_bytes'])}, in {', '.join(tops) or 'their folders'}.")
        if len(rows) > 8:
            found.append(f"And {len(rows) - 8} more people, {size(sum(r['repeats']['extra_bytes'] for r in rows[8:]))}.")
        if not all(r["repeats"]["complete"] for r in rows):
            found.append("Some folders weren't read whole (a file it couldn't read, or not reached in time): "
                         "there may be more.")
        where = rows[0]["repeats"].get("where") or {}
        py, script, scan_out = where.get("python") or "python3", where.get("script"), where.get("out_dir")
        cmds = []
        for r in rows:
            tops = [t for t, b in (r["repeats"].get("folders") or {}).items() if b > 0]
            if not tops:
                continue
            cmd = f"{q(py)} {q(script) if script else 'nomad-repeats.py'} share --place {q(path)} " + \
                  " ".join(f"--top {q(t)}" for t in sorted(tops)) + f" --out {q(scan_out) if scan_out else 'DIR'}"
            cmds.append(cmd)
        login = (f"On {server}, as each folder's owner, or as an account that may act as them through sudo "
                 "(research computing's admin account can): nomad-repeats.py runs where the files are.")
        todo = [
            {"title": "See what would be shared", "where": login, "commands": cmds, "changes": "read only",
             "note": "It only counts: how many extra copies, and how much they take."
                     + ("" if scan_out else " DIR: the folder the repeats scan writes repeats.json to.")},
            {"title": "Share them", "where": "The same, with --do at the end.",
             "commands": [c + " --do" for c in cmds], "changes": "changes no file",
             "note": "Names, owners, permissions and dates stay; a copy changed later gets its own space again. "
                     "It reads each pair of files again, so it takes about as long as the scan did."},
            {"title": "See the space freed", "where": "This page, after the next repeats scan and storage reading.",
             "commands": [], "changes": "read only", "note": ""},
        ]
        reached = [
            f"nomad-repeats.py read each folder on {server} as its owner on {day(when)}, read only, at the lowest "
            "priority: files of the same size, then of the same first MiB, then of the same SHA-256 of every byte.",
            f"The scan was told {server}'s filesystem can share blocks (XFS made with reflink, or Btrfs).",
            "Sharing asks the kernel to compare every byte of each pair again: it shares only what is the same.",
        ]
        steps.append({"kind": "repeats", "id": f"repeats:{server}:{path}",
                      "title": f"Free about {size(extra)} on {server}:{path} by sharing repeated files' space",
                      "short": f"Share repeated files' space on {server}:{path}", "gain": f"{size(extra)} on {server}",
                      "frees": extra, "frees_where": f"{server}:{path}", "risk": "Changes no file.",
                      "summary": f"{size(extra)} of your lab's data there are extra copies of the same files. "
                                 "Sharing their space frees it without changing a file.",
                      "found": found, "todo": todo, "reached": reached, "as_of": when,
                      "stale": _stale(when, now, s)})
    return steps


# -- an older backup copy ---------------------------------------------------------------

def _older_copy_steps(conn, out: dict, s: dict, now: datetime) -> list[dict]:
    from nomad.storage import views
    checks = views.copy_checks(conn)
    own = {(o["server"], o["path"]): o for o in out.get("own") or []}
    steps = []
    for (server, path), o in sorted(own.items()):
        c = checks.get((server, path))
        if not o.get("copy_of") or not c or not c.get("compared_with"):
            continue
        mine = _newest(conn, server, path)
        others = []
        for w in c["compared_with"]:
            oc = checks.get((w.get("server"), w.get("path")))
            if oc:
                others.append((_newest(conn, oc["server"], oc["path"]) or "", oc))
        if not others or not mine:
            continue
        other_newest, other = max(others, key=lambda x: x[0])
        if not other_newest or _when(other_newest) is None or _when(mine) is None \
                or _when(other_newest) - _when(mine) < timedelta(days=30):
            continue                     # kept up to date as well: not an older copy
        what = c.get("copy_of") or o["copy_of"]
        src = str(what).split(":", 1)[0]
        keep_files = (c["only_files"] or 0) + (c["other_size_files"] or 0) + (c["newer_files"] or 0)
        keep_bytes = (c["only_bytes"] or 0) + (c["other_size_bytes"] or 0) + (c["newer_bytes"] or 0)
        ds = _dataset(conn, server, path)
        taken = (ds or {}).get("used_bytes") or o.get("used_bytes") or c.get("bytes") or 0
        frees = max(0, taken - keep_bytes)
        room = o.get("available_bytes")
        found = [
            f"This copy of {src} on {server} ({path}) holds {c['files']:,} files, {size(c['bytes'])}; nothing in it "
            f"has changed since {day(mine)}. {other['server']}'s copy of the same ({other['path']}) is kept up to "
            f"date (last change {day(other_newest)}).",
            f"{c['same_files']:,} of its files ({size(c['same_bytes'])}) are in {other['server']}'s copy too, "
            "with the same size.",
        ]
        if c["only_files"]:
            found.append(f"{c['only_files']:,} files ({size(c['only_bytes'])}), in {c['only_tops']:,} top folders, "
                         f"are only here: deleted or moved on {src} since, or from accounts removed. Retiring "
                         "this copy whole would lose them.")
        if c["other_size_files"]:
            found.append(f"{c['other_size_files']:,} files ({size(c['other_size_bytes'])}) are there with another "
                         "size: this copy has an earlier version of each.")
        if c["newer_files"]:
            found.append(f"{c['newer_files']:,} files have a newer date here than there.")
        if ds is not None:
            snap = ds.get("snapshot_bytes")
            found.append("Its dataset has no snapshots." if snap == 0 else
                         f"Its snapshots keep {size(snap)} more." if snap else "")
        if room is not None:
            found.append(f"{server} has {size(room)} of room now.")
        found = [f for f in found if f]
        if c.get("unreadable"):
            found.append(f"{c['unreadable']:,} folders or files in it couldn't be read by the check: look at "
                         "them before going on.")
        if keep_files:
            summary = (f"Keep the {keep_files:,} files ({size(keep_bytes)}) that aren't in {other['server']}'s "
                       f"copy in a new dataset with compression on, then retire this copy: that frees about "
                       f"{size(frees)} on {server}" + (f" (room {size(room)} now, about {size(room + frees)} after)."
                                                        if room is not None else "."))
        else:
            summary = (f"Everything in it is in {other['server']}'s copy: retiring it frees about {size(frees)} "
                       f"on {server}.")
        if room is not None and keep_bytes > room:
            summary += (f" There isn't room on {server} for what to keep ({size(keep_bytes)} into {size(room)}): "
                        "make room first, or keep it on another NAS.")
        # the by-hand steps, with this NAS's own paths, from the machine that reads both (1.97.3)
        via = views.reached(conn)
        mine_via, other_via = via.get(server) or {}, via.get(other["server"]) or {}
        site = mine_via.get("site") if mine_via.get("site") and mine_via.get("site") == other_via.get("site") else None

        def on(srv, how):
            login = (how or {}).get("as")
            start = (how or {}).get("site")
            if start and login:
                return f"On {srv}, as root: from {start}, ssh {login}"
            if start:
                return f"On {srv}, as root (NØMAÐ reads it from {start})"
            if login:
                return f"On {srv}, as root (NØMAÐ logs in to it as {login})"
            return f"On {srv}, as root"
        logins = [x for x in ((other_via or {}).get("as"), (mine_via or {}).get("as")) if x]
        py, script, key = c.get("python") or "python3", c.get("script") or "nomad-copycheck.py", c.get("key_file")
        opy, oscript = other.get("python") or "python3", other.get("script") or "nomad-copycheck.py"
        okey, olist, oout = other.get("key_file"), other.get("list_file"), _out_of(other.get("list_file"))
        mine_out = _out_of(c.get("list_file")) or posixpath.dirname(path)
        brought = f"{mine_out}/copies/from-{other['server']}.list"
        dsname = (ds or {}).get("dataset")
        parent = posixpath.dirname(path.rstrip("/")) or "/"
        leaf = posixpath.basename(path.rstrip("/")) or "copy"
        newmount = posixpath.join(parent, f"kept-from-{leaf}")
        newds = f"{dsname.rsplit('/', 1)[0]}/kept-from-{leaf}" if dsname and "/" in dsname else None
        keep_cmd = (f"{q(py)} {q(script)} keep --place {q(path)} --against {q(brought)} --to {q(newmount)} "
                    f"--key-file {q(key) if key else 'KEYFILE'}")
        todo = [
            {"title": f"Make {other['server']}'s list fresh",
             "where": on(other["server"], other_via) + ".", "changes": "read only",
             "commands": [f"{q(opy)} {q(oscript)} manifest --place {q(other['path'])} --out {q(oout or 'OUT')} "
                          f"--key-file {q(okey) if okey else 'KEYFILE'}"],
             "note": f"About as long as the weekly check: it reads every file's size and date ({other['files']:,} "
                     "files there), no file's contents."},
            {"title": f"Bring that list to {server}",
             "where": (f"On {site}, as the account NØMAÐ reads both NAS with: it logs in to each as root."
                       if site else "From a machine that can log in to both as root"
                       + (f" (NØMAÐ's collector logs in as {' and '.join(logins)})." if logins else ".")),
             "changes": "adds one file",
             "commands": [f"scp -3 {q('root@' + other['server'] + ':' + (olist or 'LIST'))} "
                          f"{q('root@' + server + ':' + brought)}"],
             "note": "It holds no file names: each file's path as a fingerprint, its size and date."},
            {"title": "See what would be kept", "where": on(server, mine_via) + ".", "changes": "read only",
             "commands": [keep_cmd],
             "note": "It walks this copy and says how many files are only here, or differ, and whether there is room."},
            {"title": "Make a dataset for them, with compression on", "where": on(server, mine_via) + ".",
             "changes": "adds an empty dataset",
             "commands": [f"zfs create -o compression=lz4 -o mountpoint={q(newmount)} {q(newds)}"] if newds else [],
             "note": "" if newds else f"Its own dataset, compression on, mounted at {newmount}."},
            {"title": "Copy them into it", "where": on(server, mine_via) + "; inside tmux or screen (it takes hours).",
             "changes": "adds files", "commands": [keep_cmd + " --do"],
             "note": "rsync keeps owners, permissions, dates and hard links. At the end it checks every file and "
                     "says CHECK OK; anything else means keep the older copy as it is."},
            {"title": f"Set the older copy aside for {s['set_aside_days']} days",
             "where": on(server, mine_via) + "; once the copy said CHECK OK.", "changes": "can be undone",
             "commands": [f"zfs set readonly=on {q(dsname)}"] if dsname else [],
             "note": "Nothing can change in it now; if anyone still uses it, they'll notice. First make sure no "
                     f"machine still mounts it (its NFS or SMB shares). Undo: zfs set readonly=off {dsname or ''}".strip()},
            {"title": "Retire it", "where": on(server, mine_via) + f"; after {s['set_aside_days']} days without "
                                                               "anyone missing it.", "changes": "can't be undone",
             "commands": [f"zfs destroy {'-r ' if (ds or {}).get('snapshot_bytes') else ''}{q(dsname)}"] if dsname else [],
             "note": f"This frees about {size(frees)}. Then take its path out of the NAS's NØMAÐ storage scan "
                     "(its Cron Job), and this page stops listing it."},
        ]
        reached = [
            f"nomad-copycheck.py listed this copy on {day(c.get('listed_at'))} and {other['server']}'s on "
            f"{day(other.get('listed_at'))}: every file's size and date, and a fingerprint of its path "
            "(file names never leave the NAS).",
            f"NØMAÐ compared the two lists file by file on {day(c.get('checked_at'))}: a file counts as in both when "
            "the same path has the same size there.",
            f"Why this is the older copy: its newest change is {day(mine)}, {other['server']}'s {day(other_newest)} "
            "(from the storage scans of their folders).",
            f"Room and snapshots: ZFS's own figures, from {server}'s storage reading of {day(o.get('read_at'))}.",
            f"The copy step works it out again on {server} itself, with {other['server']}'s fresh list, and checks "
            "each file it copied.",
        ]
        steps.append({"kind": "older-copy", "id": f"older-copy:{server}:{path}",
                      "title": f"{server}'s older copy of {src}: keep what's only there, then free the rest",
                      "short": f"Retire {server}'s older copy of {src}, keeping what's only there",
                      "gain": f"{size(frees)} on {server}",
                      "frees": frees, "frees_where": server,
                      "risk": "Adds files first; only the last step removes the older copy, and it can't be undone.",
                      "summary": summary, "found": found, "todo": todo, "reached": reached,
                      "as_of": c.get("checked_at"), "stale": _stale(c.get("checked_at"), now, s)})
    return steps


# -- where a big folder can go -----------------------------------------------------------

def _room_steps(conn, out: dict, s: dict, frees: dict[str, int]) -> list[dict]:
    """Where the lab's big folders on shared storage could go (1.97.2: one
    step for each shared place -- a cluster's /scratch or /home, a shared
    home server -- listing its folders of big_folder_tb or more). Each
    folder gets the device it would fit on, in order of size; the room is
    shared: what one folder would take is gone for the next, across steps,
    so together they never promise more than there is."""
    devices = [d for d in out.get("devices") or [] if d.get("available_bytes") is not None]
    if not devices:
        return []
    lab_paths: dict[str, list[str]] = {}
    for o in out.get("own") or []:
        if not o.get("copy_of"):
            lab_paths.setdefault(o["server"], []).append(o["path"])
    ratios = {d["server"]: _ratio(conn, d["server"], lab_paths.get(d["server"], [])) for d in devices}
    left = {d["server"]: d["available_bytes"] for d in devices}
    later_room = {d["server"]: d["available_bytes"] + frees.get(d["server"], 0) for d in devices}
    # Where on each device (1.97.3): the lab's own place there with the most room (its data's own, not a copy's)
    into: dict[str, dict] = {}
    for o in out.get("own") or []:
        if o.get("copy_of") or o.get("available_bytes") is None:
            continue
        cur = into.get(o["server"])
        if cur is None or (o["available_bytes"], o.get("lab_bytes") or 0) > (cur["available_bytes"], cur.get("lab_bytes") or 0):
            into[o["server"]] = o
    by_place: dict[tuple, list[dict]] = {}
    for r in out.get("rows") or []:
        if not r.get("own") and (r.get("bytes") or 0) >= s["big_bytes"]:
            by_place.setdefault((r["server"], r["path"]), []).append(r)
    places = sorted(by_place.items(), key=lambda kv: -sum(r["bytes"] or 0 for r in kv[1]))

    def fit(b):
        """(device, what it would take there, how) for b bytes, or None."""
        order = sorted(devices, key=lambda d: -left[d["server"]])
        for d in order:
            if b <= left[d["server"]]:
                return d["server"], b, "whole"
        for d in order:
            ratio = ratios.get(d["server"])
            if ratio and ratio > 1.01 and b / ratio <= left[d["server"]]:
                return d["server"], b / ratio, "compressed"
        for d in order:
            ratio = ratios.get(d["server"])
            est = b / ratio if ratio and ratio > 1.01 else b
            if est <= later_room[d["server"]]:
                return d["server"], est, "later"
        return None

    steps = []
    for (server, path), rows in places:
        rows.sort(key=lambda r: -(r["bytes"] or 0))
        total = sum(r["bytes"] or 0 for r in rows)
        reduced = any(left[d["server"]] < d["available_bytes"] for d in devices)
        found = [f"{len(rows)} of your lab's people {'has' if len(rows) == 1 else 'have'} {size(s['big_bytes'])} or "
                 f"more on {server}:{path}, {size(total)} in all."]
        placed, placed_bytes, hows, last = 0, 0, [], None
        suggest = []
        for r in rows[:s["big_folders"]]:
            b = r["bytes"]
            got = fit(b)
            line = f"{r['person']}: {size(b)}"
            if r.get("unchanged_bytes"):
                line += f" ({size(r['unchanged_bytes'])} unchanged for {r.get('unchanged_days') or out.get('days')} days)"
            x = r.get("repeats") or {}
            if x.get("extra_bytes"):
                line += f", {size(x['extra_bytes'])} of it extra copies"
            if got:
                dev, takes, how = got
                suggest.append({"person": r["person"], "server": server, "path": path, "bytes": b, "nas": dev,
                                "how": how, "takes": takes, "into": (into.get(dev) or {}).get("path"),
                                "words": {"whole": f"{dev}: it fits",
                                          "compressed": f"{dev}, once compressed (about {size(takes)})",
                                          "later": f"{dev}, once the older copy there is retired (about {size(takes)})"}[how]})
                left[dev] = max(0, left[dev] - takes)
                later_room[dev] = max(0, later_room[dev] - takes)
                placed += 1
                placed_bytes += b
                hows.append(how)
                last = {"whole": f"It fits on {dev}.",
                        "compressed": f"It may fit on {dev} once compressed (about {size(takes)}).",
                        "later": f"It fits on {dev} once the older copy there is retired (about {size(takes)})."}[how]
                line += {"whole": f"; it fits on {dev}.",
                         "compressed": f"; it may fit on {dev} once compressed (about {size(takes)}).",
                         "later": f"; it fits on {dev} once the older copy there is retired (about {size(takes)})."}[how]
            else:
                line += "; no room for it on your lab's storage now."
                suggest.append({"person": r["person"], "server": server, "path": path, "bytes": b, "nas": None,
                                "how": None, "takes": None, "into": None, "words": "no room for it now"})
            found.append(line)
        more = rows[s["big_folders"]:]
        if more:
            found.append(f"And {len(more)} more, {size(sum(r['bytes'] or 0 for r in more))}: not placed here.")
        for d in devices:
            n, ratio = d["server"], ratios.get(d["server"])
            line = f"{n}: {size(d['available_bytes'])} of room"
            if ratio and ratio > 1.01:
                line += (f"; your lab's data there takes {ratio:.2f} times less space than its size (compression)")
            found.append(line + ".")
        listed = len(rows[:s["big_folders"]])
        iffy = sum(1 for h in hows if h != "whole")
        if listed == 1 and placed:
            summary = last
        elif placed:
            who = f"{'All' if placed == listed else placed} of the {listed}"
            if iffy == placed:
                head = f"{who} could go on your lab's storage only once compressed or once an older copy is retired"
            elif iffy:
                head = (f"{who} could go on your lab's storage, {iffy} of them only once compressed or once an "
                        "older copy is retired")
            else:
                head = f"{who} could go on your lab's storage"
            summary = (f"{head} ({size(placed_bytes)})"
                       + ("." if placed == listed else "; for the others, make room first or split them folder by folder."))
        else:
            summary = ("None of them fits on your lab's storage now" + (" after the steps above" if reduced else "")
                       + ": make room first, or split them folder by folder.")
        x_all = sum((r.get("repeats") or {}).get("extra_bytes", 0) for r in rows)
        if x_all:
            found.append(f"{size(x_all)} of these are extra copies of the same files: sharing them on {server} frees "
                         "room there, but a copy to a NAS takes their full size again.")
        todo = [
            {"title": "Pick where each folder goes", "where": "Save to NAS… by each suggestion above opens it with "
             "NØMAÐ's suggestion set; you can change any folder's before saving. (It's also on this page under "
             f"Data in shared places, {server}:{path}, and on the Members page, by each person's {server}:{path}.)",
             "commands": [],
             "changes": "adds a nightly copy",
             "note": "Goes to sets each folder's NAS; How often, every night (the NAS copy kept up to date) or once "
                     "(that night's copy, then left as it is: for data nobody changes any more). Save to NAS… lists "
                     "the nightly NAS copies set up for your lab: if the one you want isn't there, research "
                     "computing sets it up first."},
            {"title": "Let the nightly copy bring them over", "where": "This page shows each night's copy.",
             "commands": [], "changes": "adds files on the NAS",
             "note": "Many terabytes take several nights the first time; after that, only what changed."},
            {"title": f"Then free their space on {server}", "where": f"On {server}, once a night has copied a "
             "folder whole and this page says the copy matches.", "commands": [],
             "changes": f"can't be undone on {server}",
             "note": "The NAS copy keeps everything (a copy never removes on the NAS); its snapshots keep earlier "
                     "versions. The folder's owner removes it, or research computing does."},
        ]
        when = min((r.get("scanned_at") for r in rows if r.get("scanned_at")), default=None)
        reached = [
            f"The folder sizes are from the storage scans of {server}:{path} (the oldest of them {day(when)}).",
            "Each device's room and compression are ZFS's own figures from its latest storage reading: its "
            "datasets' data before compression over the space it takes, for your lab's own data there (not "
            "its copies of other servers).",
            "Folders are placed biggest first, and share the room: what one would take is gone for the next, here "
            "and in the steps after.",
        ]
        steps.append({"kind": "room", "id": f"room:{server}:{path}",
                      "title": f"Where your lab's big folders on {server}:{path} could go",
                      "short": f"Find room for your lab's big folders on {server}:{path}",
                      "gain": f"{size(total)} on {server}, once copied",
                      "frees": total, "frees_where": f"{server}:{path}",
                      "risk": f"Adds a copy first; the space on {server} is freed only when you remove it.",
                      "summary": summary, "found": found, "todo": todo, "reached": reached,
                      "suggest": suggest, "as_of": when, "stale": None})
    return steps


def plan(conn, out: dict, config: dict | None = None, now: datetime | None = None) -> dict:
    """The steps for the lab the overview is of (see the module's words)."""
    s = settings(config)
    now = now or datetime.now()
    steps = _repeats_steps(out, s, now)
    older = _older_copy_steps(conn, out, s, now)
    frees = {}
    for st in older:
        frees[st["frees_where"]] = frees.get(st["frees_where"], 0) + (st["frees"] or 0)
    steps += older
    steps += _room_steps(conn, out, s, frees)
    for i, st in enumerate(steps, 1):
        st["n"] = i
    return {"steps": steps, "as_of": now.isoformat(timespec="seconds"),
            "none": None if steps else "Nothing to suggest now: no repeated files worth sharing, no older copy "
                                       "to retire, and no big folder on shared storage."}
