# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""A lab's storage in one list, for its PI (1.78.0): what could be cleaned up.

Every place the lab's people hold data (as the nightly scans of
nomad-storage.sh found it, copies apart), each person's share there and how
much of it hasn't changed in a year; the lab's own storage servers and the
room left on them; and whether nomad knows of a backup of it. Read only:
nothing here changes a file.

Who counts as the lab's: its members now (the caller's lab scope), and
anyone the lab check says was in it (still there, has left, in the lab
though not in its group). Someone who has left keeps their data where they
left it, and it is the PI's to decide about: the lab check's answer comes
with them. Those the PI said were never in the lab (not in the lab, a
guest) are left out unless they are members now.

"Unchanged" is a file's last change (mtime), as the scans see it: not
whether anyone read it. A scan that couldn't finish a folder (too big for
one night, or folders it couldn't read) says so on its row.

Backups (1.79.0): a backup another tool makes (the backup_results
collector, nomad.storage.backups) marks a person's line on the place its
``on`` names: which system, what it copies (often only some folders: said),
when it last did, whether that went well and whether it is late. A lab's NAS
copying the lab's folders (1.80.0) marks the line holding those folders,
with how its whole night went. Every other line keeps ``backup`` None:
nomad knows of no backup of it.
"""
from __future__ import annotations

from datetime import datetime

IN_LAB = ("here", "left", "mine")        # lab check answers that say someone was in the lab
NOT_IN_LAB = ("not_mine", "guest")


def _lab_answers(rec, labs) -> dict:
    """netid -> the lab check's latest answer about them in one of ``labs``."""
    import sqlite3

    from nomad import lab_check
    labs = [g for g in labs if g]
    if rec is None or not labs:
        return {}
    marks = ",".join("?" * len(labs))
    cols = ("netid", "lab", "answer", "data", "note", "at")
    out: dict = {}
    try:
        rows = [dict(zip(cols, r)) for r in rec.execute(
            f"SELECT {', '.join(cols)} FROM lab_check_answers WHERE lab IN ({marks}) ORDER BY at, round",
            tuple(labs))]
    except sqlite3.OperationalError:       # no lab check kept here yet: no answers
        return {}
    for r in rows:
        words = lab_check.SAID.get(r["answer"], r["answer"])
        if r.get("data"):
            words += "; " + lab_check.SAID.get(r["data"], r["data"])
        out[r["netid"]] = {"lab": r["lab"], "answer": r["answer"], "data": r.get("data"), "at": r["at"],
                           "note": r.get("note"), "said": words}
    return out


def people_of(members, answers: dict) -> tuple[set, set]:
    """(everyone counted as the lab's, those of them not members now)."""
    members = {m for m in members if m}
    former = {n for n, a in answers.items() if a["answer"] in IN_LAB and n not in members}
    return members | former, former


