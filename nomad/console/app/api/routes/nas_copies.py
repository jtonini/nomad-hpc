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
    POST /api/storage/lab/nas-copies/choose   {site, nas, roots: {FOLDER: {files, folders: [ids], once: [ids]}}}

A folder may be copied once (1.98.0, "once": the ids among its folders):
the next night's copy takes it, then it is no longer updated; the NAS
keeps it. Each folder says so ("once": when it was picked; "once_done":
when a copy of it went well), and each copy whether its gate knows how
("once").

Set aside (1.99.0), for the PI and the lab's research assistants, on a
folder of a copy whose copy checks out (the gate checks, as it is asked):

    GET  /api/storage/lab/nas-copies/set-aside            the folders set aside, with when each is emptied
    POST /api/storage/lab/nas-copies/set-aside            {site, nas, lead, root, entry}
    POST /api/storage/lab/nas-copies/set-aside/put-back   {site, nas, lead, root, entry}
    POST /api/storage/lab/nas-copies/set-aside/empty      {site, nas, lead, root, entry, confirm: the folder's name}

Set aside renames the folder, where it is, to a hidden name, as its owner
(else as the PI): nothing is removed; it can be put back as it was until
the copy's days are up (30), then it is emptied on the cluster. The NAS's
copy stays. Its owner is emailed each time. Each folder of a copy says how
its last copy went ("copied"), and each copy whether its gate sets aside.

Bring it back (1.100.0), where the copy's table says bring_back = true:
a folder the NAS holds (from its newest copy, or from one of its
snapshots) comes back into a new folder beside where it was, written as its
owner, when the NAS next looks (every 10 minutes); see "Bring it back"
below.

Staff get {"staff": true}: a copy's folders are its PI's to pick. Viewing
as someone is read only, and it isn't them asking: nothing is asked then.
In the demo, its made-up NAS copy, and a choice kept in this process alone.

A lab's research assistants pick too (1.94.0, for "Save to NAS...", Move to... before 1.98.0): the
gate is asked as the lab's PI, whose copy and choice it is; they see the
lab's people's folders but not the PI's own (a PI's own work stays theirs),
and a choice of theirs leaves the PI's own folders, and the files at the
top of each copied folder, as the PI left them. Each copy says whose it is
("lead") and as what the caller picks ("as": "pi" or "assistant").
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
_demo_choice: dict = {}                  # (username, nas) -> {root: {"files": bool, "folders": [ids], "once": {id: when}}}
_demo_aside: dict = {}                   # (username, nas) -> [records set aside] (1.99.0)
SET_ASIDE_TIMEOUT = 1200                 # the gate looks through the folder as its owner first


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
        chosen = bool(e.get("chosen"))
        folders.append({"id": e.get("id"), "name": e.get("name"), "owner": owner, "chosen": chosen,
                        "last": last.get((nas, owner)),
                        # copied once (1.98.0): when picked, and when a copy of it went well
                        "once": (str(e.get("once"))[:32] or None) if chosen and e.get("once") else None,
                        "once_done": (str(e.get("once_done"))[:32] or None) if chosen and e.get("once_done") else None,
                        # its last copy (1.99.0): whole or not, and whether one is going on now
                        "copied": _copied(e.get("copied")) if chosen else None})
    return {"folders": folders, "has_files": has_files, "files": bool(doc.get("files")),
            "more": bool(doc.get("more"))}


def _copied(c) -> dict | None:
    if not isinstance(c, dict) or not c.get("at"):
        return None
    return {"at": str(c.get("at"))[:32], "ok": bool(c.get("ok")), "unreadable": int(c.get("unreadable") or 0),
            "running": bool(c.get("running"))}


# ── the demo's made-up copy ─────────────────────────────────────────────────

def _demo_copies(user: str) -> dict:
    """The demo's NAS copies (of demo-cluster's lab folder), for its PI: the
    folders the demo's scans hold there; until they pick, everything chosen
    on nas-02 (a copy that was copying before the picker came), nothing on
    the archive (1.95.0: a copy set up for Save to NAS...)."""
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
            from nomad.demo_cast import NAS_COPY_TO, NAS_COPY_UNTIL
            until = NAS_COPY_UNTIL.get(nas, "everything")       # how it copies before the PI picks
            before = until == "everything"
            out_roots = []
            for root in roots:
                at = conn.execute("SELECT MAX(scanned_at) FROM storage_tops WHERE server = ? AND path = ?",
                                  (server, root)).fetchone()[0]
                rows = conn.execute("SELECT top, top_owner FROM storage_tops WHERE server = ? AND path = ? "
                                    "AND scanned_at = ? ORDER BY top", (server, root, at)).fetchall() if at else []
                base = (place or "").split(":", 1)[-1].rstrip("/")
                if not rows and base and root.startswith(base + "/"):
                    # a copy of one person's folder (1.96.0): the folders inside it
                    rows = conn.execute("SELECT folder, owner FROM storage_folders WHERE server = ? AND path = ? "
                                        "AND top = ? ORDER BY folder", (server, base, root[len(base) + 1:])).fetchall()
                pick = (choice or {}).get(root)
                entries = []
                from nomad.submit.gate_backup import token_of
                once = (pick or {}).get("once") or {}
                with _demo_lock:
                    aside = {r["entry"] for r in _demo_aside.get((user, nas)) or []
                             if r.get("root") == root and r.get("state") in ("set aside", "emptying")}
                last_night = time.strftime("%Y-%m-%dT00:55:00")
                for top, owner in rows:
                    name = top.rsplit("/", 1)[-1]
                    tid = token_of(name)
                    if tid in aside:
                        continue                  # set aside: no longer listed (1.99.0)
                    yes = before if choice is None else tid in (pick or {}).get("folders", [])
                    # the demo's nightly copy: whole last night for what it copied before the PI picked
                    copied = ({"at": last_night, "ok": True, "unreadable": 0, "running": False}
                              if yes and before else None)
                    entries.append({"id": tid, "name": name, "owner": owner or "", "chosen": yes, "kind": "dir",
                                    **({"once": once[tid]} if yes and tid in once else {}),
                                    **({"copied": copied} if copied else {})})
                entries.append({"id": "@files", "chosen": before if choice is None else bool((pick or {}).get("files"))})
                doc = {"entries": entries, "files": before if choice is None else bool((pick or {}).get("files"))}
                out_roots.append({"root": root, **_folders(doc, _last_copies([nas]), nas)})
            copies.append({"site": server, "nas": nas, "to": NAS_COPY_TO.get(nas, nas), "at": "23:40",
                           "until_chosen": until, "once": True, "set_aside": True, "set_aside_days": 30,
                           "bring_back": until == "everything",
                           "chose": choice is not None, "saved": None, "on": place, "roots": out_roots, "demo": True})
        from nomad.demo_cast import SLOW_WORKSTATION
        # one of the lab's machines doesn't answer just now (1.96.0)
        return {"copies": copies, "problems": [f"{SLOW_WORKSTATION}: didn't answer in time"]}
    except (sqlite3.Error, ValueError):
        return {"copies": []}
    finally:
        conn.close()


