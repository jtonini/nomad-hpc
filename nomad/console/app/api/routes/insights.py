"""Insights endpoints — NØMAÐ Insight Engine API, one site at a time.

The engine reads the hub's combined database (the same one the Dashboard and
the education pages read), one site at a time: pooling sites would mix one
site's filesystems and nodes with another's. It used to look for
~/nomad_demo.db first and ~/.config/nomad/nomad.db second; on a hub neither
exists, so the page said "No database found" -- and still showed a green
"All Clear" under it.

Each response carries the engine's coverage (what was measured, stale, not
collected, or failed) and its health, which is "unknown" when nothing was
measured. The engine is synchronous and reads several tables, so it runs off
the event loop, and results are cached for a minute per site and window, or
until the database file changes.
"""
import re
import threading
import time
from pathlib import Path

from fastapi import APIRouter, Query
from starlette.concurrency import run_in_threadpool

from nomad.console.app.services.database import get_combined_db_path

router = APIRouter()

CACHE_SECONDS = 60
_CACHE: dict = {}
_LOCK = threading.Lock()
_KEY_LOCKS: dict = {}
MIN_NOMAD = "1.7.11"
# The windows the pages offer. Anything else would be a separate engine run
# and cache entry per request (and a year of node states to walk).
WINDOWS = (24, 72, 168, 720)


def _nomad_version() -> str:
    try:
        from importlib.metadata import version
        return version("nomad-hpc")
    except Exception:
        return "unknown"


def _database():
    """The combined database, or None with the reason."""
    path = Path(get_combined_db_path())
    if not path.exists():
        return None, f"No NØMAÐ database at {path.name}"
    return path, None


def _identity(path: Path) -> tuple:
    st = path.stat()
    return (str(path), st.st_mtime_ns, st.st_size)


def _empty(error: str, sites=None, site=None, hours=None) -> dict:
    return {"error": error, "sites": sites or [], "site": site, "hours": hours,
            "overall_health": "unknown", "measured": False, "coverage": [],
            "signals": [], "insights": [], "signal_count": 0, "insight_count": 0}


def _engine_args(hours: int, site: str | None, windows=WINDOWS):
    """(db, site, sites) for a request, or raise ValueError with the reason."""
    if hours not in windows:
        raise ValueError(f"hours must be one of {', '.join(map(str, windows))}.")
    db, why = _database()
    if db is None:
        raise ValueError(why)
    try:
        from nomad.db import scope
    except ImportError:
        raise ValueError(
            f"Insights need nomad-hpc {MIN_NOMAD} or later on the Console "
            f"(installed: {_nomad_version()}).")
    sites = scope.sites(db)
    if site and site not in sites:
        raise LookupError(f"Unknown site '{site}'.")
    if not site and sites:
        site = sites[0]
    return db, site, sites


def _cached(key, compute):
    """One computation per key at a time; others wait for it and reuse it."""
    def fresh():
        hit = _CACHE.get(key)
        return hit[1] if hit and time.monotonic() - hit[0] < CACHE_SECONDS else None

    with _LOCK:
        value = fresh()
        if value is not None:
            return value
        key_lock = _KEY_LOCKS.setdefault(key, threading.Lock())
    with key_lock:
        with _LOCK:
            value = fresh()
        if value is not None:
            return value
        value = compute()
        now = time.monotonic()
        with _LOCK:
            _CACHE[key] = (now, value)
            for k in [k for k, (t, _) in _CACHE.items() if now - t >= CACHE_SECONDS]:
                _CACHE.pop(k, None)
            # Forget locks nobody holds and nothing cached needs (keys change
            # with every sync, as the database file does).
            for k in [k for k, lock in _KEY_LOCKS.items()
                      if k not in _CACHE and not lock.locked()]:
                _KEY_LOCKS.pop(k, None)
        return value


def _insights(hours: int, site: str | None) -> dict:
    try:
        db, site, sites = _engine_args(hours, site)
    except (ValueError, LookupError) as e:
        return _empty(str(e), hours=hours, site=site)

    def compute():
        from nomad.insights import InsightEngine
        data = InsightEngine(db, hours=hours, site=site).to_dict()
        data["sites"] = sites
        data["site"] = site
        data["database"] = {"name": db.name,
                            "updated": time.strftime("%Y-%m-%d %H:%M",
                                                     time.localtime(db.stat().st_mtime))}
        return data

    try:
        return _cached(("insights",) + _identity(db) + (site, hours), compute)
    except Exception as e:  # noqa: BLE001 - the page says what failed
        return _empty(f"The Insight Engine failed: {type(e).__name__}: {e}",
                      sites=sites, site=site, hours=hours)


@router.get("/")
async def get_insights(hours: int = Query(168, ge=1, le=8760),
                       site: str | None = Query(None, max_length=64)):
    """Insight engine output for one site: signals, linked findings, coverage."""
    return await run_in_threadpool(_insights, hours, site)


def _text(kind: str, hours: int, site: str | None) -> dict:
    try:
        db, site, _ = _engine_args(hours, site)

        def compute():
            from nomad.insights import InsightEngine
            engine = InsightEngine(db, hours=hours, site=site)
            if kind == "slack":
                return engine.to_slack()
            return re.sub(r'\033\[[0-9;]*m', '', engine.brief())

        return {"text": _cached((kind,) + _identity(db) + (site, hours), compute),
                "site": site}
    except (ValueError, LookupError) as e:
        return {"text": str(e), "site": site}
    except Exception as e:  # noqa: BLE001
        return {"text": f"Error: {type(e).__name__}: {e}", "site": site}


@router.get("/brief")
async def get_brief(hours: int = Query(168, ge=1, le=8760),
                    site: str | None = Query(None, max_length=64)):
    """Plain-text brief (same as `nomad insights brief --site`)."""
    return await run_in_threadpool(_text, "brief", hours, site)


@router.get("/slack")
async def get_slack(hours: int = Query(168, ge=1, le=8760),
                    site: str | None = Query(None, max_length=64)):
    """Slack-formatted message."""
    return await run_in_threadpool(_text, "slack", hours, site)