def overview(conn, rec, config: dict | None, members, labs, own_servers, days: int | None = None,
             now: datetime | None = None) -> dict:
    """The list. ``members``: the lab's people now; ``labs``: the groups of
    the labs the caller leads (whose lab check answers count); ``own_servers``:
    the storage servers that are the lab's own."""
    from nomad.storage import cold, views
    s = cold.settings(config)
    days = int(days or s.days)
    now = now or datetime.now()
    own = {o for o in own_servers if o}
    answers = _lab_answers(rec, labs)
    people, former = people_of(members, answers)
    out = {"as_of": now.isoformat(timespec="seconds"), "days": days, "places": [], "rows": [], "own": [], "devices": [],
           "not_measured": [], "people": len(people), "former": len(former),
           "backups": {"known": 0, "systems": []}}
    if conn is None or not views.available(conn):
        out["not_measured"].append("no storage scans read yet")
        return out
    jobs = views.last_jobs(conn)
    for p in views.paths(conn):
        mine = p["server"] in own
        if mine:
            # A place on the lab's own storage that is a copy of another
            # (1.94.0) still takes its room, and shows on its card.
            out["own"].append({"server": p["server"], "path": p["path"], "total_bytes": p.get("total_bytes"),
                               "used_bytes": p.get("used_bytes"), "available_bytes": p.get("available_bytes"),
                               "read_at": p.get("read_at"), "copy_of": p.get("copy_of")})
        if p.get("copy_of"):
            continue
        scanned = views.folders_by_owner(conn, p["server"], p["path"])
        if not scanned:
            if mine or not out["not_measured"]:
                out["not_measured"].append(f"{p['server']}:{p['path']}: no scan of its folders yet")
            continue
        place = {"server": p["server"], "path": p["path"], "own": mine, "bytes": 0, "unchanged_bytes": 0,
                 "people": 0, "scanned_at": None, "complete": True, "ages": set(), "repeat_bytes": 0}
        rep = views.repeats(conn, p["server"], p["path"])
        for person in sorted(people & set(scanned)):
            r = scanned[person]
            size, age = cold._unchanged(r, days)
            if age is not None:
                place["ages"].add(age)
            said = answers.get(person)
            out["rows"].append({
                "person": person, "former": person in former, "lab_check": said,
                # Has left, as the lab check says (still in the group until taken out of it).
                "left": bool(said and said["answer"] == "left"),
                "server": p["server"], "path": p["path"], "own": mine, "folders": list(r["tops"]),
                "folder_bytes": dict(r.get("top_bytes") or {}), "bytes": r["bytes"], "files": r["files"], "unchanged_bytes": size, "unchanged_days": age,
                "last_change": r["newest"], "last_job": jobs.get(person), "scanned_at": r["scanned_at"],
                "complete": r["complete"], "backup": None, "repeats": _repeats_of(rep, r["tops"])})
            place["repeat_bytes"] += (out["rows"][-1]["repeats"] or {}).get("extra_bytes", 0)
            place["bytes"] += r["bytes"] or 0
            place["unchanged_bytes"] += size or 0
            place["people"] += 1
            if r["scanned_at"] and (place["scanned_at"] is None or r["scanned_at"] < place["scanned_at"]):
                place["scanned_at"] = r["scanned_at"]
            place["complete"] = place["complete"] and r["complete"]
        if place["people"]:
            ages = sorted(place.pop("ages"))
            if ages and max(ages) < days:
                out["not_measured"].append(f"{p['server']}:{p['path']}: the scan counts ages up to "
                                           f"{max(ages)} days, not {days}: counted by {max(ages)}")
            place["unchanged_days"] = max(ages) if ages else None
            out["places"].append(place)
    _mark_backups(conn, out, now)
    _mark_copies(conn, out, config)
    out["rows"].sort(key=lambda r: (r["own"], -(r["unchanged_bytes"] or 0), -(r["bytes"] or 0),
                                    r["person"], r["server"], r["path"]))
    out["places"].sort(key=lambda p: (p["own"], -p["unchanged_bytes"], -p["bytes"], p["server"], p["path"]))
    shared = [p for p in out["places"] if not p["own"]]
    out["shared_bytes"] = sum(p["bytes"] for p in shared)
    out["left"] = len({r["person"] for r in out["rows"] if r["left"]})
    out["shared_unchanged_bytes"] = sum(p["unchanged_bytes"] for p in shared)
    out["devices"] = _devices(conn, out, now, people)
    room = [o["available_bytes"] for o in out["own"] if o.get("available_bytes") is not None]
    # Paths on one pool share its free space: the most free on any of them is the room.
    out["own_available_bytes"] = max(room) if room else None
    out["fits"] = (None if out["own_available_bytes"] is None or not out["shared_unchanged_bytes"]
                   else out["shared_unchanged_bytes"] <= out["own_available_bytes"])
    # 1.97.0: what NØMAÐ suggests, step by step, and how it reached it.
    try:
        from nomad.storage import lab_plan
        out["plan"] = lab_plan.plan(conn, out, config, now)
        # 1.97.3: how much the lab's data shrinks on each of its devices (Save to NAS…'s room says it)
        for d in out.get("devices") or []:
            d["ratio"] = lab_plan._ratio(conn, d["server"], [o["path"] for o in out.get("own") or []
                                                             if o["server"] == d["server"] and not o.get("copy_of")])
    except Exception as e:                         # noqa: BLE001 -- the plan never takes the page down
        out["plan"] = {"steps": [], "error": f"the plan couldn't be made: {type(e).__name__}"}
    return out