# ── the routes ──────────────────────────────────────────────────────────────

def _leaders(groups: list) -> dict:
    """group -> the netids nomad.toml says lead it."""
    from nomad.config.access import access_from
    from nomad.console.app.services.access import _nomad_config
    acc = access_from(_nomad_config(), log=False)
    return {g: sorted(acc.leaders(g)) for g in groups}


async def _leads(caller: dict) -> tuple[dict | None, list]:
    """(the answer to give instead, None when the caller may pick; whose
    copies they pick: [{"lead", "as"}]): a PI their own, a research
    assistant their labs' PIs'."""
    from nomad.console.app.services.access import lab_scope
    if caller.get("role") in ("admin", "operator") and not caller.get("view_as_by"):
        return {"staff": True, "copies": []}, []
    if _read_only(caller):
        return {"read_only": True, "copies": []}, []
    scope = await lab_scope(caller)
    if scope is None:
        return {"staff": True, "copies": []}, []
    me = caller.get("username") or ""
    leads = []
    if any(lab.get("as") == "pi" for lab in scope.get("labs") or []):
        leads.append({"lead": me, "as": "pi"})
    assisted = [lab["group"] for lab in scope.get("labs") or [] if lab.get("as") == "assistant"]
    if assisted:
        for _g, names in (await asyncio.to_thread(_leaders, assisted)).items():
            for n in names:
                if n and n != me and not any(x["lead"] == n for x in leads):
                    leads.append({"lead": n, "as": "assistant"})
    if not leads:
        return {"copies": []}, []
    return None, leads


def _for_assistant(copy: dict, lead: str) -> dict:
    """A copy as a research assistant sees it: the PI's own folders left out."""
    roots = []
    for r in copy.get("roots") or []:
        roots.append({**r, "folders": [f for f in r.get("folders") or [] if f.get("owner") != lead]})
    return {**copy, "roots": roots}


def _merge(theirs: dict, now: dict, lead: str, owners: dict) -> dict:
    """A research assistant's choice merged into the PI's: the PI's own
    folders and each copied folder's top files stay as they are now; the rest
    as the assistant picked. ``now``: {root: {"files", "folders": [ids]}} as
    chosen now; ``owners``: {root: {id: owner}}."""
    out = {}
    for root in set(now) | set(theirs):
        cur = now.get(root) or {"files": False, "folders": []}
        cur_once = set(cur.get("once") or ())
        own_ids = {i for i, o in (owners.get(root) or {}).items() if o == lead}
        pick = theirs.get(root)
        if pick is None:
            out[root] = {"files": bool(cur["files"]), "folders": sorted(set(cur["folders"]))}
            if cur_once:
                out[root]["once"] = sorted(cur_once & set(cur["folders"]))
            continue
        keep = {i for i in cur["folders"] if i in own_ids}
        mine = {i for i in pick["folders"] if i not in own_ids}
        out[root] = {"files": bool(cur["files"]), "folders": sorted(keep | mine)}
        # copied once (1.98.0): the PI's own folders as they are, the rest as the assistant said
        once = (cur_once & keep) | (set(pick.get("once") or ()) & mine)
        if once:
            out[root]["once"] = sorted(once)
    return out


def _gate_sites(user: str | None = None):
    """The gates this hub may ask for USER's copies: its clusters with editing
    on, and the machines with the gate alone that are open to USER (1.96.0:
    not every lab's workstations; with no USER, every one). The gate itself
    says which copies are theirs."""
    from nomad.console.app.api.routes import files as FR
    remote = FR._remote()
    sites, hub = FR._sites(remote, {"username": user, "role": "viewer"} if user else None)
    return remote, sites[:MAX_SITES], hub


# What a machine says when it has nothing of this person's to ask about:
# not a problem to show them (1.96.0).
NOT_THEIRS = ("not something the gate does", "editing files from the Console isn't turned on", "no account ")


@router.get("")
async def nas_copies(caller: dict = Depends(require_user)):
    said, leads = await _leads(caller)
    if said is not None:
        return said
    if _demo():
        copies, problems = [], []
        for who in leads:
            got = await asyncio.to_thread(_demo_copies, who["lead"])
            problems += [p for p in got.get("problems") or [] if p not in problems]
            for c in got.get("copies") or []:
                c = {**c, "lead": who["lead"], "as": who["as"]}
                copies.append(_for_assistant(c, who["lead"]) if who["as"] == "assistant" else c)
        return {"copies": copies, **({"problems": problems} if problems else {})}
    found, problems = [], []
    for who in leads:
        got = await _copies_of(who["lead"])
        problems += got.get("problems") or []
        for c in got.get("copies") or []:
            c = {**c, "lead": who["lead"], "as": who["as"]}
            found.append(_for_assistant(c, who["lead"]) if who["as"] == "assistant" else c)
    return {"copies": found, **({"problems": problems} if problems else {})}


