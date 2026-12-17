# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""Serving the Console from the nomad-hpc package (1.68.0).

``nomad console serve`` runs the web app (``nomad.console.app``) with uvicorn,
reading the same nomad.toml and the database the machine's nomad keeps: a
hub's combined database where nomad.toml has [hub] sites, else this machine's
own (one install that collects its own machines, as a PI's lab may run it).

``nomad console service`` keeps it running: a systemd unit for the account,
or a line for its crontab where systemd won't keep a user's services.
"""
from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

EXTRA = 'pip install "nomad-hpc[console]"'
WEB = Path(__file__).resolve().parent / "web"
UNIT = "nomad-console.service"


class ServeError(Exception):
    """Something the person must fix first, said plainly."""


def missing_packages() -> list[str]:
    """The [console] extra's packages this Python lacks."""
    import importlib.util
    need = {"fastapi": "fastapi", "uvicorn": "uvicorn", "pydantic_settings": "pydantic-settings",
            "aiosqlite": "aiosqlite"}
    return [pkg for mod, pkg in need.items() if importlib.util.find_spec(mod) is None]


def web_built(web: Path | None = None) -> bool:
    return ((web or WEB) / "index.html").is_file()


def databases(config: dict) -> tuple[Path, Path, str]:
    """(combined, active, why): what the Console reads. A hub's combined
    database where [hub] lists sites; else this install's own database, for
    both."""
    from nomad.cli import get_db_path
    from nomad.config import combined_db_path
    hub = config.get("hub") or {}
    own = get_db_path(config)
    if hub.get("sites"):
        return combined_db_path(hub.get("output_db")), own, "the hub's combined database ([hub] sites)"
    return own, own, "this machine's own database (no [hub] sites)"


def environment(config_path: str | None, config: dict, host: str, port: int,
                env: dict | None = None) -> tuple[dict, list[str]]:
    """The NOMAD_CONSOLE_* settings for the app, and lines saying what it
    will use. Anything already set in the environment is kept (an
    environment file of the service's, say)."""
    env = dict(os.environ if env is None else env)
    said = []
    if config_path:
        env["NOMAD_CONFIG"] = str(Path(config_path).expanduser().resolve())
        said.append(f"settings: {env['NOMAD_CONFIG']}")
    combined, active, why = databases(config)
    for key, value in (("NOMAD_CONSOLE_COMBINED_DB", combined), ("NOMAD_CONSOLE_ACTIVE_DB", active)):
        if not env.get(key):
            env[key] = str(value)
    said.append(f"data: {env['NOMAD_CONSOLE_COMBINED_DB']} ({why})")
    env["NOMAD_CONSOLE_HOST"] = host
    env["NOMAD_CONSOLE_PORT"] = str(port)
    return env, said


def serve(config_path: str | None, host: str, port: int, echo=print) -> None:
    """Run the Console in this process until stopped."""
    gone = missing_packages()
    if gone:
        raise ServeError(f"the Console needs {', '.join(gone)}, which this Python lacks: {EXTRA}")
    from nomad.config import load_config
    config = load_config(Path(config_path).expanduser() if config_path else None) or {}
    env, said = environment(config_path, config, host, port)
    os.environ.update({k: v for k, v in env.items() if k.startswith(("NOMAD_CONSOLE_", "NOMAD_CONFIG"))})
    for line in said:
        echo(f"  {line}")
    if not web_built():
        echo("  the web pages aren't built in this install (a source checkout?): the API answers, the pages don't.\n"
             "  Build them: cd console/frontend && npm ci && npm run build")
    if host not in ("127.0.0.1", "localhost", "::1"):
        echo(f"  listening on {host}: anyone who reaches this machine's port {port} reaches the Console's sign-in")
    echo(f"  the Console: http://{'localhost' if host in ('127.0.0.1', '::1') else host}:{port}/  (Ctrl-C stops it)")
    import uvicorn
    uvicorn.run("nomad.console.app.main:app", host=host, port=port, log_level="info", proxy_headers=True,
                forwarded_allow_ips="127.0.0.1")


def nomad_command() -> list[str]:
    """How this install's nomad is run: its own script beside this Python,
    else this Python with -m."""
    script = Path(sys.executable).with_name("nomad")
    if script.is_file():
        return [str(script)]
    return [sys.executable, "-m", "nomad.cli"]


def serve_command(config_path: str | None, host: str, port: int) -> list[str]:
    cmd = nomad_command()
    if config_path:
        cmd += ["-c", str(Path(config_path).expanduser().resolve())]
    return cmd + ["console", "serve", "--host", host, "--port", str(port)]


def user_unit(config_path: str | None, host: str, port: int) -> str:
    """A systemd unit for the account's own systemd (systemctl --user)."""
    cmd = " ".join(shlex.quote(c) for c in serve_command(config_path, host, port))
    return (
        "[Unit]\n"
        "Description=NØMAÐ Console (nomad console serve)\n"
        "After=network-online.target\n\n"
        "[Service]\n"
        f"ExecStart={cmd}\n"
        "Restart=on-failure\n"
        "RestartSec=10\n\n"
        "[Install]\n"
        "WantedBy=default.target\n"
    )


def cron_line(config_path: str | None, host: str, port: int) -> str:
    """The crontab line that starts it at boot, where systemd won't keep a
    user's services running."""
    cmd = " ".join(shlex.quote(c) for c in serve_command(config_path, host, port))
    log = Path.home() / ".local" / "share" / "nomad" / "console.log"
    return f"@reboot {cmd} >> {shlex.quote(str(log))} 2>&1"


def lingering(user: str | None = None) -> bool | None:
    """Does systemd keep this account's services running when nobody is
    signed in? None when it can't be told."""
    if not shutil.which("loginctl"):
        return None
    user = user or os.environ.get("USER") or ""
    r = subprocess.run(["loginctl", "show-user", user, "-p", "Linger", "--value"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        return None
    return r.stdout.strip() == "yes"


def install_user_service(config_path: str | None, host: str, port: int, echo=print) -> bool:
    """Write and (re)start the user unit. True when systemd took it and will
    keep it running without a sign-in; False when the crontab line is the way."""
    if not shutil.which("systemctl"):
        echo("  no systemctl here: use the crontab line instead")
        return False
    unit_dir = Path.home() / ".config" / "systemd" / "user"
    unit_dir.mkdir(parents=True, exist_ok=True)
    path = unit_dir / UNIT
    text = user_unit(config_path, host, port)
    if path.exists() and path.read_text() == text:
        echo(f"  {path}: as it should be")
    else:
        if path.exists():
            path.replace(path.with_name(UNIT + ".bak"))
        path.write_text(text)
        echo(f"  wrote {path}")
    linger = lingering()
    if linger is False:
        r = subprocess.run(["loginctl", "enable-linger"], capture_output=True, text=True)
        linger = r.returncode == 0
        echo("  systemd now keeps this account's services running without a sign-in"
             if linger else "  systemd won't keep this account's services running when nobody is signed in "
                            "(loginctl enable-linger was refused)")
    # restart, not start: one running already reads the settings (and port) as they are now (1.85.0)
    for args in (["daemon-reload"], ["enable", UNIT], ["restart", UNIT]):
        r = subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True)
        if r.returncode != 0:
            echo(f"  systemctl --user {' '.join(args)}: {(r.stderr or r.stdout).strip()}")
            return False
    echo(f"  started: systemctl --user status {UNIT}")
    return bool(linger)