def _lands_on(name: str, devices: dict) -> str | None:
    """The lab's server a copy named NAME lands on: a NAS copy is named by
    its NAS (nas1), a nightly rsync copy "NAS: what"; a second copy to one
    NAS takes a name of its own after it (1.96.0: nas1-scratch)."""
    target = str(name).split(":", 1)[0].strip()
    if target in devices:
        return target
    longest = [d for d in devices if target.startswith(d + "-")]
    return max(longest, key=len) if longest else None


def _repeats_of(rep: dict, tops: list) -> dict | None:
    """A person's repeated files at a place (1.96.0): their top folders'
    latest counts summed; None where none of them has been measured."""
    got = [rep[t] for t in tops if t in rep]
    if not got:
        return None
    return {"extra_bytes": sum(x["extra_bytes"] for x in got), "extra_files": sum(x["extra_files"] for x in got),
            "groups": sum(x["groups"] for x in got), "measured_at": min(x["measured_at"] for x in got),
            "complete": all(x["complete"] for x in got) and len(got) == len(tops),
            "sharing": all(x["sharing"] for x in got),
            "folders": {x["top"]: x["extra_bytes"] for x in got},
            # 1.97.0: where the scan ran from, for the plan's by-hand steps
            "where": {k: got[0].get(k) for k in ("script", "out_dir", "python")}}


def _devices(conn, out: dict, now: datetime, people=frozenset()) -> list:
    """The lab's own storage, one entry per server (1.94.0): its room (the
    most free on any of its paths: paths on one pool share it), how much the
    lab's people hold there, and the copies that land on it (a NAS copy is
    named by its NAS; a nightly rsync copy "NAS: what"), each with its last
    night. Never offered for cleaning: the lab keeps data there.

    ``lab_bytes`` is all of it; ``own_bytes`` what is on its own places, and
    ``in_copies`` what is inside its places that hold copies of another
    server (a backup of a shared home, say), per server copied (1.97.0):
    the same people's files, held twice, so the card says them apart."""
    from nomad.storage import views
    devices: dict[str, dict] = {}
    for o in out["own"]:
        d = devices.setdefault(o["server"], {"server": o["server"], "paths": [], "total_bytes": None,
                                             "available_bytes": None, "lab_bytes": 0, "own_bytes": 0,
                                             "in_copies": [], "people": 0, "copies": []})
        d["paths"].append(o["path"])
        for k in ("total_bytes", "available_bytes"):
            if o.get(k) is not None and (d[k] is None or o[k] > d[k]):
                d[k] = o[k]
    seen: dict[str, set] = {}
    for r in out["rows"]:
        if r["own"] and r["server"] in devices:
            devices[r["server"]]["lab_bytes"] += r["bytes"] or 0
            devices[r["server"]]["own_bytes"] += r["bytes"] or 0
            seen.setdefault(r["server"], set()).add(r["person"])
    copied: dict[str, dict[str, int]] = {}
    for o in out["own"]:
        if o.get("copy_of"):                       # the copy's folders: no line of their own
            for name, r in views.folders_by_owner(conn, o["server"], o["path"]).items():
                if name in people:
                    devices[o["server"]]["lab_bytes"] += r["bytes"] or 0
                    of = copied.setdefault(o["server"], {})
                    of[o["copy_of"]] = of.get(o["copy_of"], 0) + (r["bytes"] or 0)
                    seen.setdefault(o["server"], set()).add(name)
    for server, of in copied.items():
        devices[server]["in_copies"] = [{"of": k, "bytes": v} for k, v in sorted(of.items()) if v > 0]
    for server, names in seen.items():
        devices[server]["people"] = len(names)
    try:
        from nomad.storage import backups
        if devices and backups.available(conn):
            for name, s in sorted(backups.systems(conn).items()):
                target = _lands_on(name, devices)
                if target:
                    night = backups.last_night(conn, name, now=now)
                    devices[target]["copies"].append({
                        "name": name, "from": s.get("place"), "format": s.get("format"),
                        "at": night["finished_at"] if night else None, "ok": night["ok"] if night else None,
                        "late": night["late"] if night else None})
    except Exception:                              # noqa: BLE001 -- a mark, never the page
        pass
    return sorted(devices.values(), key=lambda d: d["server"])


