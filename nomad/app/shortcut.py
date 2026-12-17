# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""`nomad shortcut` (1.86.0): NØMAÐ's icon, which opens the app (nomad.app).

    Windows   the Start menu and the desktop (NØMAÐ.lnk, made by Windows' own
              WScript.Shell, through PowerShell)
    macOS     ~/Applications/NØMAÐ.app (a small app made here, not
              downloaded: it opens without a warning)
    Linux     the menu (~/.local/share/applications/nomad-app.desktop)

Each points at this install's nomad-app (no terminal window), or at this
Python with -m nomad.app. Making them again replaces them; --remove takes
them away.
"""
from __future__ import annotations

import os
import plistlib
import shlex
import subprocess
import sys
import sysconfig
from pathlib import Path

from nomad.app import platform_name

NAME = "NØMAÐ"
WHAT = "NØMAÐ: the demo, your lab, your Console"
ICONS = Path(__file__).resolve().parent / "icons"


def launcher(platform: str | None = None, python: str | None = None) -> list:
    """What the icon runs: nomad-app beside this Python, else this Python
    (pythonw on Windows: no window) with -m nomad.app."""
    windows = platform_name(platform) == "windows"
    python = python or sys.executable
    names = ("nomad-app.exe", "nomad-app") if windows else ("nomad-app",)
    places = [Path(python).parent]
    for scheme in (None, f"{os.name}_user"):
        try:
            where = sysconfig.get_path("scripts", scheme) if scheme else sysconfig.get_path("scripts")
        except KeyError:
            continue
        if where and Path(where) not in places:
            places.append(Path(where))
    for place in places:
        for name in names:
            if (place / name).is_file():
                return [str(place / name)]
    if windows:
        quiet = Path(python).with_name("pythonw.exe")
        python = str(quiet) if quiet.is_file() else python
    return [python, "-m", "nomad.app"]


# ── Windows ──────────────────────────────────────────────────────────

_POWERSHELL = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$w = New-Object -ComObject WScript.Shell
$name = $env:NOMAD_NAME + '.lnk'
foreach ($d in @([Environment]::GetFolderPath('Programs'), [Environment]::GetFolderPath('Desktop'))) {
  if (-not $d) { continue }
  $p = Join-Path $d $name
  if ($env:NOMAD_REMOVE -eq '1') {
    if (Test-Path -LiteralPath $p) { Remove-Item -LiteralPath $p; Write-Output $p }
    continue
  }
  $s = $w.CreateShortcut($p)
  $s.TargetPath = $env:NOMAD_TARGET
  $s.Arguments = $env:NOMAD_ARGS
  $s.IconLocation = $env:NOMAD_ICON + ',0'
  $s.Description = $env:NOMAD_WHAT
  $s.WorkingDirectory = $env:USERPROFILE
  $s.Save()
  Write-Output $p
}
"""


def windows(remove: bool = False, run=None, env=None, argv=None) -> list:
    """The .lnk files made (or removed): the Start menu's and the desktop's.
    Every path and name reaches PowerShell in its environment, never in the
    script's text."""
    run = run or subprocess.run
    argv = argv or launcher("win32")
    env = {**(os.environ if env is None else env), "NOMAD_NAME": NAME, "NOMAD_WHAT": WHAT,
           "NOMAD_TARGET": argv[0], "NOMAD_ARGS": subprocess.list2cmdline(argv[1:]),
           "NOMAD_ICON": str(ICONS / "nomad.ico"), "NOMAD_REMOVE": "1" if remove else "0"}
    r = run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", _POWERSHELL],
            capture_output=True, env=env, timeout=60)
    out = (r.stdout or b"").decode("utf-8", "replace") if isinstance(r.stdout, bytes) else (r.stdout or "")
    if r.returncode != 0:
        err = (r.stderr or b"").decode("utf-8", "replace") if isinstance(r.stderr, bytes) else (r.stderr or "")
        raise OSError(f"PowerShell couldn't make the shortcut: {err.strip()[-300:]}")
    return [line.strip() for line in out.splitlines() if line.strip().lower().endswith(".lnk")]


# ── macOS ────────────────────────────────────────────────────────────

def macos(remove: bool = False, home: Path | None = None, argv=None, version: str = "") -> list:
    """~/Applications/NØMAÐ.app, made (or removed)."""
    import shutil
    app = Path(home or Path.home()) / "Applications" / f"{NAME}.app"
    if remove:
        if app.is_dir():
            shutil.rmtree(app)
            return [str(app)]
        return []
    argv = argv or launcher("darwin")
    contents = app / "Contents"
    if app.exists():
        shutil.rmtree(app)
    (contents / "MacOS").mkdir(parents=True)
    (contents / "Resources").mkdir()
    shutil.copyfile(ICONS / "nomad.icns", contents / "Resources" / "nomad.icns")
    with open(contents / "Info.plist", "wb") as f:
        plistlib.dump({"CFBundleName": NAME, "CFBundleDisplayName": NAME, "CFBundleIdentifier": "com.nomad-hpc.app",
                       "CFBundleExecutable": "nomad-app", "CFBundleIconFile": "nomad.icns",
                       "CFBundlePackageType": "APPL", "CFBundleVersion": version or "1",
                       "CFBundleShortVersionString": version or "1", "LSUIElement": True,
                       "NSHumanReadableCopyright": "AGPL-3.0-or-later"}, f)
    run_it = contents / "MacOS" / "nomad-app"
    run_it.write_text("#!/bin/sh\n# NØMAÐ's app (nomad shortcut)\nexec " + " ".join(shlex.quote(a) for a in argv)
                      + ' "$@"\n')
    run_it.chmod(0o755)
    return [str(app)]


# ── Linux ────────────────────────────────────────────────────────────

def _exec_arg(a: str) -> str:
    """One argument of a desktop entry's Exec, quoted as its spec says."""
    if a and all(c.isalnum() or c in "/._-+=:@" for c in a):
        return a
    return '"' + "".join("\\" + c if c in '"`$\\' else c for c in a) + '"'


def linux(remove: bool = False, home: Path | None = None, argv=None) -> list:
    """The menu's entry, made (or removed)."""
    entry = Path(home or Path.home()) / ".local" / "share" / "applications" / "nomad-app.desktop"
    if remove:
        if entry.is_file():
            entry.unlink()
            return [str(entry)]
        return []
    argv = argv or launcher("linux")
    entry.parent.mkdir(parents=True, exist_ok=True)
    entry.write_text("[Desktop Entry]\nType=Application\n"
                     f"Name={NAME}\nComment={WHAT}\n"
                     f"Exec={' '.join(_exec_arg(a).replace('%', '%%') for a in argv)}\n"
                     f"Icon={ICONS / 'nomad.png'}\nTerminal=false\nStartupNotify=false\n"
                     "Categories=Science;System;Monitor;\n", encoding="utf-8")
    entry.chmod(0o755)
    return [str(entry)]


def make(remove: bool = False, platform: str | None = None) -> list:
    """The icon for this computer's system, made (or removed): the paths."""
    name = platform_name(platform)
    if name == "windows":
        return windows(remove)
    if name == "macos":
        from nomad import __version__
        return macos(remove, version=__version__)
    return linux(remove)