async def _copies_of(user: str) -> dict:
    """The NAS copies USER leads, on every gate this hub asks, with each
    copied folder's folders listed as them."""
    from nomad.console.app.api.routes import files as FR
    try:
        remote, sites, hub = await asyncio.to_thread(_gate_sites, user)
    except Exception as exc:                   # noqa: BLE001 -- an unreadable nomad.toml
        log.warning("nas copies: the hub's machines couldn't be read: %s", type(exc).__name__)
        return {"copies": [], "problems": ["The hub's list of machines couldn't be read."]}
    asked = await asyncio.gather(*(FR._ask(remote, s, hub, user, "nas-copies", TIMEOUT) for s in sites))
    found, problems = [], []
    for site, doc in zip(sites, asked):
        if doc.get("ok"):
            found += [(site, c) for c in doc.get("copies") or [] if isinstance(c, dict)]
        elif not any(w in str(doc.get("error") or "") for w in NOT_THEIRS):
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
        copies.append({"site": site["name"], "nas": c["name"], "to": str(c.get("to") or c["name"]),
                       "at": c.get("at"), "on": c.get("on"), "once": bool(c.get("once")),
                       "set_aside": bool(c.get("set_aside")), "set_aside_days": int(c.get("set_aside_days") or 30),
                       "bring_back": bool(c.get("bring_back")),
                       "until_chosen": c.get("until_chosen"), "chose": chose, "saved": saved, "roots": out_roots,
                       "people": bool(c.get("people"))})
    return {"copies": copies, **({"problems": problems} if problems else {})}


async def _merged(lead: str, site_name: str, nas: str, theirs: dict) -> dict:
    """A research assistant's choice merged into the PI's current one (read
    as the PI, now): refused (502) when the PI's choice can't be read whole,
    so that nothing of theirs is lost."""
    if _demo():
        got = await asyncio.to_thread(_demo_copies, lead)
    else:
        got = await _copies_of(lead)
    copy = next((c for c in got.get("copies") or [] if c.get("site") == site_name and c.get("nas") == nas), None)
    if copy is None:
        raise HTTPException(status_code=404, detail=f"{nas} on {site_name}: not a copy your lab's PI leads.")
    if any(r.get("error") for r in copy.get("roots") or []):
        raise HTTPException(status_code=502, detail="The PI's choice couldn't be read whole: nothing changed.")
    if any(r.get("more") for r in copy.get("roots") or []):
        # A list cut short hides some of the PI's choice: saving would drop it.
        raise HTTPException(status_code=409, detail="The copied folder holds too many entries to list whole here, "
                                                    "so the PI's choice can't be changed safely from this page: "
                                                    "nothing changed.")
    now, owners = {}, {}
    for r in copy.get("roots") or []:
        now[r["root"]] = {"files": bool(r.get("files")),
                          "folders": [f["id"] for f in r.get("folders") or [] if f.get("chosen")],
                          "once": [f["id"] for f in r.get("folders") or [] if f.get("chosen") and f.get("once")]}
        owners[r["root"]] = {f["id"]: f.get("owner") or "" for f in r.get("folders") or []}
    unknown = set(theirs) - set(now)
    if unknown:
        raise HTTPException(status_code=422, detail=f"{sorted(unknown)[0]}: not a folder this copy takes.")
    return _merge(theirs, now, lead, owners)


@router.post("/choose")
async def nas_choose(body: dict = Body(...), caller: dict = Depends(require_user)):
    said, leads = await _leads(caller)
    if said is not None:
        raise HTTPException(status_code=403,
                            detail="Only a lab's PI, or its research assistants, pick what its NAS copies.")
    site_name, nas, roots = body.get("site"), body.get("nas"), body.get("roots")
    if not isinstance(site_name, str) or not isinstance(nas, str) or not isinstance(roots, dict):
        raise HTTPException(status_code=422, detail="{site, nas, roots: {FOLDER: {files, folders: [ids]}}, lead}")
    me = caller.get("username") or ""
    lead = body.get("lead") or me
    who = next((x for x in leads if x["lead"] == lead), None)
    if who is None:
        raise HTTPException(status_code=403, detail="Not a copy you pick for: your own, or your labs' PIs'.")
    from nomad.storage import nas_backups
    try:
        clean = nas_backups.clean_choice({"roots": roots})
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    from nomad.console.app.api.routes import files as FR
    if who["as"] == "assistant":
        clean = await _merged(lead, site_name, nas, clean)
    count = sum(len(p["folders"]) + (1 if p["files"] else 0) for p in clean.values())
    once_n = sum(len(p.get("once") or ()) for p in clean.values())
    if _demo():
        with _demo_lock:
            before = _demo_choice.get((lead, nas)) or {}
            now_at = time.strftime("%Y-%m-%dT%H:%M:%S")
            for root, pick in clean.items():
                if pick.get("once"):
                    had = (before.get(root) or {}).get("once") or {}
                    pick["once"] = {i: had.get(i) or now_at for i in pick["once"]}
            _demo_choice[(lead, nas)] = clean
        return {"ok": True, "saved": time.strftime("%Y-%m-%dT%H:%M:%S"), "demo": True, "chosen": count}
    remote, sites, hub = await asyncio.to_thread(_gate_sites, lead)
    site = remote.site_named(sites, site_name)
    if site is None:
        raise HTTPException(status_code=404, detail=f"{site_name}: not a machine this hub asks.")
    text = json.dumps({"roots": clean}, sort_keys=True)
    user = lead

    def go():
        try:
            return remote.call(site, "nas-choose", user, hub, timeout=TIMEOUT, body=text, nas=nas)
        except Exception as exc:               # noqa: BLE001
            return {"ok": False, "error": f"the request could not be made ({type(exc).__name__})"}
    doc = await asyncio.to_thread(go)
    await FR._audit(me, "nas_copy_choose", f"{site_name}:{nas}",
                    {"chosen": count, "ok": bool(doc.get("ok")), "folders": len(clean), "once": once_n,
                     **({"for": lead} if lead != me else {})}, must=False)
    if not doc.get("ok"):
        raise HTTPException(status_code=502, detail=str(doc.get("error") or "the gate didn't take it")[:300])
    return {"ok": True, "saved": doc.get("saved"), "chosen": count}


