# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""Health check endpoint — reports service status and engine versions."""

from fastapi import APIRouter

router = APIRouter()

CONSOLE_VERSION = "0.1.0"


def _nomad_version() -> str:
    """The nomad engine version the Console is running against."""
    try:
        import nomad
        return getattr(nomad, "__version__", "unknown")
    except Exception:
        return "not installed"


@router.get("/health")
async def health_check():
    return {
        "status": "ok",
        "service": "nomad-console",
        "console_version": CONSOLE_VERSION,
        "nomad_version": _nomad_version(),
    }
