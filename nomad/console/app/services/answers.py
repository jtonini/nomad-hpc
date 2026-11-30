# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""Slow answers kept until the database changes (fix 43).

The hub's database is rebuilt at each sync; between syncs a page asks the
same question and gets the same answer. Readiness, Groups and a person's
own pages took two to eight seconds on every visit. Their answers are kept
here until the database file changes (a new file, size or time, or a -wal
holding something new) or for MAX_AGE seconds, whichever comes first: a window like "the
last 90 days" moves on even when the data doesn't, and a change to nomad's
settings is seen within that time too.

Requests for an answer that is being worked out wait for it rather than
working it out again. A failure is never kept. Answers live in this process
only (nothing is written anywhere) and go with a restart. Callers check who
may see an answer BEFORE asking for it here, and put whatever the answer
depends on -- the person, the window -- in its key.

Worked out ahead (fix 44): an answer that took SLOW_SECONDS or more, and
that someone asked for in the last WARM_DAYS, is worked out again as soon as
the database changes, before anyone asks -- so the first visit after a sync
doesn't wait either (the busiest person's own page took three seconds).
Only answers people asked for are worked out again, at most MAX_WARM of
them, one at a time; working one out ahead doesn't count as asking for it.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from collections import OrderedDict

from starlette.concurrency import run_in_threadpool

# The hub syncs every 20 minutes; an answer kept longer than this is worked
# out again even if the database hasn't changed (a window like "the last 90
# days" moves on; nomad's settings may have changed).
MAX_AGE = 1800
MAX_KEPT = 200
SLOW_SECONDS = 0.5      # answers this slow are worked out ahead ...
WARM_DAYS = 7           # ... if someone asked for them this recently,
MAX_WARM = 40           # ... at most this many,
WARM_EVERY = 30         # ... looking for a changed database this often (s).

logger = logging.getLogger(__name__)

_kept: "OrderedDict[tuple, tuple]" = OrderedDict()      # key -> (identity, at, value)
_working: dict = {}                                     # key -> (identity, future)
# key -> {compute, paths, max_age, asked (time.time()), ident}; least
# recently asked first.
_slow: "OrderedDict[tuple, dict]" = OrderedDict()
_warmer: "asyncio.Task | None" = None


def identity(*paths) -> tuple:
    """What the database files are now: inode, size and time of each, and the
    size and time of its -wal while that holds anything (a database in WAL
    mode changes there first). An empty -wal is the same as none: SQLite
    makes one, new each time, whenever a connection opens the database and
    removes it when the last one closes, so counting it would make every
    other reader look like a change."""
    out = []
    for p in paths:
        p = str(p)
        try:
            st = os.stat(p)
            out.append((p, st.st_ino, st.st_size, st.st_mtime_ns))
        except OSError:
            out.append((p, None))
        try:
            wal = os.stat(p + "-wal")
            if wal.st_size > 0:
                out.append((p + "-wal", wal.st_size, wal.st_mtime_ns))
        except OSError:
            pass
    return tuple(out)


def _quiet(fut: asyncio.Future) -> None:
    # A failure nobody else was waiting for is the caller's to report.
    if not fut.cancelled():
        fut.exception()


def _asked(key: tuple, ident: tuple | None = None) -> None:
    entry = _slow.get(key)
    if entry is not None:
        entry["asked"] = time.time()
        if ident is not None:
            entry["ident"] = ident
        _slow.move_to_end(key)


async def kept(key: tuple, compute, *, paths, max_age: float = MAX_AGE, _warming: bool = False):
    """compute()'s answer, worked out once per version of the files in paths.

    compute is a function (run off the event loop) or a coroutine function.
    """
    ident = identity(*paths)
    hit = _kept.get(key)
    if hit and hit[0] == ident and time.monotonic() - hit[1] < max_age:
        _kept.move_to_end(key)
        if not _warming:
            _asked(key, ident)
        return hit[2]
    if not _warming:
        _asked(key)
    job = _working.get(key)
    if job and job[0] == ident:
        try:
            return await asyncio.shield(job[1])
        except asyncio.CancelledError:
            if not job[1].cancelled():
                raise                      # this request itself was cancelled
            # The request working it out went away: work it out here.

    fut = asyncio.get_running_loop().create_future()
    fut.add_done_callback(_quiet)
    _working[key] = (ident, fut)
    started = time.monotonic()
    try:
        if asyncio.iscoroutinefunction(compute):
            value = await compute()
        else:
            value = await run_in_threadpool(compute)
            if asyncio.iscoroutine(value):         # a lambda around a coroutine
                value = await value
    except BaseException as e:
        if isinstance(e, asyncio.CancelledError):
            fut.cancel()
        else:
            fut.set_exception(e)
        raise
    else:
        fut.set_result(value)
        _kept[key] = (ident, time.monotonic(), value)
        _kept.move_to_end(key)
        while len(_kept) > MAX_KEPT:
            _kept.popitem(last=False)
        if time.monotonic() - started >= SLOW_SECONDS:
            entry = _slow.setdefault(key, {"asked": time.time()})
            entry.update(compute=compute, paths=list(paths), max_age=max_age, ident=ident)
            if not _warming:
                _asked(key)
            while len(_slow) > MAX_WARM:
                _slow.popitem(last=False)
        elif key in _slow:
            _slow[key]["ident"] = ident
        return value
    finally:
        if _working.get(key, (None, None))[1] is fut:
            _working.pop(key, None)


def forget() -> None:
    """Everything kept is dropped (tests; a settings change that can't wait)."""
    _kept.clear()
    _slow.clear()


async def warm_once() -> int:
    """Work out again, most recently asked first, each slow answer whose
    database has changed since it was worked out. Returns how many."""
    now = time.time()
    done = 0
    for key, entry in reversed(list(_slow.items())):
        if now - entry["asked"] > WARM_DAYS * 86400:
            _slow.pop(key, None)
            continue
        if identity(*entry["paths"]) == entry.get("ident"):
            continue
        try:
            await kept(key, entry["compute"], paths=entry["paths"],
                       max_age=entry["max_age"], _warming=True)
            done += 1
        except Exception as exc:          # the page will say so when asked
            # The key's first part names the page; the rest can name a person.
            logger.warning("working out %s ahead failed: %s", key[0], type(exc).__name__)
        await asyncio.sleep(0)
    return done


async def _warm_forever() -> None:
    while True:
        await asyncio.sleep(WARM_EVERY)
        try:
            await warm_once()
        except Exception as exc:
            logger.warning("working out answers ahead failed: %s", type(exc).__name__)


async def start_warming() -> None:
    """At the Console's start: look for a changed database every WARM_EVERY s."""
    global _warmer
    if _warmer is None or _warmer.done():
        _warmer = asyncio.get_running_loop().create_task(_warm_forever())


async def population(module, db, days: int):
    """nomad.edu.population for the database at db: one key for every page
    that reads it (Trajectory, Recommendations, Dashboard), so it is worked
    out ahead once for all of them."""
    db = os.path.realpath(str(db))
    return await kept(("population", db, days), lambda: module.population(db, days), paths=[db])