# ── Set aside (1.99.0) ──────────────────────────────────────────────────────

SET_ASIDE_OPS = {"set-aside": "set_aside", "put-back": "set_aside_put_back", "empty-now": "set_aside_empty"}


def _aside_letter(rec: dict, site: str, op: str, lead: str, me: str, as_: str) -> tuple[str, str]:
    """The email to the folder's owner: what was done to their folder, by whom, and what it means."""
    who = (f"{lead}, your lab's PI," if me == lead else f"{me}, your lab's research assistant (for {lead}),")
    where = f"{site}:{rec.get('root')}"
    name, nas = rec.get("name"), rec.get("nas") or "the lab's NAS"
    day = str(rec.get("empty_after") or "")[:10]
    if op == "set-aside":
        subject = f"Your folder {name} on {site} was set aside"
        text = (f"{who} set aside your folder {name} in {where}.\n\n"
                f"It had been copied whole to the lab's NAS, {nas}, on {str(rec.get('copied_at') or '')[:10]}, "
                "and nothing in it had changed since.\n\n"
                f"Set aside means renamed, in the same place, to a hidden name ({rec.get('as')}). Nothing was "
                f"removed. It can be put back as it was until {day}: ask your PI, or research computing.\n"
                f"After {day} it is emptied on {site} for good. The copy on {nas} stays as it is.\n")
    elif op == "put-back":
        subject = f"Your folder {name} on {site} is back"
        text = f"{who} put your folder {name} back in {where}, as it was. Nothing in it changed.\n"
    else:
        subject = f"Your folder {name} on {site} is being emptied"
        text = (f"{who} asked that your folder {name}, set aside in {where}, be emptied now rather than on {day}. "
                f"It is being removed from {site}. The copy on {nas} stays as it is.\n")
    return subject, text + "\n-- NØMAÐ, for research computing\n"


def _tell_owner(rec: dict, site: str, op: str, lead: str, me: str, as_: str) -> str:
    owner = str(rec.get("owner") or "")
    if not owner or owner.isdigit():
        return "not sent: no account to write to"
    try:
        from nomad.console.app.api.routes.lab_accounts import _context
        A, _D, config, cs, s, conn, _path = _context()
        if conn is not None:
            conn.close()
        subject, text = _aside_letter(rec, site, op, lead, me, as_)
        return A._send_to(config, cs, s, owner, subject, text)
    except Exception as exc:                   # noqa: BLE001 -- the folder was set aside all the same
        log.warning("set aside: the email to the folder's owner: %s", type(exc).__name__)
        return f"not sent ({type(exc).__name__})"


async def _led(user: str) -> tuple[list, list, object, object]:
    """([(site, copy)] USER leads that set aside, problems, remote, hub)."""
    from nomad.console.app.api.routes import files as FR
    remote, sites, hub = await asyncio.to_thread(_gate_sites, user)
    asked = await asyncio.gather(*(FR._ask(remote, s, hub, user, "nas-copies", TIMEOUT) for s in sites))
    found, problems = [], []
    for site, doc in zip(sites, asked):
        if doc.get("ok"):
            found += [(site, c) for c in doc.get("copies") or [] if isinstance(c, dict) and c.get("set_aside")]
        elif not any(w in str(doc.get("error") or "") for w in NOT_THEIRS):
            problems.append(f"{site['name']}: {str(doc.get('error') or 'no answer')[:200]}")
    return found, problems, remote, hub


def _demo_records(lead: str, now: float | None = None) -> list:
    """The demo's folders set aside, those whose days are up taken as emptied."""
    now = now or time.time()
    out = []
    with _demo_lock:
        for (who, nas), recs in _demo_aside.items():
            if who != lead:
                continue
            for r in recs:
                if r.get("state") == "set aside" and time.mktime(time.strptime(r["empty_after"],
                                                                               "%Y-%m-%dT%H:%M:%S")) <= now:
                    r.update(state="emptied", done_at=time.strftime("%Y-%m-%dT%H:%M:%S"))
                out.append({**r, "nas_copy": nas})
    return out


@router.get("/set-aside")
async def set_aside_list(caller: dict = Depends(require_user)):
    said, leads = await _leads(caller)
    if said is not None:
        return {**said, "set_aside": []}
    out, problems = [], []
    for who in leads:
        if _demo():
            recs = [{**r, "site": r.get("site"), "lead": who["lead"], "as_caller": who["as"]}
                    for r in await asyncio.to_thread(_demo_records, who["lead"])]
        else:
            from nomad.console.app.api.routes import files as FR
            try:
                found, probs, remote, hub = await _led(who["lead"])
            except Exception as exc:           # noqa: BLE001
                problems.append(f"the hub's list of machines couldn't be read ({type(exc).__name__})")
                continue
            problems += probs
            docs = await asyncio.gather(*(FR._ask(remote, s, hub, who["lead"], "set-asides", TIMEOUT, nas=c["name"])
                                          for s, c in found))
            recs = []
            for (site, c), doc in zip(found, docs):
                if not doc.get("ok"):
                    problems.append(f"{site['name']}: {str(doc.get('error') or 'no answer')[:200]}")
                    continue
                recs += [{**r, "site": site["name"], "nas_copy": c["name"], "days": doc.get("days"),
                          "lead": who["lead"], "as_caller": who["as"]}
                         for r in doc.get("set_aside") or [] if isinstance(r, dict)]
        if who["as"] == "assistant":
            recs = [r for r in recs if r.get("owner") != who["lead"]]       # a PI's own work stays theirs
        out += recs
    out.sort(key=lambda r: (r.get("state") != "set aside", str(r.get("empty_after") or ""), str(r.get("name"))))
    return {"set_aside": out, **({"problems": problems} if problems else {})}


