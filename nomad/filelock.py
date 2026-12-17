# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""A file held for one change at a time, on Linux, macOS and Windows (1.86.1).

fcntl's lock on a Unix; on Windows, its own (msvcrt), on the file's first
byte, waiting up to about ten seconds as Windows does. A Python with
neither holds nothing (a lone writer).
"""
from __future__ import annotations

try:
    import fcntl
except ImportError:                 # Windows
    fcntl = None
try:
    import msvcrt
except ImportError:                 # a Unix
    msvcrt = None


def hold(fh) -> None:
    """FH, an open file, held: the next to hold it waits."""
    if fcntl is not None:
        fcntl.flock(fh, fcntl.LOCK_EX)
    elif msvcrt is not None:
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK, 1)


def let_go(fh) -> None:
    if fcntl is not None:
        fcntl.flock(fh, fcntl.LOCK_UN)
    elif msvcrt is not None:
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
