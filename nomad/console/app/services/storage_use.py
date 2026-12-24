"""Who holds each storage server's space, and on what (fix 49): what nomad's
storage_use collector stored (nomad 1.16), read from the combined database.

Each path's owner table (its owners, the change over a period, what the
scans found) is worked out once per version of the database and period, the
same for every caller; the routes decide who sees which rows. Every answer
says what time it is for: the reading the figures come from (as_of), the one
the change is measured from (compared_with), and the dates of the scans.
"""
from __future__ import annotations

import os
import sqlite3
from contextlib import closing

KINDS = ("user", "group", "project")
PERIODS = (7, 30, 90)


def available() -> bool:
    """Whether nomad here is 1.16 or later (nomad.storage)."""
    try:
        from nomad.storage import views  # noqa: F401
    except ImportError:
        return False
    return True


def _open(db) -> sqlite3.Connection:
    if not db or not os.path.exists(str(db)):
        raise FileNotFoundError(str(db))
    return sqlite3.connect(f"file:{db}?mode=ro", uri=True)


def last_jobs(db) -> dict:
    """username -> their latest job's submit time on any cluster: one pass
    over the jobs, kept until the database changes."""
    with closing(_open(db)) as conn:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(jobs)")}
        if "user_name" not in cols:
            return {}
        col = "submit_time" if "submit_time" in cols else "start_time"
        return dict(conn.execute(f"SELECT user_name, MAX({col}) FROM jobs WHERE user_name IS NOT NULL "
                                 "GROUP BY user_name"))


def is_named(name) -> bool:
    """A NetID (group, project name), not a number no machine could name
    ("4242", or the scans' "uid 4242" and "owner unknown")."""
    name = str(name)
    return not (name.isdigit() or name.startswith("uid ") or name == "owner unknown")


def label(name, kind: str = "user") -> str:
    if str(name).isdigit():
        return {"user": "uid", "group": "gid", "project": "project"}[kind] + f" {name}"
    return str(name)


def _scan(s: dict | None) -> dict | None:
    if not s:
        return None
    return {"tops": list(s.get("tops") or []), "bytes": s.get("bytes"), "files": s.get("files"),
            "older1_bytes": s.get("older1_bytes"), "older2_bytes": s.get("older2_bytes"),
            "ages": list(s.get("ages") or ()), "newest": s.get("newest"),
            "scanned_at": s.get("scanned_at"), "scanned_to": s.get("scanned_to"),
            "complete": bool(s.get("complete")), "denied": s.get("denied") or 0}


def servers(db) -> dict:
    """Every server's paths: size and use at the latest reading, what the
    counts cover, what the scans cover, who ran the script there, what the
    server holds copies of."""
    from nomad.storage import views
    with closing(_open(db)) as conn:
        if not views.available(conn):
            return {"servers": []}
        reads = {r["server"]: r for r in views.reads(conn)}
        out: dict = {}
        for p in views.paths(conn):
            r = reads.get(p["server"], {})
            s = out.setdefault(p["server"], {
                "server": p["server"], "copy_of": p.get("copy_of"), "paths": [],
                "usage": r.get("usage"), "scan": r.get("scan"), "sites": r.get("sites") or []})
            s["paths"].append(dict(p, coverage=views.coverage(conn, p["server"], p["path"])))
        # A server holds copies when all its paths do (1.83.0): one path's copies
        # (nomad.toml's copies) made the server's other paths copies too.
        for s in out.values():
            if any(x.get("copy_of") != s["copy_of"] for x in s["paths"]):
                s["copy_of"] = None
        return {"servers": list(out.values())}


def table(db, server: str, path: str, kind: str = "user", days: int = 30) -> dict:
    """A path's owners, largest first: the filesystem's counts (else the
    scans'), the change over days, quotas, what the scans found, with the
    time it is all for. No last jobs: those are added per answer."""
    from nomad.storage import views
    with closing(_open(db)) as conn:
        rows = views.owners(conn, server, path, kind=kind, days=days, jobs={})
        by_scan = False
        if not rows and kind == "user":
            by_scan = True
            rows = [{"name": r["name"], "used_bytes": r["bytes"], "change_bytes": None, "was_bytes": None,
                     "quotas": [], "soft_bytes": None, "hard_bytes": None, "datasets": [], "scan": r,
                     "read_at": None, "compared_with": None}
                    for r in views.scan_owners(conn, server, path, jobs={})]
        cov = views.coverage(conn, server, path)
    as_of = rows[0]["read_at"] if rows else None
    compared = rows[0]["compared_with"] if rows else None
    out = []
    for r in rows:
        change, was, new = r["change_bytes"], r["was_bytes"], False
        # Not in the reading the change is from (that reading has every
        # owner then): new since, all of it the change.
        if compared and was is None:
            change, was, new = r["used_bytes"], 0, True
        out.append({"name": r["name"], "label": label(r["name"], kind), "named": is_named(r["name"]),
                    "used_bytes": r["used_bytes"], "change_bytes": change, "was_bytes": was, "new": new,
                    "soft_bytes": r["soft_bytes"], "hard_bytes": r["hard_bytes"], "quotas": r["quotas"],
                    "datasets": r["datasets"], "scan": _scan(r.get("scan"))})
    return {"server": server, "path": path, "kind": kind, "days": days, "by_scan": by_scan,
            "as_of": as_of, "compared_with": compared, "coverage": cov, "rows": out}