async def _aside_request(op: str, body: dict, caller: dict) -> dict:
    said, leads = await _leads(caller)
    if said is not None:
        raise HTTPException(status_code=403, detail="Only a lab's PI, or its research assistants, set aside its folders.")
    site_name, nas, root, entry = body.get("site"), body.get("nas"), body.get("root"), body.get("entry")
    if not all(isinstance(x, str) and x for x in (site_name, nas, root, entry)):
        raise HTTPException(status_code=422, detail="{site, nas, lead, root, entry}")
    me = caller.get("username") or ""
    lead = body.get("lead") or me
    who = next((x for x in leads if x["lead"] == lead), None)
    if who is None:
        raise HTTPException(status_code=403, detail="Not a copy you pick for: your own, or your labs' PIs'.")
    from nomad.console.app.api.routes import files as FR
    if _demo():
        return await asyncio.to_thread(_demo_aside_do, op, lead, who["as"], site_name, nas, root, entry, body)
    remote, sites, hub = await asyncio.to_thread(_gate_sites, lead)
    site = remote.site_named(sites, site_name)
    if site is None:
        raise HTTPException(status_code=404, detail=f"{site_name}: not a machine this hub asks.")
    if who["as"] == "assistant" or op == "empty-now":
        # whose it is, and (to empty) its name typed back: from the gate's own list
        doc = await FR._ask(remote, site, hub, lead, "set-asides", TIMEOUT, nas=nas)
        rec = next((r for r in doc.get("set_aside") or [] if isinstance(r, dict) and r.get("root") == root
                    and r.get("entry") == entry and r.get("state") == "set aside"), None)
        if op != "set-aside" and rec is None:
            raise HTTPException(status_code=404, detail="No folder set aside there by that id.")
        if op == "set-aside" and who["as"] == "assistant":
            folders = await FR._ask(remote, site, hub, lead, "nas-folders", TIMEOUT, nas=nas, root=root)
            e = next((x for x in folders.get("entries") or [] if isinstance(x, dict) and x.get("id") == entry), None)
            if e is not None and e.get("owner") == lead:
                raise HTTPException(status_code=403, detail="The PI's own folders are theirs to set aside.")
        elif rec is not None and who["as"] == "assistant" and rec.get("owner") == lead:
            raise HTTPException(status_code=403, detail="The PI's own folders are theirs.")
        if op == "empty-now" and str(body.get("confirm") or "") != str(rec.get("name")):
            raise HTTPException(status_code=422, detail="Type the folder's name to empty it now.")
    doc = await FR._ask(remote, site, hub, lead, op, SET_ASIDE_TIMEOUT if op == "set-aside" else TIMEOUT,
                        nas=nas, root=root, entry=entry)
    await FR._audit(me, SET_ASIDE_OPS[op], f"{site_name}:{nas}:{root}",
                    {"entry": entry, "ok": bool(doc.get("ok")), **({"for": lead} if lead != me else {}),
                     **({"error": str(doc.get("error"))[:200]} if not doc.get("ok") else {})}, must=False)
    if not doc.get("ok"):
        raise HTTPException(status_code=409, detail=str(doc.get("error") or "the gate didn't do it")[:400])
    rec = doc.get("record") or {}
    told = await asyncio.to_thread(_tell_owner, rec, site_name, op, lead, me, who["as"])
    return {"ok": True, "record": {**rec, "site": site_name, "nas_copy": nas}, "email": told}


def _demo_aside_do(op, lead, as_, site, nas, root, entry, body) -> dict:
    """The demo's Set aside: on a folder its made-up copy had copied whole last night."""
    if op == "set-aside":
        got = _demo_copies(lead)
        copy = next((c for c in got.get("copies") or [] if c.get("site") == site and c.get("nas") == nas), None)
        r = next((r for r in (copy or {}).get("roots") or [] if r.get("root") == root), None)
        f = next((f for f in (r or {}).get("folders") or [] if f.get("id") == entry), None)
        if f is None:
            raise HTTPException(status_code=404, detail="No such folder there now.")
        if as_ == "assistant" and f.get("owner") == lead:
            raise HTTPException(status_code=403, detail="The PI's own folders are theirs to set aside.")
        if not (f.get("chosen") and (f.get("copied") or {}).get("ok")):
            raise HTTPException(status_code=409, detail=f"{f['name']}'s copy on {copy.get('to')} isn't whole yet: "
                                                        "nothing of it to keep (in the demo, nas-02's folders are).")
        t = time.time()
        rec = {"root": root, "entry": entry, "name": f["name"], "as": f".nomad-set-aside.{time.strftime('%Y%m%dT%H%M%S')}"
               f".{f['name']}", "owner": f.get("owner"), "by": f.get("owner") or lead, "lead": lead,
               "at": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t)),
               "empty_after": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t + 30 * 86400)),
               "state": "set aside", "copied_at": f["copied"]["at"], "nas": copy.get("to"), "site": site}
        with _demo_lock:
            _demo_aside.setdefault((lead, nas), []).append(rec)
        return {"ok": True, "record": {**rec, "nas_copy": nas}, "email": "demo", "demo": True}
    with _demo_lock:
        rec = next((r for r in _demo_aside.get((lead, nas)) or [] if r.get("root") == root
                    and r.get("entry") == entry and r.get("state") == "set aside"), None)
        if rec is None:
            raise HTTPException(status_code=404, detail="No folder set aside there by that id.")
        if as_ == "assistant" and rec.get("owner") == lead:
            raise HTTPException(status_code=403, detail="The PI's own folders are theirs.")
        if op == "empty-now" and str(body.get("confirm") or "") != str(rec.get("name")):
            raise HTTPException(status_code=422, detail="Type the folder's name to empty it now.")
        rec.update(state="put back" if op == "put-back" else "emptied", done_at=time.strftime("%Y-%m-%dT%H:%M:%S"))
        return {"ok": True, "record": {**rec, "nas_copy": nas}, "email": "demo", "demo": True}


