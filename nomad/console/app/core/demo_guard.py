# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""What a demo never does, whatever its settings say (1.87.0).

A demo (NOMAD_CONSOLE_DEMO) is made-up people and machines: anyone who opens
it signs in, as an admin too, with no password. On a laptop that harms no
one; on a hub's /demo (nomad.console.demo_visits) it is anyone on campus.
So the routes that reach past the demo's own made-up world are refused
before any route sees them: running actions and commands on machines, the
Shell, My files and copying files, sending jobs, changing or reaching
clusters, applying condo changes, opening issues or writing to support, and
the training jobs. What the demo's stories use (asking for an account,
approving it, help requests, staff runs, which run nothing in a demo) stays.

The visitors' demos also run as an account of their own with nothing else
(nomad-demo): this is the second wall, not the only one.
"""
from __future__ import annotations

import posixpath

NOT_IN_DEMO = ("This is a demo with made-up people and machines: it doesn't reach real ones, "
               "so this isn't in it.")

# (method or "*", path prefix): refused. Prefixes end at a "/" or the path's end.
_REFUSED = (
    ("*", "/api/admin/shell"),
    ("POST", "/api/actions/run"),
    ("POST", "/api/actions/runs/"),
    ("*", "/api/actions/files/"),
    ("*", "/api/files/"),
    ("*", "/api/submit/"),
    ("POST", "/api/clusters"), ("PUT", "/api/clusters"), ("DELETE", "/api/clusters"),
    ("PATCH", "/api/clusters"),
    ("*", "/api/condos/apply"),
    ("*", "/api/condos/send-review"),
    ("*", "/api/issue/submit"),
    ("*", "/api/issue/support"),
    ("POST", "/api/ml/"),
)
# Within those, what a demo's pages ask to draw themselves (nothing reaches out).
_KEPT = (
    ("GET", "/api/files/config"),
    ("GET", "/api/submit/clusters"),
    ("GET", "/api/submit/templates"),
)


def _under(path: str, prefix: str) -> bool:
    return path == prefix.rstrip("/") or path.startswith(prefix if prefix.endswith("/") else prefix + "/") \
        or (prefix.endswith("/") and path.startswith(prefix))


def refused(method: str, path: str) -> bool:
    """Whether a demo refuses METHOD on PATH."""
    method = (method or "").upper()
    path = posixpath.normpath("/" + (path or "").lstrip("/"))
    if any(m == method and _under(path, p) for m, p in _KEPT):
        return False
    return any((m == "*" or m == method) and _under(path, p) for m, p in _REFUSED)