def _mark_copies(conn, out: dict, config: dict | None) -> None:
    """Each line's folders found with the same files somewhere else (1.92.0,
    from nomad.storage.copies: the same names and sizes in each): where,
    and whether that place is set up as a backup of this one. ``also_in``
    stays [] when none is known: "no copy known" (folders under the match's
    size floor aren't matched)."""
    for r in out["rows"]:
        r["also_in"], r["copied_folders"] = [], 0
    try:
        from nomad.storage import copies as C
        s = C.settings(config)
        groups = C.find(conn, s)
    except Exception:                              # noqa: BLE001 -- a mark, never the page
        return
    found: dict[tuple, dict] = {}
    for g in groups:
        if g.get("kind") != "files":
            continue
        for p in g["places"]:
            if p.get("folder"):
                continue
            here = (p["server"], p["path"])
            for q in g["places"]:
                there = (q["server"], q["path"])
                if there == here:
                    continue
                spot = found.setdefault((p["server"], p["path"], p["top"]), {})
                key = f"{q['server']}:{q['path']}"
                spot[key] = spot.get(key, False) or q.get("role") == "backup"
    for r in out["rows"]:
        places: dict[str, bool] = {}
        n = 0
        for t in r["folders"]:
            got = found.get((r["server"], r["path"], t))
            if got:
                n += 1
                for k, backup in got.items():
                    places[k] = places.get(k, False) or backup
        r["copied_folders"] = n
        r["also_in"] = [{"place": k, "backup": b} for k, b in sorted(places.items())]


def _mark_backups(conn, out: dict, now: datetime) -> None:
    """Each line on a place a backup system covers, for a person it has a
    result for: that backup, in a few words."""
    from nomad.storage import backups
    if not backups.available(conn):
        return
    got = backups.latest(conn, {r["person"] for r in out["rows"]}, now=now)
    systems = backups.systems(conn)
    # Systems that copy folders named by path (a lab's NAS, 1.80.0): a line is
    # theirs when it holds one of those folders, whoever's result it is.
    by_folder = {n: s for n, s in systems.items() if backups.folders_of(s) and s.get("place")}
    nights = {n: backups.last_night(conn, n, now=now) for n in by_folder}
    used: dict[str, dict] = {}
    for r in out["rows"]:
        for name, s in sorted(by_folder.items()):
            night = nights.get(name)
            if not night or s["place"] != f"{r['server']}:{r['path']}":
                continue
            here = r["path"].rstrip("/") or "/"
            # A folder of the line's, or the line's whole path (1.83.0: a lab's own
            # scratch fileset, copied whole: every folder on it).
            whole = [c for c in backups.folders_of(s) if c.rstrip("/") == here]
            mine = whole or [c for c in backups.folders_of(s) if c in {f"{here}/{t}" for t in r["folders"]}]
            if not mine:
                continue
            rest = not whole and len(r["folders"]) > len(mine)
            # A nightly copy of the whole place (rsync, 1.92.0): its name says what.
            said = name if s.get("format") == "rsync" and whole else f"{name}: {', '.join(mine)}" + (" only" if rest else "")
            r["backup"] = {"system": name, "covers": mine, "at": night["finished_at"], "ok": night["ok"],
                           "late": night["late"], "problem": night["problem"], "folders": True,
                           "nightly": s.get("format") == "rsync", "said": said}
            used[name] = {"name": name, "covers": backups.folders_of(s)}
            break
        if r["backup"]:
            continue
        for b in got.get(r["person"], ()):
            if not b.get("place") or b["place"] != f"{r['server']}:{r['path']}" or b.get("in_folders"):
                continue
            covers = ", ".join(b["covers"]) or "their folders"
            r["backup"] = {"system": b["system"], "covers": b["covers"], "at": b["finished_at"], "ok": b["ok"],
                           "late": b["late"], "problem": b["problem"], "unread": b.get("unread", False),
                           "said": f"{b['system']}: {covers} only" if b["covers"] else b["system"]}
            used[b["system"]] = {"name": b["system"], "covers": b["covers"]}
            break
    out["backups"] = {"known": sum(1 for r in out["rows"] if r["backup"]), "systems": list(used.values())}