@router.post("/set-aside")
async def set_aside(body: dict = Body(...), caller: dict = Depends(require_user)):
    return await _aside_request("set-aside", body, caller)


@router.post("/set-aside/put-back")
async def set_aside_put_back(body: dict = Body(...), caller: dict = Depends(require_user)):
    return await _aside_request("put-back", body, caller)


@router.post("/set-aside/empty")
async def set_aside_empty(body: dict = Body(...), caller: dict = Depends(require_user)):
    return await _aside_request("empty-now", body, caller)


# ── Bring it back (1.100.0) ─────────────────────────────────────────────────
#
#   GET  /api/storage/lab/nas-copies/bring-back          what each NAS holds (its reports), its snapshots, and those asked
#   POST /api/storage/lab/nas-copies/bring-back          {site, nas, lead, root, entry, snapshot: "" (the newest) or a name}
#   POST /api/storage/lab/nas-copies/bring-back/cancel   {site, nas, lead, id}
#
# Where the copy's table says bring_back = true, a folder the NAS holds comes
# back to the cluster when the NAS next looks (every 10 minutes), into a new
# folder beside where it was (NAME.brought-back.WHEN), written as its owner:
# nothing there is written over. For the PI and the lab's research assistants
# (not on the PI's own folders). The folder's owner is emailed.

_demo_bring: dict = {}                   # (username, nas) -> [records asked] (1.100.0)
BRING_SOON = 20                          # the demo's NAS "looks" this many seconds after it is asked


def _demo_snapshots(now: float | None = None) -> list:
    """The demo NAS's snapshots: daily at 03:00 for a week, then weekly on Sundays at 03:30 for two months."""
    now = now or time.time()
    out = []
    for d in range(1, 8):
        t = time.localtime(now - d * 86400)
        out.append(time.strftime("auto-%Y-%m-%d_03-00", t))
    for w in range(1, 9):
        t = now - 7 * 86400 - w * 7 * 86400
        lt = time.localtime(t)
        t -= ((lt.tm_wday + 1) % 7) * 86400                   # back to that week's Sunday
        out.append(time.strftime("auto-%Y-%m-%d_03-30", time.localtime(t)))
    return [{"name": n, "at": f"{n[5:15]}T{n[16:18]}:{n[19:21]}:00"} for n in out]


def _demo_held(lead: str, copy: dict) -> list:
    """What the demo's NAS holds of each folder it copies: every folder (it
    copied them all before the PI picked; those no longer picked since keep
    their copy of then), and those set aside since: the NAS keeps what it
    copied."""
    roots = []
    with _demo_lock:
        aside = [r for r in _demo_aside.get((lead, copy.get("nas"))) or []]
    before = time.strftime("%Y-%m-%dT00:55:00", time.localtime(time.time() - 8 * 86400))
    for r in copy.get("roots") or []:
        folders = {f["id"]: {"id": f["id"], "name": f["name"], "owner": f.get("owner") or "",
                             "copied_at": (f.get("copied") or {}).get("at") or before, "ok": True, "unreadable": 0}
                   for f in r.get("folders") or []}
        for a in aside:
            if a.get("root") == r["root"] and a.get("entry") not in folders:
                folders[a["entry"]] = {"id": a["entry"], "name": a["name"], "owner": a.get("owner") or "",
                                       "copied_at": a.get("copied_at"), "ok": True, "unreadable": 0}
        roots.append({"root": r["root"], "folders": sorted(folders.values(), key=lambda f: f["name"]),
                      "snapshots": _demo_snapshots() if folders else []})
    return roots


def _demo_bring_records(lead: str, now: float | None = None) -> list:
    """The demo's asked ones; its made-up NAS takes each BRING_SOON seconds after it was asked."""
    now = now or time.time()
    out = []
    with _demo_lock:
        for (who, nas), recs in _demo_bring.items():
            if who != lead:
                continue
            for r in recs:
                if r.get("state") == "asked" and now - r["_t"] >= BRING_SOON:
                    r.update(state="brought back", started=r["at"], done_at=time.strftime("%Y-%m-%dT%H:%M:%S"),
                             rc=0, files=412, sent=412, bytes=3_870_000_000, seconds=14)
                out.append({k: v for k, v in r.items() if not k.startswith("_")} | {"nas_copy": nas})
    return out


def _bring_letter(rec: dict, site: str, lead: str, me: str) -> tuple[str, str]:
    """The email to the folder's owner: which copy of it comes back, where, and that nothing is written over."""
    who = (f"{lead}, your lab's PI," if me == lead else f"{me}, your lab's research assistant (for {lead}),")
    nas = rec.get("nas") or "the lab's NAS"
    which = (f"its copy in {nas}'s snapshot of {str(rec.get('snapshot_at') or rec.get('snapshot'))[:16].replace('T', ' ')}"
             if rec.get("snapshot") else f"its newest copy on {nas} (from {str(rec.get('copied_at') or '')[:10]})")
    subject = f"Your folder {rec.get('name')} is being brought back on {site}"
    text = (f"{who} asked that your folder {rec.get('name')} be brought back from {nas}: {which}.\n\n"
            f"It comes into a new folder, {site}:{rec.get('root')}/{rec.get('into')}, within about 10 minutes "
            "(longer for a big folder), as yours. Nothing there is written over: if a folder of that name is "
            "there already, it isn't brought back.\n"
            "\n-- NØMAÐ, for research computing\n")
    return subject, text