def folders(db, server: str, path: str, name: str) -> dict:
    """One owner's top folders on a path, and the folders inside each, from
    the scans that stand for them."""
    from nomad.storage import views
    with closing(_open(db)) as conn:
        by = views.folders_by_owner(conn, server, path)
        entry = by.get(name) or (by.get(f"uid {name}") if str(name).isdigit() else None)
        if not entry:
            return {"server": server, "path": path, "name": name, "tops": []}
        tops = [{"top": t, "folders": views.folders(conn, server, path, t)} for t in entry["tops"]]
    return {"server": server, "path": path, "name": name, "tops": tops,
            "scanned_at": entry.get("scanned_at"), "scanned_to": entry.get("scanned_to"),
            "complete": bool(entry.get("complete")), "ages": list(entry.get("ages") or ())}


def gather(meta: dict, tables: dict, names, jobs: dict) -> list:
    """For each of names: their space on every path, copies apart, each line
    with the time it is for; totals that count a filesystem's counts once
    (two paths on one filesystem carry the same counts)."""
    names = set(names)
    each: dict = {}
    for s in meta.get("servers", []):
        for p in s["paths"]:
            t = tables.get((s["server"], p["path"]))
            if not t:
                continue
            for r in t["rows"]:
                if r["name"] not in names:
                    continue
                e = each.setdefault(r["name"], {"name": r["name"], "label": label(r["name"]), "paths": [],
                                                "total_bytes": 0, "copies_bytes": 0, "_counted": {},
                                                "last_job": jobs.get(r["name"])})
                key = (s["server"], p.get("covers") or p["path"])
                same = e["_counted"].get(key)
                # Each path's own copy_of (its copies entry, else its server's).
                copy_of = p.get("copy_of", s.get("copy_of"))
                e["paths"].append({"server": s["server"], "path": p["path"], "copy_of": copy_of,
                                   "copy_of_path": p.get("copy_of_path"), "covers": p.get("covers"), "same_as": same, "by_scan": t["by_scan"],
                                   "as_of": t["as_of"], "compared_with": t["compared_with"],
                                   "used_bytes": r["used_bytes"], "change_bytes": r["change_bytes"],
                                   "new": r["new"], "soft_bytes": r["soft_bytes"], "hard_bytes": r["hard_bytes"],
                                   "quotas": r["quotas"], "scan": r["scan"]})
                if same is None:
                    e["_counted"][key] = p["path"]
                    if copy_of:
                        e["copies_bytes"] += r["used_bytes"] or 0
                    else:
                        e["total_bytes"] += r["used_bytes"] or 0
    for e in each.values():
        e.pop("_counted")
    return sorted(each.values(), key=lambda e: -e["total_bytes"])


def backup_nights(db, days: int = 14) -> dict:
    """Backups another tool makes (1.79.0): each system's nights."""
    from nomad.storage import backups
    with closing(_open(db)) as conn:
        if not backups.available(conn):
            return {"systems": [], "nights": []}
        return {"systems": list(backups.systems(conn).values()), "nights": backups.nights(conn, days=days)}


def backup_latest(db, users) -> dict:
    """user -> each backup system's latest result for them (1.79.0)."""
    from nomad.storage import backups
    with closing(_open(db)) as conn:
        return backups.latest(conn, users)


def selfcheck_data(db) -> dict:
    """What Check it yourself needs (1.93.0, nomad.storage.selfcheck): the
    machines' mounts, [console.storage_copies] seen_on, each scanned
    server's names a mount may give it, and each workstation's lab. Kept
    until the database changes; the routes pick the caller's machines."""
    from nomad.config import load_config
    from nomad.storage import selfcheck as S
    from nomad.storage import views
    cfg = load_config() or {}
    seen_on, addresses, problems = S.settings(cfg)
    with closing(_open(db)) as conn:
        mounts = S.mounts(conn)
        try:
            servers = {p["server"] for p in views.paths(conn)}
        except Exception:                          # noqa: BLE001 -- no scans: nothing to check
            servers = set()
        try:
            labs = {str(h).split(".")[0]: d.strip() for h, d, _ in conn.execute(
                "SELECT hostname, department, MAX(timestamp) FROM workstation_state GROUP BY hostname")
                if isinstance(d, str) and d.strip()}
        except Exception:                          # noqa: BLE001 -- no workstation records
            labs = {}
    return {"mounts": mounts, "seen_on": seen_on, "problems": problems, "labs": labs,
            "known": {sv: S.names_of(sv, addresses) for sv in servers}}


def caller_machines(db, username: str, data: dict, led: set = frozenset()) -> set:
    """The machines Check it yourself offers a person: the workstations of the
    labs they lead or assist (``led``) or belong to, and every seen_on machine."""
    from nomad.config import load_config
    from nomad.config.access import access_from, members_lookup
    acc = access_from(load_config() or {}, log=False)
    mine = set(led)
    groups = set(data.get("labs", {}).values()) | set(getattr(acc, "resources", {}) or {})
    try:
        with closing(_open(db)) as conn:
            _, members_of = members_lookup(conn)
            mine |= {g for g in groups if username in members_of(g)}
    except Exception:                              # noqa: BLE001 -- no groups read: the labs they lead
        pass
    for g in list(groups):
        try:
            if username in (acc.leaders(g) or ()):
                mine.add(g)
        except Exception:                          # noqa: BLE001
            pass
    out = {h for h, g in data.get("labs", {}).items() if g in mine}
    res = getattr(acc, "resources", {}) or {}
    for g in mine:
        out |= {str(w).split(".")[0] for w in ((res.get(g) or {}).get("workstations") or [])}
    for ms in data.get("seen_on", {}).values():
        out |= set(ms)
    return out


def copies(db) -> tuple:
    """Every folder found in more than one place (1.90.0, nomad.storage.copies),
    and the settings it was found with: the same for every caller, kept until
    the database changes; the routes decide who sees which places."""
    from nomad.config import load_config
    from nomad.storage import copies as C
    s = C.settings(load_config() or {})
    with closing(_open(db)) as conn:
        return C.find(conn, s), s
