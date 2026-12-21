# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""A lab's NAS copy, picked by its PI (1.88.0): My lab > Storage.

Where a lab's NAS copies folders from a cluster or from the lab's own
workstation, and its table says ``chosen_by = "lead"``, the PI picks which
folders go to the NAS, and the files at the top of each copied folder or
not. Nothing is kept here: each machine's gate answers, as the PI, from its
[nas_backups] (the copies they lead there) and from the PI's own choice
file there, and writes a new choice as them (nomad.submit.gate_backup).

    GET  /api/storage/lab/nas-copies          the copies the caller picks for, each copied folder's folders
    POST /api/storage/lab/nas-copies/choose   {site, nas, roots: {FOLDER: {files, folders: [ids]}}}

Staff get {"staff": true}: a copy's folders are its PI's to pick. Viewing
as someone is read only, and it isn't them asking: nothing is asked then.
In the demo, its made-up NAS copy, and a choice kept in this process alone.
"""
from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
import threading
import time

from fastapi import APIRouter, Body, Depends, HTTPException

from nomad.console.app.services.access import require_user

log = logging.getLogger(__name__)
router = APIRouter()

TIMEOUT = 60
MAX_SITES = 20
_demo_lock = threading.Lock()
_demo_choice: dict = {}                  # (username, nas) -> {root: {"files": bool, "folders": [ids]}}


def _demo() -> bool:
    try:
        from nomad.console.app.core.config import settings
        return bool(settings.DEMO)
    except Exception:                    # noqa: BLE001
        return False


def _read_only(caller: dict) -> bool:
    return bool(caller.get("view_as_by") or caller.get("read_only"))


def _last_copies(names: list) -> dict:
    """{(system, person): {"at", "ok"}}: each person's last result of each
    of these NAS copies, from the combined database (the copy's name is its
    backup system's)."""
    from nomad.console.app.services.database import get_combined_db_path
    out = {}
    if not names:
        return out
    try:
        conn = sqlite3.connect(f"file:{get_combined_db_path()}?mode=ro", uri=True)
    except sqlite3.Error:
        return out
    try:
        marks = ",".join("?" * len(names))
        for system, user, at, ok in conn.execute(
                f"SELECT system, user_name, finished_at, ok FROM backup_results WHERE system IN ({marks}) "
                "ORDER BY finished_at", list(names)):
            out[(system, user)] = {"at": at, "ok": bool(ok)}
    except sqlite3.Error:
        pass
    finally:
        conn.close()
    return out


def _folders(doc: dict, last: dict, nas: str) -> dict:
    """A copied folder as the page shows it: its folders (name, owner,
    chosen, last copied), whether its top holds files, and the files'
    choice."""
    folders, has_files = [], False
    for e in doc.get("entries") or []:
        if not isinstance(e, dict):
            continue
        if e.get("id") == "@files":
            has_files = True
            continue
        owner = str(e.get("owner") or "")
        folders.append({"id": e.get("id"), "name": e.get("name"), "owner": owner, "chosen": bool(e.get("chosen")),
                        "last": last.get((nas, owner))})
    return {"folders": folders, "has_files": has_files, "files": bool(doc.get("files")),
            "more": bool(doc.get("more"))}


# ── the demo's made-up copy ─────────────────────────────────────────────────

def _demo_copies(user: str) -> dict:
    """The demo's NAS copy (nas-02, of demo-cluster's lab folder), for its
    PI: the folders the demo's scans hold there, everything chosen until
    they pick (as a copy that was copying before the picker came)."""
    from nomad.console.app.services.database import get_combined_db_path
    try:
        conn = sqlite3.connect(f"file:{get_combined_db_path()}?mode=ro", uri=True)
    except sqlite3.Error:
        return {"copies": []}
    try:
        systems = conn.execute("SELECT system, covers, place FROM backup_systems WHERE format = 'nomad' "
                               "GROUP BY system").fetchall()
        copies = []
        for nas, covers, place in systems:
            server = (place or "").split(":", 1)[0]
            roots = [r for r in json.loads(covers or "[]") if isinstance(r, str)]
            with _demo_lock:
                choice = _demo_choice.get((user, nas))
            out_roots = []
            for root in roots:
                at = conn.execute("SELECT MAX(scanned_at) FROM storage_tops WHERE server = ? AND path = ?",
                                  (server, root)).fetchone()[0]
                rows = conn.execute("SELECT top, top_owner FROM storage_tops WHERE server = ? AND path = ? "
                                    "AND scanned_at = ? ORDER BY top", (server, root, at)).fetchall() if at else []
                pick = (choice or {}).get(root)
                entries = []
                from nomad.submit.gate_backup import token_of
                for top, owner in rows:
                    name = top.rsplit("/", 1)[-1]
                    tid = token_of(name)
                    entries.append({"id": tid, "name": name, "owner": owner or "",
                                    "chosen": True if choice is None else tid in (pick or {}).get("folders", [])})
                entries.append({"id": "@files", "chosen": True if choice is None else bool((pick or {}).get("files"))})
                doc = {"entries": entries, "files": True if choice is None else bool((pick or {}).get("files"))}
                out_roots.append({"root": root, **_folders(doc, _last_copies([nas]), nas)})
            copies.append({"site": server, "nas": nas, "at": "23:40", "until_chosen": "everything",
                           "chose": choice is not None, "saved": None, "on": place, "roots": out_roots, "demo": True})
        return {"copies": copies}
    except (sqlite3.Error, ValueError):
        return {"copies": []}
    finally:
        conn.close()


# ── the routes ──────────────────────────────────────────────────────────────

async def _pi(caller: dict) -> dict | None:
    """None when the caller may pick (a PI of a lab here); else the answer to give."""
    from nomad.console.app.services.access import lab_scope
    if caller.get("role") in ("admin", "operator") and not caller.get("view_as_by"):
        return {"staff": True, "copies": []}
    if _read_only(caller):
        return {"read_only": True, "copies": []}
    scope = await lab_scope(caller)
    if scope is None:
        return {"staff": True, "copies": []}
    if not any(lab.get("as") == "pi" for lab in scope.get("labs") or []):
        return {"copies": []}
    return None


def _gate_sites():
    """Every gate this hub may ask (its clusters with editing on, and the
    machines with the gate alone): the gate itself says which copies are
    this person's."""
    from nomad.console.app.api.routes import files as FR
    remote = FR._remote()
    sites, hub = FR._sites(remote, None)
    return remote, sites[:MAX_SITES], hub


@router.get("")
async def nas_copies(caller: dict = Depends(require_user)):
    said = await _pi(caller)
    if said is not None:
        return said
    user = caller.get("username") or ""
    if _demo():
        return await asyncio.to_thread(_demo_copies, user)
    from nomad.console.app.api.routes import files as FR
    try:
        remote, sites, hub = await asyncio.to_thread(_gate_sites)
    except Exception as exc:                   # noqa: BLE001 -- an unreadable nomad.toml
        log.warning("nas copies: the hub's machines couldn't be read: %s", type(exc).__name__)
        return {"copies": [], "problems": ["The hub's list of machines couldn't be read."]}
    asked = await asyncio.gather(*(FR._ask(remote, s, hub, user, "nas-copies", TIMEOUT) for s in sites))
    found, problems = [], []
    for site, doc in zip(sites, asked):
        if doc.get("ok"):
            found += [(site, c) for c in doc.get("copies") or [] if isinstance(c, dict)]
        elif "not something the gate does" not in str(doc.get("error") or "") \
                and "editing files from the Console isn't turned on" not in str(doc.get("error") or ""):
            problems.append(f"{site['name']}: {str(doc.get('error') or 'no answer')[:200]}")
    last = await asyncio.to_thread(_last_copies, sorted({c["name"] for _s, c in found}))
    copies = []
    for site, c in found:
        roots = [r for r in c.get("roots") or [] if isinstance(r, str)]
        docs = await asyncio.gather(*(FR._ask(remote, site, hub, user, "nas-folders", TIMEOUT, nas=c["name"],
                                              root=r) for r in roots))
        out_roots, chose, saved = [], False, None
        for root, doc in zip(roots, docs):
            if not doc.get("ok"):
                out_roots.append({"root": root, "folders": [], "has_files": False, "files": False, "more": False,
                                  "error": str(doc.get("error") or "not listed")[:300]})
                continue
            chose = chose or bool(doc.get("chose"))
            saved = saved or doc.get("saved")
            out_roots.append({"root": root, **_folders(doc, last, c["name"]), "error": None})
        copies.append({"site": site["name"], "nas": c["name"], "at": c.get("at"), "on": c.get("on"),
                       "until_chosen": c.get("until_chosen"), "chose": chose, "saved": saved, "roots": out_roots,
                       "people": bool(c.get("people"))})
    return {"copies": copies, **({"problems": problems} if problems else {})}


@router.post("/choose")
async def nas_choose(body: dict = Body(...), caller: dict = Depends(require_user)):
    said = await _pi(caller)
    if said is not None:
        raise HTTPException(status_code=403, detail="Only a lab's PI picks what its NAS copies, as themselves.")
    site_name, nas, roots = body.get("site"), body.get("nas"), body.get("roots")
    if not isinstance(site_name, str) or not isinstance(nas, str) or not isinstance(roots, dict):
        raise HTTPException(status_code=422, detail="{site, nas, roots: {FOLDER: {files, folders: [ids]}}}")
    from nomad.storage import nas_backups
    try:
        clean = nas_backups.clean_choice({"roots": roots})
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    user = caller.get("username") or ""
    count = sum(len(p["folders"]) + (1 if p["files"] else 0) for p in clean.values())
    if _demo():
        with _demo_lock:
            _demo_choice[(user, nas)] = clean
        return {"ok": True, "saved": time.strftime("%Y-%m-%dT%H:%M:%S"), "demo": True, "chosen": count}
    from nomad.console.app.api.routes import files as FR
    remote, sites, hub = await asyncio.to_thread(_gate_sites)
    site = remote.site_named(sites, site_name)
    if site is None:
        raise HTTPException(status_code=404, detail=f"{site_name}: not a machine this hub asks.")
    text = json.dumps({"roots": clean}, sort_keys=True)

    def go():
        try:
            return remote.call(site, "nas-choose", user, hub, timeout=TIMEOUT, body=text, nas=nas)
        except Exception as exc:               # noqa: BLE001
            return {"ok": False, "error": f"the request could not be made ({type(exc).__name__})"}
    doc = await asyncio.to_thread(go)
    await FR._audit(user, "nas_copy_choose", f"{site_name}:{nas}",
                    {"chosen": count, "ok": bool(doc.get("ok")), "folders": len(clean)}, must=False)
    if not doc.get("ok"):
        raise HTTPException(status_code=502, detail=str(doc.get("error") or "the gate didn't take it")[:300])
    return {"ok": True, "saved": doc.get("saved"), "chosen": count}