def _tell_owner_back(rec: dict, site: str, lead: str, me: str) -> str:
    owner = str(rec.get("owner") or "")
    if not owner or owner.isdigit():
        return "not sent: no account to write to"
    try:
        from nomad.console.app.api.routes.lab_accounts import _context
        A, _D, config, cs, s, conn, _path = _context()
        if conn is not None:
            conn.close()
        subject, text = _bring_letter(rec, site, lead, me)
        return A._send_to(config, cs, s, owner, subject, text)
    except Exception as exc:                   # noqa: BLE001 -- it was asked all the same
        log.warning("bring back: the email to the folder's owner: %s", type(exc).__name__)
        return f"not sent ({type(exc).__name__})"


async def _led_with(user: str, key: str) -> tuple[list, list, object, object]:
    """([(site, copy)] USER leads whose gate does KEY, problems, remote, hub)."""
    from nomad.console.app.api.routes import files as FR
    remote, sites, hub = await asyncio.to_thread(_gate_sites, user)
    asked = await asyncio.gather(*(FR._ask(remote, s, hub, user, "nas-copies", TIMEOUT) for s in sites))
    found, problems = [], []
    for site, doc in zip(sites, asked):
        if doc.get("ok"):
            found += [(site, c) for c in doc.get("copies") or [] if isinstance(c, dict) and c.get(key)]
        elif not any(w in str(doc.get("error") or "") for w in NOT_THEIRS):
            problems.append(f"{site['name']}: {str(doc.get('error') or 'no answer')[:200]}")
    return found, problems, remote, hub


def _not_pis(rows: list, lead: str) -> list:
    return [r for r in rows if r.get("owner") != lead]


@router.get("/bring-back")
async def bring_back_list(caller: dict = Depends(require_user)):
    said, leads = await _leads(caller)
    if said is not None:
        return {**said, "asked": []}
    copies, asked, problems = [], [], []
    for who in leads:
        lead, as_ = who["lead"], who["as"]
        if _demo():
            got = await asyncio.to_thread(_demo_copies, lead)
            for c in got.get("copies") or []:
                if not c.get("bring_back"):
                    continue
                roots = await asyncio.to_thread(_demo_held, lead, c)
                copies.append({"site": c["site"], "nas_copy": c["nas"], "nas": c.get("to") or c["nas"], "lead": lead,
                               "as_caller": as_, "roots": roots})
            recs = await asyncio.to_thread(_demo_bring_records, lead)
        else:
            from nomad.console.app.api.routes import files as FR
            try:
                found, probs, remote, hub = await _led_with(lead, "bring_back")
            except Exception as exc:           # noqa: BLE001
                problems.append(f"the hub's list of machines couldn't be read ({type(exc).__name__})")
                continue
            problems += probs
            recs = []
            for site, c in found:
                roots = []
                for root in c.get("roots") or []:
                    doc = await FR._ask(remote, site, hub, lead, "nas-held", TIMEOUT, nas=c["name"], root=root)
                    if doc.get("ok"):
                        roots.append({"root": root, "folders": [f for f in doc.get("folders") or [] if isinstance(f, dict)],
                                      "snapshots": [s for s in doc.get("snapshots") or [] if isinstance(s, dict)]})
                    else:
                        problems.append(f"{site['name']}: {str(doc.get('error') or 'no answer')[:200]}")
                copies.append({"site": site["name"], "nas_copy": c["name"], "nas": c.get("to") or c["name"], "lead": lead,
                               "as_caller": as_, "roots": roots})
                doc = await FR._ask(remote, site, hub, lead, "bring-backs", TIMEOUT, nas=c["name"])
                if doc.get("ok"):
                    recs += [{**r, "site": site["name"], "nas_copy": c["name"]}
                             for r in doc.get("brought_back") or [] if isinstance(r, dict)]
                else:
                    problems.append(f"{site['name']}: {str(doc.get('error') or 'no answer')[:200]}")
        recs = [{**r, "lead": lead, "as_caller": as_} for r in recs]
        if as_ == "assistant":
            recs = _not_pis(recs, lead)
            for c in copies:
                if c["lead"] == lead:
                    c["roots"] = [{**r, "folders": _not_pis(r["folders"], lead)} for r in c["roots"]]
        asked += recs
    for r in asked:
        r.pop("into_hex", None)
    asked.sort(key=lambda r: (r.get("state") not in ("asked", "bringing"), str(r.get("at") or "")), reverse=False)
    return {"copies": copies, "asked": asked, **({"problems": problems} if problems else {})}


