# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""What a Unix says of the account running nomad, asked where Windows has no
answer (1.86.1): its user ids are a Unix's alone."""
from __future__ import annotations

import os


def is_root() -> bool:
    """Running as root: a Unix's uid 0. Never on Windows."""
    return hasattr(os, "geteuid") and os.geteuid() == 0


def account_tag() -> str:
    """This account, for a file name of its own: its uid on a Unix, its
    name on Windows."""
    if hasattr(os, "getuid"):
        return str(os.getuid())
    import getpass
    return "".join(c for c in getpass.getuser() if c.isalnum() or c in "-_") or "user"
