# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""Practice runs in the hub's records (fix 92, nomad 1.35.1).

A practice run is a copy of one of nomad's kits sent as a job: its results
mean nothing for research. The hub tells one from its records with nomad's
own rule (nomad.demos.kits.practice_label): a job named practice-KIT, or,
for runs before 1.35.1, the kit's own job name in a folder named after the
kit. The hub keeps a job's folder's last two parts only (work_tail); they are
read here to tell, and never sent on.

With a nomad older than 1.35.1 here, no job is a practice run: the pages are
as before.
"""
from __future__ import annotations

import threading
import time

KEEP_S = 600                       # the kits' names are read again after this long

_LOCK = threading.Lock()
_CACHE: dict = {"t": 0.0, "names": None, "kits": None}


def _kits_mod():
    try:
        from nomad.demos import kits
        return kits if hasattr(kits, "practice_label") else None
    except ImportError:
        return None


def _hub_config() -> dict:
    try:
        from nomad.actions.remote import _config
        return _config() or {}
    except Exception:              # noqa: BLE001 -- nomad's own kits only
        return {}


def _load():
    """({kit: job name}, {kit: Kit}) for the hub's kits, kept KEEP_S."""
    K = _kits_mod()
    if K is None:
        return None, None
    with _LOCK:
        if _CACHE["names"] is not None and time.time() - _CACHE["t"] < KEEP_S:
            return _CACHE["names"], _CACHE["kits"]
    try:
        config = _hub_config()
        got, _ = K.kits(config)
        names = K.practice_names(config)
    except Exception:              # noqa: BLE001 -- unreadable: none known, the pages as before
        return None, None
    with _LOCK:
        _CACHE.update(t=time.time(), names=names, kits={k.name: k for k in got})
    return names, {k.name: k for k in got}


def names() -> dict | None:
    """{kit: its job name}, or None (nomad older than 1.35.1 here)."""
    return _load()[0]


def label(row: dict, known: dict | None) -> str | None:
    """The kit a job row (job_name, work_tail) ran, or None. Takes work_tail out of the row."""
    tail = row.pop("work_tail", None)
    K = _kits_mod()
    if not known or K is None:
        return None
    try:
        return K.practice_label(row.get("job_name"), tail, known)
    except Exception:              # noqa: BLE001
        return None


def about(kit: str) -> dict | None:
    """What the hub can say of a kit for a job's page, without the cluster:
    its title, the practice-run notice and its recorded run in a sentence."""
    K = _kits_mod()
    _names, kits = _load()
    k = (kits or {}).get(kit)
    if K is None or k is None:
        return None
    return {"kit": k.name, "title": k.title, "program": k.program, "practice": K.PRACTICE,
            "recorded_text": K.recorded_text(k), "look": [dict(x) for x in k.look]}


def forget() -> None:
    with _LOCK:
        _CACHE.update(t=0.0, names=None, kits=None)
