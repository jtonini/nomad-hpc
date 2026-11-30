# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""Declared maintenance, for the pages (fix 93, nomad 1.37.0).

A site taken down on purpose is declared on the hub (``nomad maintenance
start SITE --until ... --reason ...``): nomad holds the alerts about it, and
the pages say so in place of "not reporting". This reads what is declared
(nomad.maintenance.listing: the hub's maintenance.json), kept KEEP_S so a
page full of sites asks once; a window declared or ended meanwhile (the
file changed) is read at once.

With a nomad older than 1.37 here nothing is declared: the pages are as
before.
"""
from __future__ import annotations

import os
import threading
import time
from pathlib import Path

KEEP_S = 20
SHOWN = ("now", "grace", "coming")          # not the past ones: a page says what is, and what is coming

_LOCK = threading.Lock()
_CACHE: dict = {"t": 0.0, "rows": None, "path": None, "stamp": None}


def _mod():
    try:
        from nomad import maintenance
        return maintenance if hasattr(maintenance, "listing") else None
    except ImportError:
        return None


def _config() -> dict:
    try:
        from nomad.config import load_config
        return load_config() or {}
    except Exception:                       # noqa: BLE001 -- an unreadable nomad.toml: nothing declared
        return {}


def available() -> bool:
    return _mod() is not None


def _path(M, config: dict) -> Path:
    """The hub's maintenance.json: where nomad's own settings put it (beside
    [hub] output_db, or [hub] maintenance_file); when there is none there,
    beside the combined database this Console reads, which is the same file
    when the Console's account is not the one nomad syncs as."""
    named = Path(M.state_path(config))
    if named.is_file():
        return named
    try:
        from nomad.console.app.services.database import get_combined_db_path
        beside = Path(get_combined_db_path()).resolve().parent / "maintenance.json"
    except Exception:                       # noqa: BLE001 -- no database yet: nomad's own place
        return named
    return beside if beside.is_file() else named


def _stamp(path) -> tuple | None:
    """The file as it is now (changed when a window is declared or ended);
    None when there is none."""
    try:
        st = os.stat(path)
        return (st.st_mtime_ns, st.st_size)
    except (OSError, TypeError, ValueError):
        return None


def windows() -> list[dict]:
    """The windows running, just over (alerts still held) and coming, soonest
    first: {site, status, start, until, ends, held_until, reason, by}."""
    M = _mod()
    if M is None:
        return []
    with _LOCK:
        kept = dict(_CACHE)
    if (kept["rows"] is not None and time.time() - kept["t"] < KEEP_S
            and _stamp(kept["path"]) == kept["stamp"]):
        return [dict(r) for r in kept["rows"]]
    try:
        config = _config()
        path = _path(M, config)
        stamp = _stamp(path)                # before reading: a change during the read is seen next time
        rows = [{k: w.get(k) for k in ("site", "status", "start", "until", "ends", "held_until", "reason", "by")}
                for w in M.listing(config, path=path, past_days=0) if w.get("status") in SHOWN]
    except Exception:                       # noqa: BLE001 -- unreadable: nothing declared, the pages as before
        return []
    with _LOCK:
        _CACHE.update(t=time.time(), rows=rows, path=path, stamp=stamp)
    return [dict(r) for r in rows]


def forget() -> None:
    """What is kept, dropped (the tests; the pages need not: a changed file
    is read at once)."""
    with _LOCK:
        _CACHE.update(t=0.0, rows=None, path=None, stamp=None)
