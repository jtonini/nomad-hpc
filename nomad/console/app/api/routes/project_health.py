# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""Project Health endpoint — NØMAÐ Developer Toolchain API.

Exposes nomad dev check results as a read-only API for the Console.
"""

from fastapi import APIRouter, Query
from pathlib import Path
import subprocess
import json

router = APIRouter()


def _find_repo_root() -> Path | None:
    """Find the NØMAÐ repository root from known locations."""
    candidates = [
        Path.home() / "nomad",
        Path("/opt/nomad"),
        Path.cwd(),
    ]
    for p in candidates:
        if (p / "nomad" / "cli.py").exists():
            return p
    return None


@router.get("/")
async def project_health(
    module: str | None = Query(None, description="Check specific module only"),
):
    """Get codebase health report.

    Returns the same information as `nomad dev check` in JSON format.
    Read-only — does not modify files.
    """
    repo_root = _find_repo_root()
    if not repo_root:
        return {
            "status": "unavailable",
            "message": "NØMAÐ repository not found on this server.",
        }

    try:
        from nomad.dev.checker import HealthChecker

        checker = HealthChecker(repo_root)
        report = checker.check_all(module=module)

        items = []
        for item in report.items:
            items.append({
                "category": item.category,
                "description": item.description,
                "status": item.status,
                "details": item.details if item.details else None,
                "fixable": item.fixable,
            })

        # Compute summary stats
        categories = {}
        for item in report.items:
            cat = item.category
            if cat not in categories:
                categories[cat] = {"pass": 0, "warning": 0, "error": 0, "info": 0}
            categories[cat][item.status] += 1

        return {
            "status": "healthy" if not report.has_errors else "degraded",
            "summary": report.summary,
            "categories": categories,
            "items": items,
            "repo_root": str(repo_root),
        }

    except ImportError:
        return {
            "status": "unavailable",
            "message": "nomad.dev module not installed.",
        }
    except Exception as e:
        return {
            "status": "error",
            "message": str(e),
        }


@router.get("/version")
async def project_version():
    """Get current NØMAÐ version and git info."""
    repo_root = _find_repo_root()
    if not repo_root:
        return {"version": "unknown", "branch": "unknown"}

    version = "unknown"
    try:
        init_path = repo_root / "nomad" / "__init__.py"
        if init_path.exists():
            for line in init_path.read_text().splitlines():
                if "__version__" in line:
                    version = line.split('"')[1]
                    break
    except Exception:
        pass

    branch = "unknown"
    commit = "unknown"
    try:
        result = subprocess.run(
            ["git", "branch", "--show-current"],
            capture_output=True, text=True, cwd=repo_root,
        )
        branch = result.stdout.strip()

        result = subprocess.run(
            ["git", "log", "-1", "--format=%h %s"],
            capture_output=True, text=True, cwd=repo_root,
        )
        commit = result.stdout.strip()
    except Exception:
        pass

    return {
        "version": version,
        "branch": branch,
        "last_commit": commit,
    }
