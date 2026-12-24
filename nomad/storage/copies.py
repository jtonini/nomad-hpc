# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""The same folders in more than one place (1.90.0): from the nightly scans
of every storage server (each person's folder at the top of a path, and the
folders inside it), the ones found on two or more servers or paths.

Three kinds of match, from what the scans keep (no file is read here):

* "files" (1.91.0): the same fingerprint, the hash of the files' names
  below the folder and their sizes, which a scan from 1.91.0 on takes: the
  same files, whatever the folders are called and whatever disk space each
  takes (a compressed pool's copy takes less). Two folders whose
  fingerprints differ hold different files, whatever their totals say.
* "size": the same disk space to the byte and the same number of files,
  where one of them has no fingerprint (a scan from before 1.91.0, or with
  -S): not compared file by file.
* "maybe": one person's folders of the same name, size and number of files
  within ``close`` (10 %) of each other: an older or newer copy. Never for a
  hidden folder (a name starting with "."): caches and settings look alike.

Below ``min_gb`` (1 GB) nothing is matched: small folders agree by chance.

A place on a server (or a path) that nomad.toml says holds copies of another
server (``copy_of``, ``copies`` in the storage_use sources) is that one's
backup, as intended. A server with no backup of its own (``no_backup``, a
cluster's scratch, say) keeps its folder, and one copy of it elsewhere is
its backup too. Of the rest, one place is kept (the one changed last); the
others are more copies, and the space they take is what could be freed,
though which to keep is for the people who own them. Read only: nothing is
removed or moved.

Settings, in nomad.toml::

    [console.storage_copies]
    min_gb = 1                  # folders smaller than this aren't matched
    close = 0.1                 # "maybe": size and files within 10 %; 0 matches only the same
    no_backup = ["cluster1"]    # servers with no backup: one copy elsewhere is their backup
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from nomad.storage import views

ROLES = ("kept", "backup", "also")          # one kept place, its backups, more copies
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,252}$")
LIST_AT_MOST = 300                          # groups in an answer; the totals count every one


@dataclass(frozen=True)
class Settings:
    min_bytes: int = 10**9
    close: float = 0.1
    problems: tuple = field(default_factory=tuple)
    no_backup: frozenset = frozenset()


def settings(config: dict | None) -> Settings:
    console = (config or {}).get("console") or {}
    raw = console.get("storage_copies") if isinstance(console.get("storage_copies"), dict) else {}
    problems = []

    def number(key, default, lo, hi):
        v = raw.get(key, default)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
            problems.append(f"[console.storage_copies] {key} should be a number from {lo} to {hi}")
            return default
        return float(v)
    min_gb = number("min_gb", 1.0, 0.001, 1_000_000)
    close = number("close", 0.1, 0.0, 0.5)
    bare = raw.get("no_backup", [])
    if not isinstance(bare, list) or not all(isinstance(n, str) and NAME_RE.match(n) for n in bare):
        problems.append("[console.storage_copies] no_backup should be a list of server names")
        bare = []
    return Settings(min_bytes=int(min_gb * 1e9), close=close, problems=tuple(problems), no_backup=frozenset(bare))


def _owner(name, uid) -> str:
    # An owner the collecting machine can't name goes by number, never by the folder's name.
    if name:
        return str(name)
    return f"uid {uid}" if uid is not None else "owner unknown"


def places(conn) -> list[dict]:
    """Every person's folder at the top of each scanned path (the scan that
    stands for it) and each folder inside it, with the scans' figures, its
    fingerprint when the scan took one (1.91.0; "fp"), and what nomad.toml
    says the path holds copies of."""
    out = []
    scope = views._Scope(conn)
    fc = views._cols(conn, "storage_folders")
    tfp = "fingerprint" in views._cols(conn, "storage_tops")
    for p in views.paths(conn):
        server, path = p["server"], p["path"]
        sql, args = scope.of(server)
        prints = {}
        if tfp:
            prints = {(t, w): f for t, w, f in conn.execute(
                "SELECT top, scanned_at, fingerprint FROM storage_tops WHERE server = ? AND path = ? "
                f"AND fingerprint IS NOT NULL{sql}", (server, path, *args))}
        tops = {}
        for (top, owner, size, files, newest, _o1, _o2, _a1, _a2, when, complete,
             _denied, uid, _why) in views._latest_tops(conn, server, path):
            tops[top] = {"server": server, "path": path, "top": top, "folder": None, "name": top,
                         "owner": _owner(owner, uid), "bytes": size or 0, "files": files or 0,
                         "newest": newest, "scanned_at": when, "complete": bool(complete),
                         "fp": prints.get((top, when)) if complete else None,
                         "copy_of": p.get("copy_of"), "copy_of_path": p.get("copy_of_path")}
            out.append(tops[top])
        if not tops or not {"server", "path", "top", "folder"} <= fc:
            continue
        fp = "fingerprint" if "fingerprint" in fc else "NULL"
        for top, folder, owner, uid, size, files, newest, when, complete, print_ in conn.execute(
                f"SELECT top, folder, owner, owner_uid, bytes, files, newest, scanned_at, complete, {fp} "
                f"FROM storage_folders WHERE server = ? AND path = ?{sql}", (server, path, *args)):
            t = tops.get(top)
            if t is None or not folder or folder in (".", views.LINE_BREAKS) or "/" in folder:
                continue
            out.append({"server": server, "path": path, "top": top, "folder": folder, "name": folder,
                        "owner": _owner(owner, uid) if (owner or uid is not None) else t["owner"],
                        "bytes": size or 0, "files": files or 0, "newest": newest, "scanned_at": when,
                        "complete": bool(complete), "fp": print_ if complete else None,
                        "copy_of": t["copy_of"], "copy_of_path": t["copy_of_path"]})
    return out


def where(p: dict) -> str:
    """The place as a path on its server: /path/top or /path/top/folder."""
    w = p["path"].rstrip("/") + "/" + p["top"]
    return w + "/" + p["folder"] if p["folder"] else w


def _key(p: dict) -> tuple:
    return (p["server"], p["path"], p["top"], p["folder"])


def _apart(items: list[dict]) -> list[dict]:
    """Leave out a folder whose own top folder is in the same match: the top
    holds little else, so they are one place, not two."""
    tops = {(p["server"], p["path"], p["top"]) for p in items if p["folder"] is None}
    return [p for p in items if p["folder"] is None or (p["server"], p["path"], p["top"]) not in tops]


def _is_backup(p: dict, of: dict) -> bool:
    """Whether nomad.toml says p's server (or its path) holds copies of of's server (and path)."""
    if not p.get("copy_of") or p["copy_of"] != of["server"] or _key(p) == _key(of):
        return False
    want = p.get("copy_of_path")
    return not want or of["path"] == want or of["path"].startswith(want.rstrip("/") + "/")


def _changed(p: dict) -> tuple:
    return (p["newest"] or "", p["bytes"], -len(where(p)))


def _one_owners(marked: list[dict], no_backup) -> None:
    """The roles among one owner's places (their own copies)."""
    for p in marked:
        for o in marked:
            if o is not p and _is_backup(p, o):
                p["role"], p["why"] = "backup", "set"
                p["backup_of"] = p["copy_of"] + (f":{p['copy_of_path']}" if p.get("copy_of_path") else "")
                break
    rest = [p for p in marked if p["role"] is None]
    if not rest:
        return
    bare = [p for p in rest if p["server"] in no_backup]
    kept = max(bare or rest, key=_changed)
    kept["role"], kept["why"] = "kept", "no_backup" if bare else "newest"
    if bare and not any(p["role"] == "backup" and _is_backup(p, kept) for p in marked):
        elsewhere = [p for p in rest if p is not kept and p["server"] not in no_backup]
        if elsewhere:
            b = max(elsewhere, key=_changed)
            b["role"], b["why"], b["backup_of"] = "backup", "no_backup", kept["server"]
    for p in rest:
        if p["role"] is None:
            p["role"] = "also"


def roles(items: list[dict], no_backup=frozenset()) -> tuple[list[dict], int]:
    """Each place with its role, and the space its owner's more copies take.
    The roles are worked out among each owner's own places: two people's
    folders holding the same files are each their own (a course's files in
    every student's home, an environment each person made), never one the
    other's copy. Among one person's: a declared backup of another of theirs
    here, "backup" ("set"); of the rest, one is "kept": the one on a server
    with no backup of its own when there is one ("no_backup"), else the one
    changed last, the larger when alike ("newest"); a kept place on a server
    with no backup, and no declared backup of it here, has the copy elsewhere
    changed last as its backup ("no_backup"); the others: "also"."""
    marked = [dict(p) for p in items]
    for p in marked:
        p["role"], p["why"], p["backup_of"] = None, None, None
    by_owner: dict[str, list] = {}
    for p in marked:
        by_owner.setdefault(p["owner"], []).append(p)
    for mine in by_owner.values():
        _one_owners(mine, no_backup)
    extra = sum(p["bytes"] for p in marked if p["role"] == "also")
    order = {r: i for i, r in enumerate(ROLES)}
    marked.sort(key=lambda p: (p["owner"], order[p["role"]], -p["bytes"], p["server"], where(p)))
    return marked, extra


def _group(kind: str, items: list[dict], no_backup=frozenset()) -> dict | None:
    items = _apart(items)
    if len({_key(p) for p in items}) < 2:
        return None
    marked, extra = roles(items, no_backup)
    names = {p["name"] for p in marked}
    return {"kind": kind, "name": names.pop() if len(names) == 1 else None,
            "bytes": max(p["bytes"] for p in marked), "files": max(p["files"] for p in marked),
            "places": marked, "extra_bytes": extra,
            "backups": sum(1 for p in marked if p["role"] == "backup"),
            "owners": sorted({p["owner"] for p in marked})}


def _within(a: int, b: int, close: float) -> bool:
    hi = max(a, b)
    return hi == 0 or abs(a - b) <= close * hi


def find(conn, s: Settings | None = None) -> list[dict]:
    """Every match, largest space beyond one place first. A match of folders,
    each inside a top folder of a match of the same files or size, is left
    out: that match says it."""
    s = s or Settings()
    every = [p for p in places(conn) if p["files"] > 0]
    out, used = [], set()

    def take(kind, items):
        g = _group(kind, items, s.no_backup)
        if g and g["bytes"] >= s.min_bytes:
            out.append(g)
            used.update(_key(p) for p in g["places"])
    # The same files: one fingerprint (a copy on a compressed pool takes less
    # space, so the size floor is the largest place's).
    same_fp: dict[str, list] = {}
    for p in every:
        if p.get("fp"):
            same_fp.setdefault(p["fp"], []).append(p)
    for items in same_fp.values():
        if len(items) > 1:
            take("files", items)
    # The same size and number of files, where a place has no fingerprint to
    # tell: those with one that differ hold different files.
    big = [p for p in every if p["bytes"] >= s.min_bytes and _key(p) not in used]
    same: dict[tuple, list] = {}
    for p in big:
        same.setdefault((p["bytes"], p["files"]), []).append(p)
    for items in same.values():
        if len(items) < 2:
            continue
        fps = {p["fp"] for p in items if p.get("fp")}
        if len(fps) > 1:
            items = [p for p in items if not p.get("fp")]
        if len(items) > 1 and any(not p.get("fp") for p in items):
            take("size", items)
    if s.close > 0:
        by_name: dict[tuple, list] = {}
        for p in big:
            if _key(p) not in used and not p["name"].startswith("."):
                by_name.setdefault((p["owner"], p["name"]), []).append(p)
        for items in by_name.values():
            if len(items) < 2:
                continue
            items.sort(key=lambda p: -p["bytes"])
            run = [items[0]]
            for p in items[1:]:
                if _within(run[0]["bytes"], p["bytes"], s.close) and _within(run[0]["files"], p["files"], s.close):
                    run.append(p)
                    continue
                g = _group("maybe", run, s.no_backup) if len(run) > 1 else None
                if g:
                    out.append(g)
                run = [p]
            g = _group("maybe", run, s.no_backup) if len(run) > 1 else None
            if g:
                out.append(g)
    whole = [frozenset((p["server"], p["path"], p["top"]) for p in g["places"])
             for g in out if g["kind"] in ("files", "size") and all(p["folder"] is None for p in g["places"])]
    kept = []
    for g in out:
        if all(p["folder"] is not None for p in g["places"]):
            tops = frozenset((p["server"], p["path"], p["top"]) for p in g["places"])
            if len(tops) == len(g["places"]) and any(tops <= w for w in whole):
                continue
        kept.append(g)
    kept.sort(key=lambda g: (-g["extra_bytes"], -g["bytes"], g["kind"], where(g["places"][0])))
    return kept


def seen_by(groups: list[dict], owners: set | None, no_backup=frozenset()) -> list[dict]:
    """The matches as someone sees them: staff (owners None) every one; else
    only the places owned by one of ``owners``, a match kept where two or
    more of them are left, its roles worked out again among those."""
    if owners is None:
        return groups
    out = []
    for g in groups:
        mine = [{k: v for k, v in p.items() if k not in ("role", "why", "backup_of")}
                for p in g["places"] if p["owner"] in owners]
        if len({_key(p) for p in mine}) < 2:
            continue
        marked, extra = roles(mine, no_backup)
        out.append(dict(g, places=marked, extra_bytes=extra,
                        backups=sum(1 for p in marked if p["role"] == "backup"),
                        owners=sorted({p["owner"] for p in marked})))
    out.sort(key=lambda g: (-g["extra_bytes"], -g["bytes"], g["kind"], where(g["places"][0])))
    return out


def totals(groups: list[dict]) -> dict:
    """The matches counted: the space beyond one place (a folder inside a top
    folder that is itself one of the more copies counted once, with its top),
    and the places that are a declared backup."""
    extra_places = {}
    backed = {}
    for g in groups:
        for p in g["places"]:
            if p["role"] == "also":
                extra_places[_key(p)] = p
            elif p["role"] == "backup":
                backed[_key(p)] = p
    tops_extra = {(p["server"], p["path"], p["top"]) for p in extra_places.values() if p["folder"] is None}
    extra = sum(p["bytes"] for k, p in extra_places.items()
                if p["folder"] is None or (p["server"], p["path"], p["top"]) not in tops_extra)
    kinds = [g["kind"] for g in groups]
    return {"groups": len(groups), "files": kinds.count("files"), "size": kinds.count("size"),
            "maybe": kinds.count("maybe"),
            "with_more": sum(1 for g in groups if g["extra_bytes"] > 0), "extra_bytes": extra,
            "backups": len(backed), "backup_bytes": sum(p["bytes"] for p in backed.values())}


def by_owner(groups: list[dict]) -> list[dict]:
    """owner -> the space their more copies take (staff's list)."""
    out: dict[str, dict] = {}
    for g in groups:
        for p in g["places"]:
            if p["role"] == "also":
                r = out.setdefault(p["owner"], {"owner": p["owner"], "extra_bytes": 0, "places": 0})
                r["extra_bytes"] += p["bytes"]
                r["places"] += 1
    return sorted(out.values(), key=lambda r: -r["extra_bytes"])


def answer(groups: list[dict], s: Settings, owners: set | None, names: bool = True) -> dict:
    """What the Console and the CLI show: the matches where someone has more
    copies than one, the largest first; counted apart, those that are only a
    place and its backups, and those that are the same files in different
    people's folders (each may need their own); the totals. names False: the
    owners are left out (a person's own page)."""
    seen = seen_by(groups, owners, s.no_backup)
    shown = [g for g in seen if g["extra_bytes"] > 0]
    out_groups = []
    for g in shown[:LIST_AT_MOST]:
        out_groups.append({
            "kind": g["kind"], "name": g["name"], "bytes": g["bytes"], "files": g["files"],
            "extra_bytes": g["extra_bytes"], "backups": g["backups"],
            **({"owners": g["owners"]} if names else {}),
            "places": [{"server": p["server"], "where": where(p), "bytes": p["bytes"], "files": p["files"],
                        "checked": bool(p.get("fp")),
                        # Its fingerprint's first 12 digits (1.93.0): to compare with one taken by hand.
                        "fingerprint": (str(p["fp"]).split(":", 1)[-1][:12] if p.get("fp") else None),
                        "newest": p["newest"], "scanned_at": p["scanned_at"], "complete": p["complete"],
                        "role": p["role"], "why": p["why"],
                        **({"backup_of": p["backup_of"]} if p["role"] == "backup" else {}),
                        **({"owner": p["owner"]} if names else {})} for p in g["places"]]})
    return {"groups": out_groups, "listed": len(out_groups), "totals": totals(seen),
            "only_backups": sum(1 for g in seen if g["extra_bytes"] == 0 and g["backups"]),
            "between_people": sum(1 for g in seen if g["extra_bytes"] == 0 and len(g["owners"]) > 1),
            "min_gb": s.min_bytes / 1e9, "close": s.close, "no_backup": sorted(s.no_backup),
            "problems": list(s.problems)}
