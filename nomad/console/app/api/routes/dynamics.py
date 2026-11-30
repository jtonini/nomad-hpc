"""Dynamics endpoints — NØMAÐ System Dynamics API, one site at a time.

Reads the hub's combined database one site at a time (it used to look for
~/nomad_demo.db, which a hub doesn't have, and said "No database found").
With nomad 1.7.11 the group analyses (diversity by group, niche overlap,
externalities) come back ``available: false`` with the reason when jobs
can't each be placed in one group; diversity by person is always there.
The analyses are synchronous, so they run off the event loop, cached for a
minute per site and window or until the database changes.
"""
from fastapi import APIRouter, Query
from starlette.concurrency import run_in_threadpool

from nomad.console.app.api.routes.insights import _cached, _engine_args, _identity

router = APIRouter()


def _error(msg: str, **extra) -> dict:
    return {"error": msg, **extra}


WINDOWS = (24, 168, 720)


def _run(key: str, hours: int, site: str | None, compute, windows=WINDOWS) -> dict:
    try:
        db, site, sites = _engine_args(hours, site, windows)
    except (ValueError, LookupError) as e:
        return _error(str(e), site=site, hours=hours)
    try:
        data = _cached((key,) + _identity(db) + (site, hours), lambda: compute(db, site))
    except Exception as e:  # noqa: BLE001 - the page says what failed
        return _error(f"Dynamics failed: {type(e).__name__}: {e}",
                      site=site, sites=sites, hours=hours)
    return {**data, "site": site, "sites": sites, "hours": hours}


@router.get("/")
async def get_dynamics_summary(
    hours: int = Query(168, ge=1, le=8760),
    site: str | None = Query(None, max_length=64),
):
    """Full dynamics report for one site."""
    def compute(db, site):
        from nomad.dynamics.engine import DynamicsEngine
        return DynamicsEngine(db, hours=hours, site=site).to_dict()
    return await run_in_threadpool(_run, "summary", hours, site, compute)


@router.get("/diversity")
async def get_diversity(
    hours: int = Query(168, ge=1, le=8760),
    dimension: str = Query("user", pattern="^(group|partition|user)$"),
    site: str | None = Query(None, max_length=64),
):
    """Workload diversity indices."""
    def compute(db, site):
        from nomad.dynamics.diversity import compute_diversity
        from nomad.dynamics.formatters import format_diversity_json
        return format_diversity_json(
            compute_diversity(db, dimension=dimension, hours=hours, site=site))
    return await run_in_threadpool(_run, f"diversity-{dimension}", hours, site, compute)


@router.get("/niche")
async def get_niche(
    hours: int = Query(168, ge=1, le=8760),
    threshold: float = Query(0.6, ge=0, le=1),
    site: str | None = Query(None, max_length=64),
):
    """Niche overlap analysis (needs a group per job)."""
    threshold = round(threshold * 20) / 20          # 0.05 steps: a bounded cache
    def compute(db, site):
        from nomad.dynamics.niche import compute_niche_overlap
        from nomad.dynamics.formatters import format_niche_json
        return format_niche_json(compute_niche_overlap(
            db, hours=hours, overlap_threshold=threshold, site=site))
    return await run_in_threadpool(_run, f"niche-{threshold}", hours, site, compute)


@router.get("/capacity")
async def get_capacity(
    hours: int = Query(168, ge=1, le=8760),
    site: str | None = Query(None, max_length=64),
):
    """Carrying capacity: allocation, measured GPU use, busiest disk, queue."""
    def compute(db, site):
        from nomad.dynamics.capacity import compute_capacity
        from nomad.dynamics.formatters import format_capacity_json
        return format_capacity_json(compute_capacity(db, hours=hours, site=site))
    return await run_in_threadpool(_run, "capacity", hours, site, compute)


@router.get("/resilience")
async def get_resilience(
    hours: int = Query(720, ge=1, le=8760),
    site: str | None = Query(None, max_length=64),
):
    """System resilience: node failures and failure spikes; drains listed apart."""
    def compute(db, site):
        from nomad.dynamics.resilience import compute_resilience
        from nomad.dynamics.formatters import format_resilience_json
        return format_resilience_json(compute_resilience(db, hours=hours, site=site))
    return await run_in_threadpool(_run, "resilience", hours, site, compute, (168, 720))


@router.get("/externality")
async def get_externality(
    hours: int = Query(168, ge=1, le=8760),
    threshold: float = Query(0.3, ge=0, le=1),
    site: str | None = Query(None, max_length=64),
):
    """Inter-group correlations (needs a group per job)."""
    threshold = round(threshold * 20) / 20
    def compute(db, site):
        from nomad.dynamics.externality import compute_externalities
        from nomad.dynamics.formatters import format_externality_json
        return format_externality_json(compute_externalities(
            db, hours=hours, correlation_threshold=threshold, site=site))
    return await run_in_threadpool(_run, f"externality-{threshold}", hours, site, compute)
