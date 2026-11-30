"""Readiness endpoint — calls real nomad readiness estimator."""

from dataclasses import asdict
from fastapi import APIRouter
from nomad.console.app.services.answers import kept
from nomad.console.app.services.database import get_db_path

router = APIRouter()


@router.get("/summary")
async def readiness_summary():
    """Run the actual nomad readiness assessment.

    It reads every job, so it takes seconds on a hub: it runs off the event
    loop (it used to hold up every other page while it ran) and its answer is
    kept until the database changes (fix 43).
    """
    db_path = get_db_path()
    return await kept(("readiness", str(db_path)), lambda: _summary(str(db_path)),
                      paths=[db_path])


def _summary(db_path: str) -> dict:
    from nomad.ml.estimator import assess_readiness, generate_recommendations, estimate_time_to_readiness

    report = assess_readiness(db_path)
    recommendations = getattr(report, "recommendations", None) or generate_recommendations(report)

    # nomad works the time estimate out from the jobs it has just read
    # (by when they ended). Only a nomad too old to do so is asked again.
    time_est = getattr(report, "time_estimate", None)
    if not time_est:
        import sqlite3
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        try:
            jobs = [dict(r) for r in conn.execute(
                "SELECT submit_time, end_time, state FROM jobs ORDER BY submit_time"
            ).fetchall()]
        finally:
            conn.close()
        time_est = estimate_time_to_readiness(report, jobs)

    return {
        "total_jobs": report.total_jobs,
        "success_jobs": report.success_jobs,
        "failure_jobs": report.failure_jobs,
        "sample_score": report.sample_score,
        "balance_score": report.balance_score,
        "feature_score": report.feature_score,
        "recency_score": report.recency_score,
        "overall_score": report.overall_score,
        "minimum_jobs": report.minimum_jobs,
        "recommended_jobs": report.recommended_jobs,
        "optimal_jobs": report.optimal_jobs,
        "status": report.status,
        "ready_for_training": report.ready_for_training,
        "feature_coverage": report.feature_coverage,
        "estimated_accuracy": report.estimated_accuracy,
        "confidence_interval": list(report.confidence_interval),
        "recommendations": recommendations,
        "time_estimate": time_est,
    }
