# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""The menu's signs (nomad 1.82.0): beside a menu item, a few words when
something there waits for the person or is going on, and nothing otherwise.

Only counts, and only the caller's own, by what they are:

    everyone   jobs      their jobs running and waiting now (Home)
               storage   a backup of their folders late or with a problem (My storage)
               accounts  their account asks still open (My accounts)
               help      their requests answered in the last HELP_DAYS (Ask)
    a PI       approve   their labs' members' own asks waiting for them (Members)
    staff      alerts    critical alerts now (Alerts and trends)
               watch     policy-watch findings seen in the latest sweep (Policy watch)
               licenses  licences ending soon (Licenses)
               help      requests waiting for research computing (Ask), instead of theirs

No name is in the answer, and nothing names anyone: what each count is of is
the caller's to see on the page the sign is on. A sign that can't be worked
out (an older nomad, a busy database) is left out, never an error: the menu
must not go down with a page. Each person's are kept PERSON_TTL seconds;
staff's own, the same for every member of staff, STAFF_TTL.
"""
from __future__ import annotations

import inspect
import logging
import os
import sqlite3
import threading
import time
from datetime import datetime

from starlette.concurrency import run_in_threadpool

log = logging.getLogger(__name__)

STAFF_ROLES = ("admin", "operator")
PERSON_TTL = 30
STAFF_TTL = 60
HELP_DAYS = 7
KEEP = 2000

_lock = threading.Lock()
_kept: dict = {}            # key -> (monotonic time, signs)


def _get(key, ttl):
    with _lock:
        hit = _kept.get(key)
        return hit[1] if hit and time.monotonic() - hit[0] < ttl else None


def _put(key, value):
    with _lock:
        _kept[key] = (time.monotonic(), value)
        if len(_kept) > KEEP:
            for k, _ in sorted(_kept.items(), key=lambda kv: kv[1][0])[:len(_kept) - KEEP]:
                _kept.pop(k, None)


def forget() -> None:
    """Drop what is kept (tests; a change the menu should show at once)."""
    with _lock:
        _kept.clear()


def staff(caller: dict) -> bool:
    return caller.get("role") in STAFF_ROLES and not caller.get("view_as_by")


# ── Each sign: a dict of counts, or None ──

async def jobs(me: str) -> dict | None:
    from nomad.console.app.api.routes.home import jobs_now_of
    from nomad.console.app.services.database import get_combined_db_path
    got = await jobs_now_of(get_combined_db_path(), [me], datetime.now(), 0)
    c = got.get("now_counts") or {}
    return {"running": c.get("running", 0), "waiting": c.get("waiting", 0)} if any(c.values()) else None


def storage(me: str) -> dict | None:
    from nomad.console.app.services import storage_use as svc
    from nomad.console.app.services.database import get_combined_db_path
    if not svc.available():
        return None
    mine = svc.backup_latest(get_combined_db_path(), [me]).get(me) or []
    late = sum(1 for b in mine if b.get("late"))
    wrong = sum(1 for b in mine if not b.get("late") and not b.get("unread") and b.get("ok") is False)
    return {"late": late, "problems": wrong} if late or wrong else None


def accounts(me: str) -> dict | None:
    from nomad.console.app.api.routes.lab_accounts import brief_for
    n = brief_for(me).get("open", 0)
    return {"open": n} if n else None


def approve(me: str) -> dict | None:
    from nomad.console.app.api.routes.lab_accounts import waiting_for_pi
    n = waiting_for_pi(me)
    return {"waiting": n} if n else None


def help_counts(me: str | None) -> dict | None:
    """``me``'s requests answered lately; or (None) those waiting for research computing."""
    from nomad.console.app.api.routes.help import _close, _setup
    H, _config, _s, path = _setup()
    if not hasattr(H, "waiting_counts"):
        return None
    rec = H.open_records(path, False)
    if rec is None:
        return None
    try:
        got = H.waiting_counts(rec, by=me, days=HELP_DAYS)
    finally:
        _close(rec)
    if me is None:
        return {"waiting": got["open"]} if got["open"] else None
    return {"answered": got["answered"]} if got["answered"] else None


async def alerts() -> dict | None:
    from nomad.console.app.api.routes.alerts import _cached
    built = await _cached()
    n = sum(1 for a in built.get("alerts") or [] if a.get("severity") == "critical")
    return {"critical": n} if n else None


async def watch() -> dict | None:
    from nomad.console.app.api.routes.watch import policy_watch
    got = await policy_watch(days=7, all=False)
    n = sum(1 for f in got.get("findings") or [] if f.get("now") and f.get("severity") in ("critical", "warning"))
    return {"now": n} if n else None


def licenses() -> dict | None:
    try:
        from nomad import licenses as L
    except ImportError:
        return None
    if not hasattr(L, "listing") or not hasattr(L, "counts"):
        return None
    from nomad.console.app.services.database import get_combined_db_path
    db = get_combined_db_path()
    if not os.path.exists(str(db)):
        return None
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=10)
    try:
        n = L.counts(L.listing(conn)).get("soon", 0)
    finally:
        conn.close()
    return {"soon": n} if n else None


async def _try(name: str, work, *args):
    """A sign's counts, or None when it can't be worked out now."""
    try:
        if inspect.iscoroutinefunction(work):
            return await work(*args)
        return await run_in_threadpool(work, *args)
    except Exception as exc:               # noqa: BLE001 -- the menu never goes down with a page
        log.debug("sign %s: %s", name, exc)
        return None


async def _staff_signs() -> dict:
    got = _get(("staff",), STAFF_TTL)
    if got is not None:
        return got
    out = {"alerts": await _try("alerts", alerts), "watch": await _try("watch", watch),
           "licenses": await _try("licenses", licenses), "help": await _try("help", help_counts, None)}
    out = {k: v for k, v in out.items() if v}
    _put(("staff",), out)
    return out


async def signs_for(caller: dict) -> dict:
    """{sign: counts} for the caller, only those with something to say."""
    me = (caller.get("username") or "").strip()
    if not me:
        return {}
    is_staff = staff(caller)
    key = ("person", me.lower(), caller.get("role"), bool(caller.get("view_as_by")))
    got = _get(key, PERSON_TTL)
    if got is None:
        got = {"jobs": await _try("jobs", jobs, me), "storage": await _try("storage", storage, me),
               "accounts": await _try("accounts", accounts, me.lower()),
               "approve": await _try("approve", approve, me.lower())}
        if not is_staff:
            got["help"] = await _try("help", help_counts, me.lower())
        got = {k: v for k, v in got.items() if v}
        _put(key, got)
    if is_staff:
        got = {**got, **await _staff_signs()}
    return got
