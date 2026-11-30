# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""Licenses (fix 137, nomad 1.56.0): when each license of the center's
software ends, as nomad last read it on the machine that has it.

    GET /api/licenses   {available, licenses: [...], counts, soon_days,
                         remind_days, to, link, last_mail, problems,
                         tries, tries_unreached}

Each license: its site, name, what it is (about), whether it is being
renewed, when it ends and in how many days (as the Console's machine counts
them today), what was read and from where, when, any problem, and when the
center was last reminded about it (nomad licenses remind, kept in
licenses.db beside the combined database).

And (fix 141, nomad 1.59.0) whether licensed programs run on the lab
machines: each program's install, the machines it runs on, and those it
doesn't run on with why (nomad licenses tries), and the machines not reached
at the last try.

Operators and administrators only (the router's dependency): where license
files are and who renews them is the center's business. Nothing here
changes a license or a setting: they are listed in each machine's nomad.toml
([[collectors.licenses.items]], `nomad licenses add`).
"""
from __future__ import annotations

import os

from fastapi import APIRouter
from starlette.concurrency import run_in_threadpool

router = APIRouter()

NEED = ("Licenses come with nomad 1.56.0: upgrade nomad in the Console's environment and restart the "
        "Console.")


def _mod():
    try:
        from nomad import licenses as L
    except ImportError:
        return None
    return L if hasattr(L, "listing") and hasattr(L, "last_sent") else None


def tries_shown(conn, machines=None) -> list:
    """Whether licensed programs run on the lab machines (nomad 1.59.0), as
    the pages show it: per program and install, where it runs and where it
    doesn't, and why. ``machines``: only these (a lab's, short names)."""
    try:
        from nomad import license_tries as T
    except ImportError:
        return []
    out = []
    for g in T.summary(T.listing(conn, machines=machines)):
        out.append({"site": g["site"], "program": g["program"], "version": g["version"], "label": g["label"],
                    "install": g["install"], "tried_at": g["tried_at"], "runs": g["runs"],
                    "not": [{"machine": m, "result": res, "reason": why, "since": since}
                            for m, res, why, since in g["not"]]})
    return out


def _unreached(conn) -> list:
    try:
        from nomad import license_tries as T
    except ImportError:
        return []
    return sorted(({"site": h.get("site"), "machine": h["machine"], "since": h.get("reached_at")}
                   for h in T.listing(conn)["hosts"] if not h.get("reached")), key=lambda h: h["machine"])


def _read() -> dict:
    L = _mod()
    if L is None:
        return {"available": False, "why": NEED, "licenses": [], "counts": {}}
    from nomad.config import load_config

    from nomad.console.app.services.database import get_combined_db_path
    config = load_config() or {}
    s = L.settings(config)
    combined = get_combined_db_path()
    rows: list = []
    tries: list = []
    unreached: list = []
    if os.path.exists(str(combined)):
        import sqlite3
        try:
            conn = sqlite3.connect(f"file:{combined}?mode=ro", uri=True, timeout=10)
            try:
                rows = L.listing(conn)
                tries, unreached = tries_shown(conn), _unreached(conn)
            finally:
                conn.close()
        except sqlite3.Error:
            rows = []
    sent: dict = {}
    last_mail = None
    rec = L.open_record(L.db_path(s, combined))
    if rec is not None:
        try:
            sent = L.last_sent(rec)
            got = rec.execute("SELECT at, subject FROM license_mail ORDER BY id DESC LIMIT 1").fetchone()
            last_mail = {"at": got[0], "subject": got[1]} if got else None
        except Exception:                # noqa: BLE001 -- an older or missing record: nothing sent yet
            sent, last_mail = {}, None
        finally:
            rec.close()
    for r in rows:
        r["reminded"] = sent.get((r["site"], r["name"]))
        r["ends_words"] = L.ends_words(r)
    return {"available": True, "licenses": rows, "counts": L.counts(rows), "soon_days": L.SOON_DAYS,
            "remind_days": list(s.remind_days), "to": list(s.to), "link": s.link or None,
            "last_mail": last_mail, "problems": [p for p in s.problems],
            "tries": tries, "tries_unreached": unreached}


@router.get("")
async def licenses():
    return await run_in_threadpool(_read)
