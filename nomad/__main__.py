# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""python -m nomad (1.86.0): nomad, where its own command isn't on the PATH
(Windows: py -m nomad shortcut)."""
from nomad.cli import main

if __name__ == "__main__":
    main()
