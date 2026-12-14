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

Backups: none is known yet (``backup`` is None on every row). The backups
a PI turns on fill it in: which folders are copied where, the last good
run, and whether the copy matches.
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
    out = {"as_of": now.isoformat(timespec="seconds"), "days": days, "places": [], "rows": [], "own": [],
           "not_measured": [], "people": len(people), "former": len(former),
           "backups": {"known": 0}}
    if conn is None or not views.available(conn):
        out["not_measured"].append("no storage scans read yet")
        return out
    jobs = views.last_jobs(conn)
    for p in views.paths(conn):
        if p.get("copy_of"):
            continue
        mine = p["server"] in own
        if mine:
            out["own"].append({"server": p["server"], "path": p["path"], "total_bytes": p.get("total_bytes"),
                               "used_bytes": p.get("used_bytes"), "available_bytes": p.get("available_bytes"),
                               "read_at": p.get("read_at")})
        scanned = views.folders_by_owner(conn, p["server"], p["path"])
        if not scanned:
            if mine or not out["not_measured"]:
                out["not_measured"].append(f"{p['server']}:{p['path']}: no scan of its folders yet")
            continue
        place = {"server": p["server"], "path": p["path"], "own": mine, "bytes": 0, "unchanged_bytes": 0,
                 "people": 0, "scanned_at": None, "complete": True, "ages": set()}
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
                "bytes": r["bytes"], "files": r["files"], "unchanged_bytes": size, "unchanged_days": age,
                "last_change": r["newest"], "last_job": jobs.get(person), "scanned_at": r["scanned_at"],
                "complete": r["complete"], "backup": None})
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
    out["rows"].sort(key=lambda r: (r["own"], -(r["unchanged_bytes"] or 0), -(r["bytes"] or 0),
                                    r["person"], r["server"], r["path"]))
    out["places"].sort(key=lambda p: (p["own"], -p["unchanged_bytes"], -p["bytes"], p["server"], p["path"]))
    shared = [p for p in out["places"] if not p["own"]]
    out["shared_bytes"] = sum(p["bytes"] for p in shared)
    out["left"] = len({r["person"] for r in out["rows"] if r["left"]})
    out["shared_unchanged_bytes"] = sum(p["unchanged_bytes"] for p in shared)
    room = [o["available_bytes"] for o in out["own"] if o.get("available_bytes") is not None]
    # Paths on one pool share its free space: the most free on any of them is the room.
    out["own_available_bytes"] = max(room) if room else None
    out["fits"] = (None if out["own_available_bytes"] is None or not out["shared_unchanged_bytes"]
                   else out["shared_unchanged_bytes"] <= out["own_available_bytes"])
    return out
