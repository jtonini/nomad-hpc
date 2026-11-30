# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""Slurm job states as nomad groups them (fix 54): a job that has not ended,
and of those, one that has not started (again). The first is nomad's own
list when the installed nomad has it, so a state nomad adds is seen here."""

try:
    from nomad.db.jobkeys import ACTIVE_STATES as _ACTIVE
except Exception:                                   # nomad without jobkeys
    _ACTIVE = ('RUNNING', 'PENDING', 'COMPLETING', 'CONFIGURING', 'SUSPENDED',
               'REQUEUED', 'REQUEUE_HOLD', 'REQUEUE_FED', 'RESIZING', 'SIGNALING',
               'STAGE_OUT', 'STOPPED', 'RESV_DEL_HOLD', 'SPECIAL_EXIT', 'EXPEDITING')
# As nomad's Slurm collector's NOT_STARTED, and held after a special exit:
# squeue's start time for these is an estimate, never a start.
_WAITING = ('PENDING', 'REQUEUED', 'REQUEUE_HOLD', 'REQUEUE_FED', 'RESV_DEL_HOLD', 'SPECIAL_EXIT')

ACTIVE = tuple(_ACTIVE)                       # not ended: running or waiting
WAITING = tuple(s for s in _WAITING if s in ACTIVE) or ('PENDING',)
RUNNING = tuple(s for s in ACTIVE if s not in WAITING)

# Waiting reasons that can last for months on their own: the person's or an
# admin's hold, a later start, another job. A job waiting that long for any
# other reason is an old record, not a job waiting now.
LONG_WAITS = ("JobHeldUser", "JobHeldAdmin", "BeginTime", "Dependency", "Reservation")


def base(state) -> str:
    """'CANCELLED by 1234' -> 'CANCELLED'."""
    return str(state or "").split(" ")[0]