async def _bring_request(op: str, body: dict, caller: dict) -> dict:
    said, leads = await _leads(caller)
    if said is not None:
        raise HTTPException(status_code=403, detail="Only a lab's PI, or its research assistants, bring its folders back.")
    site_name, nas, lead = body.get("site"), body.get("nas"), body.get("lead") or caller.get("username") or ""
    me = caller.get("username") or ""
    who = next((x for x in leads if x["lead"] == lead), None)
    if who is None:
        raise HTTPException(status_code=403, detail="Not a copy you pick for: your own, or your labs' PIs'.")
    if not (isinstance(site_name, str) and site_name and isinstance(nas, str) and nas):
        raise HTTPException(status_code=422, detail="{site, nas, lead, ...}")
    if op == "bring-back":
        root, entry, snap = body.get("root"), body.get("entry"), body.get("snapshot") or ""
        if not (isinstance(root, str) and root and isinstance(entry, str) and entry and isinstance(snap, str)):
            raise HTTPException(status_code=422, detail="{site, nas, lead, root, entry, snapshot}")
    else:
        rid = body.get("id")
        if not (isinstance(rid, str) and rid):
            raise HTTPException(status_code=422, detail="{site, nas, lead, id}")
    if _demo():
        return await asyncio.to_thread(_demo_bring_do, op, lead, who["as"], me, site_name, nas, body)
    from nomad.console.app.api.routes import files as FR
    remote, sites, hub = await asyncio.to_thread(_gate_sites, lead)
    site = remote.site_named(sites, site_name)
    if site is None:
        raise HTTPException(status_code=404, detail=f"{site_name}: not a machine this hub asks.")
    if op == "bring-back":
        held_ = await FR._ask(remote, site, hub, lead, "nas-held", TIMEOUT, nas=nas, root=root)
        f = next((x for x in held_.get("folders") or [] if isinstance(x, dict) and x.get("id") == entry), None)
        if who["as"] == "assistant" and f is not None and f.get("owner") == lead:
            raise HTTPException(status_code=403, detail="The PI's own folders are theirs to bring back.")
        doc = await FR._ask(remote, site, hub, lead, "bring-back", TIMEOUT, nas=nas, root=root, entry=entry,
                            snapshot=snap or None, by=me if me != lead else None)
        action, target = "bring_back", f"{site_name}:{nas}:{root}"
        details = {"entry": entry, **({"snapshot": snap} if snap else {})}
    else:
        if who["as"] == "assistant":
            lst = await FR._ask(remote, site, hub, lead, "bring-backs", TIMEOUT, nas=nas)
            r = next((x for x in lst.get("brought_back") or [] if isinstance(x, dict) and x.get("id") == rid), None)
            if r is not None and r.get("owner") == lead:
                raise HTTPException(status_code=403, detail="The PI's own folders are theirs.")
        doc = await FR._ask(remote, site, hub, lead, "bring-back-cancel", TIMEOUT, nas=nas, id=rid)
        action, target, details = "bring_back_cancel", f"{site_name}:{nas}", {"id": rid}
    await FR._audit(me, action, target, {**details, "ok": bool(doc.get("ok")), **({"for": lead} if lead != me else {}),
                                         **({"error": str(doc.get("error"))[:200]} if not doc.get("ok") else {})},
                    must=False)
    if not doc.get("ok"):
        raise HTTPException(status_code=409, detail=str(doc.get("error") or "the gate didn't do it")[:400])
    rec = {k: v for k, v in (doc.get("record") or {}).items() if k != "into_hex"}
    told = await asyncio.to_thread(_tell_owner_back, rec, site_name, lead, me) if op == "bring-back" else None
    return {"ok": True, "record": {**rec, "site": site_name, "nas_copy": nas}, **({"email": told} if told else {})}


def _demo_bring_do(op, lead, as_, me, site, nas, body) -> dict:
    """The demo's Bring it back: a folder its made-up NAS holds, asked back; its NAS takes it soon after."""
    if op == "bring-back-cancel":
        with _demo_lock:
            rec = next((r for r in _demo_bring.get((lead, nas)) or [] if r.get("id") == body.get("id")), None)
            if rec is None:
                raise HTTPException(status_code=404, detail="No request by that id.")
            if as_ == "assistant" and rec.get("owner") == lead:
                raise HTTPException(status_code=403, detail="The PI's own folders are theirs.")
            if rec.get("state") != "asked":
                raise HTTPException(status_code=409, detail=f"It is {rec.get('state')} already: only one still "
                                                            "waiting can be called off.")
            rec.update(state="called off", done_at=time.strftime("%Y-%m-%dT%H:%M:%S"))
            return {"ok": True, "record": {k: v for k, v in rec.items() if not k.startswith("_")} | {"nas_copy": nas},
                    "demo": True}
    got = _demo_copies(lead)
    copy = next((c for c in got.get("copies") or [] if c.get("site") == site and c.get("nas") == nas), None)
    if copy is None or not copy.get("bring_back"):
        raise HTTPException(status_code=409, detail="Bringing folders back isn't turned on for that copy.")
    root, entry, snap = body.get("root"), body.get("entry"), body.get("snapshot") or ""
    r = next((x for x in _demo_held(lead, copy) if x["root"] == root), None)
    f = next((x for x in (r or {}).get("folders") or [] if x["id"] == entry), None)
    if f is None:
        raise HTTPException(status_code=409, detail=f"No night's report says {copy.get('to')} holds a copy of that "
                                                    "folder (in the demo, nas-02's are).")
    if as_ == "assistant" and f.get("owner") == lead:
        raise HTTPException(status_code=403, detail="The PI's own folders are theirs to bring back.")
    s = next((x for x in r["snapshots"] if x["name"] == snap), None) if snap else None
    if snap and s is None:
        raise HTTPException(status_code=409, detail=f"{snap}: not a snapshot the NAS lists.")
    t = time.time()
    with _demo_lock:
        recs = _demo_bring.setdefault((lead, nas), [])
        same = next((x for x in recs if x.get("entry") == entry and x.get("state") in ("asked", "bringing")), None)
        if same is not None:
            raise HTTPException(status_code=409, detail=f"{f['name']} is asked for already ({same['state']}, "
                                                        f"into {same['into']}).")
        rec = {"id": "@" + format(int(t * 1000) % (1 << 96), "024x"), "root": root, "entry": entry, "name": f["name"],
               "owner": f.get("owner") or "", "as": f.get("owner") or lead, "lead": lead, "by": me,
               "at": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t)), "snapshot": snap,
               "snapshot_at": (s or {}).get("at"), "copied_at": f.get("copied_at"),
               "into": f"{f['name']}.brought-back.{time.strftime('%Y%m%d-%H%M', time.localtime(t))}",
               "state": "asked", "nas": copy.get("to") or nas, "site": site, "_t": t}
        recs.append(rec)
    return {"ok": True, "record": {k: v for k, v in rec.items() if not k.startswith("_")} | {"nas_copy": nas},
            "email": "demo", "demo": True}


@router.post("/bring-back")
async def bring_back(body: dict = Body(...), caller: dict = Depends(require_user)):
    return await _bring_request("bring-back", body, caller)


@router.post("/bring-back/cancel")
async def bring_back_cancel(body: dict = Body(...), caller: dict = Depends(require_user)):
    return await _bring_request("bring-back-cancel", body, caller)
