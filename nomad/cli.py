# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
from __future__ import annotations

"""
NØMAÐ CLI

Command-line interface for NØMAÐ monitoring and analysis.

Commands:
    collect     Run collectors once or continuously
    analyze     Analyze collected data
    status      Show system status
    alerts      Show and manage alerts
"""

import json
import logging
import sqlite3
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import click
import toml

from nomad.analysis.derivatives import (
    analyze_disk_fit,
)
from nomad.issue.cli_commands import issue as issue_group

# Cloud collectors (optional — only available when provider SDKs are installed)
try:
    from nomad.collectors.cloud.aws import AWSCollector
    HAS_AWS_COLLECTOR = True
except ImportError:
    HAS_AWS_COLLECTOR = False

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(name)s: %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S',
)
logger = logging.getLogger('nomad')


def load_config(config_path: Path) -> dict[str, Any]:
    """Load TOML configuration file (parsed by nomad.config.read_toml)."""
    from nomad.config import read_toml
    if not config_path.exists():
        raise click.ClickException(f"Config file not found: {config_path}")
    return read_toml(config_path)


def _config_warning_due(err) -> bool:
    """At a terminal: always. Otherwise (cron mails every run's output) once
    an hour for the same problem, and at once for a different one."""
    if sys.stderr.isatty():
        return True
    import hashlib
    import time
    stamp = Path.home() / '.cache' / 'nomad' / 'config-warning'
    key = hashlib.sha256(str(err).encode()).hexdigest()[:16]
    try:
        if (stamp.exists() and stamp.read_text().strip() == key
                and time.time() - stamp.stat().st_mtime < 3600):
            return False
        stamp.parent.mkdir(parents=True, exist_ok=True)
        stamp.write_text(key + "\n")
    except OSError:
        pass
    return True


def _warn_config_unreadable(err) -> None:
    """One message on stderr: which file, which line, and what that means."""
    if not _config_warning_due(err):
        return
    click.echo(click.style(f"nomad: can't read {err.path}", fg='red', bold=True)
               + click.style(f" -- {err.short}", fg='red'), err=True)
    click.echo("  Running WITHOUT it: none of its settings apply (database, collectors, "
               "roles, labs). Details: nomad config check", err=True)


def resolve_config_path() -> str:
    """Find config file: user path first, then system path (nomad.config)."""
    from nomad.config import DEFAULT_CONFIG_PATHS, find_config
    found = find_config()
    return str(found or DEFAULT_CONFIG_PATHS[0])  # user path even if missing


def get_db_path(config: dict[str, Any]) -> Path:
    """Get database path from config.

    Resolution:
      1. [database].path — if absolute, use as-is; if relative, join with data_dir
      2. Fall back to data_dir / nomad.db

    A leading ~ in either is the home directory. It used to be taken as a
    directory named "~" under wherever nomad ran (cron: the home directory),
    so the database went to ~/~/.local/share/nomad/nomad.db.
    """
    default_data = str(Path.home() / '.local' / 'share' / 'nomad')
    data_dir = Path(config.get('general', {}).get('data_dir', default_data)).expanduser()

    db_path_str = config.get('database', {}).get('path', '')
    if db_path_str:
        db_path = Path(db_path_str).expanduser()
        if db_path.is_absolute():
            return db_path
        return data_dir / db_path

    return data_dir / 'nomad.db'


def _get_version():
    try:
        from importlib.metadata import version as pkg_version
        return pkg_version('nomad-hpc')
    except Exception:
        return 'dev'


@click.group()
@click.version_option(version=_get_version(), prog_name='nomad')
@click.option('-c', '--config', 'config_path',
              type=click.Path(),
              default=None,
              help='Path to config file')
@click.option('-v', '--verbose', is_flag=True, help='Enable debug logging')
@click.pass_context
def cli(ctx: click.Context, config_path: str, verbose: bool) -> None:
    """NØMAÐ - NØde Monitoring And Ðiagnostics
    
    Lightweight HPC monitoring and prediction tool.
    """
    ctx.ensure_object(dict)

    if verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    # A service account's $SHELL is often /sbin/nologin, through which ssh
    # can't run a ProxyJump: /bin/sh for this run's ssh and scp (1.17.3).
    from nomad.shell_env import fix_shell
    replaced = fix_shell()
    if replaced is not None:
        logging.getLogger(__name__).debug("SHELL=%r can't run ssh's ProxyJump; using /bin/sh", replaced)

    # A visitor's demo (1.87.0) reads its own copy's nomad.toml, never the
    # hub's: it runs as an account that is to hold nothing else.
    if ctx.invoked_subcommand == 'demo-visit' and config_path is None:
        ctx.obj.update(config={}, config_path=None, config_target='', config_error=None)
        return

    # Try to load config, but don't fail if not found
    if config_path is None:
        config_path = resolve_config_path()
    config_file = Path(config_path)
    # The file `nomad lab` edits: this one, even if it doesn't exist yet or
    # doesn't load -- never the packaged default the fallback below reads.
    ctx.obj['config_target'] = str(config_file.expanduser())
    ctx.obj['config_error'] = None
    if config_file.exists():
        try:
            ctx.obj['config'] = load_config(config_file)
            ctx.obj['config_path'] = config_path
        except Exception as exc:
            from nomad.config import ConfigError
            from nomad.config.problems import unreadable
            ctx.obj['config'] = {}
            ctx.obj['config_path'] = None
            ctx.obj['config_error'] = (exc if isinstance(exc, ConfigError) else
                                       unreadable(config_file, exc) if isinstance(exc, OSError)
                                       else ConfigError(config_file, str(exc)))
            # Out loud, on stderr (cron mails it; $(...) doesn't capture it):
            # running on with none of the file's settings is otherwise silent.
            # These commands say so themselves, in their own terms.
            if ctx.invoked_subcommand not in ('config', 'console', 'lab', 'machine', 'syscheck'):
                _warn_config_unreadable(ctx.obj['config_error'])
    else:
        # No user/system config: fall back to the packaged default so shipped
        # defaults (e.g. [energy]) are honored instead of an empty config.
        try:
            from nomad.config import get_default_config_path
            default_path = get_default_config_path()
            if default_path.exists():
                ctx.obj['config'] = load_config(default_path)
                ctx.obj['config_path'] = str(default_path)
            else:
                ctx.obj['config'] = {}
                ctx.obj['config_path'] = None
        except Exception:
            ctx.obj['config'] = {}
            ctx.obj['config_path'] = None

@cli.command()
@click.option('--collector', '-C', multiple=True, help='Specific collectors to run')
@click.option('--once', is_flag=True, help='Run once and exit')
@click.option('--interval', '-i', type=int, default=60, help='Collection interval (seconds)')
@click.option('--db', type=click.Path(), help='Database path override')
@click.pass_context
def collect(ctx: click.Context, collector: tuple, once: bool, interval: int, db: str) -> None:
    """Run data collectors.
    
    By default, runs all enabled collectors continuously.
    Use --once to run a single collection cycle.
    """
    config = ctx.obj['config']

    # Determine database path
    if db:
        db_path = Path(db).expanduser()
    else:
        db_path = get_db_path(config)

    # Ensure database schema exists
    from nomad.db import ensure_database
    ensure_database(db_path)

    click.echo(f"Database: {db_path}")

    # Initialize the alert dispatcher so collectors can dispatch alerts.
    # Without this, send_alert() calls from collectors (e.g. node_state's
    # _dispatch_state_alerts) silently no-op because the global _dispatcher
    # remains None. Discovered 2026-05-20 when production drains generated
    # zero alerts despite the collector observing them every 5 minutes.
    try:
        from nomad.alerts import init_dispatcher
        dispatcher = init_dispatcher(config)
        # Alerts, and what has been raised (alert_state), go to the database
        # this run collects into -- also without [database] path, or --db.
        dispatcher.db_path = str(db_path)
        if dispatcher.backends:
            backend_names = [b.__class__.__name__ for b in dispatcher.backends]
            click.echo(
                f"Alert dispatcher initialized: {len(dispatcher.backends)} "
                f"backend(s) ({', '.join(backend_names)})"
            )
        else:
            click.echo(
                "Alert dispatcher initialized (no backends configured -- "
                "collectors will record events but won't send notifications)"
            )
    except Exception as e:
        # Dispatcher init must not crash collection. Alerts are a
        # notification feature, not load-bearing for data collection.
        click.echo(click.style(
            f"Warning: could not initialize alert dispatcher: {e}",
            fg="yellow",
        ))
        click.echo(
            "Collectors will run but alerts will not be dispatched. "
            "Check [alerts.*] configuration in nomad.toml."
        )

    # Which collectors run here: nomad.collectors.plan decides, the same
    # answer `nomad collectors` explains. (A fixed list here used to leave
    # out storage and network_perf, so enabling them did nothing.)
    from nomad.collectors.plan import build
    # The alert check after each collector reads its thresholds from the
    # registry's config, which nothing used to set: [alerts.thresholds] in
    # nomad.toml was never read, and every site alerted at 80/95%.
    from nomad.collectors.base import registry as _registry
    _registry._config = config
    try:
        collectors, planned = build(config, db_path, only=collector)
    except ValueError as e:
        raise click.ClickException(str(e))

    if not collectors:
        raise click.ClickException("No collectors enabled")

    running_names = [c.name for c in collectors]
    click.echo(f"Running collectors: {running_names}")
    off = [p.name for p in planned if not p.enabled and p.name not in running_names]
    if off:
        click.echo(f"Not enabled here: {off}")

    if once:
        # Single collection cycle
        for c in collectors:
            result = c.run()
            status = click.style('✓', fg='green') if result.success else click.style('✗', fg='red')
            why = result.error_message or result.note
            click.echo(f"  {status} {c.name}: {result.records_collected} records"
                       + (f" -- {why}" if why else ""))
        _expire_change_log(db_path)
        _watch_hub(db_path, config)
    else:
        # Continuous collection
        click.echo(f"Starting continuous collection (interval: {interval}s)")
        click.echo("Press Ctrl+C to stop")

        try:
            while True:
                for c in collectors:
                    result = c.run()
                    status = '✓' if result.success else '✗'
                    why = result.error_message or result.note
                    click.echo(f"[{datetime.now():%H:%M:%S}] {status} {c.name}: "
                               f"{result.records_collected} records"
                               + (f" -- {why}" if why else ""))
                _expire_change_log(db_path)
                _watch_hub(db_path, config)

                time.sleep(interval)
        except KeyboardInterrupt:
            click.echo("\nStopping collectors")


def _expire_change_log(db_path) -> None:
    """The change log a hub's incremental sync keeps in this database (see
    nomad.db.delta_site), taken out once no hub has read it for a week: a
    site taken out of the hub's [hub] sites, or a hub retired, would leave it
    growing forever. Never stops collection."""
    try:
        from nomad.db import delta_site
        conn = sqlite3.connect(str(db_path), timeout=5, isolation_level=None)
        try:
            done = delta_site.expire(conn)
        finally:
            conn.close()
        if done:
            click.echo(f"The change log for a hub's sync {done}: no hub has read it for "
                       f"{delta_site.EXPIRE_DAYS} days" if done == "removed" else
                       f"The change log for a hub's sync {done}: it grew too long unread")
    except Exception as e:
        logging.getLogger(__name__).debug(f"change log not checked: {e}")


def _watch_hub(db_path, config) -> None:
    """After a site's collection: say so when a hub that read this site
    regularly has stopped (nomad.hub_watch, 1.37.0). Never stops collection."""
    try:
        from nomad.hub_watch import watch
        for item in watch(db_path, config):
            click.echo(click.style(f"  ! {item['message']}", fg="yellow"))
    except Exception as e:
        logging.getLogger(__name__).debug(f"hub not watched: {e}")


@cli.command('collectors')
@click.option('--db', type=click.Path(), help='Database to read (default: this host\'s; '
              'a hub\'s combined.db shows every site)')
@click.option('--days', type=int, default=7, show_default=True, help='Window for run counts')
@click.pass_context
def collectors_cmd(ctx: click.Context, db: str, days: int) -> None:
    """Which collectors run here, why, and whether they collect anything.

    On a site: every collector nomad has, whether this host's config turns
    it on, what it needs that this host lacks, and how its runs went
    (from collection_log). On the hub (--db combined.db): how each site's
    collectors ran.
    """
    from nomad.collectors import plan as plan_mod
    from nomad.collectors import status

    config = ctx.obj['config']
    db_path = Path(db).expanduser() if db else get_db_path(config)
    stats, hub_sites = {}, []
    if db_path.exists():
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            stats = status.read(conn, days)
            hub_sites = status.sites(conn)
        finally:
            conn.close()

    if hub_sites:
        click.echo(f"Collectors at each site, last {days} days ({db_path})")
        for site in hub_sites:
            click.echo(f"\n{site}")
            order = [sp.logged_as for sp in plan_mod.SPECS]
            names = sorted({k for (s, k) in stats if s == site},
                           key=lambda n: (order.index(n) if n in order else 99, n))
            for name in names:
                st = stats[(site, name)]
                flag = "" if st.working and not st.now_message else \
                    click.style("  <--", fg="yellow")
                click.echo(f"  {name:13} {st.summary()}{flag}")
                if st.last_message and not st.working:
                    click.echo(f"  {'':13} {st.last_message[:100]}")
                elif st.now_message:
                    click.echo(f"  {'':13} now: {st.now_message[:100]}")
            missing = [sp.name for sp in plan_mod.SPECS if (site, sp.logged_as) not in stats]
            click.echo(f"  {'not run:':13} {', '.join(missing) or '-'}")
        return

    import socket
    from nomad.config import resolve_cluster_name
    planned = plan_mod.plan(config)
    click.echo(f"Collectors on {socket.gethostname()} (site {resolve_cluster_name(config)})")
    click.echo(f"  config:   {ctx.obj.get('config_path') or '(none found: built-in defaults)'}")
    click.echo(f"  database: {db_path}{'' if db_path.exists() else ' (not created yet)'}")
    click.echo("")
    needs_config = {"storage": "storage_devices", "network_perf": "network_tests",
                    "workstation": "workstations"}
    problems = []
    for p in planned:
        st = stats.get((None, p.spec.logged_as))
        state = click.style("on ", fg="green") if p.enabled else "off"
        line = f"  {p.name:13} {state}  {p.why}"
        click.echo(line)
        if p.enabled:
            missing = p.missing()
            key = needs_config.get(p.name)
            if key and not p.config.get(key):
                missing.append(f"a {key} list in [collectors.{p.name}]")
            if missing:
                problems.append(f"{p.name} needs {', '.join(missing)}")
                click.echo(f"  {'':13}      needs: {', '.join(missing)}")
            if st:
                click.echo(f"  {'':13}      {st.summary()}")
                if st.last_message and not st.working:
                    click.echo(f"  {'':13}      {st.last_message[:100]}")
                elif st.now_message:
                    click.echo(f"  {'':13}      now: {st.now_message[:100]}")
            else:
                click.echo(f"  {'':13}      no runs logged in the last {days} days")
        else:
            click.echo(f"  {'':13}      for: {p.spec.where}")
        for w in p.warnings:
            problems.append(f"{p.name}: {w}")

    listed = plan_mod.unused_enabled_list(config)
    if listed is not None:
        click.echo("")
        click.echo("Note: the list [collectors] enabled = " + str(listed) + " is not read. "
                   "Each collector's own [collectors.<name>] enabled = true/false decides; "
                   "the ones marked 'on by default' run unless turned off there.")
    if problems:
        click.echo("")
        click.echo(click.style("To look at:", bold=True))
        for item in problems:
            click.echo(f"  - {item}")


@cli.command('temps')
@click.option('--host', 'hosts', multiple=True, help='Only this host (more than once for several).')
@click.option('--hours', default=24, show_default=True, type=click.IntRange(0, 24 * 400),
              help='How far back the hourly history goes (0: none).')
@click.option('--all-sensors', is_flag=True, help="Every sensor (each core's too), and every sensor's history.")
@click.option('--brief', is_flag=True, help='One line a host: its CPU now, and its hottest other sensor.')
@click.option('--check', is_flag=True, help='Check the CPU readings against [alerts.temps] now, and say '
              'what would be raised.')
@click.option('--warning', type=float, help='With --check: this warning limit (°C) instead.')
@click.option('--critical', type=float, help='With --check: this critical limit (°C) instead.')
@click.option('--sustain', type=float, help='With --check: this many minutes instead.')
@click.option('--send', is_flag=True, help='With --check: send what it finds, through [alerts] (a test).')
@click.option('--db', type=click.Path(dir_okay=False), help="Database (default: this host's).")
@click.pass_context
def temps_cmd(ctx, hosts, hours, all_sensors, brief, check, warning, critical, sustain, send, db):
    """Hardware temperatures the temps collector read (1.25.6).

    \b
    nomad temps                              each host's sensors now, and the CPU's last 24 hours
    nomad temps --host H --hours 168         a week, hour by hour, day and night
    nomad temps --brief                      one line a host (a cluster's nodes)
    nomad temps --check --warning 70 --send  test the alert: what it would raise, sent

    The CPU is its package's own sensor (k10temp Tctl, coretemp Package id).
    Each hour: the lowest, mean and highest reading."""
    from nomad.collectors import temps as T
    config = ctx.obj['config']
    path = Path(db).expanduser() if db else get_db_path(config)
    if not path.exists():
        raise click.ClickException(f"no database at {path}")
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        now_rows = T.latest(conn)
        if hosts:
            now_rows = [r for r in now_rows if r[0] in hosts or r[0].split(".")[0] in hosts]
        if not now_rows:
            raise click.ClickException(
                "no temperatures here yet" + (f" for {', '.join(hosts)}" if hosts else "") +
                f" ({path}): [collectors.temps] enabled, with hosts, and nomad collect -C temps")
        by_node: dict = {}
        for r in now_rows:
            by_node.setdefault(r[0], []).append(r)
        alerts = (config.get("alerts") or {}).get("temps") or {}
        now = datetime.now()
        for node, rs in by_node.items():
            rows = [{"node": n, "chip": c, "sensor": se, "label": la, "temp_c": t, "timestamp": ts}
                    for n, c, se, la, t, ts in rs]
            cpus = T.cpu_sensor(rows)
            rule = T.rules(alerts, node)
            last = max(r["timestamp"] for r in rows)
            if brief:
                cpu = max(cpus, key=lambda r: r["temp_c"]) if cpus else None
                rest = [r for r in rows if r not in cpus and not (r["label"] or "").startswith("Core ")]
                hot = max(rest, key=lambda r: r["temp_c"]) if rest else None
                cpu_text = f"CPU {cpu['temp_c']:5.1f} °C" if cpu else "CPU     ?   "
                click.echo(f"{node:<24} {cpu_text}   " + (f"hottest other: {hot['chip']} "
                           f"{hot['label'] or hot['sensor']} {hot['temp_c']:g} °C" if hot else "") +
                           f"   (read {last[11:16]})")
                if not check:
                    continue
            try:
                ago = int((now - datetime.fromisoformat(last)).total_seconds())
                ago_text = f"{ago} s ago" if ago < 120 else f"{ago // 60} min ago"
            except ValueError:
                ago_text = "?"
            if not brief:
                click.echo(click.style(node, bold=True) + f"  (read {last[11:19]}, {ago_text})")
            for r in sorted(rows, key=lambda r: (r not in cpus, r["chip"], r["sensor"])):
                if brief or (not all_sensors and r not in cpus and (r["label"] or "").startswith("Core ")):
                    continue                                   # each core's: --all-sensors
                tag = "CPU" if r in cpus else "   "
                limits = (f"   alerts: warning {rule['warning']:g}, critical {rule['critical']:g} °C, for "
                          f"{rule['sustain_minutes']:g} min" + ("" if rule["enabled"] else " (off)")) \
                    if r in cpus else ""
                click.echo(f"  {tag}  {r['chip'] + ' ' + (r['label'] or r['sensor']):<28} {r['temp_c']:6.1f} °C"
                           + limits)
            for r in ([] if brief or hours == 0 else rows if all_sensors else cpus):
                hist = T.hourly(conn, node, r["chip"], r["sensor"], now - timedelta(hours=hours))
                if not hist:
                    continue
                name = f"{r['chip']} {r['label'] or r['sensor']}"
                click.echo(f"  Last {hours} hours, {name} (each hour: lowest, mean, highest °C):")
                for hour, lo, avg, hi, n in hist:
                    t = datetime.fromisoformat(hour)
                    click.echo(f"    {t:%a %d %b %H:00}   {lo:5.1f}  {avg:5.1f}  {hi:5.1f}   ({n} readings)")
                day = [h for h in hist if 8 <= datetime.fromisoformat(h[0]).hour < 20]
                night = [h for h in hist if not 8 <= datetime.fromisoformat(h[0]).hour < 20]
                for word, part in (("day (08-20)", day), ("night (20-08)", night)):
                    if part:
                        n = sum(h[4] for h in part)
                        mean = sum(h[2] * h[4] for h in part) / n if n else 0
                        click.echo(f"    {word}: {min(h[1] for h in part):.1f}-{max(h[3] for h in part):.1f} °C, "
                                   f"mean {mean:.1f}")
            if check:
                over = dict(rule)
                for key, v in (("warning", warning), ("critical", critical), ("sustain_minutes", sustain)):
                    if v is not None:
                        over[key] = float(v)
                found = [f for f in (T.check_cpu(path, node, c, over, rows, now) for c in cpus) if f]
                if not cpus:
                    click.echo("  check: no CPU package sensor read here")
                for f in found:
                    click.echo(f"  check: {f['severity']}: {f['message']}")
                    if send:
                        from nomad.alerts import init_dispatcher, send_alert
                        d = init_dispatcher(config)
                        d.db_path = str(path)
                        order = {"info": 0, "warning": 1, "critical": 2}
                        if not getattr(d, "backends", None):
                            click.echo("  not sent: no alert backends here ([alerts.email] enabled = false, or "
                                       "none set up): nomad test-alerts --email says more")
                        elif order.get(f["severity"], 0) < order.get(getattr(d, "min_severity", "warning"), 1):
                            click.echo(f"  not sent: {f['severity']} is below [alerts] min_severity "
                                       f"({d.min_severity}) here")
                        else:
                            sent = send_alert(severity=f["severity"], source="temps", host=node, test=True,
                                              subject="CPU temperature (a test: nomad temps --check --send)",
                                              message="(A test, from nomad temps --check --send.) " + f["message"],
                                              details=f["details"])
                            said = ", ".join(f"{k} {'sent' if v else 'FAILED'}" for k, v in (sent or {}).items())
                            click.echo(f"  sent: {said}" if said else "  not sent (see the log above)")
                if cpus and not found:
                    click.echo(f"  check: nothing to raise (warning {over['warning']:g}, critical "
                               f"{over['critical']:g} °C, for {over['sustain_minutes']:g} min)")
    finally:
        conn.close()


@cli.command('templates')
@click.option('--site', required=True, help='The site whose templates and modules to show.')
@click.option('--hub', 'on_hub', is_flag=True, help="Its modules from the hub's combined database (every site's).")
@click.option('--make', 'program', help='Write the script for this program (with --input).')
@click.option('--input', 'input_path', help='With --make: the input file (or folder of inputs), a full path.')
@click.option('--module', help='With --make: this version (default: the one chosen first).')
@click.option('--choose', 'choices', multiple=True, metavar='OPTION=N',
              help="With --make: this choice of an option (its number, from 1, or its label; more than once).")
@click.option('--check', is_flag=True,
              help="Make every program's script, every way its options can be chosen (nothing saved); fail if one "
                   "can't be made.")
@click.option('--db', type=click.Path(dir_okay=False), help="Database the module list is in (default: this host's).")
@click.pass_context
def templates_cmd(ctx, site, on_hub, program, input_path, module, choices, check, db):
    """The job script templates a site offers (1.26.0): [[submit.templates]].

    \b
    nomad templates --site hpc1 --hub          each program, its versions there, the one chosen first,
                                                 its options (1.29.0) and their choices
    nomad templates --site hpc1 --hub --make Gaussian --input /home/me/water.gjf
                                                 the script it would write (nothing is saved)
    nomad templates --site hpc1 --hub --make CP2K --input /home/me/h2o.inp --choose parallel=2
    nomad templates --site hpc1 --hub --check  every script each template can make, made (for its staff)

    The versions are the cluster's own modules ([collectors.modules] there)."""
    from nomad.collectors.modules import available
    from nomad.submit import templates as TT
    config = ctx.obj['config']
    if db:
        path = Path(db).expanduser()
    elif on_hub:
        from nomad.config import combined_db_path
        path = combined_db_path(((config.get("hub") or {}) if isinstance(config.get("hub"), dict) else {})
                                .get("output_db"))
    else:
        path = get_db_path(config)
    mods = []
    if path.exists():
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            mods = available(conn, site if on_hub else None)
        finally:
            conn.close()
    got = TT.offer(config, site, mods)
    if check:
        made, failed = TT.check_all(config, site, mods)
        for problem in got["problems"]:
            if problem not in failed:
                click.echo(f"  ! {problem}")
        for f in failed:
            click.echo(f"  ! {f}")
        click.echo(f"{site}: {made} script(s) made from {len(got['programs'])} template(s); "
                   + (f"{len(failed)} couldn't be" if failed else "every one could be"))
        if failed:
            raise SystemExit(1)
        return
    if program:
        if not input_path:
            raise click.ClickException("--make needs --input (a full path)")
        prog = next((p for p in got["programs"] if p["program"].lower() == program.lower()), None)
        if prog is None:
            raise click.ClickException(f"{site} offers no {program} template"
                                       + (f": {'; '.join(got['problems'])}" if got["problems"] else ""))
        choose = {}
        for c in choices:
            k, eq, v = c.partition("=")
            if not eq or not k.strip() or not v.strip():
                raise click.ClickException(f"--choose {c!r}: OPTION=N (its number, from 1, or its label)")
            choose[k.strip()] = v.strip()
        try:
            made = TT.make(config, site, prog["program"], module=module or prog["choose"], input_path=input_path,
                           available=mods, choose=choose)
        except TT.TemplateError as e:
            raise click.ClickException(str(e)) from None
        click.echo(f"# would be saved as {made['path']}" + (f"; writes {', '.join(made['outputs'])}"
                                                             if made["outputs"] else ""))
        click.echo(made["text"], nl=False)
        return
    settings = got["settings"]
    click.echo(f"{site}: {len(got['programs'])} program(s); {len(mods)} module(s) known"
               + (f"; module use {', '.join(settings['module_paths'])}" if settings["module_paths"] else ""))
    for p in got["programs"]:
        what = f"inputs {', '.join(p['inputs'])}" if p["inputs"] else f"a folder holding {p['folder']}"
        click.echo(f"  {p['program']:<12} {what}; {p['cpus']} CPUs, {p['mem']}, {p['time']}"
                   + (f", {p['gpus']} GPU(s)" if p["gpus"] else "") + (f", {p['partition']}" if p["partition"] else ""))
        click.echo(f"    versions: {', '.join(p['versions'])}  (first: {p['choose']})")
        for o in p.get("options") or []:
            click.echo(f"    {o['label']} (--choose {o['name']}=N): "
                       + "; ".join(f"{i}. {c['label']}" for i, c in enumerate(o["choices"], 1)))
    for problem in got["problems"]:
        click.echo(f"  ! {problem}")


@cli.command('clock')
@click.option('--host', 'hosts', multiple=True, help='Only this host (more than once for several).')
@click.option('--history', default=0, show_default=True, type=click.IntRange(0, 1000),
              help="Each host's last readings too (this many).")
@click.option('--hub', 'on_hub', is_flag=True, help="The hub's combined database (every site's), as nomad sync writes it.")
@click.option('--site', help="With --hub: only this site's hosts.")
@click.option('--check', is_flag=True, help='Say what would be alerted now, as [alerts.clock] has it.')
@click.option('--send', is_flag=True, help='With --check: send it, through [alerts] (a test).')
@click.option('--db', type=click.Path(dir_okay=False), help="Database (default: this host's).")
@click.pass_context
def clock_cmd(ctx, hosts, history, on_hub, site, check, send, db):
    """How fast each CPU really runs when busy (1.27.0): a CPU braked far
    below its clock (a power supply lost, PROCHOT) is said here.

    \b
    nomad clock                        each host: its clock busy, what it should give, throttled since
    nomad clock --host node02 --history 10
    nomad clock --check --send         what would be alerted now, sent as a test
    nomad clock --hub --site hpc2   a site's, on the hub

    The clock collector reads each host's CPU cycle counter over a short busy
    loop ([collectors.clock])."""
    from nomad.collectors import clock as C
    config = ctx.obj['config']
    if db:
        path = Path(db).expanduser()
    elif on_hub:
        from nomad.config import combined_db_path
        path = combined_db_path(((config.get("hub") or {}) if isinstance(config.get("hub"), dict) else {})
                                .get("output_db"))
    else:
        path = get_db_path(config)
    if not path.exists():
        raise click.ClickException(f"no database at {path}")
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    rules = (config.get("alerts") or {}).get("clock") or {}
    rules = rules if isinstance(rules, dict) else {}
    try:
        try:
            rows = C.hosts_now(conn, site=site if on_hub or db else None)
        except sqlite3.Error:
            rows = []
        if hosts:
            rows = [r for r in rows if r["node"] in hosts or r["node"].split(".")[0] in hosts]
        if not rows:
            raise click.ClickException("no clock readings here yet" + (f" for {', '.join(hosts)}" if hosts else "")
                                       + f" ({path}): [collectors.clock] and nomad collect -C clock --once")
        now = datetime.now()
        items = []
        for r in rows:
            where = f" at {r['source_site']}" if r.get("source_site") and not site else ""
            try:
                ago = int((now - datetime.fromisoformat(r["read_at"])).total_seconds() // 60)
                ago_text = f"{ago} min ago" if ago < 180 else r["read_at"][:16].replace("T", " ")
            except (TypeError, ValueError):
                ago_text = "?"
            if r.get("measure") == "mhz" and r.get("mhz"):
                now_text = f"{r['mhz']} MHz busy"
            elif r.get("sha_mbps"):
                now_text = f"{r['sha_mbps']:g} MB/s sha256 (no cycle counter)"
            else:
                now_text = "no reading"
            ref = (f", {r['ratio']:.0%} of {r['reference']:g} ({r['basis']})" if r.get("ratio") is not None
                   and r.get("reference") else ", nothing yet to compare it with")
            if r.get("throttled"):
                label = click.style("THROTTLED", fg="red" if r.get("severity") == "critical" else "yellow", bold=True)
            elif r.get("low_since"):
                label = click.style("low      ", fg="yellow")
            else:
                label = "ok       "
            click.echo(f"{r['node'] + where:<22} {label} {now_text}{ref}; read {ago_text}")
            if r.get("low_since"):
                click.echo(f"  low since {r['low_since'][:16].replace('T', ' ')}: {r.get('problem') or ''}")
            supplies, unread = C.power_of(conn, r["node"], r.get("source_site"))
            if supplies:
                click.echo("  its power: " + "; ".join(supplies))
            elif unread and r.get("low_since"):
                click.echo(f"  its power: {unread}")
            if r.get("model"):
                click.echo(f"  {r['model']}" + (f", governor {r['governor']}" if r.get("governor") else ""))
            if history:
                cols = {x[1] for x in conn.execute("PRAGMA table_info(cpu_clock)")}
                by = " AND source_site = ?" if "source_site" in cols and r.get("source_site") else ""
                args = (r["node"], r["source_site"]) if by else (r["node"],)
                for t, mhz, sha, low in conn.execute(
                        f"SELECT timestamp, mhz, sha_mbps, low FROM cpu_clock WHERE node = ?{by} "
                        "ORDER BY timestamp DESC LIMIT ?", (*args, history)):
                    click.echo(f"    {t[:16].replace('T', ' ')}  " + (f"{mhz} MHz" if mhz else f"{sha:g} MB/s")
                               + ("  low" if low else ""))
            rule = C.rules(rules, r["node"])
            if r.get("throttled") and rule["enabled"]:
                items.append(C.alert_item(r["node"], r, supplies, unread, where))
        if check and rules.get("enabled") is False:
            click.echo("\ncheck: [alerts.clock] enabled = false: nothing is alerted")
        elif check:
            click.echo("")
            if not items:
                click.echo("check: nothing to alert now")
            for it in items:
                click.echo(f"check: {it['severity']}: {it['subject']}: {it['message']}")
                if send:
                    from nomad.alerts import init_dispatcher, send_alert
                    d = init_dispatcher(config)
                    d.db_path = str(path)
                    order = {"info": 0, "warning": 1, "critical": 2}
                    if not getattr(d, "backends", None):
                        click.echo("  not sent: no alert backends here: nomad test-alerts --email says more")
                    elif order.get(it["severity"], 0) < order.get(getattr(d, "min_severity", "warning"), 1):
                        click.echo(f"  not sent: {it['severity']} is below [alerts] min_severity ({d.min_severity})")
                    else:
                        sent = send_alert(severity=it["severity"], source="clock", host=it["host"], test=True,
                                          subject=f"{it['subject']} (a test: nomad clock --check --send)",
                                          message="(A test, from nomad clock --check --send.) " + it["message"],
                                          details=it["details"])
                        said = ", ".join(f"{k} {'sent' if v else 'FAILED'}" for k, v in (sent or {}).items())
                        click.echo(f"  sent: {said}" if said else "  not sent (see the log above)")
    finally:
        conn.close()


@cli.command('power')
@click.option('--host', 'hosts', multiple=True, help='Only this host (more than once for several).')
@click.option('--all', 'all_sensors', is_flag=True, help='Every sensor read, not only what is wrong and the supplies.')
@click.option('--events', default=10, show_default=True, type=click.IntRange(0, 10000),
              help="The boards' last log entries shown (0: none).")
@click.option('--hub', 'on_hub', is_flag=True, help="The hub's combined database (every site's), as nomad sync writes it.")
@click.option('--site', help="With --hub: only this site's hosts.")
@click.option('--check', is_flag=True, help='Say what would be alerted now, as [alerts.power] has it.')
@click.option('--send', is_flag=True, help='With --check: send it, through [alerts] (a test).')
@click.option('--db', type=click.Path(dir_okay=False), help="Database (default: this host's).")
@click.pass_context
def power_cmd(ctx, hosts, all_sensors, events, on_hub, site, check, send, db):
    """Power supplies, voltages and fans, as the boards read them (1.25.8).

    \b
    nomad power                       each host: what is wrong, its supplies, its log
    nomad power --host gpu09 --all    every sensor of one host
    nomad power --check --send        what would be alerted now, sent as a test
    nomad power --hub --site hpc3    a site's, on the hub

    The power collector reads them from the root helper's file
    (scripts/power_root_probe.py, run by root's cron)."""
    import json as _json
    from nomad.collectors import power as P
    config = ctx.obj['config']
    if db:
        path = Path(db).expanduser()
    elif on_hub:
        from nomad.config import combined_db_path
        path = combined_db_path(((config.get("hub") or {}) if isinstance(config.get("hub"), dict) else {})
                                .get("output_db"))
    else:
        path = get_db_path(config)
    if not path.exists():
        raise click.ClickException(f"no database at {path}")
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    rules = (config.get("alerts") or {}).get("power") or {}
    rules = rules if isinstance(rules, dict) else {}
    try:
        try:
            rows = P.hosts_now(conn, site=site)
        except sqlite3.Error:
            rows = []
        if hosts:
            rows = [r for r in rows if r[0] in hosts or r[0].split(".")[0] in hosts]
        if not rows:
            raise click.ClickException(
                "no power readings here yet" + (f" for {', '.join(hosts)}" if hosts else "")
                + f" ({path}): the root helper's cron, [collectors.power] files, and nomad collect -C power")
        scols = {r[1] for r in conn.execute("PRAGMA table_info(power_sensors)")}
        by_site = "source_site" in scols
        now = datetime.now()
        found_all = []
        for r in rows:
            node, read_at, error, n_sensors, n_problems, severity, sel_entries, notes = r[:8]
            where = f" at {r[8]}" if len(r) > 8 and r[8] and not site else ""
            try:
                ago = int((now - datetime.fromisoformat(read_at)).total_seconds() // 60)
                ago_text = f"{read_at[11:16]}, {ago} min ago" if ago < 180 else f"{read_at[:16].replace('T', ' ')}"
            except (TypeError, ValueError):
                ago_text = "?"
            row_site = r[8] if len(r) > 8 else None
            args = (node, row_site) if by_site else (node,)
            sensors = conn.execute(
                "SELECT sensor, type, kind, status, reading, unit, state, severity, problem, subject FROM power_sensors "
                "WHERE node = ?" + (" AND source_site = ?" if by_site else "")
                + " ORDER BY CASE type WHEN 'Power Supply' THEN 0 WHEN 'Power Unit' THEN 1 WHEN 'Voltage' THEN 2 "
                "WHEN 'Current' THEN 3 ELSE 4 END, state IS NULL, sensor",
                args).fetchall()
            loose = []
            try:
                hp = conn.execute("SELECT host_problems FROM power_hosts WHERE node = ?"
                                  + (" AND source_site = ?" if by_site else ""), args).fetchone()
                loose = [p for p in _json.loads((hp or [None])[0] or "[]") if isinstance(p, dict)]
            except (sqlite3.Error, ValueError):
                pass
            mine = [{"sensor": s[0], "subject": s[9], "severity": s[7], "problem": s[8]}
                    for s in sensors if s[7] and not P.ignored(rules, node, s[0])
                    and not (s[9] == "fans" and rules.get("fans") is False)]
            mine += [dict(p, sensor=None) for p in loose
                     if not any(P.ignored(rules, node, x) for x in (p.get("sensors") or ()))]
            if error and ("/dev/ipmi" in str(error) or "could not open device" in str(error).lower()):
                # 1.27.0: no board controller reachable in-band is not a healthy board: its supplies aren't seen
                click.echo(f"{node + where:<22} {click.style('NOT WATCHED', fg='yellow', bold=True)} its board "
                           f"can't be read in-band ({ago_text}: {error}): its supplies aren't seen from here "
                           "(the clock collector still sees a CPU braked for lack of power)")
            elif error:
                click.echo(f"{node + where:<22} not read ({ago_text}): {error}")
            else:
                # as the rules here judge it ([alerts.power] ignore, fans), not as the site stored it
                worst = max((p["severity"] for p in mine), key=lambda x: P.RANK.get(x, 0), default=None)
                label = {"critical": click.style("CRITICAL", fg="red", bold=True),
                         "warning": click.style("WARNING ", fg="yellow", bold=True)}.get(worst, "ok      ")
                click.echo(f"{node + where:<22} {label} read {ago_text}")
            for subject in P.SUBJECTS:
                said = [p["problem"] for p in mine if p["subject"] == subject]
                if said:
                    click.echo(f"  {subject}{' (when last read)' if error else ''}: " + "; ".join(said))
            if error:
                continue
            watts = [(s[0], s[4]) for s in sensors if s[2] == "power_supply"
                     and ((s[5] or "").lower() == "watts" or s[4] is None and s[6] is None)]
            if watts and all(v is None for _n, v in watts):
                click.echo(f"  supplies: {', '.join(n for n, _v in watts)}: no reading (the board gets no "
                           "figure from them: supplies that don't report their power, or that are off)")
            elif watts:
                click.echo("  supplies: " + ", ".join(f"{n} {v:g} W" if v is not None else f"{n} no reading"
                                                      for n, v in watts))
            if all_sensors:
                for s in sensors:
                    value = s[6] if s[6] is not None else (f"{s[4]:g} {s[5] or ''}".strip()
                                                           if s[4] is not None else "no reading")
                    click.echo(f"    {s[1] or '':<13} {s[0]:<18} {s[3] or '':<4} {value}"
                               + (f"   <- {s[7]}" if s[7] else ""))
            if sel_entries is not None:
                full = conn.execute("SELECT sel_overflow, sel_used_pct FROM power_hosts WHERE node = ?"
                                    + (" AND source_site = ?" if by_site else ""), args).fetchone() or (0, None)
                click.echo(f"  board log: {sel_entries} entr{'y' if sel_entries == 1 else 'ies'}"
                           + (" (FULL: the board logs nothing new until it is cleared: ipmitool sel clear, "
                              "after nomad has read it)" if full[0] else
                              f" ({full[1]}% full)" if full[1] and full[1] >= 75 else ""))
            if notes:
                click.echo(f"  notes: {notes}")
            found_all += [(node, mine)]
        if events:
            ecols = {r[1] for r in conn.execute("PRAGMA table_info(power_events)")}
            if ecols:
                where, args = [], []
                if hosts:
                    where.append(f"node IN ({','.join('?' * len(hosts))})")
                    args += list(hosts)
                if site and "source_site" in ecols:
                    where.append("source_site = ?")
                    args.append(site)
                got = conn.execute(
                    "SELECT node, logged, sensor, event, direction, detail, severity, history FROM power_events"
                    + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY first_seen DESC, id DESC LIMIT ?",
                    args + [events]).fetchall()
                if got:
                    click.echo(f"\nThe boards' last log entries ({len(got)}, newest first; * = alerted kind, "
                               "h = already in the log at the first read):")
                    for node, logged, sensor, event, direction, detail, sev, hist in got:
                        click.echo(f"  {'*' if sev else ' '}{'h' if hist else ' '} {node:<10} {logged or '':<20} "
                                   f"{sensor or '':<28} {event or ''}" + (f" ({direction})" if direction else "")
                                   + (f" {detail}" if detail else ""))
        if check and rules.get("enabled") is False:
            click.echo("\ncheck: [alerts.power] enabled = false: nothing is alerted")
        elif check:
            items = [it for node, mine in found_all for it in P.alert_items(node, mine)]
            click.echo("")
            if not items:
                click.echo("check: nothing to alert now")
            for it in items:
                click.echo(f"check: {it['severity']}: {it['subject']}: {it['message']}")
                if send:
                    from nomad.alerts import init_dispatcher, send_alert
                    d = init_dispatcher(config)
                    d.db_path = str(path)
                    order = {"info": 0, "warning": 1, "critical": 2}
                    if not getattr(d, "backends", None):
                        click.echo("  not sent: no alert backends here: nomad test-alerts --email says more")
                    elif order.get(it["severity"], 0) < order.get(getattr(d, "min_severity", "warning"), 1):
                        click.echo(f"  not sent: {it['severity']} is below [alerts] min_severity ({d.min_severity})")
                    else:
                        sent = send_alert(severity=it["severity"], source="power", host=it["host"], test=True,
                                          subject=f"{it['subject']} (a test: nomad power --check --send)",
                                          message="(A test, from nomad power --check --send.) " + it["message"],
                                          details=it["details"])
                        said = ", ".join(f"{k} {'sent' if v else 'FAILED'}" for k, v in (sent or {}).items())
                        click.echo(f"  sent: {said}" if said else "  not sent (see the log above)")
    finally:
        conn.close()


def _partitions_condos(ctx, db_path, site: str, as_json: bool) -> None:
    """nomad partitions --site S --condos: nomad.preemption's check of each
    condo against Slurm, and the slurm.conf lines on and off."""
    import json as _json
    from nomad import partitions as parts
    from nomad import preemption as pre
    from nomad.condo import config as ccfg
    try:
        report = ccfg.load(None, ctx.obj.get('config_target'))
    except ccfg.CondoConfigError as e:
        raise click.ClickException(f"report.toml couldn't be read: {e}") from None
    if not report.cluster(site).configured:
        raise click.ClickException(f"report.toml has no [report.clusters.{site}.condos]: no condos to check")
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        rows = parts.current(conn, site)
        cfg = pre.config_of(conn, site)
    finally:
        conn.close()
    if not rows:
        raise click.ClickException(f"no partitions for site {site}")
    s = pre.settings(ctx.obj.get('config') or {})
    res = pre.check(rows, cfg, report.cluster(site), s,
                    owner_start_minutes=getattr(getattr(report, "policy", None), "owner_start_minutes", None))
    if as_json:
        click.echo(_json.dumps({
            "site": site, "on": res["on"], "config": res["config"], "notes": res["notes"], "guest": {
                k: v for k, v in (res["guest"] or {}).items() if k != "treated"},
            "condos": [{"condo": c.name, "nodes": c.nodes, "owners": c.owners, "groups": c.groups,
                        "partition": (c.partition or {}).get("partition"), "problems": c.problems,
                        "changes": [list(x) for x in c.changes],
                        "others": [{"partition": q["partition"], "preempted": bool(t), "words": w}
                                   for q, t, w in c.others]} for c in res["condos"]],
            "plan": pre.plan_text(res, s, site)}, indent=2))
        return
    cfg = res["config"]
    if not cfg:
        click.echo(f"{site}: Slurm's preemption settings aren't read yet (nomad 1.28.0's node_state collector "
                   "reads them; on the hub, after the next sync)")
    else:
        click.echo(f"{site}: Slurm {'PREEMPTS' if res['on'] else 'preempts nothing'} "
                   f"(PreemptType {cfg.get('PreemptType') or '?'}, PreemptMode {cfg.get('PreemptMode') or '?'}, "
                   f"JobRequeue {cfg.get('JobRequeue') or '?'})")
    for c in res["condos"]:
        p = c.partition or {}
        state = "OK: the owners first, only their lab, guests preempted" if not c.problems else "not yet"
        click.echo(f"\n  {c.name:<12} {len(c.nodes)} node(s)  owners {', '.join(c.owners) or '?'}"
                   + (f"  members group:{','.join(c.groups)}" if c.groups else "") + f"  -- {state}")
        if p:
            click.echo(f"    {p['partition']}: PriorityTier {p.get('priority_tier') or 0}, PreemptMode "
                       f"{p.get('preempt_mode') or 'OFF'}, AllowGroups {p.get('allow_groups') or 'ALL'}")
        for q, _t, words in c.others:
            click.echo(f"    {q['partition']} on its nodes: {words}")
        for prob in c.problems:
            click.echo(f"    ! {prob}")
    g = res["guest"] or {}
    if g:
        if g.get("exists"):
            t = g.get("treated")
            click.echo(f"\n  {g['partition']}: " + (f"guests preempted ({t['mode'].lower()}, after "
                                                      f"{t['grace_s'] // 60} min)" if t else "not preempted yet"))
        else:
            click.echo(f"\n  {g['partition']}: not one of Slurm's partitions yet"
                       + (f" (today the guests' door is {', '.join(g['now'])})" if g.get("now") else ""))
    for n in res["notes"]:
        click.echo(f"  note: {n}")
    click.echo("")
    for line in pre.plan_text(res, s, site):
        click.echo(line)


def _partitions_sorted(ctx, db_path, site: str, as_json: bool) -> None:
    """nomad partitions --site S --sorted: nomad.submit.where's sort, as
    the Console would make it for someone in no lab (whose condo is whose
    is the condo reports')."""
    import json as _json
    from nomad import partitions as parts
    from nomad.condo import config as ccfg
    from nomad.submit import where
    why = None
    try:
        report = ccfg.load(None, ctx.obj.get('config_target'))
    except ccfg.CondoConfigError as e:
        report, why = None, str(e)
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        rows = parts.current(conn, site)
        specs = where.node_specs(conn, site)
    finally:
        conn.close()
    if not rows:
        raise click.ClickException(f"no partitions for site {site}")
    listed = report is not None and report.cluster(site).configured
    condos = where.my_condos(report, site, "", rows, lambda c: set()) if listed else []
    lost = where.unplaced_condos(report, site, rows) if listed else []
    sorted_parts = where.partitions(rows, specs, condos, report.cluster(site).guest_partitions if listed else [])
    unconfirmed = sorted(c.name for c in report.cluster(site).condos.values() if not c.confirmed) if listed else []
    from nomad.hostlist import expand_hostlist
    unread = sorted({n for r in rows if r.get("nodes") for n in expand_hostlist(r["nodes"])
                     if not (specs.get(n) or (None, 0))[0]})
    notes = []
    if why:
        notes.append(f"report.toml couldn't be read ({why}): only the default partition is suggested")
    elif not listed:
        notes.append(f"report.toml has no [report.clusters.{site}.condos]: only the default partition is "
                     "suggested (nomad usage-report condos init; an empty table for a site with no condos)")
    elif lost:
        notes.append(f"the nodes of {', '.join(lost)} can't be found (no nodes in report.toml, and its partition "
                     "isn't one of Slurm's now): only the default partition is suggested until they are")
    if unconfirmed:
        notes.append(f"not confirmed yet (a condo's nodes, no one's own until then): {', '.join(unconfirmed)}")
    no_members = where.unlisted_members(report, site) if listed else []
    if no_members:
        notes.append(f"no members in report.toml (only the owners see them as their own; the others as "
                     f"guests): {', '.join(no_members)} -- members = [\"netid\", ...], \"group:NAME\" or "
                     "\"account:NAME\"")
    unlisted = sorted(p.name for p in sorted_parts if p.kind == "condo" and not p.condos)
    if unlisted:
        notes.append(f"condo nodes report.toml lists no condo for (offered to guests, no one's own): "
                     f"{', '.join(unlisted)}")
    if unread:
        notes.append(f"no memory reading for {', '.join(unread[:20])}{' ...' if len(unread) > 20 else ''}: "
                     "their partitions count as several kinds (not suggested) until the node_state collector "
                     "reads them")
    if as_json:
        click.echo(_json.dumps({"site": site, "partitions": [p.to_dict() for p in sorted_parts], "notes": notes},
                               indent=2))
        return
    words = {"small": "shared, least memory", "big": "shared, big memory (overflow for short jobs)",
             "gpu": "GPU nodes", "condo": "condo", "mixed": "several kinds: not suggested"}
    click.echo(f"{site}: how Where it starts soonest sorts its partitions")
    for p in sorted_parts:
        mem = (f"{p.mem_mb // 1024} GB" if p.mem_mb == p.max_mem_mb else
               f"{(p.mem_mb or 0) // 1024}-{(p.max_mem_mb or 0) // 1024} GB") if p.max_mem_mb else "memory ?"
        extra = []
        if p.default:
            extra.append("the default: always offered")
        if p.aliases:
            extra.append(f"also {', '.join(p.aliases)}")
        if p.condos:
            extra.append(f"condos {', '.join(p.condos)}")
        if p.gpus:
            extra.append(f"{p.gpus} GPUs a node")
        click.echo(f"  {p.name:<16} {words.get(p.kind, p.kind):<44} {len(p.nodes):>3} node"
                   f"{'' if len(p.nodes) == 1 else 's'}  {mem}" + (f"  ({'; '.join(extra)})" if extra else ""))
    for n in notes:
        click.echo(f"  Note: {n}")


@cli.command('partitions')
@click.option('--site', help='Only this site (on a hub).')
@click.option('--changes', 'show_changes', is_flag=True, help='When partitions appeared, changed or went.')
@click.option('--days', default=90, show_default=True, help='With --changes: how far back.')
@click.option('--db', type=click.Path(dir_okay=False),
              help="Database (default: the hub's combined.db if there is one, else this host's).")
@click.option('--json', 'as_json', is_flag=True, help='As JSON.')
@click.option('--mask', is_flag=True,
              help="Partitions, accounts and groups as stand-ins (partition names often name a PI), "
                   "for sharing the output.")
@click.option('--sorted', 'sorted_', is_flag=True,
              help="With --site: how the Console's \"Where it starts soonest\" sorts them (1.25.4): condo, "
                   "small, big, GPU, or several kinds (not suggested), and why.")
@click.option('--condos', 'condos_', is_flag=True,
              help="With --site: each condo of report.toml against Slurm (1.28.0): the owners first on their nodes, "
                   "only their lab in their partition, guests preempted; what slurm.conf would change, and back.")
@click.pass_context
def partitions_cmd(ctx, site, show_changes, days, db, as_json, mask, sorted_, condos_):
    """Each Slurm partition's limits, who may use it, and its preemption.

    \b
    nomad partitions                  as the node_state collector last read them
    nomad partitions --site c1
    nomad partitions --changes        what changed in the last 90 days

    Read from `scontrol show partition` at each node_state collection, and
    stored when something changes.
    """
    import json as _json
    from nomad import partitions as parts
    db_path = _usage_db(ctx, db)
    if condos_:
        if not site:
            raise click.UsageError("--condos needs --site")
        if mask:
            raise click.UsageError("--condos names the condos' owners and groups: it has no --mask")
        return _partitions_condos(ctx, db_path, site, as_json)
    if sorted_:
        if not site:
            raise click.UsageError("--sorted needs --site")
        return _partitions_sorted(ctx, db_path, site, as_json)
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        have = parts._has(conn, parts.SETTINGS)
        if site and have and "source_site" not in have:
            raise click.ClickException("--site is for a hub's combined database (this one is one site's)")
        rows = parts.current(conn, site)
        hist = parts.changes(conn, site, datetime.now() - timedelta(days=days)) if show_changes else []
        everywhere = parts.current(conn, None, gone=True) if site and not rows else rows
    finally:
        conn.close()
    if site and not rows and not hist:
        sites = sorted({r["site"] for r in everywhere if r["site"]})
        raise click.ClickException(
            f"no partitions for site {site}" + (f" (sites: {', '.join(sites)})" if sites else
                                                " (--site is for a hub's combined database)"))
    if mask:
        rows, hist = parts.masked(rows, hist)
    if as_json:
        click.echo(_json.dumps({"partitions": rows, "changes": hist} if show_changes else rows,
                               indent=2, default=str))
        return
    if not rows and not hist:
        click.echo("No partition settings stored yet: the node_state collector reads them "
                   "(nomad 1.18 or later, at a Slurm site).")
        return
    if show_changes:
        if not hist:
            click.echo(f"No changes in the last {days} days.")
        for c in hist:
            where = f"{c['site']}: " if c["site"] else ""
            if c["kind"] == "changed" and c["changes"]:
                what = "; ".join(f"{k} {a} -> {b}" for k, (a, b) in c["changes"].items())
            else:
                what = {"new": "first seen", "gone": "no longer listed",
                        "back": "listed again"}.get(c["kind"], c["kind"])
            click.echo(f"{c['at'][:16]}  {where}{c['partition']}: {what}")
        return
    from nomad.hostlist import expand_hostlist
    by_site: dict = {}
    for r in rows:
        by_site.setdefault(r["site"] or r["cluster"], []).append(r)
    for name, ps in by_site.items():
        click.echo(f"{name} ({len(ps)} partition{'' if len(ps) == 1 else 's'})")
        for p in ps:
            n = (len(expand_hostlist(p.get("nodes"))) if p.get("nodes") else 0) or p.get("total_nodes") or 0
            limit = parts.time_text(p.get("max_time_min"), p.get("max_time_unlimited"))
            default = parts.time_text(p.get("default_time_min"), False)
            times = ("no time limit" if limit == "none" else f"time limit {limit}") + (
                "" if default == "not set" else f", default {default}")
            mem = (f"{parts.mem_text(p['def_mem_per_cpu_mb'])}/core" if p.get("def_mem_per_cpu_mb")
                   else f"{parts.mem_text(p['def_mem_per_node_mb'])}/node" if p.get("def_mem_per_node_mb")
                   else "not set")
            who = []
            for key, word in (("allow_accounts", "accounts"), ("allow_groups", "groups"),
                              ("allow_qos", "QOS")):
                v = p.get(key)
                if v and v.upper() != "ALL":
                    who.append(f"{word} {v}")
            for key, word in (("deny_accounts", "not accounts"), ("deny_qos", "not QOS")):
                if p.get(key):
                    who.append(f"{word} {p[key]}")
            flags = []
            if p.get("is_default"):
                flags.append("default")
            if p.get("hidden"):
                flags.append("hidden")
            if p.get("root_only"):
                flags.append("root only")
            if (p.get("state") or "UP").upper() != "UP":
                flags.append(p["state"])
            if parts.is_guest(p, ps):
                flags.append("guest (preemptible)")
            pre = p.get("preempt_mode")
            pre = "" if not pre or pre.upper() == "OFF" else f", preempt {pre}" + (
                f" after {p['grace_time_s']} s" if p.get("grace_time_s") else "")
            click.echo(f"  {p['partition']}{' [' + ', '.join(flags) + ']' if flags else ''}: "
                       f"{n} node{'' if n == 1 else 's'}, {times}, "
                       f"memory default {mem}, tier {p.get('priority_tier') or 0}{pre}; "
                       f"{'; '.join(who) if who else 'anyone'}")


@cli.command('per-user')
@click.option('--db', type=click.Path(), help='Database to read (default: this host\'s; '
              'a hub\'s combined.db shows every site)')
@click.option('--days', type=int, default=7, show_default=True, help='Window')
@click.option('--mask', is_flag=True,
              help='Replace user and command names with stand-ins (for sharing the output)')
@click.pass_context
def per_user_cmd(ctx: click.Context, db: str, days: int, mask: bool) -> None:
    """Heavy use of shared hosts (login nodes): what was flagged, and who
    used each host most.

    From what the per_user collector stored: its flags (one line per process,
    or per episode of a user's processes together) and its daily per-user
    totals.
    """
    from nomad.collectors.per_user.report import report

    db_path = Path(db).expanduser() if db else get_db_path(ctx.obj['config'])
    if not db_path.exists():
        raise click.ClickException(f"{db_path} does not exist")
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        for line in report(conn, days=days, mask=mask, db_label=str(db_path)):
            click.echo(line)
    finally:
        conn.close()


# ── storage: who uses each storage server's space (1.16) ─────────────────────

def _size(b, binary: bool = False) -> str:
    """Decimal units, as df -H and the Console say them (binary: TiB, as du -h)."""
    from nomad.storage import format_size
    return format_size(b, binary)


def _size_option(ctx, param, value):
    if value is None:
        return None
    from nomad.storage import parse_size
    try:
        return parse_size(value)
    except (ValueError, ArithmeticError) as e:
        raise click.BadParameter(str(e)) from None


@cli.group('storage')
def storage_group():
    """Who uses each storage server's space, and on what.

    \b
    nomad storage script > nomad-storage.sh    the part that runs on the server
    nomad storage script --nas-backup > nomad-backup.py
                                               a lab's NAS copying the lab's folders from a cluster
    nomad storage nas-backup NAME ...          its settings, in nomad.toml, and its key's line here
    nomad storage source NAME --host H ...     a server whose scans are read here (nomad.toml)
    nomad storage cron /home /scratch          how to run it there, and nomad.toml's part
    nomad storage use                          who holds what, growth, what is old
    nomad storage status                       what was read from each server, when
    nomad storage cold                         data unchanged for a year, and the cases about it

    Seeing everyone's files takes root on the storage server (or sudo, or an
    account given just those rights), and nomad itself never runs with them:
    nomad-storage.sh only reads (df, xfs_quota report, zfs userspace, find,
    stat) and writes what it read for the storage_use collector, which picks
    it up with an ordinary account. See docs/storage.md.
    """


@storage_group.command('script')
@click.option('--find', 'find_wrapper', is_flag=True,
              help="Print nomad-storage-find instead: the only command sudo need allow for --run-as owners "
                   "(nomad storage cron --run-as owners --find-wrapper).")
@click.option('--nas-backup', 'nas_backup', is_flag=True,
              help="Print nomad-backup.py instead (1.80.0): on a lab's NAS, the nightly copy of the lab's folders "
                   "from a cluster, through its nomad-gate (docs/storage.md, A lab's NAS copying its folders).")
@click.option('--repeats', 'repeats', is_flag=True,
              help="Print nomad-repeats.py instead (1.96.0): on a storage server, the repeated files in people's "
                   "folders (docs/storage.md, Repeated files).")
@click.option('--copycheck', 'copycheck', is_flag=True,
              help="Print nomad-copycheck.py instead (1.97.0): on a NAS, each backup copy's list of files (no "
                   "names), so copies of one server can be compared (docs/storage.md, Comparing copies).")
def storage_script(find_wrapper, nas_backup, repeats, copycheck):
    """Print nomad-storage.sh, to install on a storage server."""
    if sum(map(bool, (find_wrapper, nas_backup, repeats, copycheck))) > 1:
        raise click.UsageError("one of --find, --nas-backup, --repeats and --copycheck")
    from nomad.storage import FIND_WRAPPER, script_text
    if nas_backup:
        click.echo(script_text("nas_pull.py"), nl=False)
        return
    if repeats:
        click.echo(script_text("repeats_scan.py"), nl=False)
        return
    if copycheck:
        click.echo(script_text("copycheck.py"), nl=False)
        return
    click.echo(script_text(FIND_WRAPPER if find_wrapper else None), nl=False)


def _sudoers_arg(a: str) -> str:
    """One argument as sudoers matches it: , : = \\ and spaces escaped."""
    import re as _re
    return _re.sub(r'([\\,:= ])', r'\\\1', a)


@storage_group.command('cron')
@click.argument('paths', nargs=-1, required=True)
@click.option('--run-as', 'run_as', type=click.Choice(['root', 'sudo', 'sudo-readers', 'owners', 'user']),
              default='root', show_default=True,
              help="root: root's crontab (or TrueNAS's Cron Jobs). sudo: --user's crontab, through sudo, "
                   "for exactly these command lines. sudo-readers: --user's crontab, as --user, asking sudo "
                   "only for xfs_quota, zfs and du (where sudo already allows them). owners: --user's "
                   "crontab, as --user, measuring each top folder as its owner (sudo -n -u OWNER find, where "
                   "sudo lets --user act as the others but not as root; Linux). user: --user with only "
                   "the right to read every file, through systemd (Linux).")
@click.option('--user', 'account', default=None,
              help='The account for --run-as sudo, sudo-readers, owners or user.')
@click.option('--script', 'script_path', default='/usr/local/sbin/nomad-storage.sh', show_default=True,
              help='Where nomad-storage.sh is on the server.')
@click.option('--dir', 'out_dir', default='/var/lib/nomad-storage', show_default=True,
              help='Where it writes (on TrueNAS: a folder on a pool, as /mnt/POOL/nomad-storage/out).')
@click.option('--group', default=None, help="The group that may read what it writes (the collecting account's).")
@click.option('--seconds', type=int, default=10800, show_default=True, help="The nightly scan's time budget.")
@click.option('--large', type=click.IntRange(0, 10 ** 6), default=10, show_default=True,
              help="--run-as owners: a top folder of this many GB or more is measured nightly (the others "
                   "weekly, or when they change).")
@click.option('--find-wrapper', 'find_wrapper', default=None,
              help="--run-as owners: where nomad-storage-find is (root's, 755; `nomad storage script --find`): "
                   "sudo then need allow only it, never find itself.")
@click.option('--min-uid', 'min_uid', type=click.IntRange(1, 2 ** 31), default=1000, show_default=True,
              help="--run-as owners: folders of accounts numbered below this (system accounts) aren't "
                   "measured, and sudo isn't asked to act as them (nor ever as root).")
@click.option('--server', default=None, help="The server's name in nomad.")
def storage_cron(paths, run_as, account, script_path, out_dir, group, seconds, large, find_wrapper, min_uid,
                 server):
    """How to run nomad-storage.sh on a server -- as root, through sudo, as
    an account with only the right to read, or measuring each top folder as
    its owner -- and the [collectors.storage_use] part of nomad.toml that
    reads what it writes."""
    import re as _re
    import shlex as _sh
    for p in paths:
        if not p.startswith("/"):
            raise click.UsageError(f"{p}: an absolute path")
    for v, what in ((script_path, "--script"), (out_dir, "--dir")):
        if not v.startswith("/"):
            raise click.UsageError(f"{what}: an absolute path")
    # Only characters that mean the same to the shell, cron (% is a line
    # break there), sudoers (* ? [ ] ! # match or end a rule) and systemd ($ %
    # are expanded): a path outside them can't be allowed exactly.
    for v in (*paths, script_path, out_dir):
        if not _re.match(r"^/[A-Za-z0-9._/+@,:=-]*$", v):
            raise click.UsageError(f"{v!r}: a path of letters, digits and . _ / + @ , : = - only")
    if group and not _re.match(r"^[A-Za-z0-9._-]+$", group):
        raise click.UsageError(f"--group {group!r}: a group name")
    if run_as != "root" and not (account and _re.match(r"^[A-Za-z_][A-Za-z0-9._-]*$", account)):
        raise click.UsageError(f"--run-as {run_as}: say which account with --user NAME")
    if run_as in ("sudo-readers", "owners") and out_dir == "/var/lib/nomad-storage":
        raise click.UsageError(f"--run-as {run_as}: give --dir, a folder {account} can make "
                               f"(as /home/{account}/nomad-storage)")
    seconds = int(seconds)
    args = (["-S"] if run_as == "sudo-readers" else []) + ["-d", out_dir] + (["-g", group] if group else [])
    usage = ["/bin/sh", script_path, *args, "usage", *paths]
    if find_wrapper is not None:
        if run_as != "owners":
            raise click.UsageError("--find-wrapper: for --run-as owners")
        if not _re.match(r"^/[A-Za-z0-9._/+-]+$", find_wrapper) or "/../" in find_wrapper + "/":
            raise click.UsageError(f"--find-wrapper {find_wrapper!r}: an absolute path")
    owner_args = (["-O"] + (["-L", str(large)] if large != 10 else [])
                  + (["-U", str(min_uid)] if min_uid != 1000 else [])
                  + (["-F", find_wrapper] if find_wrapper else [])) if run_as == "owners" else []
    scan = ["/bin/sh", script_path, *args, *owner_args, "-s", str(seconds), "scan", *paths]

    def line(argv):
        return " ".join(_sh.quote(a) for a in argv)

    echo = click.echo
    if run_as in ("sudo-readers", "owners"):
        echo(f"# On the server: the script, owned by {account} (or root) and writable only by its owner, in")
        echo(f"# folders only {account} or root can change (as /home/{account}/bin):")
        echo(f"#   install -m 755 nomad-storage.sh {_sh.quote(script_path)}")
    else:
        echo("# On the server, as root: the script, owned by root and writable only by root:")
        echo(f"#   install -o root -m 755 nomad-storage.sh {_sh.quote(script_path)}")
    if run_as == "sudo-readers":
        echo(f"# {account} runs it, as {account}, and asks sudo -n only for the readers that need root:")
        echo("# xfs_quota (and zfs) for usage, GNU du for the scan. `sudo -l` on the server must list them")
        echo("# with NOPASSWD; if it doesn't, root adds (visudo -f /etc/sudoers.d/nomad-storage):")
        echo(f"#   {account} ALL=(root) NOPASSWD: /usr/sbin/xfs_quota, /usr/bin/du")
        echo(f"# {account}'s crontab (crontab -e as {account}):")
        echo(f"17 * * * * {line(usage)}")
        echo(f"30 1 * * * {line(scan)}")
    elif run_as == "owners":
        echo(f"# {account} runs it, as {account}, and the scan measures each top folder as the account that owns")
        echo("# it: sudo -n -u '#UID', read only, at the lowest priority, one find per owner.")
        if find_wrapper:
            echo(f"# sudo runs only {find_wrapper} as them: a fixed find that lists names and sizes and changes")
            echo("# nothing. As root, install it and allow only it (visudo -f /etc/sudoers.d/nomad-storage):")
            echo("#   nomad storage script --find > nomad-storage-find")
            echo(f"#   install -o root -g root -m 755 nomad-storage-find {_sh.quote(find_wrapper)}")
            echo(f"#   {account} ALL=(ALL,!root) NOPASSWD: {_sudoers_arg(find_wrapper)}")
            echo("# (its real path, with no link in it: the script refuses a link, which could be swapped; sudo")
            echo("# 1.8.28 or later; (%GROUP) in place of (ALL,!root) narrows it to one group's accounts).")
        else:
            echo(f"# It relies on sudo already letting {account} run commands as people's accounts: `sudo -l` as")
            echo(f"# {account} shows a rule such as (%GROUP) ALL. Where there is none, don't allow find itself")
            echo("# (find runs other programs, deletes and writes files): use --find-wrapper, which sudo may")
            echo("# allow alone.")
        echo(f"# Each top folder is measured weekly, on a night of its own; nightly when it is {large} GB or")
        echo("# more (--large) or changed (an entry made, removed or renamed in it, or its owner or mode).")
        echo("# The others keep their last measurement, with its time. Folders of root and of accounts")
        echo(f"# numbered below {min_uid} (--min-uid) are listed as not measured without asking sudo; an owner")
        echo("# sudo refuses is asked again after a week (sudo logs each refusal). A folder its owner can't")
        echo("# read all of is flagged short, and replaces a larger earlier figure only for a new owner or")
        echo("# after four weeks. Each owner's counts come from the scan (usage, as an ordinary account,")
        echo("# reads only df).")
        echo(f"# {account}'s crontab (crontab -e as {account}):")
        echo(f"17 * * * * {line(usage)}")
        echo(f"30 1 * * * {line(scan)}")
        echo("# Instead, one sudoers line that lets it run the script itself as root (root owns the script")
        echo(f"# and {account} can't change it): nomad storage cron --run-as sudo --user {account} ...")
    elif run_as == "root":
        echo("# Root's crontab (crontab -e as root): usage hourly, the scan nightly.")
        echo(f"17 * * * * {line(usage)}")
        echo(f"30 1 * * * {line(scan)}")
        echo()
        echo("# TrueNAS: put the script and the folder on a pool (the system disk is replaced at")
        echo("# upgrades), then Tasks > Cron Jobs > Add, Run As User root, once for each line:")
        echo(f"#   Command: {line(usage)}")
        echo("#   Schedule: hourly")
        echo(f"#   Command: {line(scan)}")
        echo("#   Schedule: daily")
    elif run_as == "sudo":
        echo(f"# As root: visudo -f /etc/sudoers.d/nomad-storage, with these two lines: {account} may")
        echo("# run these exact command lines as root, and nothing else (no other folders, no other options).")
        for argv in (usage, scan):
            echo(f"{account} ALL=(root) NOPASSWD: " + " ".join(_sudoers_arg(a) for a in argv))
        echo()
        echo(f"# {account}'s crontab (crontab -e as {account}):")
        echo(f"17 * * * * sudo -n {line(usage)}")
        echo(f"30 1 * * * sudo -n {line(scan)}")
    else:
        unit = "/etc/systemd/system/nomad-storage-{}.{}"
        echo(f"# {account} runs it, with only the right to read every file and folder (CAP_DAC_READ_SEARCH),")
        echo("# given by systemd: cron can't give it. Linux only (on TrueNAS CORE, run it as root).")
        if group:
            echo(f"# {account} must be in {group}: the script gives its files to that group.")
        echo("# As root, the output folder, owned by the account:")
        echo(f"#   install -d -o {account}{' -g ' + _sh.quote(group) if group else ''} -m 750 {_sh.quote(out_dir)}"
             f" && touch {_sh.quote(out_dir + '/.nomad-storage')}"
             f" && chown {account} {_sh.quote(out_dir + '/.nomad-storage')}")
        echo("# XFS: each owner's counts (usage) need root (xfs_quota's report). Run usage as root or")
        echo("# through sudo with a folder of its own (nomad storage cron ... --dir /var/lib/nomad-storage-usage),")
        echo("# leave out the usage unit below, and give the source usage_dir = that folder.")
        echo("# ZFS: let the account read the counts:")
        echo("#   zfs allow -u " + account + " userused,groupused,userquota,groupquota DATASET")
        for mode, argv, when in (("usage", usage, "*-*-* *:17:00"), ("scan", scan, "*-*-* 01:30:00")):
            echo()
            echo(f"# {unit.format(mode, 'service')}")
            echo("[Unit]")
            echo(f"Description=NOMAD storage use ({mode}): nomad-storage.sh as {account}")
            echo("[Service]")
            echo("Type=oneshot")
            echo(f"User={account}")
            echo(f"ExecStart={line(argv)}")
            echo("AmbientCapabilities=CAP_DAC_READ_SEARCH")
            echo("CapabilityBoundingSet=CAP_DAC_READ_SEARCH")
            echo("NoNewPrivileges=yes")
            echo("ProtectSystem=strict")
            echo(f"ReadWritePaths={out_dir}")
            echo("Nice=19")
            echo("IOSchedulingClass=idle")
            echo()
            echo(f"# {unit.format(mode, 'timer')}")
            echo("[Timer]")
            echo(f"OnCalendar={when}")
            echo("Persistent=true")
            echo("[Install]")
            echo("WantedBy=timers.target")
        echo()
        echo("# Then: systemctl daemon-reload && systemctl enable --now nomad-storage-usage.timer "
             "nomad-storage-scan.timer")
    echo()
    echo("# nomad.toml where the storage_use collector runs (a site, or the hub):")
    echo("[collectors.storage_use]")
    echo("enabled = true")
    echo()
    echo("[[collectors.storage_use.sources]]")
    name = server or "SERVER"
    echo(f'server = "{name}"')
    echo(f'host = "{name}"           # ssh to it; leave out if the files are on this machine')
    echo(f'dir = "{out_dir}"')
    echo('# usage_dir = "..."        # usage.txt\'s own folder, if usage runs apart from the scan')
    echo('# copy_of = "OTHER"        # it holds copies (replicas, backups) of OTHER\'s files')
    echo('# copies = {"/its/path" = "OTHER:/path"}   # or only these paths do')
    echo('# same_accounts = true     # it and this machine share their accounts (one directory)')
    echo('# account_floor = 1000     # ... from this number up (below it, each machine\'s own)')


@storage_group.command('use')
@click.option('--db', type=click.Path(dir_okay=False), help="Database (default: the hub's combined.db if there is one, else this host's).")
@click.option('--server', 'only_server', default=None, help='Only this server.')
@click.option('--path', 'only_path', default=None, help="Only this path (as /home), on every server that has it.")
@click.option('--top', 'top_n', type=int, default=10, show_default=True, help='Owners shown per path.')
@click.option('--groups', is_flag=True, help='Groups instead of users.')
@click.option('--projects', is_flag=True, help='XFS projects instead of users.')
@click.option('--days', type=click.IntRange(1, 3650), default=30, show_default=True,
              help='The change over this many days (7, 30, 90...).')
@click.option('--over', 'over', default=None, callback=_size_option, metavar='SIZE',
              help='Only owners holding more than SIZE: 500M, 20G, 1T (powers of 1024, as du -h and '
                   'xfs_quota -h) or 500MB, 20GB, 1TB (powers of 1000).')
@click.option('--list', 'as_list', is_flag=True,
              help='Plain tab-separated lines to paste: folders (or path), owner, used, last job, change.')
@click.option('--binary', is_flag=True, help='Sizes in KiB, MiB, GiB, TiB (as du -h and xfs_quota -h show them).')
@click.option('--mask', is_flag=True, help='Stand-ins for names (and for paths below the first folder), for sharing the output.')
@click.pass_context
def storage_use_cmd(ctx, db, only_server, only_path, top_n, groups, projects, days, over, as_list, binary, mask):
    """Who holds each path's space: now, the change over 30 days (--days),
    and what the scans found older than their ages; with each person's last
    job. --over 1T --list gives the plain list of who holds more than 1 TiB."""
    from nomad.storage import views
    from nomad.usage import sources
    kind = "project" if projects else "group" if groups else "user"
    db_path = _usage_db(ctx, db)
    conn = sources.open_db(db_path)
    stand: dict = {}
    spaths: dict = {}

    def sz(b):
        return _size(b, binary)

    def who(name):
        if mask:
            return stand.setdefault(name, f"{kind} {len(stand) + 1}")
        # A bare number: an account (group, project) no one could name.
        if str(name).isdigit():
            return {"user": "uid", "group": "gid", "project": "project"}[kind] + f" {name}"
        return name

    def where(path):
        if not mask or path.count("/") <= 1:
            return path
        return spaths.setdefault(path, f"/{path.split('/')[1]}/... (path {len(spaths) + 1})")

    def when(t):
        return str(t)[:10] if t else "-"

    def at(t):
        return str(t)[:16].replace("T", " ") if t else "-"

    def change(ch):
        return ('+' if ch and ch > 0 else '') + sz(ch) if ch is not None else '-'

    def copies_of(p):
        return p["copy_of"] + (f":{where(p['copy_of_path'])}" if p.get("copy_of_path") else "")
    try:
        if not views.available(conn):
            click.echo("No storage readings yet: the storage_use collector stores them "
                       "(nomad storage cron, docs/storage.md).")
            return
        jobs = views.last_jobs(conn)
        # A list is every owner (over SIZE), unless --top is given.
        list_all = as_list and ctx.get_parameter_source("top_n") is not click.core.ParameterSource.COMMANDLINE
        if as_list:
            click.echo(f"# folders\towner\tused\tlast job\t{days}-day change\tnote")
        for p in views.paths(conn):
            if only_server and p["server"] != only_server:
                continue
            if only_path and p["path"] != (only_path.rstrip("/") or "/"):
                continue
            cov = views.coverage(conn, p["server"], p["path"])
            rows = views.owners(conn, p["server"], p["path"], kind=kind, days=days, jobs=jobs)
            by_scan = not rows and kind == "user" and cov["tops"]
            if by_scan:
                rows = [dict(r, used_bytes=r["bytes"], change_bytes=None, scan=r) for r in
                        views.scan_owners(conn, p["server"], p["path"], jobs=jobs)]
            shown = [r for r in rows if over is None or (r["used_bytes"] or 0) > over]
            if over is None and not list_all:
                shown = shown[:top_n]
            if as_list:
                note = "; ".join(x for x in (
                    f"copies of {copies_of(p)}'s files, not added to totals" if p.get("copy_of") else "",
                    f"counts cover all of {where(p['covers'])}" if p.get("covers") else "",
                    "by the scans" if by_scan else "") if x)
                for r in shown:
                    # By the scans: when each owner's figures were measured.
                    measured = (f"measured {when(r['scanned_at'])}" if by_scan and r.get("scanned_at") else "")
                    tops = (r.get("scan") or {}).get("tops") or []
                    if mask:
                        folders = where(p["path"]) + "/(masked)"
                    elif tops:
                        folders = ",".join(f"{p['path'].rstrip('/')}/{t}" for t in tops)
                    else:
                        folders = f"{p['server']}:{p['path']}"
                    click.echo(f"{folders}\t{who(r['name'])}\t{sz(r['used_bytes'])}\t"
                               f"{when(r.get('last_job')) if r.get('last_job') else 'none'}\t"
                               f"{change(r.get('change_bytes'))}\t{'; '.join(x for x in (note, measured) if x)}")
                if len(shown) < len(rows) and over is None:
                    click.echo(f"# {p['server']}:{where(p['path'])}: {len(rows) - len(shown)} more (--top)")
                continue
            used, total = p["used_bytes"], p["total_bytes"]
            pct = f" ({100 * used / total:.0f}%)" if used and total else ""
            size = f"  {sz(used)} of {sz(total)}{pct}" if total else ""
            click.echo(f"{p['server']}:{where(p['path'])}  {p['fs'] or '?'}{size}"
                       f"  read {at(p['read_at'])}")
            if p.get("copy_of"):
                click.echo(f"  holds copies of {copies_of(p)}'s files: shown here, never added to anyone's totals")
            if p.get("covers"):
                click.echo(f"  the per-owner counts are of everything at {where(p['covers'])}, not only this path")
            if p.get("errors"):
                click.echo(f"  not read: {p['errors']}")
            if not p["accounting"]:
                click.echo(f"  no per-owner counts: {p['note'] or 'the scan counts by folder'}")
            if cov["tops"]:
                extra = ""
                if cov["unfinished"]:
                    extra += f"; {cov['unfinished']} never finished in the scan's time (raise -s)"
                if cov.get("unreadable"):
                    extra += (f"; {cov['unreadable']} short of what is there: their owner can't read all "
                              "of them (more time won't help)")
                if cov["denied"]:
                    extra += f"; {cov['denied']:,} files or folders it couldn't read"
                span = (f", scanned {when(cov['oldest'])} to {when(cov['newest'])}" if cov["oldest"] else "")
                click.echo(f"  scans: {cov['recent']} of {cov['tops']} top folders finished in the last "
                           f"{cov['days']} days{span}{extra}")
            for d in views.datasets(conn, p["server"], p["path"]):
                q = d["quota_bytes"] or d["refquota_bytes"]
                if q:
                    click.echo(f"  dataset {d['dataset'] if not mask else '(masked)'}: "
                               f"{sz(d['used_bytes'])} of its quota {sz(q)}")
            if not rows:
                continue
            if by_scan:
                click.echo("  owners by what the scans found in their top folders, each as of when measured")
            else:
                # What time the figures are for: the reading, and the one the change is from.
                since = (f"; the change is since {at(rows[0]['compared_with'])}" if rows[0]["compared_with"]
                         else f"; no reading {days} days back yet")
                click.echo(f"  owners as of {at(rows[0]['read_at'])}{since}")
            if over is not None:
                click.echo(f"  {len(shown)} of {len(rows)} hold more than {sz(over)}")
            ages = next((r["scan"]["ages"] for r in rows if r.get("scan")), None)
            head = f"  {'owner':<14} {'scanned' if by_scan else 'used':>10}"
            if by_scan:
                head += f" {'measured':>10}"
            else:
                head += f" {str(days) + ' days':>10} {'quota':>9}"
            if ages:
                head += f" {'>' + str(ages[1]) + ' days':>11} {'newest change':>13}"
            head += f" {'last job':>10}" if kind == "user" else ""
            click.echo(head)
            for r in shown:
                out = f"  {str(who(r['name']))[:14]:<14} {sz(r['used_bytes']):>10}"
                if by_scan:
                    out += f" {when(r.get('scanned_at')):>10}"
                else:
                    quota = r["hard_bytes"] or r["soft_bytes"]
                    qs = sz(quota) if quota else ("several" if r["quotas"] else "none")
                    out += f" {change(r['change_bytes']):>10} {qs:>9}"
                if ages:
                    sc = r.get("scan")
                    out += (f" {sz(sc['older2_bytes']) if sc else '-':>11} "
                            f"{when(sc['newest']) if sc else '-':>13}")
                if kind == "user":
                    out += f" {when(r.get('last_job')) if r.get('last_job') else 'none':>10}"
                if by_scan and not r["complete"]:
                    out += "  (not all finished)"
                click.echo(out)
            if len(rows) > len(shown):
                rest = [r for r in rows if r not in shown]
                click.echo(f"  ... {len(rest)} more, {sz(sum(r['used_bytes'] or 0 for r in rest))}")
    finally:
        conn.close()


@storage_group.command('backups')
@click.option('--days', type=click.IntRange(1, 60), default=14, show_default=True, help="Nights shown.")
@click.option('--person', help="One person's latest line on each system instead.")
@click.option('--db', type=click.Path(dir_okay=False), help="Database (default: as for use).")
@click.pass_context
def storage_backups_cmd(ctx, days, person, db):
    """Backups another tool makes (1.79.0), and a lab's NAS copying the
    lab's folders (1.80.0), as the backup_results collector read them: each
    night, whom it started, who has a result, what was copied, who has a
    problem or left no result, and results it can't read."""
    from nomad.storage import backups
    from nomad.usage import sources
    conn = sources.open_db(_usage_db(ctx, db))
    try:
        if not backups.available(conn):
            click.echo("No backup results read yet: enable [collectors.backup_results] where the "
                       "backup tool leaves its results (docs: Storage use, Backups another tool makes).")
            return
        if person:
            got = backups.latest(conn, [person]).get(person) or []
            if not got:
                click.echo(f"{person}: no backup result read")
            for b in got:
                state = ("late" if b["late"] else "its result can't be read here" if b.get("unread")
                         else "ok" if b["ok"] else (b["problem"] or "a problem"))
                covers = ", ".join(b["covers"]) or "their folders"
                click.echo(f"{b['system']} ({covers}): last {str(b['finished_at'])[:16].replace('T', ' ')}, "
                           f"{b['uploaded'] or 0} files ({(b['bytes'] or 0) / 1e9:.2f} GB) copied, "
                           f"{b['failed'] or 0} not copied: {state}")
            return
        nights = backups.nights(conn, days=days)
        for name, system in sorted(backups.systems(conn).items()):
            covers = ", ".join(system["covers"]) or "-"
            click.echo(f"{name}: copies {covers}" + (f" on {system['place']}" if system.get("place") else ""))
            mine = [n for n in nights if n["system"] == name]
            if not mine:
                click.echo("  no results in these nights")
            for n in mine:
                started = "-" if n["started"] is None else n["started"]
                line = (f"  {n['night']}  started {started:>4}  results {n['results']:>4}  ok {n['ok']:>4}  "
                        f"copied {n['files']:>7} files {n['bytes'] / 1e9:>9.2f} GB")
                if n["problems"] and n.get("format") == "rsync":
                    line += "  " + "; ".join(p["problem"] or "a problem" for p in n["problems"])   # its own words
                elif n["problems"]:
                    line += f"  problems {len(n['problems'])}"
                if n["missing"]:
                    line += f"  no result {len(n['missing'])}"
                if n.get("unread"):
                    line += f"  unreadable {n['unread']}"
                for note in n.get("notes") or []:
                    line += f"  ({note})"
                click.echo(line)
    finally:
        conn.close()


@storage_group.command('nas-backup')
@click.argument('name', required=False)
@click.option('--nas-key', metavar='"PUBLIC LINE"', help="The NAS's key (nomad-backup.py setup prints it).")
@click.option('--nas-address', metavar='ADDRESS',
              help="Where the NAS connects from (sshd's from=; nomad-backup.py address says).")
@click.option('--copy', 'copies', multiple=True, metavar='CLUSTER-FOLDER=NAS-FOLDER',
              help="A folder here and where it goes on the NAS (repeat; given, they replace the list).")
@click.option('--lead', help="Whom the folders are listed as, and read as when a folder's owner can't "
                             "(the PI); default: each folder's owner.")
@click.option('--on', 'place', metavar='SERVER:/PATH', help="Where those folders are, as the storage scans name it.")
@click.option('--at', 'at', metavar='HH:MM', help="When the NAS starts its copy each night (default 23:40).")
@click.option('--exclude', 'excludes', multiple=True, metavar='PATTERN',
              help="What rsync leaves out (repeat; given, they replace the list; default .nfs*).")
@click.option('--gate', metavar='PATH', help="nomad-gate's full path here (default /usr/local/sw/nomad/bin/nomad-gate).")
@click.option('--chosen-by', 'chosen_by', type=click.Choice(['lead', 'nobody']),
              help="lead (1.88.0): only the folders the lead picks in the Console are copied; nobody: everything, "
                   "as before.")
@click.option('--until-chosen', 'until_chosen', type=click.Choice(['nothing', 'everything']),
              help="--chosen-by lead: what is copied before the lead picks (default nothing).")
@click.option('--people', metavar='GROUP', help="(1.89.0) Only the folders of this group's people and the lead's, in "
              "a copied folder that holds everyone's (a cluster's /home or /scratch); none takes it out.")
@click.option('--nas', 'to', metavar='SERVER', help="(1.96.0) The NAS it lands on, as the storage scans name it, "
                                                  "when NAME isn't that (a second copy to one NAS, from another "
                                                  "place: NAME nas1-scratch, --nas nas1). 'none' takes it out.")
@click.option('--bring-back', 'bring_back', type=click.Choice(['on', 'off']),
              help="(1.100.0) on: the lead may have a folder the NAS holds brought back here, written as its "
                   "owner into a new folder beside where it was (the NAS's key then writes here, only that); "
                   "off, as before: the key only reads.")
@click.option('--off', is_flag=True, help="Take NAME out, and its key's line.")
@click.option('--apply', is_flag=True, help="Write it (else only say what would change).")
@click.pass_context
def storage_nas_backup_cmd(ctx, name, nas_key, nas_address, copies, lead, place, at, excludes, gate, chosen_by,
                           until_chosen, people, to, bring_back, off, apply):
    """A lab's NAS copying folders of this cluster each night (1.80.1): all
    its settings in [nas_backups.NAME] of nomad.toml, and the NAS key's line
    in this account's ~/.ssh/authorized_keys (nomad-gate serve --nas NAME
    --config NOMAD-TOML: the gate reads the folders from there). Run it as
    the account with nomad-gate, the one the NAS connects to. The same
    command again with other options changes NAME. Without NAME: the NAS
    copies set here. On the NAS, nomad-backup.py fetch --apply takes the
    settings."""
    from nomad.config.edit import loads, table_text
    from nomad.storage import nas_backups
    if not name:
        got, problems = nas_backups.from_config(ctx.obj.get('config') or {})
        if not got and not problems:
            click.echo("No NAS copies here ([nas_backups] in nomad.toml; nomad storage nas-backup NAME ...).")
        for n in got:
            click.echo(f"{n['name']}: {len(n['copies'])} folder(s), every night at {n['at']}"
                       + (f", from {n['on']}" if n['on'] else "") + (f", listed as {n['lead']}" if n['lead'] else "")
                       + (", folders may be brought back" if n.get('bring_back') else ""))
            for src, dst in n['copies'].items():
                click.echo(f"  {src} -> {dst}")
        for p in problems:
            click.echo(f"  problem: {p}")
        return
    edit = _lab_edit(ctx)
    path = ("nas_backups", name)
    if edit.assigned(("nas_backups",)) or edit.assigned(path) or edit.defined_inline(path):
        raise click.ClickException("[nas_backups] is written another way here (inline): change it by hand")
    old = ((edit.data.get("nas_backups") or {}).get(name))
    old = dict(old) if isinstance(old, dict) else None
    config_path = str(Path(edit.path).expanduser().resolve())
    if off:
        if old is None:
            click.echo(f"No NAS copy {name} here. Nothing to change.")
            return
        body = None
    else:
        body = dict(old or {})
        m = nas_backups.AT_RE.fullmatch(at or "")
        if m:
            at = f"{int(m.group(1)):02d}:{m.group(2)}"
        for key, val in (("nas_key", nas_key), ("nas_address", nas_address), ("lead", lead), ("on", place),
                         ("at", at), ("gate", gate)):
            if val is not None:
                body[key] = val.strip() if key == "nas_key" else val
        if copies:
            pairs = {}
            for c in copies:
                src, eq, dst = c.partition("=")
                if not eq:
                    raise click.UsageError(f"--copy {c!r}: CLUSTER-FOLDER=NAS-FOLDER")
                pairs[src.rstrip("/")] = dst.rstrip("/")
            body["copies"] = pairs
        if excludes:
            body["excludes"] = list(excludes)
        if chosen_by == "lead":
            body["chosen_by"] = "lead"
        elif chosen_by == "nobody":
            body.pop("chosen_by", None)
            body.pop("until_chosen", None)
        if until_chosen is not None:
            body["until_chosen"] = until_chosen
        if people == "none":
            body.pop("people", None)
        elif people is not None:
            body["people"] = people
        if to == "none":
            body.pop("nas", None)
        elif to is not None:
            body["nas"] = to
        if bring_back == "on":
            body["bring_back"] = True
        elif bring_back == "off":
            body.pop("bring_back", None)
        body.setdefault("at", nas_backups.DEFAULT_AT)
        body.setdefault("excludes", list(nas_backups.DEFAULT_EXCLUDES))
        order = nas_backups.KEYS
        body = {k: body[k] for k in order if k in body} | {k: v for k, v in body.items() if k not in order}
        _got, problems = nas_backups.one(name, body)
        if problems:
            raise click.UsageError("; ".join(problems))
        for need in ("nas_key", "nas_address"):
            if not body.get(need):
                raise click.UsageError(f"--{need.replace('_', '-')} is needed (the NAS's key is let in from its address only)")
        try:
            from nomad.actions.agent import parse_public_key
            parse_public_key(body["nas_key"])
        except ValueError as e:
            raise click.UsageError(f"--nas-key: {e}") from None
    same = body == old
    if not same:
        edit.set_table(path, body or {})

    def check_back(d):
        return ((d.get("nas_backups") or {}).get(name)) == body

    if not check_back(loads(edit.text)):
        raise click.ClickException("the edit didn't read back as meant: nothing written")
    from nomad.submit import remote
    key = (body or old or {}).get("nas_key")
    gate_path = (body or old or {}).get("gate", nas_backups.DEFAULT_GATE)
    try:
        if body is None:
            status, lines = remote.remove_key(key, apply=apply) if key else ("absent", [])
        else:
            status, lines = remote.install_key(key, origins=body["nas_address"], gate_path=gate_path, apply=apply,
                                               backup={"name": name, "config": config_path})
    except (ValueError, OSError) as e:
        raise click.ClickException(f"the NAS key's line: {e}") from None
    if same and status == "present":
        click.echo(f"{name} is so already, and its key's line too. Nothing to change.")
        return
    if not apply:
        if not same:
            if body is None:
                click.echo(f"Would take [nas_backups.{name}] out of {edit.path}.")
            else:
                click.echo(f"Would write, in {edit.path}:")
                click.echo(table_text(path, body))
        for line in lines:
            if not line.startswith("Nothing written"):
                click.echo(line)
        click.echo("Run again with --apply to write it.")
        return
    if not same:
        try:
            keep = edit.save(check_back, tag="nas-backup")
        except ValueError as e:
            raise click.ClickException(f"nothing written: {e}") from None
        click.echo(f"Written in {edit.path}" + (f" (the file before: {keep.name})" if keep else "") + ".")
    for line in lines:
        click.echo(line)
    if body is not None:
        click.echo("On the NAS, as root: nomad-backup.py fetch --apply takes these settings.")
        if body.get("chosen_by") == "lead":
            click.echo(f"{body['lead']} picks its folders in the Console (My lab > Storage); before that, "
                       f"{'everything' if body.get('until_chosen') == 'everything' else 'nothing'} is copied.")
        if body.get("people"):
            click.echo(f"Only the folders of {body['people']}'s people (and {body['lead']}'s) are offered and copied.")


@storage_group.command('backup-system')
@click.argument('name')
@click.option('--results', metavar='PATTERN', help="Each person's result file, with {user}: /tmp/.backup.*.{user}; "
              "for --format nomad, the NAS's reports the gate keeps: ~ACCOUNT/.local/state/nomad-gate/backups/NAS/*.json")
@click.option('--covers', multiple=True, metavar='FOLDER', help="What it copies, in people's words (repeat): ~/backedup; "
              "for a NAS copying a lab's folders, their full paths (/scratch/lab1)")
@click.option('--on', 'place', metavar='SERVER:/PATH', help="Where those folders are, as the storage scans name it.")
@click.option('--runs', metavar='PATTERN', help="Each run's own log, naming whom it started.")
@click.option('--started', metavar='TEXT', help="How that log names each one, with {user} (default u='{user}').")
@click.option('--format', 'fmt', type=click.Choice(['clusterbackup', 'nomad', 'rsync']),
              help="How a result reads (default clusterbackup); nomad: a lab's NAS copying the lab's folders "
                   "(nomad storage script --nas-backup, 1.80.0); rsync: a nightly rsync --stats copy of a whole "
                   "place, from its logs (--results the logs, --job its part of them, 1.92.0).")
@click.option('--job', metavar='TEXT', help="--format rsync: the log's line that starts this copy's part "
              "(\"--- Job: /mnt/pool/home/ ---\").")
@click.option('--host', metavar='HOST', help="--format nomad: the reports are kept on HOST, by its gate (a lab's "
              "workstation the NAS copies from, 1.87.4): read over ssh from here.")
@click.option('--ssh-user', 'ssh_user', metavar='ACCOUNT', help="--host: the account ssh logs in as there "
              "(default: as ssh's own settings here say).")
@click.option('--off', is_flag=True, help="Take NAME out (the collector stays on for any other).")
@click.option('--apply', is_flag=True, help="Write it (else only say what would change).")
@click.pass_context
def storage_backup_system_cmd(ctx, name, results, covers, place, runs, started, fmt, job, host, ssh_user, off, apply):
    """A backup another tool makes, for the backup_results collector to read
    on this machine (1.79.0): [[collectors.backup_results.systems]] NAME in
    nomad.toml, and [collectors.backup_results] enabled. The same command
    again with other options changes NAME; --off takes it out. A lab's NAS
    copying the lab's folders (1.80.0): --format nomad, --results the
    reports nomad-gate keeps for it, --covers each folder's full path; when
    the gate is on a machine where nomad doesn't collect (a lab's
    workstation, 1.87.4), --host reads them over ssh from here. A nightly
    rsync copy of a whole place (1.92.0): --format rsync, --results its
    logs, --job the line that starts its part, --on the place it copies."""
    from nomad.cli import _lab_edit
    from nomad.collectors.backup_results import systems_from
    from nomad.config.edit import loads, table_text
    edit = _lab_edit(ctx)
    path = ("collectors", "backup_results", "systems")
    if edit.assigned(path) or edit.assigned(("collectors", "backup_results")) or edit.defined_inline(path):
        raise click.ClickException("[collectors.backup_results] is written another way here (inline): change it by hand")
    section = ((edit.data.get("collectors") or {}).get("backup_results") or {})
    entries = [e for e in (section.get("systems") or []) if isinstance(e, dict)]
    old = next((e for e in entries if e.get("name") == name), None)
    if off:
        if old is None:
            click.echo(f"No backup system {name} here. Nothing to change.")
            return
        body = None
    else:
        body = dict(old or {"name": name})
        for key, val in (("results", results), ("format", fmt), ("job", job), ("on", place), ("runs", runs),
                         ("started", started), ("host", host), ("ssh_user", ssh_user)):
            if val is not None:
                body[key] = val
        if covers:
            body["covers"] = list(covers)
        order = ("name", "results", "format", "job", "covers", "on", "host", "ssh_user", "runs", "started", "late_hours",
                 "settle_hours")
        body = {k: body[k] for k in order if k in body} | {k: v for k, v in body.items() if k not in order}
        got, problems = systems_from({"systems": [body]})
        if problems:
            raise click.UsageError("; ".join(problems))
        if body == old and section.get("enabled") is True:
            click.echo(f"{name} is so already. Nothing to change.")
            return
    head = {k: v for k, v in section.items() if k != "systems"}
    if body is not None:
        head["enabled"] = True
    edit.set_table(("collectors", "backup_results"), head)
    edit.remove_entries(path, name=name)
    if body is not None:
        edit.add_entry(path, body)

    def check_back(d):
        sec = ((d.get("collectors") or {}).get("backup_results") or {})
        mine = [e for e in (sec.get("systems") or []) if isinstance(e, dict) and e.get("name") == name]
        others = [e for e in (sec.get("systems") or []) if isinstance(e, dict) and e.get("name") != name]
        was = [e for e in entries if e.get("name") != name]
        return others == was and (mine == ([body] if body is not None else []))

    if not check_back(loads(edit.text)):
        raise click.ClickException("the edit didn't read back as meant: nothing written")
    if not apply:
        if body is None:
            click.echo(f"Would take backup system {name} out of {edit.path}.")
        else:
            click.echo(f"Would write, in {edit.path}:")
            click.echo(table_text(("collectors", "backup_results"), head))
            click.echo(table_text(path, body, array=True))
        click.echo("Run again with --apply to write it.")
        return
    try:
        keep = edit.save(check_back, tag="backup-system")
    except ValueError as e:
        raise click.ClickException(f"nothing written: {e}") from None
    click.echo(f"Written in {edit.path}" + (f" (the file before: {keep.name})" if keep else "") + ".")
    if body is not None:
        click.echo("The next `nomad collect` here reads its results (nomad collect -C backup_results --once to try now).")


@storage_group.command('source')
@click.argument('name')
@click.option('--host', metavar='HOST', help="Reach it over ssh (leave out when the files are on this machine).")
@click.option('--ssh-user', 'ssh_user', metavar='ACCOUNT', help="The account ssh logs in as there "
              "(default: as ssh's own settings here say).")
@click.option('--dir', 'out_dir', metavar='FOLDER', help="Where nomad-storage.sh writes there "
              "(default /var/lib/nomad-storage).")
@click.option('--usage-dir', 'usage_dir', metavar='FOLDER', help="usage.txt's own folder, when usage runs apart "
              "from the scan.")
@click.option('--off', is_flag=True, help="Take NAME out (the collector stays on for any other).")
@click.option('--apply', is_flag=True, help="Write it (else only say what would change).")
@click.pass_context
def storage_source_cmd(ctx, name, host, ssh_user, out_dir, usage_dir, off, apply):
    """A storage server whose scans the storage_use collector reads here
    (1.87.4): [[collectors.storage_use.sources]] NAME in nomad.toml, and the
    collector on. nomad-storage.sh runs there (nomad storage cron says how);
    this is the reading side. The same command again with other options
    changes NAME; --off takes it out. Its other settings (copy_of, copies,
    same_accounts, account_floor) are kept as they are."""
    from nomad.cli import _lab_edit
    from nomad.collectors.storage_use import sources_from
    from nomad.config.edit import loads, table_text
    edit = _lab_edit(ctx)
    path = ("collectors", "storage_use", "sources")
    if edit.assigned(path) or edit.assigned(("collectors", "storage_use")) or edit.defined_inline(path):
        raise click.ClickException("[collectors.storage_use] is written another way here (inline): change it by hand")
    section = ((edit.data.get("collectors") or {}).get("storage_use") or {})
    entries = [e for e in (section.get("sources") or []) if isinstance(e, dict)]
    old = next((e for e in entries if (e.get("server") or e.get("host")) == name), None)
    if off:
        if old is None:
            click.echo(f"No storage source {name} here. Nothing to change.")
            return
        body = None
    else:
        body = dict(old or {"server": name})
        body["server"] = name
        for key, val in (("host", host), ("ssh_user", ssh_user), ("dir", out_dir), ("usage_dir", usage_dir)):
            if val is not None:
                body[key] = val
        order = ("server", "host", "ssh_user", "dir", "usage_dir")
        body = {k: body[k] for k in order if k in body} | {k: v for k, v in body.items() if k not in order}
        got, problems = sources_from({"sources": [body]})
        if problems:
            raise click.UsageError("; ".join(problems))
        if body == old and section.get("enabled") is True:
            click.echo(f"{name} is so already. Nothing to change.")
            return
    head = {k: v for k, v in section.items() if k != "sources"}
    if body is not None:
        head["enabled"] = True
    edit.set_table(("collectors", "storage_use"), head)
    if old is not None:
        # by its server name; one written with only a host, by that host and no server
        edit.remove_entries(path, server=old.get("server"), **({} if old.get("server") else {"host": name}))
    if body is not None:
        edit.add_entry(path, body)

    def check_back(d):
        sec = ((d.get("collectors") or {}).get("storage_use") or {})
        rows = [e for e in (sec.get("sources") or []) if isinstance(e, dict)]
        mine = [e for e in rows if (e.get("server") or e.get("host")) == name]
        others = [e for e in rows if (e.get("server") or e.get("host")) != name]
        was = [e for e in entries if (e.get("server") or e.get("host")) != name]
        return others == was and (mine == ([body] if body is not None else []))

    if not check_back(loads(edit.text)):
        raise click.ClickException("the edit didn't read back as meant: nothing written")
    if not apply:
        if body is None:
            click.echo(f"Would take storage source {name} out of {edit.path}.")
        else:
            click.echo(f"Would write, in {edit.path}:")
            click.echo(table_text(("collectors", "storage_use"), head))
            click.echo(table_text(path, body, array=True))
        click.echo("Run again with --apply to write it.")
        return
    try:
        keep = edit.save(check_back, tag="storage-source")
    except ValueError as e:
        raise click.ClickException(f"nothing written: {e}") from None
    click.echo(f"Written in {edit.path}" + (f" (the file before: {keep.name})" if keep else "") + ".")
    if body is not None:
        click.echo("The next `nomad collect` here reads it (nomad collect -C storage_use --once to try now).")


@storage_group.command('copies')
@click.option('--owner', help="Only this person's places (as the Console's My storage shows them).")
@click.option('--top', 'top', type=click.IntRange(0, 1000), default=20, show_default=True,
              help="Matches listed, largest space beyond one place first.")
@click.option('--counts', is_flag=True, help="The totals and each server's count alone: no folder, no name.")
@click.option('--json', 'as_json', is_flag=True, help="The Console's answer, as JSON.")
@click.option('--db', type=click.Path(dir_okay=False), help="Database (default: as for use).")
@click.pass_context
def storage_copies_cmd(ctx, owner, top, counts, as_json, db):
    """The same folders in more than one place (1.90.0), from the storage
    scans: the same files (their names and sizes, the scans' fingerprints,
    1.91.0), the same size and number of files where a scan took no
    fingerprint, or maybe (one person's folders of the same name, close in
    size). Among each person's own places: one on a server nomad.toml says
    holds copies of another (copy_of, copies) is its backup, and so is one
    copy of a folder on a server with no backup ([console.storage_copies]
    no_backup); of the rest, one is kept (changed last) and the others are
    more copies, the space they take said. Read only."""
    import json as _json

    from nomad.storage import copies as C
    from nomad.usage import sources
    s = C.settings((ctx.obj or {}).get('config'))
    for p in s.problems:
        click.echo(f"note: {p}", err=True)
    conn = sources.open_db(_usage_db(ctx, db))
    try:
        found = C.find(conn, s)
    finally:
        conn.close()
    a = C.answer(found, s, {owner} if owner else None, names=not counts)

    def size(b):
        return f"{b / 1e12:.2f} TB" if b >= 1e12 else f"{b / 1e9:.1f} GB"
    t = a["totals"]
    if as_json:
        if counts:
            a = {"totals": t, "only_backups": a["only_backups"], "between_people": a["between_people"],
                 "min_gb": a["min_gb"], "close": a["close"]}
        click.echo(_json.dumps(a, indent=2))
        return
    head = (f"{t['groups']} match(es) of {a['min_gb']:g} GB or more ({t['files']} the same files, "
            f"{t['size']} the same size, {t['maybe']} maybe): {t['with_more']} with someone's more copies, "
            f"{size(t['extra_bytes'])} beyond one place each; {t['backups']} place(s) a backup "
            f"({size(t['backup_bytes'])}), {a['only_backups']} match(es) only a place and its backups, "
            f"{a['between_people']} the same in different people's folders")
    click.echo(("Of " + owner + "'s places: " if owner else "") + head)
    if counts:
        per: dict[str, list] = {}
        for g in C.seen_by(found, {owner} if owner else None, s.no_backup):
            for p in g["places"]:
                if p["role"] == "also":
                    r = per.setdefault(p["server"], [0, 0])
                    r[0] += 1
                    r[1] += p["bytes"]
        for server, (n, b) in sorted(per.items(), key=lambda kv: -kv[1][1]):
            click.echo(f"  {server}: {n} more cop(ies), {size(b)}")
        return
    for g in a["groups"][:top]:
        label = {"files": "the same files", "size": "the same size"}.get(g["kind"], "maybe the same")
        name = f" {g['name']}" if g["name"] else ""
        click.echo(f"\n{label}{name}: {size(g['bytes'])}, {g['files']} files, "
                   f"{size(g['extra_bytes'])} beyond one place ({', '.join(g.get('owners') or [])})")
        for p in g["places"]:
            what = {"kept": "kept", "also": "more", "backup": "backup"}[p["role"]]
            when = str(p["newest"] or "")[:10]
            extra = ""
            if p.get("backup_of"):
                extra = (f"  a backup of {p['backup_of']}" if p.get("why") == "set"
                         else f"  the copy of {p['backup_of']}'s, which has no backup")
            elif p["role"] == "kept" and p.get("why") == "no_backup":
                extra = "  (this server has no backup)"
            each = f"  {size(p['bytes'])}" if g["kind"] != "size" else ""
            whose = f"  ({p['owner']}'s)" if p.get("owner") and len(g.get("owners") or []) > 1 else ""
            click.echo(f"  {what:<12}  {p['server']}:{p['where']}{whose}  newest change {when or '-'}{each}{extra}")
    if len(a["groups"]) > top:
        click.echo(f"\n({len(a['groups']) - top} more: --top {len(a['groups'])})")


@storage_group.command('status')
@click.option('--db', type=click.Path(dir_okay=False), help="Database (default: as for use).")
@click.pass_context
def storage_status_cmd(ctx, db):
    """What the storage_use collector read from each server, and when."""
    from nomad.storage import views
    from nomad.usage import sources
    conn = sources.open_db(_usage_db(ctx, db))

    def at(t):
        return str(t or '-')[:16].replace('T', ' ')
    try:
        rows = views.reads(conn)
        if not rows:
            click.echo("Nothing read yet: enable [collectors.storage_use] (nomad storage cron).")
            return
        known: dict[str, set] = {}
        for p in views.paths(conn):
            known.setdefault(p["server"], set()).add(p["path"])
        for r in rows:
            head = f"{r['server']}:"
            if r.get("read_at"):
                head += f" read {at(r['read_at'])}" + (f" ({r['note']})" if r.get("note") else "")
            if r.get("copy_of"):
                head += f"  [copies of {r['copy_of']}]"
            click.echo(head)
            for path, of in sorted((r.get("copies") or {}).items()):
                if path in known.get(r["server"], set()):
                    click.echo(f"  {path} holds copies of {of}'s files: never added to anyone's totals")
                else:
                    click.echo(f"  copies: {path} isn't one of its paths ({', '.join(sorted(known.get(r['server'], set()))) or 'none read yet'}): "
                               "nothing is marked as copies there; use the path exactly as the script reads it")
            if len(r.get("sites") or []) > 1:
                click.echo(f"  read by {len(r['sites'])} sites ({', '.join(r['sites'])}): only {r['site']}'s "
                           "readings are shown; read it from one")
            for mode in ("usage", "scan"):
                m = r.get(mode)
                if not m:
                    click.echo(f"  {mode}: none yet")
                    continue
                extra = ""
                if mode == "scan" and m["not_scanned"]:
                    extra += f"; {m['not_scanned']} top folders left for the next run"
                if mode == "scan" and m.get("odd_names"):
                    extra += f"; {m['odd_names']} left out for a tab, line break or backslash in the name"
                if mode == "scan" and m.get("unreadable"):
                    extra += f"; couldn't list {m['unreadable'].replace(chr(10), ', ')}"
                by = f", by {m['run_by']}" if m.get("run_by") else ""
                click.echo(f"  {mode}: run of {at(m['started'])}{by}{extra}")
                if m.get("naming") == "none":
                    click.echo(f"    owners {r['server']} gives only as numbers are shown as numbers (uid N): if it "
                               "shares this machine's accounts, set same_accounts = true for it")
                if mode != "scan":
                    continue
                for n in m.get("nested") or []:
                    if n["top"]:
                        click.echo(f"    left out {n['path'].rstrip('/')}/{n['top']}: it is {n['is']}, scanned as that path")
                    else:
                        click.echo(f"    left out {n['path']}: the same as {n['is']}, scanned once")
                for n in m.get("contains") or []:
                    click.echo(f"    {n['path'].rstrip('/')}/{n['top']} holds {n['holds']}, also scanned: what is "
                               "there is counted in both")
                if m.get("short_tops"):
                    click.echo(f"    {m['short_tops']} top folders measured short (time ran out, or "
                               + ("their owner can't read all of them" if m.get("scan_as") == "owner"
                                  else "find stopped early") + "): their last whole measurement stands")
                if m.get("scan_as") == "owner":
                    nm = m.get("not_measured") or []
                    click.echo(f"    measured as each owner (sudo -n -u): {m['carried'] or 0} top folders kept "
                               "from earlier nights, each with the time it was measured")
                    if nm:
                        whys = {"sudo": "sudo wouldn't act as them (asked again after a week)",
                                "name": "no account name to act as", "root": "root's (never acted as)",
                                "system": "system accounts' (below the lowest user number)",
                                "unreadable": "unreadable", "unreachable": "gone or unreadable as the owner"}
                        said = sorted({whys.get(x["why"], x["why"]) for x in nm})
                        click.echo(f"    not measured: {m['not_measured_owners']} owners, {len(nm)} top folders "
                                   f"({'; '.join(said)})")
    finally:
        conn.close()


@cli.command()
@click.option('--path', '-p', default='/localscratch', help='Filesystem path to analyze')
@click.option('--hours', '-h', type=int, default=24, help='Hours of history')
@click.option('--limit-gb', type=float, help='Disk limit in GB for projection')
@click.option('--db', type=click.Path(), help='Database path override')
@click.pass_context
def analyze(ctx: click.Context, path: str, hours: int, limit_gb: float, db: str) -> None:
    """A filesystem's trend: how fast it fills, and when it will be full.

    From the disk collector's readings of PATH over the last HOURS: a curve
    fitted to every reading (1.66.0), its rate now and, where it bends, its
    acceleration, and the size in a day and a week.
    """
    config = ctx.obj['config']

    if db:
        db_path = Path(db)
    else:
        db_path = get_db_path(config)

    if not db_path.exists():
        raise click.ClickException(f"Database not found: {db_path}")

    # Get historical data: the disk collector's readings (1.66.0: it read a
    # table the NAS collector writes, without a path, and failed)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    cols = {r[1] for r in conn.execute("PRAGMA table_info(filesystems)")}
    if not {"path", "timestamp", "used_bytes", "total_bytes"} <= cols:
        raise click.ClickException(f"{db_path}: no disk readings (the disk collector writes them)")
    pct = "used_percent" if "used_percent" in cols else "100.0 * used_bytes / NULLIF(total_bytes, 0)"
    since = (datetime.now() - timedelta(hours=hours)).isoformat()
    rows = conn.execute(
        f"""
        SELECT timestamp, used_bytes, {pct} AS used_percent, total_bytes
        FROM filesystems
        WHERE path = ?
          AND timestamp > ?
        ORDER BY timestamp ASC
        """,
        (path, since)
    ).fetchall()

    if not rows:
        known = [r[0] for r in conn.execute("SELECT DISTINCT path FROM filesystems ORDER BY path LIMIT 12")]
        raise click.ClickException(f"No readings of {path} in the last {hours} hours"
                                   + (f" (read: {', '.join(known)})" if known else ""))

    # Convert to history format
    history = [dict(row) for row in rows]

    # Determine limit
    limit_bytes = None
    if limit_gb:
        limit_bytes = int(limit_gb * 1e9)
    elif history:
        limit_bytes = history[-1]['total_bytes']

    # Analyze
    analysis = analyze_disk_fit(history, limit_bytes=limit_bytes)   # 1.66.0: over every reading

    # Display results
    click.echo()
    click.echo(click.style(f"═══ Analysis: {path} ═══", bold=True))
    click.echo(f"  Records:     {analysis.n_points}")
    click.echo(f"  Time span:   {analysis.time_span_hours:.1f} hours")
    click.echo()

    # Current state
    current_gb = analysis.current_value / 1e9
    total_gb = limit_bytes / 1e9 if limit_bytes else 0
    pct = (current_gb / total_gb * 100) if total_gb else 0

    click.echo(f"  Current:     {current_gb:.2f} GB / {total_gb:.2f} GB ({pct:.1f}%)")

    # Trend
    trend_colors = {
        'stable': 'green',
        'increasing_linear': 'yellow',
        'decreasing_linear': 'cyan',
        'accelerating_growth': 'red',
        'decelerating_growth': 'yellow',
        'accelerating_decline': 'cyan',
        'decelerating_decline': 'green',
        'unknown': 'white',
    }
    trend_color = trend_colors.get(analysis.trend.value, 'white')
    click.echo(f"  Trend:       {click.style(analysis.trend.value, fg=trend_color)}")

    # Derivatives
    if analysis.first_derivative:
        rate_gb = analysis.first_derivative / 1e9
        direction = "↑" if rate_gb > 0 else "↓" if rate_gb < 0 else "→"
        click.echo(f"  Rate:        {direction} {abs(rate_gb):.4f} GB/day")

    if analysis.second_derivative:
        accel_gb = analysis.second_derivative / 1e9
        direction = "↑↑" if accel_gb > 0 else "↓↓" if accel_gb < 0 else "→→"
        click.echo(f"  Accel:       {direction} {abs(accel_gb):.6f} GB/day²")

    # Projections
    click.echo()
    if analysis.projected_value_1d:
        proj_1d_gb = analysis.projected_value_1d / 1e9
        click.echo(f"  In 1 day:    {proj_1d_gb:.2f} GB")

    if analysis.projected_value_7d:
        proj_7d_gb = analysis.projected_value_7d / 1e9
        click.echo(f"  In 7 days:   {proj_7d_gb:.2f} GB")

    if analysis.days_until_limit:
        click.echo(f"  Days until full: {click.style(f'{analysis.days_until_limit:.1f}', fg='red')}")

    # Alert level
    click.echo()
    alert_colors = {
        'none': 'green',
        'info': 'blue',
        'warning': 'yellow',
        'critical': 'red',
    }
    alert_color = alert_colors.get(analysis.alert_level.value, 'white')
    click.echo(f"  Alert:       {click.style(analysis.alert_level.value.upper(), fg=alert_color)}")
    click.echo()


@cli.command()
@click.option('--db', type=click.Path(), help='Database path override')
@click.pass_context
def status(ctx: click.Context, db: str) -> None:
    """Show system status overview."""
    config = ctx.obj['config']

    if db:
        db_path = Path(db)
    else:
        db_path = get_db_path(config)

    if not db_path.exists():
        raise click.ClickException(f"Database not found: {db_path}")

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row

    click.echo()
    click.echo(click.style("═══ NØMAÐ Status ═══", bold=True))
    click.echo()

    # Filesystem status
    click.echo(click.style("Filesystems:", bold=True))
    try:
        fs_rows = conn.execute(
            """
            SELECT hostname,
                   round(used_bytes/1e9, 2) as used_gb,
                   round(total_bytes/1e9, 2) as total_gb,
                   round(usage_percent, 1) as pct,
                   timestamp
            FROM storage_state f1
            WHERE timestamp = (
                SELECT MAX(timestamp) FROM storage_state f2 WHERE f2.hostname = f1.hostname
            )
            ORDER BY hostname
            """
        ).fetchall()

        for row in fs_rows:
            pct = row['pct']
            color = 'green' if pct < 70 else 'yellow' if pct < 85 else 'red'
            bar_len = int(pct / 5)
            bar = '█' * bar_len + '░' * (20 - bar_len)
            click.echo(f"  {row['hostname']:<20} [{click.style(bar, fg=color)}] {click.style(f'{pct}%', fg=color)} ({row['used_gb']}/{row['total_gb']} GB)")
    except Exception:
        click.echo("  No filesystem data available")

    # Queue status
    click.echo(click.style("Queue:", bold=True))
    try:
        queue_rows = conn.execute(
            """
            SELECT partition, pending_jobs, running_jobs, total_jobs, timestamp
            FROM queue_state q1
            WHERE timestamp = (
                SELECT MAX(timestamp) FROM queue_state q2 WHERE q2.partition = q1.partition
            )
            ORDER BY partition
            """
        ).fetchall()

        if queue_rows:
            for row in queue_rows:
                click.echo(f"  {row['partition']:<15} Running: {row['running_jobs']:>3}  Pending: {row['pending_jobs']:>3}")
        else:
            click.echo("  No queue data")
    except Exception:
        click.echo("  No queue data available")

    # I/O status (from iostat)
    click.echo(click.style("I/O:", bold=True))
    try:
        iostat_row = conn.execute(
            """
            SELECT iowait_percent, user_percent, system_percent, idle_percent, timestamp
            FROM iostat_cpu
            ORDER BY timestamp DESC
            LIMIT 1
            """
        ).fetchone()

        if iostat_row:
            iowait = iostat_row['iowait_percent']
            iowait_color = 'green' if iowait < 10 else 'yellow' if iowait < 30 else 'red'
            click.echo(f"  CPU iowait:    {click.style(f'{iowait:.1f}%', fg=iowait_color)}")
            click.echo(f"  CPU user/sys:  {iostat_row['user_percent']:.1f}% / {iostat_row['system_percent']:.1f}%")

            # Device utilization
            device_rows = conn.execute(
                """
                SELECT device, util_percent, write_kb_per_sec, write_await_ms
                FROM iostat_device
                WHERE timestamp = (SELECT MAX(timestamp) FROM iostat_device)
                  AND device NOT LIKE 'loop%'
                  AND device NOT LIKE 'dm-%'
                ORDER BY util_percent DESC
                LIMIT 3
                """
            ).fetchall()

            for row in device_rows:
                util = row['util_percent']
                util_color = 'green' if util < 50 else 'yellow' if util < 80 else 'red'
                click.echo(f"  {row['device']:<12} util: {click.style(f'{util:.1f}%', fg=util_color):<8} write: {row['write_kb_per_sec']:.0f} KB/s  latency: {row['write_await_ms']:.1f}ms")
        else:
            click.echo("  No iostat data (run: nomad collect -C iostat --once)")
    except sqlite3.OperationalError:
        click.echo("  No iostat data (table not created yet)")

    click.echo()

    # CPU Core status (from mpstat)
    click.echo(click.style("CPU Cores:", bold=True))
    try:
        mpstat_row = conn.execute(
            """
            SELECT num_cores, avg_busy_percent, max_busy_percent, min_busy_percent,
                   std_busy_percent, busy_spread, imbalance_ratio, 
                   cores_idle, cores_saturated, timestamp
            FROM mpstat_summary
            ORDER BY timestamp DESC
            LIMIT 1
            """
        ).fetchone()

        if mpstat_row:
            avg_busy = mpstat_row['avg_busy_percent']
            busy_color = 'green' if avg_busy < 50 else 'yellow' if avg_busy < 80 else 'red'

            imbalance = mpstat_row['imbalance_ratio']
            imbalance_color = 'green' if imbalance < 0.3 else 'yellow' if imbalance < 0.6 else 'red'

            click.echo(f"  Cores:         {mpstat_row['num_cores']}")
            click.echo(f"  Avg busy:      {click.style(f'{avg_busy:.1f}%', fg=busy_color)}")
            click.echo(f"  Range:         {mpstat_row['min_busy_percent']:.1f}% - {mpstat_row['max_busy_percent']:.1f}% (spread: {mpstat_row['busy_spread']:.1f}%)")
            click.echo(f"  Imbalance:     {click.style(f'{imbalance:.2f}', fg=imbalance_color)} (std/avg)")

            if mpstat_row['cores_idle'] > 0:
                click.echo(f"  Idle cores:    {click.style(str(mpstat_row['cores_idle']), fg='cyan')} (<5% busy)")
            if mpstat_row['cores_saturated'] > 0:
                click.echo(f"  Saturated:     {click.style(str(mpstat_row['cores_saturated']), fg='red')} (>95% busy)")
        else:
            click.echo("  No mpstat data (run: nomad collect -C mpstat --once)")
    except sqlite3.OperationalError:
        click.echo("  No mpstat data (table not created yet)")

    click.echo()

    # Memory status (from vmstat)
    click.echo(click.style("Memory:", bold=True))
    try:
        vmstat_row = conn.execute(
            """
            SELECT swap_used_kb, free_kb, buffer_kb, cache_kb,
                   swap_in_kb, swap_out_kb, procs_blocked,
                   memory_pressure, timestamp
            FROM vmstat
            ORDER BY timestamp DESC
            LIMIT 1
            """
        ).fetchone()

        if vmstat_row:
            free_gb = vmstat_row['free_kb'] / 1024 / 1024
            cache_gb = vmstat_row['cache_kb'] / 1024 / 1024
            swap_mb = vmstat_row['swap_used_kb'] / 1024
            pressure = vmstat_row['memory_pressure']

            pressure_color = 'green' if pressure < 0.3 else 'yellow' if pressure < 0.6 else 'red'
            swap_color = 'green' if swap_mb < 100 else 'yellow' if swap_mb < 1000 else 'red'

            click.echo(f"  Free:          {free_gb:.2f} GB")
            click.echo(f"  Cache:         {cache_gb:.2f} GB")
            click.echo(f"  Swap used:     {click.style(f'{swap_mb:.0f} MB', fg=swap_color)}")
            click.echo(f"  Pressure:      {click.style(f'{pressure:.2f}', fg=pressure_color)}")

            if vmstat_row['procs_blocked'] > 0:
                click.echo(f"  Blocked procs: {click.style(str(vmstat_row['procs_blocked']), fg='yellow')}")
            if vmstat_row['swap_in_kb'] > 0 or vmstat_row['swap_out_kb'] > 0:
                click.echo(f"  Swap activity: {click.style('ACTIVE', fg='red')} (in:{vmstat_row['swap_in_kb']} out:{vmstat_row['swap_out_kb']} KB/s)")
        else:
            click.echo("  No vmstat data")
    except sqlite3.OperationalError:
        click.echo("  No vmstat data (table not created yet)")

    click.echo()

    # Node status (from scontrol)
    click.echo(click.style("Nodes:", bold=True))
    try:
        node_rows = conn.execute(
            """
            SELECT node_name, state, cpus_alloc, cpus_total,
                   memory_alloc_mb, memory_total_mb, cpu_load, reason
            FROM node_state
            WHERE timestamp = (SELECT MAX(timestamp) FROM node_state)
            ORDER BY node_name
            """
        ).fetchall()

        if node_rows:
            for node in node_rows:
                state = node['state']
                state_color = 'green' if state in ('IDLE', 'MIXED', 'ALLOCATED') else 'yellow' if 'DRAIN' in state else 'red'

                cpu_pct = (node['cpus_alloc'] / node['cpus_total'] * 100) if node['cpus_total'] else 0
                mem_pct = (node['memory_alloc_mb'] / node['memory_total_mb'] * 100) if node['memory_total_mb'] else 0

                click.echo(f"  {node['node_name']:<15} {click.style(state, fg=state_color):<12} CPU: {node['cpus_alloc']}/{node['cpus_total']} ({cpu_pct:.0f}%)  Mem: {mem_pct:.0f}%  Load: {node['cpu_load']:.2f}")

                if node['reason']:
                    click.echo(f"    └─ Reason: {click.style(node['reason'], fg='yellow')}")
        else:
            click.echo("  No node data")
    except sqlite3.OperationalError:
        click.echo("  No node data (table not created yet)")

    click.echo()

    # GPU status (if available)
    try:
        gpu_rows = conn.execute(
            """
            SELECT gpu_index, gpu_name, gpu_util_percent, memory_util_percent,
                   memory_used_mb, memory_total_mb, temperature_c, power_draw_w
            FROM gpu_stats
            WHERE timestamp = (SELECT MAX(timestamp) FROM gpu_stats)
            ORDER BY gpu_index
            """
        ).fetchall()

        if gpu_rows:
            click.echo(click.style("GPUs:", bold=True))
            for gpu in gpu_rows:
                util = gpu['gpu_util_percent']
                util_color = 'green' if util < 50 else 'yellow' if util < 80 else 'red'
                temp = gpu['temperature_c']
                temp_color = 'green' if temp < 70 else 'yellow' if temp < 85 else 'red'

                mem_pct = (gpu['memory_used_mb'] / gpu['memory_total_mb'] * 100) if gpu['memory_total_mb'] else 0
                power = gpu['power_draw_w']
                power = f"{power:.0f}W" if power is not None else "n/a"

                click.echo(f"  GPU {gpu['gpu_index']}: {gpu['gpu_name']}")
                click.echo(f"    Util: {click.style(f'{util:.0f}%', fg=util_color)}  Mem: {mem_pct:.0f}%  Temp: {click.style(f'{temp}°C', fg=temp_color)}  Power: {power}")
            click.echo()
    except sqlite3.OperationalError:
        pass  # No GPU table - skip silently

    click.echo()

    # Recent collection stats
    click.echo(click.style("Collection:", bold=True))
    try:
        collection_rows = conn.execute(
        """
        SELECT collector, 
               COUNT(*) as runs,
               SUM(CASE WHEN success THEN 1 ELSE 0 END) as successes,
               MAX(completed_at) as last_run
        FROM collection_log
        WHERE started_at > datetime('now', '-24 hours')
        GROUP BY collector
        """
        ).fetchall()
        if collection_rows:
            for row in collection_rows:
                success_rate = (row['successes'] / row['runs'] * 100) if row['runs'] else 0
                color = 'green' if success_rate == 100 else 'yellow' if success_rate > 90 else 'red'
                click.echo(f"  {row['collector']:<15} {row['runs']:>3} runs  {click.style(f'{success_rate:.0f}% success', fg=color)}")
            else:
                click.echo("  No collection data")
    except Exception:
            click.echo(" No collection data available")
    click.echo()

    # Cloud Resources
    try:
        cloud_count = conn.execute(
            "SELECT COUNT(DISTINCT node_name) as n FROM cloud_metrics WHERE node_name NOT LIKE 'EC2/%'"
        ).fetchone()
        if cloud_count and cloud_count['n'] > 0:
            click.echo(click.style("Cloud Resources:", bold=True))
            cloud_instances = conn.execute(
                "SELECT DISTINCT node_name, instance_type, availability_zone "
                "FROM cloud_metrics WHERE node_name NOT LIKE 'EC2/%' AND instance_type IS NOT NULL"
            ).fetchall()
            for inst in cloud_instances:
                cpu_row = conn.execute(
                    "SELECT AVG(value) as avg_cpu FROM cloud_metrics "
                    "WHERE node_name = ? AND metric_name = 'cpu_util' "
                    "AND timestamp > datetime('now', '-7 days')",
                    (inst['node_name'],)
                ).fetchone()
                mem_row = conn.execute(
                    "SELECT AVG(value) as avg_mem FROM cloud_metrics "
                    "WHERE node_name = ? AND metric_name = 'mem_util' "
                    "AND timestamp > datetime('now', '-7 days')",
                    (inst['node_name'],)
                ).fetchone()
                cost_row = conn.execute(
                    "SELECT value FROM cloud_metrics "
                    "WHERE node_name LIKE ? AND metric_name = 'daily_cost_usd' "
                    "ORDER BY timestamp DESC LIMIT 1",
                    ('EC2/' + inst['node_name'],)
                ).fetchone()
                cpu_val = cpu_row['avg_cpu'] if cpu_row and cpu_row['avg_cpu'] else 0
                mem_val = mem_row['avg_mem'] if mem_row and mem_row['avg_mem'] else 0
                cost_val = cost_row['value'] if cost_row else 0
                cpu_color = 'green' if cpu_val < 50 else 'yellow' if cpu_val < 80 else 'red'
                mem_color = 'green' if mem_val < 50 else 'yellow' if mem_val < 80 else 'red'
                cpu_bar_len = int(cpu_val / 5)
                cpu_bar = chr(9608) * cpu_bar_len + chr(9617) * (20 - cpu_bar_len)
                click.echo(
                    "  {:<18} {:<14} [{}] CPU: {}  Mem: {}  ${:.2f}/day".format(
                        inst['node_name'], inst['instance_type'],
                        click.style(cpu_bar, fg=cpu_color),
                        click.style(f"{cpu_val:.0f}%", fg=cpu_color),
                        click.style(f"{mem_val:.0f}%", fg=mem_color),
                        cost_val))
            total_cost = conn.execute(
                "SELECT SUM(value) as total FROM cloud_metrics "
                "WHERE metric_name = 'daily_cost_usd' AND timestamp > datetime('now', '-7 days')"
            ).fetchone()
            if total_cost and total_cost['total']:
                click.echo("  {:<34} {}".format('Total 7-day cost:',
                    click.style("${:.2f}".format(total_cost['total']), fg='yellow', bold=True)))
            click.echo()
    except sqlite3.OperationalError:
        pass

def _show_active_alerts(conn, config) -> None:
    """Conditions that hold now (seen within the episode gap), from alert_state."""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(alert_state)")}
    if not cols:
        return
    gap = float((config.get('alerts', {}) or {}).get('episode_gap_minutes', 60))
    since = (datetime.now() - timedelta(minutes=gap)).isoformat()
    site = "source_site" if "source_site" in cols else "NULL"
    now_sev = "COALESCE(last_severity, severity)" if "last_severity" in cols else "severity"
    active = conn.execute(
        f"SELECT {site}, {now_sev}, message, first_seen, last_raised, raised_count "
        "FROM alert_state WHERE last_seen >= ? "
        f"ORDER BY CASE {now_sev} WHEN 'critical' THEN 0 WHEN 'warning' THEN 1 ELSE 2 END, "
        "first_seen", (since,)).fetchall()
    click.echo(click.style(f"  Active now: {len(active)}", bold=True)
               + ("" if active else " (no condition seen in the last "
                  f"{gap:g} minutes)"))
    for r in active:
        color = {'critical': 'red', 'warning': 'yellow'}.get(r[1], 'blue')
        where = f"{r[0]}: " if r[0] else ""
        click.echo(f"    {click.style(r[1].upper()[:4], fg=color)}  {where}{r[2]}")
        click.echo(f"          since {str(r[3])[:16].replace('T', ' ')}, "
                   + (f"raised {r[5]}x, last {str(r[4] or '-')[:16].replace('T', ' ')}" if r[5] else
                      "not mailed yet: waiting, as it may pass on its own ([alerts.wait])"))
    click.echo()
    click.echo(click.style("  Raised, newest first", bold=True))
    click.echo()


@cli.command()
@click.option('--db', type=click.Path(), help='Database path override')
@click.option('--unresolved', is_flag=True, help='Show only unresolved alerts')
@click.option('--severity', type=click.Choice(['info', 'warning', 'critical']), help='Filter by severity')
@click.pass_context
def alerts(ctx: click.Context, db: str, unresolved: bool, severity: str) -> None:
    """Show and manage alerts."""
    config = ctx.obj['config']

    if db:
        db_path = Path(db)
    else:
        db_path = get_db_path(config)

    if not db_path.exists():
        raise click.ClickException(f"Database not found: {db_path}")

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row

    # Check if alerts table exists
    table_check = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='alerts'"
    ).fetchone()
    if not table_check:
        click.echo()
        click.echo("  No alerts table found. Use NØMAÐ Console for real-time alerts.")
        click.echo()
        conn.close()
        return

    # Build query
    query = "SELECT * FROM alerts WHERE 1=1"
    params = []

    if unresolved:
        query += " AND resolved = 0"

    if severity:
        query += " AND severity = ?"
        params.append(severity)

    query += " ORDER BY timestamp DESC LIMIT 20"

    rows = conn.execute(query, params).fetchall()

    click.echo()
    click.echo(click.style("═══ Alerts ═══", bold=True))
    click.echo()
    _show_active_alerts(conn, config)

    if not rows:
        click.echo("  No alerts found")
        click.echo()
        return

    severity_colors = {
        'info': 'blue',
        'warning': 'yellow',
        'critical': 'red',
    }

    # Enrich alerts with insight narratives
    _stype_narr = {}
    _stype_rec = {}
    try:
        from nomad.insights import InsightEngine
        _eng = InsightEngine(db_path, hours=168)
        for _s, _n in _eng.narratives:
            _k = _s.signal_type.value
            if _k not in _stype_narr:
                _stype_narr[_k] = _n
        for _ins in _eng.insights:
            if _ins.recommendation:
                for _s in _ins.source_signals:
                    _k = _s.signal_type.value
                    if _k not in _stype_rec:
                        _stype_rec[_k] = _ins.recommendation
    except Exception:
        pass
    _alert_src = {"disk": "disk", "memory": "memory", "gpu": "gpu", "job": "jobs", "slurm": "jobs", "network": "network", "cloud": "cloud"}
    for row in rows:
        color = severity_colors.get(row['severity'], 'white')
        resolved = '✓' if row['resolved'] else '○'

        click.echo(f"  {resolved} [{click.style(row['severity'].upper(), fg=color)}] {row['timestamp']}")
        click.echo(f"    {row['message']}")
        if row['source']:
            click.echo(f"    Source: {row['source']}")
        _src = row["source"] if "source" in row.keys() else None
        _st = _alert_src.get(_src, _src) if _src else None
        _narr = _stype_narr.get(_st) if _st else None
        _rec = _stype_rec.get(_st) if _st else None
        if _narr:
            click.echo(click.style(f"    Insight: {_narr}", dim=True))
        if _rec:
            click.echo(click.style(f"    >> {_rec}", dim=True))
        click.echo()


@cli.command()
@click.option('--interval', '-i', type=int, default=30, help='Sample interval (seconds)')
@click.option('--once', is_flag=True, help='Run once and exit')
@click.option('--nfs-paths', multiple=True, help='Paths to classify as NFS')
@click.option('--local-paths', multiple=True, help='Paths to classify as local')
@click.option('--db', type=click.Path(), help='Database path override')
@click.pass_context
def monitor(ctx: click.Context, interval: int, once: bool,
            nfs_paths: tuple, local_paths: tuple, db: str) -> None:
    """Monitor running jobs for I/O metrics.
    
    Tracks NFS vs local storage writes in real-time.
    Updates job_summary with actual I/O patterns when jobs complete.
    """
    from nomad.monitors.job_monitor import JobMonitor

    config = ctx.obj['config']

    # Determine database path
    if db:
        db_path = Path(db)
    else:
        db_path = get_db_path(config)

    click.echo(f"Database: {db_path}")

    # Build monitor config
    monitor_config = config.get('monitor', {})
    monitor_config['sample_interval'] = interval

    if nfs_paths:
        monitor_config['nfs_paths'] = list(nfs_paths)
    if local_paths:
        monitor_config['local_paths'] = list(local_paths)

    # Create and run monitor
    job_monitor = JobMonitor(monitor_config, str(db_path))

    click.echo(f"Starting job monitor (interval: {interval}s)")
    if not once:
        click.echo("Press Ctrl+C to stop")

    job_monitor.run(once=once)


@cli.command()
@click.option('--min-samples', type=int, default=3, help='Min I/O samples per job')
@click.option('--export', type=click.Path(), help='Export JSON for visualization')
@click.option('--find-similar', type=str, help='Find jobs similar to this job ID')
@click.option('--db', type=click.Path(), help='Database path override')
@click.pass_context
def similarity(ctx: click.Context, min_samples: int, export: str,
               find_similar: str, db: str) -> None:
    """Analyze job similarity and clustering.
    
    Computes similarity matrix using enriched feature vectors
    from both sacct metrics and real-time I/O monitoring.
    """
    from nomad.analysis.similarity import SimilarityAnalyzer

    config = ctx.obj['config']

    if db:
        db_path = Path(db)
    else:
        db_path = get_db_path(config)

    analyzer = SimilarityAnalyzer(str(db_path))

    if find_similar:
        features = analyzer.get_enriched_features(min_samples)
        sim_matrix, job_ids = analyzer.compute_similarity_matrix(features)
        similar = analyzer.find_similar_jobs(find_similar, features, sim_matrix)

        click.echo(f"\nJobs similar to {find_similar}:")
        for job_id, score in similar:
            bar = "█" * int(score * 20)
            click.echo(f"  {job_id}: {bar} {score:.3f}")

    elif export:
        import json
        features = analyzer.get_enriched_features(min_samples)
        sim_matrix, job_ids = analyzer.compute_similarity_matrix(features)
        clusters = analyzer.cluster_jobs(sim_matrix, job_ids)
        data = analyzer.export_for_visualization(features, sim_matrix, clusters)

        with open(export, 'w') as f:
            json.dump(data, f, indent=2)
        click.echo(f"Exported {len(data['nodes'])} nodes, {len(data['edges'])} edges to {export}")

    else:
        click.echo(analyzer.summary_report())


@cli.command()
@click.pass_context
def syscheck(ctx: click.Context) -> None:
    """Check system requirements and configuration.
    
    Validates SLURM setup, database, config, and filesystems.
    """
    import shutil
    import subprocess

    click.echo()
    click.echo(click.style("NØMAÐ System Check", bold=True))
    click.echo("═" * 40)
    click.echo()

    errors = 0
    warnings = 0

    # Python check
    click.echo(click.style("Python:", bold=True))
    py_version = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    if sys.version_info >= (3, 10):
        click.echo(f"  {click.style('✓', fg='green')} Version {py_version} (requires >=3.10)")
    else:
        click.echo(f"  {click.style('✗', fg='red')} Version {py_version} (requires >=3.10)")
        errors += 1

    # Check required packages
    required_packages = ['click', 'toml', 'rich', 'numpy', 'pandas', 'scipy']
    missing = []
    for pkg in required_packages:
        try:
            __import__(pkg)
        except ImportError:
            missing.append(pkg)

    if not missing:
        click.echo(f"  {click.style('✓', fg='green')} Required packages installed")
    else:
        click.echo(f"  {click.style('✗', fg='red')} Missing packages: {', '.join(missing)}")
        errors += 1

    # ML packages (optional)
    click.echo()
    click.echo(click.style("ML Packages (optional):", bold=True))
    ml_packages = [("sklearn", "scikit-learn"), ("torch", "pytorch"), ("torch_geometric", "torch-geometric")]
    ml_available = True
    for pkg, name in ml_packages:
        try:
            __import__(pkg)
            click.echo(f"  {click.style('✓', fg='green')} {name}")
        except ImportError:
            click.echo(f"  {click.style('○', fg='cyan')} {name} (not installed)")
            ml_available = False
    if not ml_available:
        click.echo(f"  {click.style('→', fg='yellow')} Install with: pip install nomad[ml]")

    click.echo()

    # SLURM check
    click.echo(click.style("SLURM:", bold=True))

    slurm_commands = ['sinfo', 'squeue', 'sacct', 'sstat']
    for cmd in slurm_commands:
        if shutil.which(cmd):
            click.echo(f"  {click.style('✓', fg='green')} {cmd} available")
        else:
            click.echo(f"  {click.style('✗', fg='red')} {cmd} not found")
            errors += 1

    # Check slurmdbd
    try:
        result = subprocess.run(['sacct', '--version'], capture_output=True, text=True, timeout=5)
        result2 = subprocess.run(['sacct', '-n', '-X', '-j', '1'], capture_output=True, text=True, timeout=5)
        if 'Slurm accounting storage is disabled' in result2.stderr:
            click.echo(f"  {click.style('⚠', fg='yellow')} slurmdbd not enabled (job history limited)")
            click.echo("    → Enable AccountingStorageType in slurm.conf")
            warnings += 1
        else:
            click.echo(f"  {click.style('✓', fg='green')} slurmdbd enabled")
    except Exception:
        click.echo(f"  {click.style('⚠', fg='yellow')} Could not check slurmdbd status")
        warnings += 1

    # Check JobAcctGather
    try:
        result = subprocess.run(['scontrol', 'show', 'config'], capture_output=True, text=True, timeout=10)
        if 'JobAcctGatherType' in result.stdout:
            if 'jobacct_gather/linux' in result.stdout or 'jobacct_gather/cgroup' in result.stdout:
                click.echo(f"  {click.style('✓', fg='green')} JobAcctGather configured")
            elif 'jobacct_gather/none' in result.stdout:
                click.echo(f"  {click.style('✗', fg='red')} JobAcctGather disabled (no per-job metrics)")
                click.echo("    → Add: JobAcctGatherType=jobacct_gather/linux")
                errors += 1
    except Exception:
        pass

    click.echo()

    # System tools check
    click.echo(click.style("System Tools:", bold=True))

    if shutil.which('iostat'):
        click.echo(f"  {click.style('✓', fg='green')} iostat available")
    else:
        click.echo(f"  {click.style('⚠', fg='yellow')} iostat not found (install sysstat package)")
        click.echo("    → apt install sysstat  OR  yum install sysstat")
        warnings += 1

    if shutil.which('mpstat'):
        click.echo(f"  {click.style('✓', fg='green')} mpstat available")
    else:
        click.echo(f"  {click.style('⚠', fg='yellow')} mpstat not found (install sysstat package)")
        click.echo("    → apt install sysstat  OR  yum install sysstat")
        warnings += 1

    if shutil.which('vmstat'):
        click.echo(f"  {click.style('✓', fg='green')} vmstat available")
    else:
        click.echo(f"  {click.style('⚠', fg='yellow')} vmstat not found")
        warnings += 1

    if shutil.which('nvidia-smi'):
        click.echo(f"  {click.style('✓', fg='green')} nvidia-smi available (GPU monitoring)")
    else:
        click.echo(f"  {click.style('○', fg='cyan')} nvidia-smi not found (no GPU monitoring)")

    if shutil.which('nfsiostat'):
        click.echo(f"  {click.style('✓', fg='green')} nfsiostat available (NFS monitoring)")
    else:
        click.echo(f"  {click.style('○', fg='cyan')} nfsiostat not found (no NFS monitoring)")

    if Path('/proc/1/io').exists():
        click.echo(f"  {click.style('✓', fg='green')} /proc/[pid]/io accessible")
    else:
        click.echo(f"  {click.style('⚠', fg='yellow')} /proc/[pid]/io not accessible (job I/O monitoring limited)")
        warnings += 1

    click.echo()

    # Database check
    click.echo(click.style("Database:", bold=True))

    config = ctx.obj.get('config', {})
    db_path = get_db_path(config)

    if shutil.which('sqlite3'):
        click.echo(f"  {click.style('✓', fg='green')} SQLite available")
    else:
        click.echo(f"  {click.style('⚠', fg='yellow')} sqlite3 CLI not found (optional)")
        warnings += 1

    if db_path.exists():
        click.echo(f"  {click.style('✓', fg='green')} Database: {db_path}")
        # Check schema
        try:
            conn = sqlite3.connect(db_path)
            version = conn.execute("SELECT version FROM schema_version ORDER BY version DESC LIMIT 1").fetchone()
            if version:
                click.echo(f"  {click.style('✓', fg='green')} Schema version: {version[0]}")
            conn.close()
        except Exception as e:
            click.echo(f"  {click.style('⚠', fg='yellow')} Could not read schema: {e}")
            warnings += 1
    else:
        click.echo(f"  {click.style('⚠', fg='yellow')} Database not found: {db_path}")
        click.echo("    → Run: nomad collect --once")
        warnings += 1

    click.echo()

    # Config check
    click.echo(click.style("Config:", bold=True))

    config_path = ctx.obj.get('config_path')
    if config_path and Path(config_path).exists():
        click.echo(f"  {click.style('✓', fg='green')} Config: {config_path}")

        # Check partitions match SLURM
        config_partitions = config.get('collectors', {}).get('slurm', {}).get('partitions', [])
        if config_partitions:
            try:
                result = subprocess.run(['sinfo', '-a', '-h', '-o', '%P'], capture_output=True, text=True, timeout=5)
                slurm_partitions = [p.strip().rstrip('*') for p in result.stdout.strip().split('\n') if p.strip()]

                for p in config_partitions:
                    if p not in slurm_partitions:
                        click.echo(f"  {click.style('⚠', fg='yellow')} Partition '{p}' in config but not in SLURM")
                        warnings += 1
            except Exception:
                pass
    elif ctx.obj.get('config_error') is not None:
        err = ctx.obj['config_error']
        click.echo(f"  {click.style('✗', fg='red')} Config can't be read: {err.path}")
        click.echo(f"    {err.short}")
        click.echo("    → Details: nomad config check (nothing in it applies until it reads)")
        errors += 1
    else:
        expected = resolve_config_path()
        click.echo(f"  {click.style('✗', fg='red')} Config not found: {expected}")
        click.echo("    → Run: nomad init")
        errors += 1

    click.echo()

    # Filesystem check
    click.echo(click.style("Filesystems:", bold=True))

    filesystems = config.get('collectors', {}).get('disk', {}).get('filesystems', ['/'])
    for fs in filesystems:
        if Path(fs).exists():
            click.echo(f"  {click.style('✓', fg='green')} {fs} (accessible)")
        else:
            click.echo(f"  {click.style('✗', fg='red')} {fs} (not found)")
            errors += 1

    click.echo()

    # Summary
    click.echo("─" * 40)
    if errors == 0 and warnings == 0:
        click.echo(click.style("✓ All checks passed!", fg='green', bold=True))
    else:
        parts = []
        if errors > 0:
            parts.append(click.style(f"{errors} error(s)", fg='red'))
        if warnings > 0:
            parts.append(click.style(f"{warnings} warning(s)", fg='yellow'))
        click.echo(f"Summary: {', '.join(parts)}")

    click.echo()


@cli.command()
@click.pass_context
def version(ctx: click.Context) -> None:
    """Show version information."""
    # The installed package's version -- the same one `nomad --version` prints.
    click.echo(f"NØMAÐ v{_get_version()}")
    click.echo("NØde Monitoring And Ðiagnostics")


@cli.command()
@click.option('--host', default='localhost', help='Host to bind to (use 0.0.0.0 for all interfaces)')
@click.option('--port', '-p', type=int, default=8050, help='Port to listen on')
@click.option('--db', '-d', type=click.Path(), help='Path to database file')
@click.pass_context
def dashboard(ctx, host, port, db):
    """Start the interactive web dashboard.
    
    The dashboard provides a 3D visualization of job networks with two view modes:
    
    - Raw Axes: Jobs positioned by nfs_write, local_write, io_wait
    - PCA View: Jobs positioned by principal components (patterns emerge from data)
    
    Remote access via SSH tunnel:
        ssh -L 8050:localhost:8050 gpuws1
        Then open http://localhost:8050 in your browser
    
    Examples:
        nomad dashboard                      # Start with demo data
        nomad dashboard --port 9000          # Custom port
        nomad dashboard --db /path/to.db   # Use database
    """
    from nomad.viz.server import serve_dashboard

    # Try to find data source
    data_source = db
    if not data_source:
        config = ctx.obj.get('config', {})
        # Try database first (skip empty/uninitialized files)
        db_path = get_db_path(config)
        if db_path.exists() and db_path.stat().st_size > 0:
            data_source = str(db_path)
        else:
            # Try demo database
            demo_db = Path.home() / "nomad_demo.db"
            if demo_db.exists() and demo_db.stat().st_size > 0:
                data_source = str(demo_db)
            else:
                # Try simulation metrics
                metrics_paths = [
                    Path('/tmp/nomad-metrics.log'),
                    Path.home() / 'nomad-metrics.log',
                ]
                for mp in metrics_paths:
                    if mp.exists():
                        data_source = str(mp)
                        break

    click.echo(click.style("===========================================", fg='cyan'))
    click.echo(click.style("           ", fg='cyan') +
               click.style("NØMAÐ Dashboard", fg='white', bold=True))
    click.echo(click.style("===========================================", fg='cyan'))
    click.echo()

    serve_dashboard(host, port, config_path=ctx.obj.get('config_path'), db_path=data_source)


@cli.command()
@click.option("--db", type=click.Path(), help="Database path")
@click.option("-v", "--verbose", is_flag=True, help="Show feature details")
@click.pass_context
def readiness(ctx, db, verbose):
    """Check data readiness for ML training.
    
    Analyzes your job data and reports:
    - Sample size adequacy (minimum, recommended, optimal thresholds)
    - Class balance (success/failure ratio)
    - Feature coverage and variance
    - Data recency
    - Estimated model accuracy at current sample size
    
    Examples:
        nomad readiness                # Check readiness
        nomad readiness -v             # Verbose with feature details
        nomad readiness --db data.db   # Specify database
    """
    from nomad.ml.estimator import check_readiness

    db_path = db
    if not db_path:
        config = ctx.obj.get("config", {})
        db_path = str(get_db_path(config))

    if not Path(db_path).exists():
        click.echo(click.style(f"Database not found: {db_path}", fg="red"))
        click.echo("Run 'nomad collect' first to gather job data.")
        return

    report = check_readiness(db_path, verbose=verbose)
    click.echo(report)



@cli.command()
@click.option("--db", type=click.Path(), help="Database path")
@click.option("--epochs", "-e", type=int, default=100, help="Training epochs")
@click.option("--verbose", "-v", is_flag=True, help="Show training progress")
@click.pass_context
def train(ctx, db, epochs, verbose):
    """Train ML ensemble models on job data.
    
    Trains GNN, LSTM, and Autoencoder models on historical job data
    and saves predictions to the database.
    
    Examples:
        nomad train                    # Train with default settings
        nomad train --epochs 50        # Fewer epochs (faster)
        nomad train --db data.db       # Specify database
    """
    from nomad.ml import is_torch_available, train_and_save_ensemble

    if not is_torch_available():
        click.echo(click.style("Error: PyTorch not available", fg="red"))
        click.echo("Install with: pip install torch torch-geometric")
        return

    db_path = db
    if not db_path:
        config = ctx.obj.get("config", {})
        db_path = str(get_db_path(config))

    if not Path(db_path).exists():
        click.echo(click.style(f"Database not found: {db_path}", fg="red"))
        return

    click.echo(click.style("=" * 60, fg="cyan"))
    click.echo(click.style("  NØMAÐ ML Training", fg="white", bold=True))
    click.echo(click.style("=" * 60, fg="cyan"))
    click.echo(f"  Database: {db_path}")
    click.echo(f"  Epochs: {epochs}")
    click.echo()

    result = train_and_save_ensemble(db_path, epochs=epochs, verbose=verbose)

    click.echo()
    click.echo(click.style("=" * 60, fg="green"))
    click.echo(click.style("  Training Complete", fg="white", bold=True))
    click.echo(click.style("=" * 60, fg="green"))
    click.echo(f"  Prediction ID: {result.get('prediction_id', '-')}")
    click.echo(f"  High-risk jobs: {len(result.get('high_risk', []))}")
    click.echo(f"  Anomalies: {result.get('n_anomalies', 0)}")
    if result.get("summary"):
        s = result["summary"]
        click.echo(f"  GNN Accuracy: {s.get('gnn_accuracy', 0)*100:.1f}%")
        click.echo(f"  LSTM Accuracy: {s.get('lstm_accuracy', 0)*100:.1f}%")


@cli.command()
@click.option("--db", type=click.Path(), help="Database path")
@click.option("--top", "-n", type=int, default=20, help="Number of high-risk jobs to show")
@click.pass_context
def predict(ctx, db, top):
    """Show ML predictions for jobs.
    
    Displays high-risk jobs identified by the ensemble model.
    Run 'nomad train' first to generate predictions.
    
    Examples:
        nomad predict                  # Show top 20 high-risk jobs
        nomad predict --top 50         # Show top 50
    """
    from nomad.ml import load_predictions_from_db

    db_path = db
    if not db_path:
        config = ctx.obj.get("config", {})
        db_path = str(get_db_path(config))

    if not Path(db_path).exists():
        click.echo(click.style(f"Database not found: {db_path}", fg="red"))
        return

    predictions = load_predictions_from_db(db_path)

    if not predictions:
        click.echo(click.style("No predictions found. Run 'nomad train' first.", fg="yellow"))
        return

    click.echo(click.style("=" * 60, fg="cyan"))
    click.echo(click.style("  NØMAÐ ML Predictions", fg="white", bold=True))
    click.echo(click.style("=" * 60, fg="cyan"))
    click.echo(f"  Status: {predictions.get('status', 'unknown')}")
    click.echo(f"  Jobs analyzed: {predictions.get('n_jobs', 0)}")
    click.echo(f"  Anomalies: {predictions.get('n_anomalies', 0)}")
    click.echo(f"  Threshold: {predictions.get('threshold', 0):.4f}")
    click.echo()

    high_risk = predictions.get("high_risk", [])[:top]
    if high_risk:
        click.echo(click.style(f"  Top {len(high_risk)} High-Risk Jobs:", fg="red", bold=True))
        click.echo(f"  {'Job ID':<12} {'Score':<10} {'Anomaly':<8} {'Failure'}")
        click.echo(f"  {'-'*12} {'-'*10} {'-'*8} {'-'*10}")
        for job in high_risk:
            anomaly = "Yes" if job.get("is_anomaly") else "No"
            failure = job.get("predicted_name", job.get("failure_reason", "-"))
            click.echo(f"  {str(job.get('job_id', '-')):<12} {job.get('anomaly_score', 0):<10.2f} {anomaly:<8} {failure}")


@cli.command()
@click.option("--db", type=click.Path(), help="Database path")
@click.option("--output", "-o", type=click.Path(), help="Output file (default: stdout)")
@click.pass_context
def report(ctx, db, output):
    """Generate ML analysis report.
    
    Creates a summary report of job failures and ML predictions.
    
    Examples:
        nomad report                   # Print to stdout
        nomad report -o report.txt     # Save to file
    """
    import sqlite3

    from nomad.ml import FAILURE_NAMES, load_predictions_from_db

    db_path = db
    if not db_path:
        config = ctx.obj.get("config", {})
        db_path = str(get_db_path(config))

    if not Path(db_path).exists():
        click.echo(click.style(f"Database not found: {db_path}", fg="red"))
        return

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    jobs = [dict(row) for row in conn.execute("SELECT * FROM jobs").fetchall()]
    conn.close()

    predictions = load_predictions_from_db(db_path)

    lines = []
    lines.append("=" * 60)
    lines.append("  NØMAÐ Analysis Report")
    lines.append("=" * 60)
    lines.append(f"  Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append(f"  Database: {db_path}")
    lines.append("")

    # A job whose outcome is not known (state UNKNOWN) is neither.
    unknown = sum(1 for j in jobs if str(j.get("state") or "").upper() == "UNKNOWN")
    jobs = [j for j in jobs if str(j.get("state") or "").upper() != "UNKNOWN"]
    total = len(jobs)
    success = sum(1 for j in jobs if (j.get("failure_reason") or 0) == 0)
    failed = total - success
    lines.append("  JOB SUMMARY")
    lines.append(f"  Total jobs: {total}")
    if total:
        lines.append(f"  Success: {success} ({100*success/total:.1f}%)")
        lines.append(f"  Failed: {failed} ({100*failed/total:.1f}%)")
    if unknown:
        lines.append(f"  Outcome unknown (not counted): {unknown}")
    lines.append("")

    if failed > 0:
        lines.append("  FAILURE BREAKDOWN")
        failure_counts = {}
        for j in jobs:
            fr = j.get("failure_reason") or 0
            if fr > 0:
                name = FAILURE_NAMES.get(fr, f"Type {fr}")
                failure_counts[name] = failure_counts.get(name, 0) + 1
        for name, count in sorted(failure_counts.items(), key=lambda x: -x[1]):
            lines.append(f"    {name}: {count} ({100*count/failed:.1f}%)")
        lines.append("")

    if predictions:
        lines.append("  ML PREDICTIONS")
        lines.append(f"  Status: {predictions.get('status', 'unknown')}")
        lines.append(f"  Anomalies detected: {predictions.get('n_anomalies', 0)}")
        if predictions.get("summary"):
            s = predictions["summary"]
            lines.append(f"  GNN Accuracy: {s.get('gnn_accuracy', 0)*100:.1f}%")
            lines.append(f"  LSTM Accuracy: {s.get('lstm_accuracy', 0)*100:.1f}%")
            lines.append(f"  AE Precision: {s.get('ae_precision', 0)*100:.1f}%")
        lines.append("")

        high_risk = predictions.get("high_risk", [])[:10]
        if high_risk:
            lines.append("  TOP 10 HIGH-RISK JOBS")
            for job in high_risk:
                lines.append(f"    Job {job.get('job_id', '-')}: score={job.get('anomaly_score', 0):.2f}")
    else:
        lines.append("  ML PREDICTIONS: Not available (run 'nomad train')")

    lines.append("")
    lines.append("=" * 60)

    report_text = "\n".join(lines)

    if output:
        Path(output).write_text(report_text)
        click.echo(f"Report saved to {output}")
    else:
        click.echo(report_text)



@cli.command('collection-check')
@click.option('--db', 'db_path', type=click.Path(), default=None,
              help="Database to read (default: the hub's combined.db, else this host's)")
@click.option('--send', is_flag=True,
              help='Raise what is found as alerts, as the hub does after each sync')
@click.pass_context
def collection_check(ctx, db_path, send):
    """Is every site still collecting? (read-only unless --send)

    Lists sites where nothing was collected lately, collectors that stopped
    or fail every run, GPU nodes that went quiet and GPU nodes where DCGM
    stopped answering. The hub checks this after each sync and alerts (source
    'collection'); settings in [hub]: alert_after_minutes, gpu_fallback_hours,
    quiet_collectors, quiet_nodes, collection_alerts.
    """
    from nomad.collection_health import collection_alerts, collection_problems, settings
    from nomad.facts.cli import _db
    config = ctx.obj.get('config') or {}
    path = _db(ctx, db_path)
    if not path.exists():
        raise click.ClickException(f"no database at {path}")
    s = settings(config)
    click.echo(f"{path}: judged on the last 30 days; quiet after {s.after_minutes:.0f} min, "
               f"DCGM missing after {s.fallback_hours:.0f} h"
               + ("" if s.enabled else " (collection_alerts = false: the hub sends none)"))
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=30)
        try:
            from nomad.collection_health import disabled_collectors
            from nomad.config import default_data_dir
            cache = default_data_dir() / 'sync_cache'
            problems = collection_problems(conn, config=config,
                                           disabled=disabled_collectors(cache if cache.is_dir() else None))
        finally:
            conn.close()
    except sqlite3.Error as e:
        raise click.ClickException(f"cannot read {path}: {e}")
    if not problems:
        click.echo(click.style("  every site collecting; every GPU node reporting", fg="green"))
    for p in problems:
        color = "red" if p.severity == "critical" else "yellow"
        click.echo(click.style(f"  {p.severity:<8}", fg=color) + f" {p.message}")
    if send and problems:
        # The same record of what was sent as the hub's sync keeps (run it as
        # the account that runs the sync).
        sent = collection_alerts(path, cache if cache.is_dir() else None, config=config)
        click.echo(f"  sent {len(sent)} (the rest were sent before and aren't due a reminder)")


@cli.command('test-alerts')
@click.option('--email', is_flag=True, help='Test only the email backend')
@click.option('--slack', is_flag=True, help='Test only the Slack backend')
@click.option('--webhook', is_flag=True, help='Test only the webhook backend')
@click.pass_context
def test_alerts(ctx, email, slack, webhook):
    """Test configured alert notification backends end-to-end.

    Runs a connection check on each configured backend, then dispatches
    a synthetic warning-severity alert through the dispatch path
    (severity filter, send; a test ignores the cooldown). Use this to
    confirm that real alerts will reach their destinations.

    Examples:
        nomad test-alerts                  # Test all configured backends
        nomad test-alerts --email          # Test only email
        nomad test-alerts --email --slack  # Test email and Slack
    """
    from nomad.alerts import AlertDispatcher

    config = ctx.obj.get('config', {})
    dispatcher = AlertDispatcher(config)

    if not dispatcher.backends:
        click.echo(click.style("No alert backends configured.", fg="yellow"))
        click.echo("Add configuration to nomad.toml. For example:")
        click.echo("")
        click.echo('[mail]')
        click.echo('host = "smtp.your-institution.edu"   # or "localhost" for local sendmail')
        click.echo('port = 587')
        click.echo('starttls = "required"')
        click.echo('from = "hpc@your-institution.edu"      # a sender your mail server accepts')
        click.echo("")
        click.echo('[alerts.email]')
        click.echo('enabled = true')
        click.echo('recipients = ["admin@your-institution.edu"]')
        click.echo("")
        click.echo('[alerts.slack]')
        click.echo('enabled = true')
        click.echo('webhook_url = "https://hooks.slack.com/services/..."')
        click.echo("")
        click.echo('[alerts.webhook]')
        click.echo('enabled = true')
        click.echo('url = "https://your-monitoring.example.com/webhook"')
        return

    flag_to_class = {
        'EmailBackend':   email,
        'SlackBackend':   slack,
        'WebhookBackend': webhook,
    }
    selected_classes = {cls for cls, flag in flag_to_class.items() if flag}

    if selected_classes:
        filtered = [b for b in dispatcher.backends
                    if b.__class__.__name__ in selected_classes]
        if not filtered:
            missing = ", ".join(sorted(selected_classes))
            click.echo(click.style(
                f"Requested backend(s) not configured: {missing}",
                fg="yellow",
            ))
            configured = ", ".join(
                b.__class__.__name__ for b in dispatcher.backends
            )
            click.echo(f"Configured backends: {configured}")
            return
        dispatcher.backends = filtered

    click.echo(f"Testing {len(dispatcher.backends)} backend(s)...")

    results = dispatcher.test_backends()
    for backend, success in results.items():
        if success:
            click.echo(click.style(f"  {backend}: OK", fg="green"))
        else:
            click.echo(click.style(f"  {backend}: FAILED", fg="red"))

    click.echo("")
    click.echo("Sending test alert (severity=warning)...")
    # A test is sent every time it is asked for: the cooldown, which now
    # remembers stored alerts between runs, would hold back a second test.
    dispatcher.cooldown_minutes = 0
    send_results = dispatcher.dispatch({
        'severity': 'warning',
        'source': 'test',
        'message': ('NØMAÐ test alert (nomad test-alerts). '
                    'If you received this, real alerts will reach you.'),
        'host': 'cli-test',
    })

    if not send_results:
        click.echo(click.style(
            "  No backends dispatched. Possible causes:", fg="yellow",
        ))
        click.echo("    - Alert filtered by [alerts] min_severity")
        click.echo("    - No backends matched the selected flags")
        return

    for backend, success in send_results.items():
        if success:
            click.echo(click.style(f"  {backend}: Sent", fg="green"))
        else:
            click.echo(click.style(
                f"  {backend}: Failed (see log for details)", fg="red",
            ))



@cli.command()
@click.option('--db', type=click.Path(), help='Database path')
@click.option('--strategy', type=click.Choice(['time', 'count', 'drift']),
              default='count', help='Retraining strategy')
@click.option('--threshold', type=int, default=100,
              help='Job count threshold (for count strategy)')
@click.option('--interval', type=int, default=6,
              help='Hours between training (for time strategy)')
@click.option('--epochs', type=int, default=100, help='Training epochs')
@click.option('--force', is_flag=True, help='Force training regardless of strategy')
@click.option('--daemon', is_flag=True, help='Run as daemon')
@click.option('--check-interval', type=int, default=300,
              help='Daemon check interval in seconds')
@click.option('--status', 'show_status', is_flag=True, help='Show training status')
@click.option('--history', 'show_history', is_flag=True, help='Show training history')
@click.option('-v', '--verbose', is_flag=True, help='Verbose output')
@click.pass_context
def learn(ctx, db, strategy, threshold, interval, epochs, force, daemon,
          check_interval, show_status, show_history, verbose):
    """Continuous learning - retrain models as new data arrives.
    
    \b
    Strategies:
      count  Retrain after N new jobs (default: 100)
      time   Retrain every N hours (default: 6)
      drift  Retrain when prediction accuracy drops
    
    \b
    Examples:
      nomad learn --status           Show training status
      nomad learn --force            Train now
      nomad learn --strategy count   Train after 100 new jobs
      nomad learn --daemon           Run continuously
    """
    from nomad.ml import is_torch_available
    from nomad.ml.continuous import ContinuousLearner

    if not is_torch_available():
        click.echo(click.style("Error: PyTorch not available", fg="red"))
        return

    db_path = db
    if not db_path:
        config = ctx.obj.get('config', {})
        db_path = str(get_db_path(config))

    if not Path(db_path).exists():
        click.echo(click.style(f"Database not found: {db_path}", fg="red"))
        return

    # Build config
    learn_config = {
        'learning': {
            'strategy': strategy,
            'job_threshold': threshold,
            'interval_hours': interval,
            'epochs': epochs
        }
    }

    learner = ContinuousLearner(db_path, learn_config)

    # Show status
    if show_status:
        status = learner.get_training_status()
        click.echo(click.style("=" * 50, fg="cyan"))
        click.echo(click.style("  NØMAÐ Learning Status", fg="white", bold=True))
        click.echo(click.style("=" * 50, fg="cyan"))
        click.echo(f"  Strategy: {status['strategy']}")
        click.echo(f"  Total jobs: {status['total_jobs']}")
        click.echo(f"  Jobs since last training: {status['jobs_since_last_training']}")
        click.echo(f"  Last trained: {status['last_trained_at'] or 'Never'}")

        should_train, reason = learner.should_retrain()
        if should_train:
            click.echo(click.style(f"  Status: Training needed - {reason}", fg="yellow"))
        else:
            click.echo(click.style(f"  Status: Up to date - {reason}", fg="green"))
        return

    # Show history
    if show_history:
        history = learner.get_training_history()
        click.echo(click.style("=" * 70, fg="cyan"))
        click.echo(click.style("  Training History", fg="white", bold=True))
        click.echo(click.style("=" * 70, fg="cyan"))

        if not history:
            click.echo("  No training runs yet")
            return

        click.echo(f"  {'Completed':<20} {'Status':<10} {'Jobs':<8} {'GNN':<8} {'LSTM':<8}")
        click.echo(f"  {'-'*20} {'-'*10} {'-'*8} {'-'*8} {'-'*8}")

        for run in history:
            completed = run.get('completed_at', 'N/A')[:19] if run.get('completed_at') else 'N/A'
            status_color = 'green' if run['status'] == 'completed' else 'red'
            gnn = f"{run.get('gnn_accuracy', 0)*100:.1f}%" if run.get('gnn_accuracy') else 'N/A'
            lstm = f"{run.get('lstm_accuracy', 0)*100:.1f}%" if run.get('lstm_accuracy') else 'N/A'

            click.echo(f"  {completed:<20} " +
                      click.style(f"{run['status']:<10}", fg=status_color) +
                      f" {run.get('jobs_trained', 'N/A'):<8} {gnn:<8} {lstm:<8}")
        return

    # Run daemon
    if daemon:
        click.echo(click.style("Starting continuous learning daemon...", fg="cyan"))
        click.echo(f"  Strategy: {strategy}")
        click.echo(f"  Check interval: {check_interval}s")
        click.echo("  Press Ctrl+C to stop")
        try:
            learner.run_daemon(check_interval=check_interval, verbose=verbose)
        except KeyboardInterrupt:
            click.echo("\nDaemon stopped")
        return

    # Single training run
    result = learner.train(force=force, verbose=verbose)

    if result['status'] == 'skipped':
        click.echo(click.style(f"Training skipped: {result['reason']}", fg="yellow"))
    elif result['status'] == 'completed':
        click.echo(click.style("=" * 50, fg="green"))
        click.echo(click.style("  Training Completed", fg="white", bold=True))
        click.echo(click.style("=" * 50, fg="green"))
        click.echo(f"  Prediction ID: {result.get('prediction_id')}")
        click.echo(f"  High-risk jobs: {len(result.get('high_risk', []))}")
    else:
        click.echo(click.style(f"Training failed: {result.get('error')}", fg="red"))




@cli.command()
@click.option('--system', is_flag=True, help='Install system-wide for HPC')
@click.option('--force', is_flag=True, help='Overwrite existing files')
@click.option('--quick', is_flag=True, help='Skip wizard, use auto-detected defaults')
@click.option('--no-systemd', is_flag=True, help='Skip systemd service installation')
@click.option('--no-prolog', is_flag=True, help='Skip SLURM prolog hook')
@click.option('--dry-run', is_flag=True, help='Show config without writing')
@click.option('--show', is_flag=True, help='Display current config and exit')
@click.option('--look', 'look_only', is_flag=True,
              help='Only show what NØMAÐ finds here and on the machines this account '
                   'signs in to (read only)')
@click.option('--json', 'as_json', is_flag=True, help='With --look: as JSON')
@click.option('--counts', is_flag=True,
              help="With --look: numbers instead of people's, groups' and accounts' names")
@click.option('--no-machines', is_flag=True,
              help='With --look: this machine only, no other machine tried')
@click.option('--web', is_flag=True,
              help="My own lab's setup in the browser, which opens on it (this machine only)")
@click.option('--web-port', type=int, default=None,
              help="With --web: the Console's port (default: the one it has, else the first free from 8000)")
@click.option('--no-browser', is_flag=True,
              help="With --web: don't open the browser; only print the link")
@click.pass_context
def init(ctx, system, force, quick, no_systemd, no_prolog, dry_run, show, look_only, as_json,
         counts, no_machines, web, web_port, no_browser):
    """Initialize NØMAÐ with an interactive setup wizard.

    \b
    The wizard walks you through configuring NØMAÐ for your
    HPC cluster(s). It will ask about your clusters, partitions,
    storage, and monitoring preferences.

    \b
    If the wizard is interrupted (Ctrl+C), your progress is saved
    automatically. Run 'nomad init' again to pick up where you
    left off.

    \b
    User install (default):
      ~/.config/nomad/nomad.toml   Configuration
      ~/.local/share/nomad/         Data directory

    \b
    System install (--system, requires root):
      /etc/nomad/nomad.toml        Configuration
      /var/lib/nomad/               Data directory

    \b
    Examples:
      nomad init                    Interactive wizard
      nomad init --quick            Auto-detect everything
      nomad init --force            Overwrite existing config
      nomad init --show             Display current config
      nomad init --look             What NØMAÐ finds by itself (read only)
      nomad init --web              My own lab's setup, in the browser
      nomad init --web --no-browser Only print the setup's link
      nomad init --dry-run          Preview without writing
      sudo nomad init --system      System-wide installation
    """
    import os
    import subprocess as sp

    # ── Determine paths ──────────────────────────────────────────────
    if system:
        config_dir = Path('/etc/nomad')
        data_dir = Path('/var/lib/nomad')
        log_dir = Path('/var/log/nomad')
    else:
        config_dir = Path.home() / '.config' / 'nomad'
        data_dir = Path.home() / '.local' / 'share' / 'nomad'
        log_dir = data_dir / 'logs'

    config_file = config_dir / 'nomad.toml'

    # ── Show current config and exit ────────────────────────────────
    if show:
        if config_file.exists():
            click.echo()
            click.echo(click.style(
                f"  Config: {config_file}", fg="cyan", bold=True))
            click.echo(click.style(
                "  ══════════════════════════════════════", fg="cyan"))
            click.echo()
            click.echo(config_file.read_text())
        else:
            click.echo()
            click.echo(click.style(
                f"  No config found at {config_file}", fg="yellow"))
            click.echo("  Run 'nomad init' to create one.")
            click.echo()
        return

    # ── What NØMAÐ finds by itself (1.71.0): read only ────────────────
    if look_only:
        from nomad.setup import look as LK
        say = (lambda t: click.echo(t, err=True)) if as_json else click.echo
        found = LK.find(machines=not no_machines, progress=lambda t: say(f"  {t}"))
        if as_json:
            data = LK.to_dict(found)
            if counts:
                data = LK.counted(data)
            click.echo(json.dumps(data, indent=2, ensure_ascii=False))
        else:
            for line in LK.report(found, counts=counts):
                click.echo(line)
        return

    # ── My own lab's setup in the browser (1.72.0) ─────────────────────
    if web:
        if system:
            raise click.ClickException(
                "the setup in the browser is for a lab's own account: nomad init --web, without --system")
        from nomad.setup import web as W
        ctx.exit(W.run(config_file, data_dir, web_port, echo=click.echo, force=force,
                       browser=not no_browser))

    # Check existing config
    if config_file.exists() and not force:
        click.echo(click.style(
            f"\n  Config already exists: {config_file}", fg="yellow"))
        if not click.confirm("  Overwrite it?", default=False):
            click.echo(
                "  Run with --force to overwrite, or edit the file directly.")
            return

    # ── Create directories ───────────────────────────────────────────
    try:
        config_dir.mkdir(parents=True, exist_ok=True)
        data_dir.mkdir(parents=True, exist_ok=True)
        log_dir.mkdir(parents=True, exist_ok=True)
        (data_dir / 'models').mkdir(exist_ok=True)
    except PermissionError:
        click.echo(click.style(
            "\n  Permission denied. Use: sudo nomad init --system",
            fg="red"))
        return

    # ── State file for resume support ────────────────────────────────
    state_file = config_dir / '.wizard_state.json'

    def save_state(state):
        """Save wizard progress so it can be resumed if interrupted."""
        try:
            config_dir.mkdir(parents=True, exist_ok=True)
            state['_timestamp'] = datetime.now().isoformat()
            state_file.write_text(json.dumps(state, indent=2))
        except Exception:
            pass

    def load_state():
        """Load saved wizard progress."""
        try:
            if state_file.exists():
                return json.loads(state_file.read_text())
        except Exception:
            pass
        return None

    def clear_state():
        """Remove state file after successful completion."""
        try:
            if state_file.exists():
                state_file.unlink()
        except Exception:
            pass

    # ── Helper: run a command locally or via SSH ─────────────────────
    def run_cmd(cmd, host=None, ssh_user=None, ssh_key=None):
        """Run a command locally or via SSH. Returns stdout or None."""
        if host:
            if not ssh_user:
                ssh_user = os.getenv("USER", "root")
            ssh_cmd = ["ssh", "-o", "ConnectTimeout=5",
                       "-o", "BatchMode=yes",
                       "-o", "StrictHostKeyChecking=accept-new"]
            if ssh_key:
                ssh_cmd += ["-i", ssh_key]
            ssh_cmd += [f"{ssh_user}@{host}", cmd]
            full_cmd = ssh_cmd
        else:
            full_cmd = cmd.split()
        try:
            result = sp.run(full_cmd, capture_output=True, text=True,
                            timeout=15)
            return result.stdout.strip() if result.returncode == 0 else None
        except Exception:
            return None

    def detect_partitions(host=None, ssh_user=None, ssh_key=None):
        out = run_cmd("sinfo -a -h -o %P", host, ssh_user, ssh_key)
        if out:
            return [line.strip().rstrip('*')
                    for line in out.split('\n') if line.strip()]
        return []

    def detect_nodes_per_partition(partition, host=None, ssh_user=None,
                                   ssh_key=None):
        out = run_cmd(f"sinfo -h -p {partition} -o %n",
                      host, ssh_user, ssh_key)
        if out:
            return sorted({line.strip() for line in out.split('\n') if line.strip()})
        return []

    def detect_gpu_nodes(host=None, ssh_user=None, ssh_key=None):
        out = run_cmd("sinfo -h -o %n,%G", host, ssh_user, ssh_key)
        if out:
            gpu = set()
            for line in out.split('\n'):
                parts = line.strip().split(',', 1)
                if len(parts) == 2 and 'gpu' in parts[1].lower():
                    gpu.add(parts[0])
            return sorted(gpu)
        return []

    def detect_filesystems(host=None, ssh_user=None, ssh_key=None):
        out = run_cmd("df -h --output=target", host, ssh_user, ssh_key)
        hpc_paths = {'/', '/home', '/scratch', '/localscratch', '/project',
                     '/work', '/data', '/shared'}
        if out:
            found = [line.strip() for line in out.split('\n')[1:]
                     if line.strip() in hpc_paths]
            return sorted(found) if found else ['/', '/home']
        return ['/', '/home']

    def has_command(cmd, host=None, ssh_user=None, ssh_key=None):
        return run_cmd(f"which {cmd}", host, ssh_user, ssh_key) is not None

    def ask_type(is_remote, default=1):
        """1 (a Slurm cluster) or 2 (a workstation group). From a separate
        machine only a workstation group: Slurm's collectors run its
        commands where they run (1.68.0 says so, rather than writing a
        host they never use)."""
        if is_remote:
            click.echo(
                "  From a separate machine NØMAÐ reads a workstation group")
            click.echo(
                "  over SSH. A Slurm cluster is read on the cluster itself:")
            click.echo(
                "  install NØMAÐ on its login node too (nomad init there,")
            click.echo(
                "  choosing 1 in Step 1), and this machine can gather it as")
            click.echo(
                "  a hub (asked at the end).")
            click.echo()
            return 2
        click.echo("  What type of system is this?")
        click.echo(
            "    1) HPC cluster (managed by SLURM)")
        click.echo(
            "    2) Workstation group"
            " (department machines, not SLURM)")
        click.echo()
        return click.prompt(
            "  Select",
            type=click.IntRange(1, 2), default=default)

    # ── Reusable collection helpers ──────────────────────────────────
    def collect_partitions(cluster, host, ssh_user, ssh_key):
        """Ask user about partitions and nodes. Modifies cluster."""
        cluster["partitions"] = {}
        is_hpc = cluster.get("type") == "hpc"
        is_remote_ws = (cluster.get("mode") == "remote"
                        and not is_hpc)

        if is_hpc:
            click.echo("  Detecting SLURM partitions... ", nl=False)
            detected = detect_partitions(host, ssh_user, ssh_key)
            gpu_nodes = detect_gpu_nodes(host, ssh_user, ssh_key)

            if detected:
                click.echo(click.style(
                    f"found {len(detected)}", fg="green"))
                click.echo()
                for i, p in enumerate(detected, 1):
                    click.echo(f"    {i}) {p}")
                click.echo()
                use_all = click.confirm(
                    "  Show all of these partitions in the queue view?"
                    " (jobs are recorded from every partition)",
                    default=True)
                if use_all:
                    chosen = detected
                else:
                    click.echo()
                    click.echo(
                        "  Type the numbers of the partitions")
                    click.echo(
                        "  you want, separated by commas.")
                    click.echo(
                        f"  (e.g., 1,2 for"
                        f" {detected[0]} and"
                        f" {detected[1] if len(detected) > 1 else detected[0]})")
                    click.echo()
                    sel_str = click.prompt(
                        "  Partitions",
                        default=','.join(
                            str(i) for i in
                            range(1, len(detected) + 1)))
                    chosen = []
                    for part in sel_str.split(','):
                        part = part.strip()
                        # Accept numbers or names
                        try:
                            idx = int(part) - 1
                            if 0 <= idx < len(detected):
                                chosen.append(detected[idx])
                        except ValueError:
                            if part in detected:
                                chosen.append(part)
                    if not chosen:
                        click.echo(click.style(
                            "  No valid selection,"
                            " using all partitions.",
                            fg="yellow"))
                        chosen = detected
            else:
                click.echo(click.style(
                    "could not auto-detect", fg="yellow"))
                click.echo()
                click.echo(
                    "  NØMAÐ could not detect partitions automatically.")
                click.echo(
                    "  This usually means SLURM is not installed here,")
                click.echo(
                    "  or the SSH connection is not working yet.")
                click.echo()
                click.echo(
                    "  You can find partition names by running this")
                click.echo("  command on the cluster headnode:")
                click.echo('    sinfo -h -o "%P"')
                click.echo()
                click.echo(
                    "  Type your partition names separated by commas:")
                chosen_str = click.prompt("  Partitions")
                chosen = [p.strip() for p in chosen_str.split(',')
                          if p.strip()]
            click.echo()

            click.echo("  Detecting nodes per partition...")
            for p in chosen:
                nodes = detect_nodes_per_partition(
                    p, host, ssh_user, ssh_key)
                part_gpu = [n for n in nodes if n in gpu_nodes]
                if nodes:
                    gpu_info = (f" ({len(part_gpu)} with GPU)"
                                if part_gpu else "")
                    click.echo(
                        f"    {p}: {len(nodes)} nodes{gpu_info}")
                else:
                    click.echo(
                        f"    {p}: could not detect nodes automatically")
                    click.echo()
                    click.echo(f"  Type the node names for '{p}',")
                    click.echo("  separated by commas:")
                    click.echo("  (e.g., node01, node02, node03)")
                    nodes_str = click.prompt(
                        f"  Nodes for {p}", default="")
                    nodes = [n.strip() for n in nodes_str.split(',')
                             if n.strip()]
                    part_gpu = []

                cluster["partitions"][p] = {
                    "nodes": nodes,
                    "gpu_nodes": part_gpu,
                }
            # Ask for node_ssh_user (e.g., monitor on the head node but root on nodes)
            click.echo()
            click.echo(
                "  Some clusters require SSHing into compute nodes")
            click.echo(
                "  for GPU monitoring. If your compute nodes need a")
            click.echo(
                "  different SSH user (e.g., 'root'), enter it here.")
            click.echo("  Leave blank to use your current user.")
            click.echo()
            import getpass
            node_user = click.prompt(
                "  Compute node SSH user (optional)",
                default="",
                show_default=False)
            if node_user.strip():
                cluster["node_ssh_user"] = node_user.strip()
        else:
            # Workstation group
            click.echo(
                "  For workstation groups, you organize machines by")
            click.echo(
                "  department or lab. Each group becomes a section")
            click.echo("  in the Console.")
            click.echo()
            # Ask for workstation SSH user (monitor may ssh as root, etc.)
            import getpass
            current_user = getpass.getuser()
            click.echo(
                "  The collector will SSH to each workstation to gather")
            click.echo(
                "  metrics. What user should it connect as?")
            click.echo()
            ws_ssh_user = click.prompt(
                "  Workstation SSH user", default=current_user)
            cluster["ws_ssh_user"] = ws_ssh_user
            click.echo()
            click.echo(
                "  Type your department/lab names, separated by commas:")
            click.echo("  (e.g., biology, chemistry, physics)")
            click.echo()
            depts_str = click.prompt("  Departments")
            depts = [d.strip() for d in depts_str.split(',')
                     if d.strip()]
            click.echo()

            for dept in depts:
                click.echo(f"  Type the hostnames for '{dept}',")
                click.echo("  separated by commas:")
                click.echo("  (e.g., bio-ws01, bio-ws02, bio-ws03)")
                nodes_str = click.prompt(f"  Nodes for {dept}")
                nodes = [n.strip() for n in nodes_str.split(',')
                         if n.strip()]
                cluster["partitions"][dept] = {
                    "nodes": nodes,
                    "gpu_nodes": [],
                }
                # Test SSH to first workstation in each group
                if is_remote_ws and nodes and ssh_user:
                    click.echo(
                        f"  Testing SSH to {nodes[0]}... ",
                        nl=False)
                    test = run_cmd(
                        "echo ok", nodes[0], ssh_user, ssh_key)
                    if test:
                        click.echo(click.style(
                            "✓ Connected", fg="green"))
                    else:
                        click.echo(click.style(
                            "✗ Could not connect", fg="yellow"))
                        click.echo(
                            f"    Check that {nodes[0]} is"
                            f" reachable and your SSH key"
                            f" is authorized.")
                click.echo()

    def collect_filesystems(cluster, host, ssh_user, ssh_key):
        """Ask user about filesystems. Modifies cluster."""
        # For remote workstation groups, probe first node
        # For local HPC headnode, run df locally (host=None)
        probe_host = host
        if (not probe_host
                and cluster.get("mode") == "remote"
                and cluster.get("type") == "workstations"
                and cluster.get("partitions")):
            first_part = next(iter(cluster["partitions"].values()), {})
            first_nodes = first_part.get("nodes", [])
            if first_nodes:
                probe_host = first_nodes[0]

        click.echo()
        click.echo(click.style("  Storage", fg="green", bold=True))
        click.echo()
        click.echo(
            "  Which filesystems should NØMAÐ monitor for disk")
        click.echo(
            "  usage? Common HPC paths: /, /home, /scratch,")
        click.echo("  /localscratch, /project")
        click.echo()
        detected_fs = detect_filesystems(
            probe_host, ssh_user, ssh_key)
        default_fs = ', '.join(detected_fs)
        fs_str = click.prompt(
            "  Filesystems (comma-separated)", default=default_fs)
        cluster["filesystems"] = [
            f.strip() for f in fs_str.split(',') if f.strip()]

    def collect_features(cluster, host, ssh_user, ssh_key):
        """Ask user about optional features. Modifies cluster."""
        # For remote workstation groups, probe first node
        # For local HPC headnode, run commands locally
        probe_host = host
        if (not probe_host
                and cluster.get("mode") == "remote"
                and cluster.get("type") == "workstations"
                and cluster.get("partitions")):
            first_part = next(iter(cluster["partitions"].values()), {})
            first_nodes = first_part.get("nodes", [])
            if first_nodes:
                probe_host = first_nodes[0]

        click.echo()
        click.echo(click.style(
            "  Optional Features", fg="green", bold=True))
        click.echo()

        has_gpu_cmd = has_command(
            "nvidia-smi", probe_host, ssh_user, ssh_key)
        if has_gpu_cmd:
            click.echo("  ✓ GPU support detected (nvidia-smi found)")
            cluster["has_gpu"] = click.confirm(
                "  Enable GPU monitoring?", default=True)
        else:
            click.echo("  ○ nvidia-smi not found (no GPU detected)")
            cluster["has_gpu"] = click.confirm(
                "  Enable GPU monitoring anyway?", default=False)

        has_nfs_cmd = has_command(
            "nfsiostat", probe_host, ssh_user, ssh_key)
        if has_nfs_cmd:
            click.echo(
                "  ✓ NFS monitoring available (nfsiostat found)")
            cluster["has_nfs"] = click.confirm(
                "  Enable NFS monitoring?", default=True)
        else:
            click.echo("  ○ nfsiostat not found (no NFS detected)")
            cluster["has_nfs"] = click.confirm(
                "  Enable NFS monitoring anyway?", default=False)

        has_jup = run_cmd(
            "pgrep -f jupyterhub",
            probe_host, ssh_user, ssh_key) is not None
        has_rst = run_cmd(
            "pgrep -f rserver",
            probe_host, ssh_user, ssh_key) is not None
        if has_jup or has_rst:
            services = []
            if has_jup:
                services.append("JupyterHub")
            if has_rst:
                services.append("RStudio Server")
            click.echo(f"  ✓ Detected: {', '.join(services)}")
            cluster["has_interactive"] = click.confirm(
                "  Enable interactive session monitoring?",
                default=True)
        else:
            click.echo(
                "  ○ No JupyterHub or RStudio Server detected")
            cluster["has_interactive"] = click.confirm(
                "  Enable interactive session monitoring?",
                default=False)

    def show_cluster_summary(cluster, is_remote):
        """Display a summary of a configured cluster."""
        click.echo(click.style(
            f"  ─── Summary: {cluster['name']} ───", fg="cyan"))
        click.echo()
        ctype_label = ("HPC cluster"
                       if cluster.get("type") == "hpc"
                       else "Workstation group")
        click.echo(f"    Type:         {ctype_label}")
        if cluster.get("host"):
            click.echo(f"    Headnode:     {cluster['host']}")
        if cluster.get("ssh_user"):
            click.echo(f"    SSH user:     {cluster['ssh_user']}")
        parts = cluster.get("partitions", {})
        part_label = ("Partition" if cluster.get("type") == "hpc"
                      else "Group")
        for pid, pdata in parts.items():
            gpu_info = (f" ({len(pdata['gpu_nodes'])} GPU)"
                        if pdata.get("gpu_nodes") else "")
            click.echo(
                f"    {part_label}:    {pid}"
                f" — {len(pdata['nodes'])} nodes{gpu_info}")
        click.echo(
            f"    Filesystems:  "
            f"{', '.join(cluster.get('filesystems', []))}")
        feats = []
        if cluster.get("has_gpu"):
            feats.append("GPU")
        if cluster.get("has_nfs"):
            feats.append("NFS")
        if cluster.get("has_interactive"):
            feats.append("Interactive")
        if feats:
            click.echo(f"    Monitoring:   {', '.join(feats)}")
        click.echo()

    # ── Banner ───────────────────────────────────────────────────────
    click.echo("\033[2J\033[H", nl=False)  # Clear screen
    click.echo()
    click.echo(click.style(
        "  ◈ NØMAÐ Setup Wizard", fg="cyan", bold=True))
    click.echo(click.style(
        "  ══════════════════════════════════════", fg="cyan"))
    click.echo()

    # ── Check for previous incomplete setup ──────────────────────────
    saved = load_state()
    resume = False

    if saved and not quick and not force:
        from datetime import datetime as dt
        try:
            ts = dt.fromisoformat(saved['_timestamp'])
            age = ts.strftime('%b %d at %H:%M')
        except Exception:
            age = "unknown time"

        click.echo("  A previous setup was interrupted.")
        click.echo()

        if saved.get('clusters'):
            click.echo("  Progress saved:")
            mode_label = ("remote (SSH)" if saved.get('is_remote')
                          else "local (headnode)")
            click.echo(f"    Mode: {mode_label}")
            for ci, c in enumerate(saved['clusters']):
                pcount = len(c.get('partitions', {}))
                click.echo(
                    f"    Cluster {ci+1}: "
                    f"{c.get('name', '?')} ({pcount} partitions)")
            remaining = (saved.get('num_clusters', 1)
                         - len(saved['clusters']))
            if remaining > 0:
                click.echo(
                    f"    {remaining} cluster(s) still to configure")
        click.echo(f"    (from {age})")
        click.echo()

        resume = click.confirm(
            "  Continue where you left off?", default=True)
        click.echo()

        if not resume:
            clear_state()
            saved = None

    # ── My own lab (1.68.0): a lab's PI runs NØMAÐ for the lab ────────
    if not quick and not (saved and resume):
        click.echo(click.style(
            "  ━━ What are you setting up? ━━", fg="cyan", bold=True))
        click.echo()
        click.echo("    1) A cluster, or a site's machines")
        click.echo("       for a computing center: Slurm, interactive servers,")
        click.echo("       workstation groups, a hub")
        click.echo()
        click.echo("    2) My own lab")
        click.echo("       for a lab's PI: the lab's machines and storage, a")
        click.echo("       condo node, and the Console for the lab, all from")
        click.echo("       this machine, as you, without root")
        click.echo("       (or in the browser: nomad init --web)")
        click.echo()
        route = click.prompt("  Select", type=click.IntRange(1, 2), default=1)
        click.echo()
        if route == 2:
            if system:
                raise click.ClickException(
                    "my own lab runs as a normal account: run `nomad init` without --system")
            from nomad import pi_lab
            pi_lab.wizard(config_file, data_dir, dry_run, click.prompt, click.confirm, click.echo)
            clear_state()
            return

    if not saved or not resume:
        click.echo(
            "  This wizard will help you configure NØMAÐ for your")
        click.echo(
            "  HPC environment. Press Enter to accept the default")
        click.echo("  value shown in [brackets].")
        click.echo()
        click.echo(click.style(
            "  Tip:", fg="green", bold=True) +
            " After this wizard, run 'nomad syscheck' to verify")
        click.echo(
            "  your environment is ready for data collection.")
        click.echo()

    # ── Collect configuration ────────────────────────────────────────
    clusters = (saved.get('clusters', [])
                if (saved and resume) else [])
    admin_email = (saved.get('admin_email', '')
                   if (saved and resume) else "")
    dash_port = (saved.get('dash_port', 8050)
                 if (saved and resume) else 8050)
    condo_plan = None              # the condo step's answers (interactive only)
    # What NØMAÐ finds here by itself (1.71.0): the cluster's name, a mail
    # server, the campus sign-in; for defaults and the hints at the end.
    try:
        from nomad.setup import look as LK
        found_here = LK.look_here()
    except Exception:
        LK, found_here = None, None
    slurm_name = (found_here.slurm.cluster if found_here and found_here.slurm else "") or ""

    def show_hints():
        """What was found here that the settings may want, in words."""
        hints = LK.cluster_hints(found_here) if LK and found_here else []
        if hints:
            import textwrap as _tw
            click.echo(click.style("  Also found here:", bold=True))
            click.echo()
            for h in hints:
                click.echo(_tw.fill(h, 72, initial_indent="    • ", subsequent_indent="      "))
            click.echo()

    if quick:
        # ── Quick mode: auto-detect everything ───────────────────────
        click.echo("  Quick mode: auto-detecting your environment...")
        click.echo()
        hostname = slurm_name or run_cmd("hostname -s") or "my-cluster"
        partitions = detect_partitions()
        gpu_nodes = detect_gpu_nodes()
        filesystems = detect_filesystems()
        has_gpu = has_command("nvidia-smi")
        has_nfs = has_command("nfsiostat")
        has_jupyter = (
            run_cmd("pgrep -f jupyterhub") is not None)
        has_rstudio = (
            run_cmd("pgrep -f rserver") is not None)

        cluster = {
            "name": hostname,
            "mode": "local",
            "type": "hpc",
            "partitions": {},
            "filesystems": filesystems,
            "has_gpu": has_gpu,
            "has_nfs": has_nfs,
            "has_interactive": has_jupyter or has_rstudio,
        }
        for p in partitions:
            nodes = detect_nodes_per_partition(p)
            cluster["partitions"][p] = {
                "nodes": nodes,
                "gpu_nodes": [n for n in nodes if n in gpu_nodes],
            }
        clusters.append(cluster)

        click.echo(f"  Cluster:      {hostname}")
        click.echo(
            f"  Partitions:   "
            f"{', '.join(partitions) or 'none detected'}")
        click.echo(f"  Filesystems:  {', '.join(filesystems)}")
        click.echo(f"  GPU:          {'yes' if has_gpu else 'no'}")
        click.echo(f"  NFS:          {'yes' if has_nfs else 'no'}")
        click.echo(
            f"  Interactive:  "
            f"{'yes' if cluster['has_interactive'] else 'no'}")
        click.echo()

    else:
        # ── Interactive wizard ───────────────────────────────────────

        # Restore or ask for connection mode
        if saved and resume and 'is_remote' in saved:
            is_remote = saved['is_remote']
            num_clusters = saved.get('num_clusters', 1)
        else:
            # Step 1: Connection mode
            click.echo(click.style(
                "  ━━ Step 1: Connection Mode ━━",
                fg="cyan", bold=True))
            click.echo()
            click.echo("  Where is NØMAÐ running?")
            click.echo()
            click.echo("    1) On the cluster headnode")
            click.echo(
                "       NØMAÐ has direct access to SLURM commands")
            click.echo("       like sinfo, squeue, and sacct.")
            click.echo()
            click.echo(
                "    2) On a separate machine"
                " (a lab's or a department's)")
            click.echo(
                "       NØMAÐ reads workstations over SSH from here."
                " A Slurm")
            click.echo(
                "       cluster is read on the cluster itself; this"
                " machine can")
            click.echo(
                "       gather it as a hub (asked at the end).")
            click.echo()
            mode_choice = click.prompt(
                "  Select", type=click.IntRange(1, 2), default=1)
            is_remote = (mode_choice == 2)
            click.echo()
            save_state({
                'is_remote': is_remote, 'clusters': clusters,
                'admin_email': admin_email,
                'dash_port': dash_port})

            # ── SSH key setup helper (remote only) ───────────────────
            if is_remote:
                click.echo(click.style(
                    "  SSH Key Setup", fg="green", bold=True))
                click.echo()
                click.echo(
                    "  Remote mode requires SSH key authentication"
                    " so")
                click.echo(
                    "  NØMAÐ can connect to your cluster(s) without")
                click.echo(
                    "  asking for a password every time.")
                click.echo()

                ssh_dir = Path.home() / ".ssh"
                key_types = [
                    ("id_ed25519", "Ed25519 (recommended)"),
                    ("id_rsa", "RSA"),
                    ("id_ecdsa", "ECDSA"),
                ]
                found_keys = []
                for keyfile, label in key_types:
                    if (ssh_dir / keyfile).exists():
                        found_keys.append((keyfile, label))

                if found_keys:
                    click.echo("  ✓ Found existing SSH key(s):")
                    for keyfile, label in found_keys:
                        click.echo(
                            f"    • ~/.ssh/{keyfile} ({label})")
                    click.echo()
                else:
                    click.echo("  ○ No SSH keys found in ~/.ssh/")
                    click.echo()
                    click.echo(
                        "  An SSH key is like a digital ID card"
                        " that")
                    click.echo(
                        "  lets your computer prove who you are"
                        " to a")
                    click.echo(
                        "  remote server, without needing to type"
                        " a")
                    click.echo("  password.")
                    click.echo()

                    if click.confirm(
                            "  Would you like NØMAÐ to create one"
                            " for you?", default=True):
                        click.echo()
                        ssh_dir.mkdir(mode=0o700, exist_ok=True)
                        key_path = ssh_dir / "id_ed25519"
                        email = click.prompt(
                            "  Your email"
                            " (used as a label on the key)",
                            default=(os.getenv("USER", "user")
                                     + "@localhost"))
                        click.echo()
                        click.echo(
                            "  Generating SSH key... ", nl=False)

                        result = sp.run(
                            ["ssh-keygen", "-t", "ed25519",
                             "-C", email,
                             "-f", str(key_path), "-N", ""],
                            capture_output=True, text=True)
                        if result.returncode == 0:
                            click.echo(click.style(
                                "✓ Created", fg="green"))
                            click.echo(
                                "    Private key:"
                                " ~/.ssh/id_ed25519")
                            click.echo(
                                "    Public key: "
                                " ~/.ssh/id_ed25519.pub")
                            found_keys.append(
                                ("id_ed25519", "Ed25519"))
                        else:
                            click.echo(click.style(
                                "✗ Failed", fg="red"))
                            click.echo(
                                f"    {result.stderr.strip()}")
                            click.echo()
                            click.echo(
                                "  You can create one"
                                " manually later:")
                            click.echo(
                                '    ssh-keygen -t ed25519'
                                ' -C "your@email.com"')
                        click.echo()
                    else:
                        click.echo()
                        click.echo(
                            "  You can create one later"
                            " by running:")
                        click.echo(
                            '    ssh-keygen -t ed25519'
                            ' -C "your@email.com"')
                        click.echo()

                if found_keys:
                    click.echo(
                        "  To connect without a password, your"
                        " public")
                    click.echo(
                        "  key needs to be copied to each cluster.")
                    click.echo(
                        "  NØMAÐ can do this for you now.")
                    click.echo()
                    click.echo(
                        "  (This will ask for your cluster password"
                        " ONE TIME.")
                    click.echo(
                        "   After that, SSH will use the key"
                        " automatically.)")
                    click.echo()

                    if click.confirm(
                            "  Copy SSH key to your cluster(s)"
                            " now?",
                            default=True):
                        click.echo()
                        copy_host = click.prompt(
                            "  Cluster headnode hostname"
                            " (e.g., cluster.university.edu)")
                        copy_user = click.prompt(
                            "  SSH username"
                            " (your login on the cluster)")
                        click.echo()

                        key_to_copy = str(
                            ssh_dir / found_keys[0][0])
                        click.echo(
                            f"  Copying {found_keys[0][0]}"
                            f" to {copy_host}...")
                        click.echo(
                            f"  You will be asked for your"
                            f" password on {copy_host}.")
                        click.echo()

                        copy_result = sp.run(
                            ["ssh-copy-id",
                             "-i", key_to_copy + ".pub",
                             f"{copy_user}@{copy_host}"])
                        click.echo()
                        if copy_result.returncode == 0:
                            click.echo(click.style(
                                "  ✓ Key copied! Password-free"
                                " SSH is ready.", fg="green"))
                        else:
                            click.echo(click.style(
                                "  ✗ Could not copy key"
                                " automatically.",
                                fg="yellow"))
                            click.echo()
                            click.echo(
                                "  You can do it manually"
                                " later:")
                            click.echo(
                                "    ssh-copy-id your_username"
                                "@cluster.university.edu")
                        click.echo()
                    else:
                        click.echo()
                        click.echo(
                            "  No problem. Copy your key"
                            " later with:")
                        click.echo(
                            "    ssh-copy-id your_username"
                            "@cluster.university.edu")
                        click.echo()

            # Step 2: Deployment strategy
            click.echo(click.style(
                "  ━━ Step 2: Deployment Strategy ━━",
                fg="cyan", bold=True))
            click.echo()
            click.echo(
                "  NØMAÐ supports two deployment strategies:")
            click.echo()
            click.echo(click.style(
                "  Strategy A — One NØMAÐ per machine + sync",
                fg="green", bold=True))
            click.echo(
                "    Install NØMAÐ on each machine independently.")
            click.echo(
                "    Each instance monitors its own environment.")
            click.echo(
                "    Use 'nomad sync' on a central host to merge")
            click.echo(
                "    all databases into one, for the Console.")
            click.echo()
            click.echo(
                "    Best when: machines have different roles")
            click.echo(
                "    (HPC + interactive server + workstations),")
            click.echo(
                "    or are on different networks.")
            click.echo()
            click.echo(click.style(
                "  Strategy B — One NØMAÐ reads several workstation groups",
                fg="green", bold=True))
            click.echo(
                "    A single instance reads workstation groups")
            click.echo(
                "    via SSH from one machine (a Slurm cluster")
            click.echo(
                "    is still read on the cluster itself).")
            click.echo()
            click.echo(
                "    Best when: the machines are reachable from one")
            click.echo(
                "    machine and you want a simpler setup.")
            click.echo()
            click.echo(click.style(
                "  Tip: ", fg="yellow") +
                "Strategy A is recommended for most sites.")
            click.echo(
                "  You can always start with B and split later.")
            click.echo()
            click.echo(
                "  How many HPC clusters or workstation groups")
            click.echo(
                "  will THIS NØMAÐ instance monitor?")
            click.echo()
            click.echo(
                "  - Strategy A: enter 1 (this machine only)")
            click.echo(
                "  - Strategy B: enter the total number of systems")
            click.echo()
            num_clusters = click.prompt(
                "  Number of clusters",
                type=click.IntRange(1, 20), default=1)
            click.echo()
            save_state({
                'is_remote': is_remote,
                'num_clusters': num_clusters,
                'clusters': clusters,
                'admin_email': admin_email,
                'dash_port': dash_port})

        # ── Step 3: Configure each cluster ───────────────────────────
        start_from = len(clusters)

        for i in range(start_from, num_clusters):
            click.echo(click.style(
                f"  ─── Cluster {i + 1} of {num_clusters}"
                f" {'─' * 25}", fg="green"))
            click.echo()

            # Cluster name — always generic default
            default_name = (slurm_name if slurm_name and not is_remote and i == 0
                            else f"cluster-{i + 1}")      # Slurm's own name, when found
            name = click.prompt(
                "  Cluster name", default=default_name)

            # Cluster type
            click.echo()
            ctype = ask_type(is_remote)
            is_hpc = (ctype == 1)
            click.echo()

            cluster = {
                "name": name,
                "mode": "remote" if is_remote else "local",
                "type": "hpc" if is_hpc else "workstations",
                "partitions": {},
                "filesystems": ['/', '/home'],
                "has_gpu": False,
                "has_nfs": False,
                "has_interactive": False,
            }

            # SSH details (remote only)
            ssh_user = None
            ssh_key = None
            host = None
            if is_remote:
                if is_hpc:
                    # HPC: need a headnode to SSH into
                    click.echo("  SSH connection details:")
                    click.echo(
                        "  (NØMAÐ will use SSH to reach"
                        " this cluster)")
                    click.echo()
                    host = click.prompt(
                        "  Headnode hostname"
                        " (e.g., cluster.university.edu)")
                else:
                    # Workstations: no headnode, NØMAÐ connects
                    # directly to each machine
                    click.echo("  SSH connection details:")
                    click.echo(
                        "  For workstation groups, NØMAÐ connects")
                    click.echo(
                        "  directly to each machine via SSH. Just")
                    click.echo(
                        "  provide a username and key below — the")
                    click.echo(
                        "  individual machine hostnames will be set")
                    click.echo(
                        "  when you list your departments.")
                    click.echo()
                    host = None

                ssh_user = click.prompt(
                    "  SSH username"
                    " (your login on the machines)")
                default_key = str(
                    Path.home() / ".ssh" / "id_ed25519")
                if not Path(default_key).exists():
                    default_key = str(
                        Path.home() / ".ssh" / "id_rsa")
                ssh_key = click.prompt(
                    "  SSH key path", default=default_key)

                if host:
                    cluster["host"] = host
                cluster["ssh_user"] = ssh_user
                cluster["ssh_key"] = ssh_key

                # Test connection (HPC headnode only;
                # workstation nodes tested per-department)
                if host:
                    click.echo()
                    click.echo(
                        "  Testing SSH connection... ", nl=False)
                    test = run_cmd(
                        "echo ok", host, ssh_user, ssh_key)
                    if test:
                        click.echo(click.style(
                            "✓ Connected", fg="green"))
                    else:
                        click.echo(click.style(
                            "✗ Could not connect", fg="red"))
                        click.echo()
                        click.echo("  Check that:")
                        click.echo(
                            f"    - {host} is reachable"
                            f" from this machine")
                        click.echo(
                            f"    - SSH key {ssh_key} exists"
                            f" and is authorized")
                        click.echo(
                            f"    - Username '{ssh_user}'"
                            f" is correct")
                        click.echo()
                        click.echo(
                            "  You can fix these settings in the"
                            " config file later.")
                click.echo()

            # Collect partitions, filesystems, features
            collect_partitions(cluster, host, ssh_user, ssh_key)
            collect_filesystems(cluster, host, ssh_user, ssh_key)
            collect_features(cluster, host, ssh_user, ssh_key)
            click.echo()

            # ── Confirm / edit / redo loop ───────────────────────────
            while True:
                show_cluster_summary(cluster, is_remote)

                choice = click.prompt(
                    "  Is this correct?"
                    " (y)es / (e)dit / (s)tart over",
                    type=click.Choice(
                        ['y', 'e', 's'],
                        case_sensitive=False),
                    default='y')

                if choice == 'y':
                    break

                elif choice == 's':
                    # Redo entire cluster
                    click.echo()
                    click.echo(click.style(
                        f"  ─── Cluster {i + 1}"
                        f" of {num_clusters}"
                        f" (redo) {'─' * 19}",
                        fg="green"))
                    click.echo()

                    name = click.prompt(
                        "  Cluster name",
                        default=cluster["name"])
                    cluster["name"] = name

                    click.echo()
                    ctype = ask_type(is_remote)
                    is_hpc = (ctype == 1)
                    cluster["type"] = (
                        "hpc" if is_hpc
                        else "workstations")
                    click.echo()

                    if is_remote:
                        if is_hpc:
                            host = click.prompt(
                                "  Headnode hostname",
                                default=cluster.get(
                                    "host", ""))
                            cluster["host"] = host
                        else:
                            host = None
                            cluster.pop("host", None)
                        ssh_user = click.prompt(
                            "  SSH username"
                            " (your login on the machines)",
                            default=cluster.get(
                                "ssh_user", ""))
                        ssh_key = click.prompt(
                            "  SSH key path",
                            default=cluster.get(
                                "ssh_key", ""))
                        cluster["ssh_user"] = ssh_user
                        cluster["ssh_key"] = ssh_key
                        click.echo()

                    collect_partitions(
                        cluster, host, ssh_user, ssh_key)
                    collect_filesystems(
                        cluster, host, ssh_user, ssh_key)
                    collect_features(
                        cluster, host, ssh_user, ssh_key)
                    click.echo()
                    continue

                elif choice == 'e':
                    click.echo()
                    click.echo(
                        "  What would you like to edit?")
                    click.echo("    1) Cluster name")
                    click.echo(
                        "    2) Partitions and nodes")
                    click.echo("    3) Filesystems")
                    click.echo(
                        "    4) Optional features"
                        " (GPU / NFS / Interactive)")
                    if is_remote:
                        click.echo(
                            "    5) SSH connection")
                    click.echo()
                    max_opt = 5 if is_remote else 4
                    edit_choice = click.prompt(
                        "  Select",
                        type=click.IntRange(1, max_opt))

                    if edit_choice == 1:
                        cluster["name"] = click.prompt(
                            "  Cluster name",
                            default=cluster["name"])

                    elif edit_choice == 2:
                        click.echo()
                        p_label = ("partitions"
                                   if cluster.get("type") == "hpc"
                                   else "groups")
                        click.echo(
                            f"  Current {p_label}:")
                        for pid, pdata in (
                                cluster[
                                    "partitions"].items()):
                            ncount = len(pdata["nodes"])
                            click.echo(
                                f"    • {pid}"
                                f" ({ncount} nodes)")
                        click.echo()
                        click.echo(
                            f"  Enter ALL {p_label} names"
                            f" you want")
                        click.echo(
                            "  (this replaces the"
                            " current list):")
                        current = ', '.join(
                            cluster["partitions"].keys())
                        new_str = click.prompt(
                            f"  {'Partitions' if cluster.get('type') == 'hpc' else 'Groups'}",
                            default=current)
                        new_parts = [
                            p.strip()
                            for p in new_str.split(',')
                            if p.strip()]

                        _h = cluster.get("host")
                        _u = cluster.get("ssh_user")
                        _k = cluster.get("ssh_key")
                        gn = detect_gpu_nodes(_h, _u, _k)

                        new_partitions = {}
                        for p in new_parts:
                            if p in cluster["partitions"]:
                                new_partitions[p] = (
                                    cluster[
                                        "partitions"][p])
                                nc = len(
                                    new_partitions[p][
                                        'nodes'])
                                click.echo(
                                    f"    {p}: keeping"
                                    f" {nc} nodes")
                            else:
                                if cluster.get("type") == "hpc":
                                    nodes = (
                                        detect_nodes_per_partition(
                                            p, _h, _u, _k))
                                    pg = [n for n in nodes
                                          if n in gn]
                                    if nodes:
                                        click.echo(
                                            f"    {p}:"
                                            f" detected"
                                            f" {len(nodes)}"
                                            f" nodes")
                                    else:
                                        click.echo(
                                            f"  Nodes for"
                                            f" '{p}',"
                                            f" comma-separated:")
                                        ns = click.prompt(
                                            f"  Nodes for {p}")
                                        nodes = [
                                            n.strip()
                                            for n in
                                            ns.split(',')
                                            if n.strip()]
                                        pg = []
                                else:
                                    click.echo(
                                        f"  Hostnames for"
                                        f" '{p}',"
                                        f" comma-separated:")
                                    ns = click.prompt(
                                        f"  Nodes for {p}")
                                    nodes = [
                                        n.strip()
                                        for n in
                                        ns.split(',')
                                        if n.strip()]
                                    pg = []
                                new_partitions[p] = {
                                    "nodes": nodes,
                                    "gpu_nodes": pg}
                        cluster["partitions"] = (
                            new_partitions)

                    elif edit_choice == 3:
                        current_fs = ', '.join(
                            cluster.get(
                                "filesystems", []))
                        fs_str = click.prompt(
                            "  Filesystems"
                            " (comma-separated)",
                            default=current_fs)
                        cluster["filesystems"] = [
                            f.strip()
                            for f in fs_str.split(',')
                            if f.strip()]

                    elif edit_choice == 4:
                        gpu_st = click.style(
                            "on" if cluster.get("has_gpu")
                            else "off",
                            fg="green" if cluster.get("has_gpu")
                            else "red")
                        nfs_st = click.style(
                            "on" if cluster.get("has_nfs")
                            else "off",
                            fg="green" if cluster.get("has_nfs")
                            else "red")
                        int_st = click.style(
                            "on" if cluster.get("has_interactive")
                            else "off",
                            fg="green"
                            if cluster.get("has_interactive")
                            else "red")
                        click.echo()
                        click.echo(
                            f"    1) GPU monitoring:"
                            f"         {gpu_st}")
                        click.echo(
                            f"    2) NFS monitoring:"
                            f"         {nfs_st}")
                        click.echo(
                            f"    3) Interactive sessions:"
                            f"  {int_st}")
                        click.echo(
                            "    4) Toggle all")
                        click.echo()
                        feat_choice = click.prompt(
                            "  Select",
                            type=click.IntRange(1, 4),
                            default=4)
                        if feat_choice == 1:
                            cluster["has_gpu"] = (
                                not cluster.get(
                                    "has_gpu", False))
                            st = ("enabled"
                                  if cluster["has_gpu"]
                                  else "disabled")
                            click.echo(
                                f"  GPU monitoring {st}.")
                        elif feat_choice == 2:
                            cluster["has_nfs"] = (
                                not cluster.get(
                                    "has_nfs", False))
                            st = ("enabled"
                                  if cluster["has_nfs"]
                                  else "disabled")
                            click.echo(
                                f"  NFS monitoring {st}.")
                        elif feat_choice == 3:
                            cluster["has_interactive"] = (
                                not cluster.get(
                                    "has_interactive",
                                    False))
                            st = ("enabled"
                                  if cluster[
                                      "has_interactive"]
                                  else "disabled")
                            click.echo(
                                "  Interactive session"
                                f" monitoring {st}.")
                        elif feat_choice == 4:
                            cluster["has_gpu"] = (
                                click.confirm(
                                    "  Enable GPU?",
                                    default=cluster.get(
                                        "has_gpu",
                                        False)))
                            cluster["has_nfs"] = (
                                click.confirm(
                                    "  Enable NFS?",
                                    default=cluster.get(
                                        "has_nfs",
                                        False)))
                            cluster["has_interactive"] = (
                                click.confirm(
                                    "  Enable interactive?",
                                    default=cluster.get(
                                        "has_interactive",
                                        False)))

                    elif (edit_choice == 5
                          and is_remote):
                        if is_hpc:
                            cluster["host"] = click.prompt(
                                "  Headnode hostname",
                                default=cluster.get(
                                    "host", ""))
                            host = cluster["host"]
                        cluster["ssh_user"] = (
                            click.prompt(
                                "  SSH username"
                                " (your login on"
                                " the machines)",
                                default=cluster.get(
                                    "ssh_user", "")))
                        cluster["ssh_key"] = (
                            click.prompt(
                                "  SSH key path",
                                default=cluster.get(
                                    "ssh_key", "")))
                        ssh_user = cluster["ssh_user"]
                        ssh_key = cluster["ssh_key"]

                    click.echo()
                    continue

            # Save after each confirmed cluster
            clusters.append(cluster)
            save_state({
                'is_remote': is_remote,
                'num_clusters': num_clusters,
                'clusters': clusters,
                'admin_email': admin_email,
                'dash_port': dash_port})

        # ── Alerts ───────────────────────────────────────────────────
        click.echo(click.style(
            "  ━━ Step 3: Alerts ━━", fg="cyan", bold=True))
        click.echo()
        click.echo(
            "  NØMAÐ can send you email alerts when something"
            " needs")
        click.echo(
            "  attention (disk filling up, nodes going down,"
            " etc.).")
        click.echo(
            "  The Console shows every alert too.")
        click.echo()
        admin_email = click.prompt(
            "  Your email address (press Enter to skip)",
            default="", show_default=False)
        click.echo()
        save_state({
            'is_remote': is_remote,
            'num_clusters': num_clusters,
            'clusters': clusters,
            'admin_email': admin_email,
            'dash_port': dash_port})

        # ── Dashboard ────────────────────────────────────────────────
        click.echo(click.style(
            "  ━━ Step 4: Dashboard ━━", fg="cyan", bold=True))
        click.echo()
        click.echo(
            "  People see NØMAÐ in the Console, which runs on the hub")
        click.echo(
            "  (the machine that gathers every site's data). Here,")
        click.echo(
            "  `nomad dashboard` shows this machine's own data on a")
        click.echo(
            "  page of its own, on a port you choose.")
        click.echo()
        dash_port = click.prompt(
            "  Dashboard port", type=int, default=8050)
        click.echo()

        # ── Condo reports ────────────────────────────────────────────
        click.echo(click.style(
            "  ━━ Step 5: Condo reports ━━", fg="cyan", bold=True))
        click.echo()
        from nomad.condo import wizard as condo_wizard
        condo_plan = condo_wizard.ask(clusters, click.prompt, click.confirm, click.echo)
        click.echo()

    # ══════════════════════════════════════════════════════════════════
    # Generate TOML config file
    # ══════════════════════════════════════════════════════════════════
    lines = []
    lines.append("# NØMAÐ Configuration File")
    lines.append("# Generated by: nomad init")
    lines.append(
        f"# Date:"
        f" {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append("")

    lines.append("[general]")
    lines.append('log_level = "info"')
    lines.append(f'data_dir = "{data_dir}"')
    lines.append("")

    # Name database after primary cluster
    db_name = clusters[0]["name"].lower().replace(" ", "_") if clusters else "nomad"
    lines.append("[database]")
    lines.append(f'path = "{db_name}.db"')
    lines.append("")

    # Collector feature flags
    any_gpu = any(c.get("has_gpu") for c in clusters)
    any_nfs = any(c.get("has_nfs") for c in clusters)
    any_interactive = any(
        c.get("has_interactive") for c in clusters)

    lines.append("[collectors]")
    lines.append("# Collection interval in seconds")
    lines.append("interval = 60")
    lines.append("")

    # Disk collector
    all_fs = set()
    for c in clusters:
        all_fs.update(c.get("filesystems", []))
    fs_items = ', '.join(f'"{f}"' for f in sorted(all_fs))
    lines.append("[collectors.disk]")
    lines.append("enabled = true")
    lines.append(f"filesystems = [{fs_items}]")
    lines.append("")

    # SLURM collector (only if HPC clusters exist)
    has_hpc = any(c.get("type", "hpc") == "hpc" for c in clusters)
    all_parts = set()
    for c in clusters:
        if c.get("type", "hpc") == "hpc":
            all_parts.update(
                c.get("partitions", {}).keys())
    lines.append("[collectors.slurm]")
    lines.append(f"enabled = {str(has_hpc).lower()}")
    if all_parts:
        parts_items = ', '.join(
            f'"{p}"' for p in sorted(all_parts))
        lines.append(f"partitions = [{parts_items}]")
    lines.append("")

    # Node state collector (requires SLURM)
    lines.append("[collectors.node_state]")
    lines.append(f"enabled = {str(has_hpc).lower()}")
    lines.append("")

    # System stat collectors
    lines.append("[collectors.iostat]")
    lines.append("enabled = true")
    lines.append("")
    lines.append("[collectors.mpstat]")
    lines.append("enabled = true")
    lines.append("")
    lines.append("[collectors.vmstat]")
    lines.append("enabled = true")
    lines.append("")
    lines.append("[collectors.job_metrics]")
    lines.append(f"enabled = {str(has_hpc).lower()}")
    lines.append("")
    # Group membership doesn't need Slurm (job accounting does, and is
    # skipped without it), so every site collects it.
    lines.append("[collectors.groups]")
    lines.append("enabled = true")
    lines.append("")

    # GPU collector
    lines.append("[collectors.gpu]")
    lines.append(f"enabled = {str(any_gpu).lower()}")
    if any_gpu:
        # Use node_ssh_user from any HPC cluster that has it
        gpu_ssh_user = None
        all_gpu_nodes = []
        for c in clusters:
            if c.get("type") == "hpc":
                if c.get("node_ssh_user") and not gpu_ssh_user:
                    gpu_ssh_user = c["node_ssh_user"]
                for pdata in c.get("partitions", {}).values():
                    all_gpu_nodes.extend(pdata.get("gpu_nodes", []))
        if gpu_ssh_user:
            lines.append(f'ssh_user = "{gpu_ssh_user}"')
        if all_gpu_nodes:
            nodes_items = ', '.join(
                f'"{n}"' for n in sorted(set(all_gpu_nodes)))
            lines.append(f"gpu_nodes = [{nodes_items}]")
    lines.append("")

    # NFS collector
    lines.append("[collectors.nfs]")
    lines.append(f"enabled = {str(any_nfs).lower()}")
    if any_nfs:
        lines.append("mount_points = []")
    lines.append("")

    # Interactive collector
    lines.append("[collectors.interactive]")
    lines.append(f"enabled = {str(any_interactive).lower()}")
    lines.append("")

    # Workstation collector
    any_workstation = any(
        c.get("type") == "workstations" for c in clusters)
    if any_workstation:
        lines.append("[collectors.workstation]")
        lines.append("enabled = true")
        # Use the user-specified ws_ssh_user (or fallback to current user)
        ws_user = None
        for c in clusters:
            if c.get("type") == "workstations" and c.get("ws_ssh_user"):
                ws_user = c["ws_ssh_user"]
                break
        if not ws_user:
            import getpass
            ws_user = getpass.getuser()
        lines.append(f'ssh_user = "{ws_user}"')
        ws_list = []
        for c in clusters:
            if c.get("type") != "workstations":
                continue
            for dept, pdata in c.get("partitions", {}).items():
                for node in pdata.get("nodes", []):
                    ws_list.append(
                        f'  {{hostname = "{node}", '
                        f'department = "{dept}"}}')
        if ws_list:
            lines.append("workstations = [")
            for ws in ws_list:
                lines.append(ws + ",")
            lines.append("]")
        lines.append("")
    else:
        lines.append("[collectors.workstation]")
        lines.append("enabled = false")
        lines.append("")

    # Clusters
    lines.append("# ============================================")
    lines.append("# CLUSTERS")
    lines.append("# ============================================")
    lines.append("")

    for cluster in clusters:
        cid = cluster["name"].lower().replace(' ', '-')
        lines.append(f'[clusters.{cid}]')
        lines.append(f'name = "{cluster["name"]}"')
        lines.append(
            f'type = "{cluster.get("type", "hpc")}"')

        # SSH user for accessing compute nodes (e.g., root)
        if cluster.get("type") == "hpc":
            if cluster.get("node_ssh_user"):
                lines.append(
                    '# SSH user for compute nodes')
                lines.append(
                    f'node_ssh_user = "{cluster["node_ssh_user"]}"')
            else:
                lines.append(
                    '# SSH user for compute nodes'
                    ' (if different from current user)')
                lines.append('# node_ssh_user = "root"')

        if cluster.get("mode") == "remote":
            if cluster.get("host"):
                lines.append(f'host = "{cluster["host"]}"')
            lines.append(
                f'ssh_user = "{cluster["ssh_user"]}"')
            lines.append(
                f'ssh_key = "{cluster["ssh_key"]}"')

        total_nodes = sum(
            len(p["nodes"])
            for p in cluster["partitions"].values())
        ctype_label = (
            "cluster" if cluster.get("type") == "hpc"
            else "workstation group")
        lines.append(
            f'description ='
            f' "{total_nodes}-node {ctype_label}"')
        lines.append("")

        sect_label = ("partitions"
                      if cluster.get("type") == "hpc"
                      else "groups")
        for pid, pdata in cluster["partitions"].items():
            lines.append(
                f'[clusters.{cid}.{sect_label}.{pid}]')
            desc_label = ("partition"
                          if cluster.get("type") == "hpc"
                          else "group")
            lines.append(
                f'description ='
                f' "{len(pdata["nodes"])}-node {desc_label}"')
            nodes_items = ', '.join(
                f'"{n}"' for n in pdata["nodes"])
            lines.append(f'nodes = [{nodes_items}]')
            if pdata.get("gpu_nodes"):
                gpu_items = ', '.join(
                    f'"{n}"' for n in pdata["gpu_nodes"])
                lines.append(f'gpu_nodes = [{gpu_items}]')
            lines.append("")

    # Alerts
    lines.append("# ============================================")
    lines.append("# ALERTS")
    lines.append("# ============================================")
    lines.append("")
    lines.append("[alerts]")
    lines.append("enabled = true")
    lines.append('min_severity = "warning"')
    lines.append("cooldown_minutes = 15")
    lines.append("")
    lines.append("[alerts.thresholds.disk]")
    lines.append("used_percent_warning = 80")
    lines.append("used_percent_critical = 95")
    lines.append("")

    if any_gpu:
        lines.append("[alerts.thresholds.gpu]")
        lines.append("memory_percent_warning = 90")
        lines.append("temperature_warning = 80")
        lines.append("temperature_critical = 90")
        lines.append("")

    if any_nfs:
        lines.append("[alerts.thresholds.nfs]")
        lines.append("retrans_percent_warning = 1.0")
        lines.append("retrans_percent_critical = 5.0")
        lines.append("avg_rtt_ms_warning = 50")
        lines.append("avg_rtt_ms_critical = 100")
        lines.append("")

    if any_interactive:
        lines.append("[alerts.thresholds.interactive]")
        lines.append("idle_sessions_warning = 50")
        lines.append("idle_sessions_critical = 100")
        lines.append("memory_gb_warning = 32")
        lines.append("memory_gb_critical = 64")
        lines.append("")

    # Interactive session monitoring config (top-level, read by collect)
    if any_interactive:
        lines.append("# ============================================")
        lines.append("# INTERACTIVE SESSION MONITORING")
        lines.append("# ============================================")
        lines.append("")
        lines.append("[interactive]")
        lines.append("enabled = true")
        lines.append("idle_session_hours = 24")
        lines.append("memory_hog_mb = 8192")
        lines.append("")

    if admin_email and found_here and found_here.mail:
        lines.append("[mail]")
        lines.append("# A mail server runs on this machine (found by nomad init):"
                     " alerts go through it.")
        lines.append('host = "localhost"')
        lines.append("port = 25")
        lines.append('starttls = "off"')
        lines.append(f'from = "{found_here.user}@{found_here.fqdn}"')
        lines.append("")
        lines.append("[alerts.email]")
        lines.append("enabled = true")
        lines.append(f'recipients = ["{admin_email}"]')
        lines.append("")
    elif admin_email:
        lines.append("[mail]")
        lines.append(
            "# Update these with your mail server's details"
            " (every option: nomad.toml.example):")
        lines.append('host = "smtp.example.com"')
        lines.append("port = 587")
        lines.append('starttls = "required"')
        lines.append('from = "nomad@example.com"')
        lines.append("")
        lines.append("[alerts.email]")
        lines.append("enabled = true")
        lines.append(f'recipients = ["{admin_email}"]')
        lines.append("")

    # Dashboard
    lines.append("# ============================================")
    lines.append("# DASHBOARD")
    lines.append("# ============================================")
    lines.append("")
    lines.append("[dashboard]")
    lines.append('host = "127.0.0.1"')
    lines.append(f"port = {dash_port}")
    lines.append("")

    # ML
    lines.append("# ============================================")
    lines.append("# ML PREDICTION")
    lines.append("# ============================================")
    lines.append("")
    lines.append("[ml]")
    lines.append("enabled = true")
    lines.append("")

    # Write the config

    # ============================================
    # HUB ROLE (optional — pulls databases from other sites)
    # ============================================
    click.echo()
    click.echo(click.style(
        "  ── Hub role ──", fg="cyan", bold=True))
    click.echo()
    click.echo(
        "  A hub machine pulls NØMAÐ databases from one or more other")
    click.echo(
        "  sites and merges them into a single combined database for")
    click.echo(
        "  the Console and the reports across sites.")
    click.echo()

    is_hub = click.confirm(
        "  Will this machine also pull from other sites?",
        default=False)

    if is_hub:
        click.echo()
        click.echo(
            "  For each remote site, you will need: a name, a hostname")
        click.echo(
            "  reachable via SSH, the SSH user, and the path to that")
        click.echo("  site's nomad.db.")
        click.echo()

        hub_sites = []
        site_idx = 1
        while True:
            click.echo(click.style(
                f"  Site {site_idx}", fg="cyan"))
            site_name = click.prompt(
                "    Name (e.g., hpc2)", type=str).strip()
            site_host = click.prompt(
                "    Hostname or SSH alias",
                default=site_name, type=str).strip()
            site_user = click.prompt(
                "    SSH user", type=str).strip()
            site_db = click.prompt(
                "    Remote db_path",
                default="~/.local/share/nomad/nomad.db",
                type=str).strip()
            site_key = click.prompt(
                "    SSH key path (blank for default)",
                default="", show_default=False, type=str).strip()

            site_dict = {
                'name': site_name,
                'host': site_host,
                'ssh_user': site_user,
                'db_path': site_db,
            }
            if site_key:
                site_dict['ssh_key'] = site_key
            hub_sites.append(site_dict)

            click.echo()
            if not click.confirm(
                    "    Add another site?", default=True):
                break
            site_idx += 1
            click.echo()

        # Hub-level settings
        click.echo()
        hub_output_db = click.prompt(
            "  Output database path",
            default="~/.local/share/nomad/combined.db",
            type=str).strip()
        hub_interval = click.prompt(
            "  Sync interval (minutes)",
            default=10, type=int)

        # Optional SSH connectivity test
        click.echo()
        if click.confirm(
                "  Test SSH connectivity to each site now?",
                default=True):
            import subprocess as _sp
            click.echo()
            failures = []
            for s in hub_sites:
                user = s['ssh_user']
                host = s['host']
                key = s.get('ssh_key')
                cmd = ['ssh', '-o', 'BatchMode=yes',
                       '-o', 'ConnectTimeout=5',
                       '-o', 'StrictHostKeyChecking=accept-new']
                if key:
                    cmd += ['-i', key]
                cmd += [f'{user}@{host}', 'true']
                click.echo(f"    {s['name']}: ", nl=False)
                try:
                    r = _sp.run(cmd, capture_output=True,
                                text=True, timeout=10)
                    if r.returncode == 0:
                        click.echo(click.style("OK", fg="green"))
                    else:
                        err = (r.stderr.strip().splitlines()[0]
                               if r.stderr.strip()
                               else f"exit {r.returncode}")
                        click.echo(click.style(
                            f"FAILED — {err[:80]}", fg="red"))
                        failures.append(s['name'])
                except _sp.TimeoutExpired:
                    click.echo(click.style(
                        "TIMEOUT", fg="red"))
                    failures.append(s['name'])
                except Exception as _e:
                    click.echo(click.style(
                        f"ERROR — {_e}", fg="red"))
                    failures.append(s['name'])

            if failures:
                click.echo()
                click.echo(click.style(
                    f"  {len(failures)} site(s) failed: "
                    f"{', '.join(failures)}", fg="yellow"))
                click.echo(
                    "  Common fixes: copy your key with `ssh-copy-id`,")
                click.echo(
                    "  add the host to ~/.ssh/config, or update ssh_key.")
                click.echo(
                    "  You can re-run with `nomad hub test` after fixing.")
                if not click.confirm(
                        "  Continue saving config anyway?",
                        default=True):
                    click.echo(click.style(
                        "  Aborted. Config not written.", fg="red"))
                    return

        # Append [hub] sections to the config
        lines.append("# ============================================")
        lines.append("# HUB (cross-site database aggregation)")
        lines.append("# ============================================")
        lines.append("")
        lines.append("[hub]")
        lines.append("enabled = true")
        lines.append(f'output_db = "{hub_output_db}"')
        lines.append(f"sync_interval_minutes = {hub_interval}")
        lines.append("")
        for s in hub_sites:
            lines.append("[[hub.sites]]")
            lines.append(f'name = "{s["name"]}"')
            lines.append(f'host = "{s["host"]}"')
            lines.append(f'ssh_user = "{s["ssh_user"]}"')
            lines.append(f'db_path = "{s["db_path"]}"')
            if 'ssh_key' in s:
                lines.append(f'ssh_key = "{s["ssh_key"]}"')
            lines.append("")

        # Optional cron entry — install only if not in dry-run mode
        click.echo()
        install_cron = click.confirm(
            "  Add a cron entry to run `nomad sync` automatically?",
            default=True)
        if install_cron and not dry_run:
            import shutil as _sh2
            import subprocess as _sp2
            nomad_bin = _sh2.which('nomad') or 'nomad'      # (not `which`: some systems lack it)

            cron_line = (
                f"*/{hub_interval} * * * * "
                f"{nomad_bin} sync >/dev/null 2>&1"
            )

            try:
                _ct = _sp2.run(['crontab', '-l'],
                               capture_output=True,
                               text=True, timeout=10)
                existing = _ct.stdout if _ct.returncode == 0 else ""
            except Exception:
                existing = ""

            if 'nomad sync' in existing:
                click.echo(click.style(
                    "  Crontab already has a `nomad sync` line — "
                    "skipping insert.", fg="yellow"))
                click.echo("  Suggested line:")
                click.echo(f"    {cron_line}")
            else:
                new_crontab = (
                    existing.rstrip() + chr(10) + cron_line + chr(10)
                    if existing.strip()
                    else cron_line + chr(10)
                )
                try:
                    _ins = _sp2.run(['crontab', '-'],
                                    input=new_crontab,
                                    capture_output=True,
                                    text=True, timeout=10)
                    if _ins.returncode == 0:
                        click.echo(click.style(
                            "  ✓ Cron entry installed.", fg="green"))
                        click.echo(f"    {cron_line}")
                    else:
                        click.echo(click.style(
                            "  Failed to install cron entry. "
                            "Add manually:", fg="yellow"))
                        click.echo(f"    {cron_line}")
                except Exception as _e:
                    click.echo(click.style(
                        f"  Could not run crontab: {_e}", fg="yellow"))
                    click.echo("  Add this line manually:")
                    click.echo(f"    {cron_line}")
        elif install_cron and dry_run:
            click.echo(click.style(
                "  (dry-run: cron entry not installed)", fg="yellow"))

    config_content = '\n'.join(lines)

    if dry_run:
        click.echo()
        click.echo(click.style(
            "  ── Preview (--dry-run) ──", fg="yellow", bold=True))
        click.echo()
        click.echo(config_content)
        click.echo()
        click.echo(click.style(
            f"  Would be written to: {config_file}", fg="yellow"))
        if condo_plan:
            _init_condo_write(config_file, condo_plan, True)
        click.echo("  Run without --dry-run to save.")
        click.echo()
        show_hints()
        return

    config_file.write_text(config_content)
    condo_written = bool(condo_plan) and _init_condo_write(config_file, condo_plan, False)

    # Clean up wizard state file
    clear_state()

    # ── Summary ──────────────────────────────────────────────────────
    click.echo(click.style(
        "  ══════════════════════════════════════", fg="cyan"))
    click.echo(click.style(
        "  ✓ NØMAÐ configured!", fg="green", bold=True))
    click.echo()
    click.echo(f"  Config:  {config_file}")
    click.echo(f"  Data:    {data_dir}")
    click.echo()
    click.echo("  Clusters:")
    for c in clusters:
        pcount = len(c["partitions"])
        ncount = sum(
            len(p["nodes"])
            for p in c["partitions"].values())
        if c.get("host"):
            loc = f" → {c['host']}"
        elif c.get("mode") == "remote":
            loc = " (SSH to each node)"
        else:
            loc = " (local)"
        plabel = ("partitions"
                  if c.get("type") == "hpc"
                  else "groups")
        click.echo(
            f"    • {c['name']}:"
            f" {pcount} {plabel},"
            f" {ncount} nodes{loc}")
    click.echo()

    features = []
    if any_gpu:
        features.append("GPU monitoring")
    if any_nfs:
        features.append("NFS monitoring")
    if any_interactive:
        features.append("interactive sessions")
    if features:
        click.echo(f"  Enabled: {', '.join(features)}")
        click.echo()

    show_hints()

    click.echo(click.style("  What to do next:", bold=True))
    click.echo()
    click.echo("    1. Review your config (optional):")
    click.echo(f"         nano {config_file}")
    click.echo()
    click.echo("    2. Check that everything is ready:")
    click.echo("         nomad syscheck")
    click.echo()
    click.echo("    3. Start collecting data:")
    click.echo("         nomad collect")
    click.echo()
    click.echo(
        "    4. See it: the Console, on the hub (docs: Console); here,")
    click.echo("       this machine's own data on a page of its own:")
    click.echo("         nomad dashboard")
    click.echo()
    import re as _re
    condo_like = sorted({p for c in clusters for p in (c.get("partitions") or {})
                         if _re.search("condo", str(p), _re.IGNORECASE)})
    if condo_written:
        click.echo("    5. Condo reports: see what is left to set up, and the reports:")
        click.echo("         nomad usage-report condos status")
        click.echo("         nomad usage-report condos")
        click.echo("       They are made where the cluster's data is gathered. On a hub that")
        click.echo("       syncs this site, set them up there (the Console's Settings > Condo")
        click.echo("       reports, or nomad usage-report condos init): the hub knows this")
        click.echo("       site by its name in [hub.sites].")
        click.echo()
    elif condo_like:
        click.echo(f"    5. Condo reports ({', '.join(condo_like)} looks like the guest partition of condos):")
        click.echo("         where this site's data is gathered (the hub, or here):")
        click.echo("         nomad usage-report condos init --apply")
        click.echo("         or the Console: Settings > Condo reports")
        click.echo()





def _init_condo_write(config_file, plan, dry_run) -> bool:
    """report.toml beside the nomad.toml init writes; a failure here is
    said and leaves nomad.toml as written."""
    from nomad.condo import wizard as condo_wizard
    path = Path(config_file).parent / "report.toml"
    try:
        condo_wizard.write(path, plan, dry_run, click.echo)
    except Exception as e:         # noqa: BLE001 -- init has written nomad.toml; say, don't stop
        click.echo(click.style(f"  ! report.toml not written ({e}); later: "
                               "nomad usage-report condos init --apply", fg="yellow"))
        return False
    return not dry_run


def _pull_via_backup(user, host, remote_db, local_copy, ssh_key=None, why=None, how=None,
                     refuse_live=False):
    """Copy a site's database to the hub as a consistent snapshot; True when
    ``local_copy`` is a complete new copy, False with it untouched (and the
    reason appended to ``why``). ``how`` gets "live" when the live file had
    to be copied instead, or "no snapshot" when that was refused. See
    nomad.db.pull."""
    from nomad.db.pull import pull
    if refuse_live:
        return pull(user, host, remote_db, local_copy, ssh_key, why=why, how=how, refuse_live=True)
    return pull(user, host, remote_db, local_copy, ssh_key, why=why, how=how)


def _publish_combined(tmp_path, combined_path):
    """A freshly built combined database in place of the published one.

    One the Console may have open is never replaced by renaming a file over
    it: a reader still holding the old file, and the write-ahead log and its
    index (named after the file, so shared by old and new), would mix the
    two ("database disk image is malformed"), and fold the old frames into
    the new file when those readers close. Instead the new build is copied
    into the open database with SQLite's backup, as one write that readers
    see whole or not at all, and the write-ahead log is emptied after. Only
    when there is no published file yet is the build renamed into place."""
    import os
    import sqlite3
    from nomad.db import delta_hub
    tmp_path, combined_path = Path(tmp_path), Path(combined_path)
    if not combined_path.exists():
        for suffix in ("-wal", "-shm"):          # left by some earlier file: not this one's
            stale = Path(f"{combined_path}{suffix}")
            if stale.exists():
                stale.unlink()
        os.replace(str(tmp_path), str(combined_path))
        return
    src = sqlite3.connect(str(tmp_path))
    dst = delta_hub.connect(combined_path)
    try:
        src.backup(dst)
        delta_hub.shrink_wal(dst)
    finally:
        src.close()
        dst.close()
    for p in (tmp_path, Path(f"{tmp_path}-wal"), Path(f"{tmp_path}-shm")):
        try:
            p.unlink()
        except OSError:
            pass


def _load_hub_config(config_file_override=None, config_path=None):
    """Load hub/sync configuration.

    Priority order:
      1. ``config_file_override`` (from --config-file flag) — a file with
         top-level [[sites]], same shape as legacy sync.toml, or a nomad.toml
         with a [hub] section. No fallback if this is given and missing.
      2. The [hub] section of the nomad.toml in use — ``config_path`` (from
         -c), else ~/.config/nomad/nomad.toml, else /etc/nomad/nomad.toml
         (a service account's settings live there).
      3. ``~/.config/nomad/sync.toml`` — deprecated, warns every run.

    Returns a dict with keys:
        sites                   list of {name, host, ssh_user, db_path,
                                         ssh_key?} dicts (ssh_user is the
                                         canonical key — `user` accepted as
                                         legacy alias)
        output_db               Path or None (caller picks default)
        sync_interval_minutes   int or None (informational; cron is wizard's
                                job, not sync's)
        source                  human-readable string for diagnostics

    Returns None if no config can be found. Caller is responsible for
    printing the "create one with ..." help in that case.
    """
    from nomad.config import read_toml

    def _normalize_sites(raw_sites):
        """Accept ssh_user or legacy `user`; emit ssh_user."""
        out = []
        for s in raw_sites or []:
            site = dict(s)
            if 'ssh_user' not in site and 'user' in site:
                site['ssh_user'] = site.pop('user')
            elif 'user' in site and 'ssh_user' in site:
                site.pop('user')
            out.append(site)
        return out

    # 1. Explicit --config-file override
    if config_file_override:
        path = Path(config_file_override).expanduser()
        if not path.exists():
            return None
        data = read_toml(path)
        if isinstance(data.get('hub'), dict) and data['hub'].get('sites'):
            data = data['hub']                    # a nomad.toml
        sites = _normalize_sites(data.get('sites', []))
        if not sites:
            return None
        return {
            'sites': sites,
            'output_db': data.get('output_db'),
            'sync_interval_minutes': data.get('sync_interval_minutes'),
            'alert_after_minutes': data.get('alert_after_minutes'),
            'source': str(path),
        }

    nomad_toml = Path(config_path or resolve_config_path()).expanduser()
    sync_toml = Path.home() / '.config' / 'nomad' / 'sync.toml'

    nomad_has_hub = False
    nomad_hub_data = None
    if nomad_toml.exists():
        try:
            cfg = read_toml(nomad_toml)
            hub = cfg.get('hub')
            if isinstance(hub, dict) and hub.get('sites'):
                nomad_has_hub = True
                nomad_hub_data = hub
        except Exception:
            pass

    sync_toml_exists = sync_toml.exists()

    # 2. nomad.toml [hub] is canonical
    if nomad_has_hub:
        if sync_toml_exists:
            click.echo(click.style(
                "  Warning: both nomad.toml [hub] and sync.toml exist. "
                "Using nomad.toml. Remove sync.toml to silence this.",
                fg="yellow"))
        sites = _normalize_sites(nomad_hub_data.get('sites', []))
        if not sites:
            return None
        return {
            'sites': sites,
            'output_db': nomad_hub_data.get('output_db'),
            'sync_interval_minutes': nomad_hub_data.get(
                'sync_interval_minutes'),
            'alert_after_minutes': nomad_hub_data.get('alert_after_minutes'),
            'source': f"{nomad_toml} [hub]",
        }

    # 3. Legacy sync.toml fallback
    if sync_toml_exists:
        click.echo(click.style(
            "  Deprecation warning: sync.toml is deprecated. Move your "
            "site list under a [hub] section in nomad.toml. See "
            "`nomad sync --help` for the new format.",
            fg="yellow"))
        try:
            data = read_toml(sync_toml)
        except Exception as e:
            click.echo(click.style(
                f"  Failed to parse sync.toml: {e}", fg="red"))
            return None
        sites = _normalize_sites(data.get('sites', []))
        if not sites:
            return None
        return {
            'sites': sites,
            'output_db': data.get('output_db'),
            'sync_interval_minutes': data.get('sync_interval_minutes'),
            'alert_after_minutes': data.get('alert_after_minutes'),
            'source': f"{sync_toml} (deprecated)",
        }

    return None


SYNC_INDEXES = [
        ("node_state", "cluster, timestamp"),
        ("node_state", "timestamp"),
        ("interactive_sessions", "timestamp"),
        ("interactive_summary", "timestamp"),
        ("jobs", "source_site"),
        ("jobs", "user_name"),
        # Each person's latest job (storage views' last_jobs: MAX(submit_time)
        # per user_name), read on every storage page (1.17.1).
        ("jobs", "user_name, submit_time"),
        ("jobs", "state"),
        ("job_summary", "job_id"),
        ("gpu_stats", "timestamp"),
        ("workstation_state", "timestamp"),
        # Per-site reads (nomad.db.scope: WHERE source_site = ? AND
        # timestamp >= ?) for the Insight and Dynamics engines.
        ("node_state", "source_site, timestamp"),
        ("filesystems", "source_site, timestamp"),
        ("queue_state", "source_site, timestamp"),
        ("iostat_device", "source_site, timestamp"),
        ("gpu_stats", "source_site, timestamp"),
        # Is each site still collecting (nomad.collection_health, 1.14.5).
        ("collection_log", "source_site, started_at"),
        ("workstation_state", "source_site, timestamp"),
        ("alerts", "source_site, timestamp"),
        ("jobs", "source_site, end_time"),
        ("jobs", "source_site, submit_time"),
        # One job by its number (1.17.3): the Console's job details, search
        # by job number and Explain read the whole table without it.
        ("jobs", "job_id"),
        # A lab's machines and storage (nomad console roles, the PI
        # view): each machine's and each export's latest record.
        ("workstation_state", "hostname, timestamp"),
        # A person's own sessions on the machines (My Activity, nomad edu
        # me): until 1.14.6 every visit read all of them.
        ("workstation_user_snapshot", "username, timestamp"),
        ("workstation_mount_state", "source, timestamp"),
        ("workstation_mount_state", "hostname, timestamp"),
        # Interactive servers: a site's days and hours, a course's or a
        # lab's people over a term (nomad facts, the usage report).
        ("interactive_sessions", "source_site, timestamp"),
        ("interactive_daily", "source_site, day"),
        ("interactive_daily", "user, day"),
        ("interactive_hourly", "source_site, hour"),
        ("interactive_person_hourly", "source_site, hour"),
        ("interactive_person_hourly", "user, hour"),
        # Who used which environment (a course's kernel) this term.
        ("interactive_env_daily", "source_site, day"),
        ("interactive_env_daily", "environment, day"),
        # Who is in a group, and which groups a person is in: every
        # course, lab and Console sign-in asks (nomad course discover asks
        # of every group).
        ("group_membership", "group_name"),
        ("group_membership", "username"),
        ("oom_kills", "source_site, timestamp"),
        # Compute nodes' local disks: each node's latest reading (1.14),
        # and who has the data (1.14.3).
        ("node_disks", "source_site, node, timestamp"),
        ("node_disk_owner_counts", "source_site, node, path, timestamp"),
        ("node_disk_owners", "source_site, node, path, timestamp"),
        # What each node's memory holds (1.47.1): each node's latest.
        ("node_memory", "source_site, node, timestamp"),
        # Who uses each storage server's space (1.16).
        ("storage_owners", "source_site, server, path, kind, timestamp"),
        ("storage_owners", "name, timestamp"),
        ("storage_paths", "source_site, server, path, timestamp"),
        ("storage_datasets", "source_site, server, path, timestamp"),
        ("storage_reports", "source_site, server, mode, started"),
        ("storage_tops", "source_site, server, path, top, scanned_at"),
        ("storage_folders", "source_site, server, path, top"),
        ("storage_folders", "top_owner"),
        # Copies compared file by file (1.97.0).
        ("storage_copy_checks", "server, path, checked_at"),
]


def _site_configs(sites, cache_dir, ctx) -> dict:
    """Each site's partitions, filesystems and kind, from its nomad.toml (the
    hub's own for a site on the hub), for sync_sites."""
    import subprocess as sp
    from nomad.config import read_toml
    from nomad.db.pull import is_local
    site_configs = {}
    for site in sites:
        name = site.get('name', 'unknown')
        host = site.get('host', 'localhost')
        user = site.get('ssh_user') or site.get('user', '')
        ssh_key = site.get('ssh_key')
        # Derive config path from user's home
        if user == 'root':
            remote_toml = '/root/.config/nomad/nomad.toml'
        else:
            remote_toml = f'/home/{user}/.config/nomad/nomad.toml'
        local_toml = cache_dir / f'{name}.toml'
        try:
            if is_local(host):
                # The hub's own collectors: the settings this run uses (a
                # service account's are in /etc/nomad, not its home).
                local_toml = Path(ctx.obj.get('config_target') or resolve_config_path())
                fetched = local_toml.is_file()
            else:
                toml_cmd = ['scp', '-o', 'ConnectTimeout=5',
                            '-o', 'BatchMode=yes']
                if ssh_key:
                    toml_cmd += ['-i', ssh_key]
                toml_cmd += [f'{user}@{host}:{remote_toml}',
                             str(local_toml)]
                r = sp.run(toml_cmd, capture_output=True,
                           text=True, timeout=15)
                fetched = r.returncode == 0
            if fetched and local_toml.exists():
                cfg = read_toml(local_toml)
                partitions = (cfg.get('collectors', {})
                              .get('slurm', {})
                              .get('partitions', []))
                filesystems = (cfg.get('collectors', {})
                               .get('disk', {})
                               .get('filesystems', []))
                cluster_type = 'hpc'
                for cn, cv in cfg.get('clusters', {}).items():
                    ct = cv.get('type', 'hpc')
                    if ct in ('workstations', 'workstation'):
                        cluster_type = 'workstation'
                    break
                site_configs[name] = {
                    'partitions': ','.join(partitions)
                        if partitions else '',
                    'filesystems': ','.join(filesystems)
                        if filesystems else '',
                    'cluster_type': cluster_type,
                }
        except Exception:
            pass

    return site_configs


@cli.group(invoke_without_command=True)
@click.option('--config-file', '-c', type=click.Path(),
              help='Sync config file (default: read [hub] from nomad.toml, '
                   'falls back to ~/.config/nomad/sync.toml)')
@click.option('--output', '-o', type=click.Path(),
              default=None, help='Output combined database path')
@click.option('--dry-run', is_flag=True, help='Show what would be synced')
@click.option('--full', is_flag=True,
              help='Copy every site whole instead of applying only what changed (in place, '
                   'into the combined database the Console reads; the first sync after an '
                   'upgrade builds it whole once).')
@click.option('--remove-logs', is_flag=True,
              help="Take the change log and its triggers out of every site's database (before "
                   'going back to a nomad older than 1.17, which copies whole databases), then stop.')
@click.pass_context
def sync(ctx, config_file, output, dry_run, full, remove_logs):
    """Sync remote NØMAÐ databases into a combined local database.

    \b
    Pulls nomad.db from each configured remote site via SCP,
    then merges all tables into a single combined database.
    Each site keeps its own database as a fallback.

    \b
    Preferred config location — the [hub] section of the nomad.toml in use
    (-c, else ~/.config/nomad/nomad.toml, else /etc/nomad/nomad.toml):
      [hub]
      output_db = "~/.local/share/nomad/combined.db"
      sync_interval_minutes = 10

      [[hub.sites]]
      name = "cluster-a"
      host = "headnode-a"
      ssh_user = "rcadmin"
      db_path = "~/.local/share/nomad/nomad.db"

      [[hub.sites]]
      name = "workstations"
      host = "labhead1"
      ssh_user = "monitor"
      db_path = "~/.local/share/nomad/nomad.db"

      [[hub.sites]]
      name = "hub"                   # collectors on the hub itself:
      host = "localhost"             # read directly, no ssh
      db_path = "/var/lib/nomad/nomad.db"

    \b
    Legacy fallback — ~/.config/nomad/sync.toml (deprecated, will be
    removed in a future release):
      [[sites]]
      name = "cluster-a"
      host = "headnode-a"
      user = "rcadmin"
      db_path = "~/.local/share/nomad/nomad.db"

    \b
    Examples:
      nomad sync                     Sync all configured sites
      nomad sync --dry-run           Show what would happen
      nomad sync -o /tmp/combined.db Custom output path
      nomad sync status              How each site's last syncs went (reads only)
    """
    if ctx.invoked_subcommand:
        # `nomad sync -c FILE -o DB status`: the subcommand reads the same hub.
        if dry_run or full or remove_logs:
            raise click.UsageError(f"--dry-run, --full and --remove-logs are for a sync, not for "
                                   f"`nomad sync {ctx.invoked_subcommand}`")
        ctx.obj["sync_config_file"], ctx.obj["sync_output"] = config_file, output
        return
    import shutil
    import sqlite3
    import subprocess as sp

    # Resolve config via shared loader (handles nomad.toml [hub] preference,
    # sync.toml fallback with deprecation warning, --config-file override)
    hub_cfg = _load_hub_config(config_file_override=config_file,
                               config_path=ctx.obj.get('config_target'))

    if hub_cfg is None:
        nomad_toml_path = Path(ctx.obj.get('config_target') or resolve_config_path())
        click.echo(click.style(
            "  No hub configuration found.", fg="red"))
        click.echo()
        click.echo(f"  Add a [hub] section to {nomad_toml_path}:")
        click.echo()
        click.echo('    [hub]')
        click.echo('    output_db = "~/.local/share/nomad/combined.db"')
        click.echo('    sync_interval_minutes = 10')
        click.echo()
        click.echo('    [[hub.sites]]')
        click.echo('    name = "cluster-a"')
        click.echo('    host = "headnode-a"')
        click.echo('    ssh_user = "rcadmin"')
        click.echo('    db_path = "~/.local/share/nomad/nomad.db"')
        click.echo()
        click.echo("  Or run `nomad init` to set this up interactively.")
        click.echo()
        return

    sites = hub_cfg['sites']

    if remove_logs:
        from nomad.db import delta_hub
        for site in sites:
            name = site.get('name', 'unknown')
            try:
                n = delta_hub.remove_log(site)
                click.echo(f"  {name}: change log removed ({n} triggers)")
            except delta_hub.DeltaError as e:
                click.echo(click.style(f"  {name}: not removed: {e}", fg="red"))
        click.echo("  The next `nomad sync` copies every site whole (and puts the logs back, "
                   "unless the hub runs a nomad older than 1.17).")
        # A nomad older than 1.17 replaces the combined database by renaming a
        # new file over it, which is safe only with its write-ahead log empty.
        from nomad.config import combined_db_path
        _combined = (Path(output).expanduser() if output
                     else combined_db_path(hub_cfg.get('output_db')))
        if _combined.exists():
            _c = delta_hub.connect(_combined)
            try:
                _empty = delta_hub.shrink_wal(_c, wait_seconds=60)
            finally:
                _c.close()
            if _empty:
                click.echo(f"  {_combined}: its write-ahead log is folded in and empty.")
            else:
                click.echo(click.style(
                    f"  {_combined}: its write-ahead log could not be emptied (something kept "
                    "reading it). Stop the Console before the first sync with an older nomad.",
                    fg="yellow"))
        return

    # Output path
    from nomad.config import combined_db_path, default_data_dir
    default_data = default_data_dir()
    if output:
        combined_path = Path(output).expanduser()
    else:
        # Where the settings say: where `nomad facts`, `nomad course` and
        # the Console read it (it was written to the default regardless).
        combined_path = combined_db_path(hub_cfg.get('output_db'))

    cache_dir = default_data / 'sync_cache'
    cache_dir.mkdir(parents=True, exist_ok=True)

    click.echo()
    click.echo(click.style(
        "  NØMAÐ Sync", fg="cyan", bold=True))
    click.echo(click.style(
        "  ══════════════════════════════════════", fg="cyan"))
    click.echo()
    click.echo(f"  Sites:    {len(sites)}")
    click.echo(f"  Output:   {combined_path}")
    _old_default = default_data / 'combined.db'
    if (not output and combined_path != _old_default and _old_default.exists()
            and not combined_path.exists()):
        # Said on the first sync there: until 1.12.6 output_db was ignored.
        click.echo(click.style(
            f"  Note: writing {combined_path}, as [hub] output_db says. Before "
            f"nomad 1.12.6 sync wrote {_old_default} whatever it said; that copy "
            "is no longer updated (point --db or the Console at the new one).",
            fg="yellow"))
    click.echo()

    if dry_run:
        click.echo(click.style("  Dry run mode", fg="yellow"))
        click.echo()
        for site in sites:
            name = site.get('name', 'unknown')
            host = site.get('host', '?')
            user = site.get('ssh_user') or site.get('user', '?')
            db = site.get('db_path', '?')
            click.echo(f"  Would sync: {name}")
            from nomad.db.pull import is_local
            if is_local(host):
                _src = Path(db).expanduser()
                _src = _src if _src.is_absolute() else default_data / _src
                click.echo(f"    copy {_src} (on this host) -> {cache_dir}/{name}.db")
            else:
                click.echo(f"    scp {user}@{host}:{db} -> {cache_dir}/{name}.db")
        click.echo()
        from nomad.db import delta_hub
        if delta_hub.is_incremental(combined_path):
            if full:
                click.echo(f"  Would copy every site whole into: {combined_path} (in place)")
            else:
                click.echo(f"  Would ask each site for what changed and apply it to: {combined_path}")
                click.echo("  (a site seen for the first time, or whose log started over, is copied whole once)")
        else:
            click.echo(f"  Would merge into: {combined_path}")
        return

    # Only one sync may run at a time. A full sync can take many minutes (7m23s
    # measured on a four-site hub pulling ~12GB of remote databases), so any
    # cron interval shorter than the runtime makes runs overlap. That matters
    # because the merge only aborts when it produces ZERO records — an
    # overlapping run can therefore swap in a PARTIAL combined.db with no error
    # at all, silently dropping whole sites. An exclusive advisory lock makes
    # that impossible, and the kernel releases it if this process dies.
    import fcntl  # POSIX only; imported here so `nomad` itself loads on Windows
    _lock_path = combined_path.with_suffix(combined_path.suffix + ".lock")
    try:
        _lock_fh = open(_lock_path, "w")
        fcntl.flock(_lock_fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        click.echo(click.style(
            "  Another sync is already running — skipping this run.",
            fg="yellow"))
        click.echo()
        return
    except OSError as _lock_err:
        # Never let a lock problem stop a sync that would otherwise work.
        click.echo(click.style(
            f"  Could not take sync lock ({_lock_err}) — continuing anyway.",
            fg="yellow"))
        _lock_fh = None

    from nomad.db import delta_hub
    # What this hub tells each site it reads (1.37.0): its name, when it will
    # be away, and the site's own maintenance window, as declared with
    # `nomad maintenance`.
    from nomad import maintenance as _maint
    _cfg_now = ctx.obj.get('config') or {}
    delta_hub.set_notes(lambda _s: _maint.site_args(_s.get('name', ''), _cfg_now))
    ctx.call_on_close(lambda: delta_hub.set_notes(None))
    try:
        for _w in _maint.listing(_cfg_now, past_days=0):
            if _w["status"] in ("now", "grace"):
                click.echo(f"  In maintenance: {_w['site']} until {_maint.shown(_w['until'])} ({_w['reason']})"
                           + ("" if _w["site"] == _maint.HUB else
                              f"; alerts about it held until {_maint.shown(_w['held_until'])}"))
    except Exception as _e:               # what is declared can't be read: the sync goes on
        click.echo(click.style(f"  Maintenance windows not read ({_e}): no alert is held", fg="yellow"))
    if delta_hub.is_incremental(combined_path):
        # --full too: every site copied whole, but into the database in place
        # (never a new file renamed over one the Console has open).
        return _sync_incremental(ctx, hub_cfg, sites, combined_path, cache_dir, copy_all=full)
    if combined_path.exists():
        click.echo("  The combined database was built by an older nomad: building it once more, "
                   "whole, in the form later syncs update in place.")
        click.echo()
    _hub = delta_hub.hub_id(combined_path)
    # Sites whose copy says truly where in its log it stands (the log was set
    # up just before, and the copy is a snapshot, not the live file), and
    # what the site called that copy.
    trusted, tokens = {}, {}

    # Phase 1: Pull remote databases
    click.echo(click.style(
        "  Phase 1: Pulling remote databases", bold=True))
    click.echo()

    def _fall_back_to_cache(name, local_copy, pulled):
        """Use the previous cached copy when a live pull fails — if it is sound.

        A pull can fail for transient reasons, most commonly ".backup failed:
        database is locked" while that site's own collector is mid-write. Using
        the last cached copy keeps the site present (a little stale) instead of
        dropping it from the combined DB entirely.

        But a cached copy is NOT automatically trustworthy: a failed .backup can
        leave behind a partial file that looks complete by size and is in fact a
        malformed database. Merging one of those corrupts the run — worse than
        losing the site for a cycle — so the copy is integrity-checked first, and
        a corrupt one is deleted rather than left to poison the next attempt.
        """
        if not local_copy.exists():
            return False
        try:
            age_min = (time.time() - local_copy.stat().st_mtime) / 60.0
            size_mb = local_copy.stat().st_size / (1024 * 1024)
        except OSError:
            return False

        try:
            _chk = sqlite3.connect(f"file:{local_copy}?mode=ro", uri=True)
            _sound = _chk.execute("PRAGMA quick_check").fetchone()[0] == "ok"
            _chk.close()
        except Exception:
            _sound = False

        if not _sound:
            click.echo(click.style(
                "pull failed and the cached copy is corrupt — discarding it",
                fg="red"))
            try:
                local_copy.unlink()
            except OSError:
                pass
            return False

        click.echo(click.style(
            f"pull failed — using cached copy "
            f"({size_mb:.1f} MB, {age_min:.0f} min old)", fg="yellow"))
        pulled.append((name, local_copy))
        from_cache.add(name)
        return True

    pulled = []
    # Sites whose data came from a cached copy rather than a live pull. Their
    # data IS present (so the completeness guard is satisfied), but it is
    # ageing — which is exactly what a quiet-source check needs to know.
    from_cache = set()
    # Why a site's live pull failed (for sync_sites.error, the summary and
    # the alert), whether or not its cached copy stood in.
    pull_errors = {}
    for site in sites:
        name = site.get('name', 'unknown')
        host = site.get('host')
        user = site.get('ssh_user') or site.get('user')
        remote_db = site.get('db_path', '~/.local/share/nomad/nomad.db')
        ssh_key = site.get('ssh_key')
        local_copy = cache_dir / f"{name}.db"

        click.echo(f"  {name}: ", nl=False)
        # Use SQLite .backup for atomic snapshot to fix corruption from
        # WAL mid-write during scp. Falls back to direct scp.
        try:
            # The site's change log first, so the copy says where in it it
            # stands and the next sync asks only for what came after.
            _logged = True
            try:
                tokens[name] = delta_hub.init_site(site, hub=_hub).get("token")
            except Exception as _no_log:          # never stops the copy
                _logged = False
                logging.getLogger("nomad.sync").info(
                    f"{name}: no change log there ({_no_log}); copied whole each time")
            _why, _how = [], []
            ok = _pull_via_backup(
                user, host, remote_db, local_copy, ssh_key, why=_why, how=_how)
            trusted[name] = ok and _logged and "live" not in _how
            if not ok:
                pull_errors[name] = _why[-1] if _why else "pull failed (see log)"
            if ok:
                for suffix in ["-wal", "-shm"]:
                    stale = Path(str(local_copy) + suffix)
                    if stale.exists():
                        stale.unlink()
                size_mb = local_copy.stat().st_size / (1024 * 1024)
                click.echo(click.style(
                    f"OK ({size_mb:.1f} MB)", fg="green"))
                pulled.append((name, local_copy))
            else:
                _used_cache = _fall_back_to_cache(name, local_copy, pulled)
                if not _used_cache:
                    click.echo(click.style(
                        "FAILED, no cached copy to fall back on", fg="red"))
                click.echo(f"      why: {pull_errors[name]}")
        except Exception as e:
            pull_errors[name] = f"{type(e).__name__}: {e}"
            _used_cache = _fall_back_to_cache(name, local_copy, pulled)
            if not _used_cache:
                click.echo(click.style(f"ERROR: {e}", fg="red"))

    if not pulled:
        click.echo()
        click.echo(click.style(
            "  No databases pulled. Check SSH connectivity.",
            fg="red"))
        try:
            _sync_alerts(combined_path, pull_errors, cache_dir,
                         after=hub_cfg.get('alert_after_minutes'),
                         blocked="no site could be pulled",
                         config=ctx.obj.get('config') or None)
        except Exception as _alert_err:      # never let an alert stop a sync
            logging.getLogger("nomad.sync").warning(f"sync alert not sent: {_alert_err}")
        return

    click.echo()

    # Phase 1b: Pull site configs (for partition metadata)
    site_configs = _site_configs(sites, cache_dir, ctx)

    # Phase 2: Merge into combined database: every site's copy, whole, into a
    # new database (nomad.db.delta_hub.apply_snapshot), in the form later syncs
    # update in place; each row keeps its site and its rowid there.
    click.echo(click.style(
        "  Phase 2: Merging databases", bold=True))
    click.echo()

    # Build to a temp path so a failed or interrupted sync doesn't destroy
    # the existing combined.db. Swap into place only after successful merge.
    import os as _os
    combined_tmp_path = combined_path.with_suffix(combined_path.suffix + ".tmp")
    for _leftover in (combined_tmp_path, Path(f"{combined_tmp_path}-wal"),
                      Path(f"{combined_tmp_path}-shm")):
        if _leftover.exists():
            _leftover.unlink()
    _init = sqlite3.connect(combined_tmp_path)
    _init.execute("PRAGMA journal_mode=WAL")
    _init.close()
    _names = delta_hub.connect(combined_tmp_path)
    try:
        _sync_usernames(ctx, _names)
    finally:
        _names.close()

    total_records = 0
    # Per-site merge OUTCOMES. A site that was pulled is not necessarily a site
    # whose data made it in: a malformed source makes the merge raise, and
    # reporting len(pulled) as "sites merged" then states the opposite of what
    # happened. Everything downstream — the summary line, sync_sites, and the
    # completeness guard — reads this instead.
    merge_results = {}

    for site_name, db_path in pulled:
        click.echo(f"  Merging {site_name}... ", nl=False)
        # A fresh connection per site, so one site's failure leaves nothing
        # behind for the next (apply_snapshot rolls its own transaction back).
        combined = delta_hub.connect(combined_tmp_path)
        try:
            try:
                _tmp = sqlite3.connect(str(db_path))
                _tmp.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                _tmp.close()
            except Exception:
                pass
            # A cached copy stands in from an earlier run: copied whole again next time.
            _got = delta_hub.apply_snapshot(combined, site_name, db_path,
                                            trust_log=trusted.get(site_name, False)
                                            and site_name not in from_cache,
                                            token=tokens.get(site_name))
            # Where it is, to tell it if it is taken out of [hub] sites later.
            delta_hub.remember_site(combined, next(
                (s for s in sites if s.get('name', 'unknown') == site_name), {"name": site_name}))
            total_records += _got["records"]
            merge_results[site_name] = {
                "merged": 1, "records": _got["records"], "error": None}
            click.echo(click.style(
                f"OK ({_got['records']:,} records)", fg="green"))
        except Exception as e:
            merge_results[site_name] = {
                "merged": 0, "records": 0, "error": str(e)[:200]}
            click.echo(click.style(f"ERROR: {e}", fg="red"))
        finally:
            try:
                combined.close()
            except Exception:
                pass
    # (``datetime`` is imported again further down in this function, which
    # makes it local here: hence the module's own name.)
    import datetime as _dtmod
    _m = None
    try:
        _m = delta_hub.connect(combined_tmp_path)
        delta_hub.set_meta(_m, "format", delta_hub.FORMAT)
        delta_hub.set_meta(_m, "analyzed_at", _dtmod.datetime.now().isoformat())
    except Exception as _meta_err:
        logging.getLogger("nomad.sync").warning(f"sync bookkeeping not written: {_meta_err}")
    finally:
        if _m is not None:
            _m.close()

    # Write sync_sites metadata table (fresh connection, matching the
    # per-site pattern above).
    # Write the table whenever there is anything to record. Gating on
    # site_configs alone means a build where no headnode was reachable
    # writes no metadata at all — losing the record of what happened
    # exactly when it matters most.
    if site_configs or merge_results:
        combined = sqlite3.connect(combined_tmp_path)
        try:
            combined.execute(
                'CREATE TABLE IF NOT EXISTS sync_sites ('
                '  name TEXT PRIMARY KEY,'
                '  partitions TEXT,'
                '  filesystems TEXT,'
                '  cluster_type TEXT,'
                '  synced_at TEXT,'
                '  merged INTEGER,'
                '  records INTEGER,'
                '  error TEXT,'
                '  source TEXT,'
                '  last_success TEXT'
                ')'
            )
            from datetime import datetime
            now = datetime.now().isoformat()

            # Carry last_success forward from the PREVIOUS combined DB. This
            # table is rewritten every build, so without this a site's success
            # history resets the moment it fails once — losing exactly the
            # information needed to notice a source has gone quiet.
            _prior_success = {}
            if combined_path.exists():
                try:
                    _p = sqlite3.connect(
                        f"file:{combined_path}?mode=ro", uri=True)
                    for _n, _ls in _p.execute(
                            'SELECT name, last_success FROM sync_sites'):
                        _prior_success[_n] = _ls
                    _p.close()
                except Exception:
                    pass  # no prior table (first build after upgrade)

            combined.execute('DELETE FROM sync_sites')
            # Every site we ATTEMPTED gets a row. Iterating site_configs alone
            # silently omitted any site whose config could not be fetched —
            # e.g. a cluster whose headnode is down for maintenance — even when
            # that site merged fine from its cached copy. That both hid the
            # site and mis-based the completeness guard on it.
            _all_sites = sorted(set(site_configs) | set(merge_results) | set(pull_errors))
            for sname in _all_sites:
                smeta = site_configs.get(sname) or {}
                _res = merge_results.get(sname, {})
                _merged = int(_res.get("merged", 0))
                combined.execute(
                    'INSERT OR REPLACE INTO sync_sites '
                    '(name, partitions, filesystems, cluster_type, '
                    ' synced_at, merged, records, error, source, '
                    ' last_success) '
                    'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                    (sname, smeta.get('partitions'),
                     smeta.get('filesystems'),
                     smeta.get('cluster_type'), now,
                     _merged,
                     _res.get("records", 0),
                     pull_errors.get(sname) or _res.get("error"),
                     'cache' if sname in from_cache else 'live',
                     # the last LIVE pull: data merged from the cached copy
                     # is only as recent as that copy
                     now if (_merged and sname not in from_cache)
                     else _prior_success.get(sname))
                )
            combined.commit()
        except Exception:
            pass
        finally:
            try:
                combined.close()
            except Exception:
                pass

    # Index the freshly-merged DB before swapping it in. Without these, queries
    # against a combined DB of any size full-scan millions of rows: on a real
    # 7.6GB combined.db (3.2M node_state rows, 4.6M interactive_sessions rows)
    # the Console's dashboard query measured 83s unindexed vs 0.07s indexed,
    # for ~12s of index build. A missing table is not an error — sites differ
    # in which collectors they run — so each index is attempted independently.
    if total_records > 0:
        _INDEXES = SYNC_INDEXES
        click.echo("  Indexing... ", nl=False)
        _built = 0
        try:
            _idx_conn = sqlite3.connect(combined_tmp_path)
            for _table, _cols in _INDEXES:
                _name = "idx_{}_{}".format(
                    _table, _cols.replace(", ", "_").replace(" ", ""))
                try:
                    _idx_conn.execute(
                        f"CREATE INDEX IF NOT EXISTS {_name} "
                        f"ON {_table}({_cols})")
                    _built += 1
                except Exception:
                    pass  # table absent at this site
            try:
                _idx_conn.execute("ANALYZE")
            except Exception:
                pass
            _idx_conn.commit()
            _idx_conn.close()
            click.echo(click.style(f"OK ({_built} indexes)", fg="green"))
        except Exception as _idx_err:
            click.echo(click.style(f"skipped ({_idx_err})", fg="yellow"))

    # Atomic swap: replace the real combined.db with the freshly-built
    # temp DB. If anything earlier failed badly enough to leave total_records
    # at 0, preserve the previous combined.db instead of clobbering it.
    # Completeness guard. A build that merged fewer sites than the existing
    # combined.db contains must not replace it: publishing it would silently
    # drop whole sites from every consumer, and the existing DB — merely a
    # cycle stale — is strictly better than one missing a site outright.
    _prev_merged = 0
    if combined_path.exists():
        try:
            _pc = sqlite3.connect(f"file:{combined_path}?mode=ro", uri=True)
            _prev_merged = _pc.execute(
                'SELECT COUNT(*) FROM sync_sites WHERE merged = 1').fetchone()[0]
            _pc.close()
        except Exception:
            # No sync_sites, or no merged column (a build from before this
            # version). Nothing to compare against, so allow the swap —
            # otherwise the first run after upgrading could never publish.
            _prev_merged = 0

    _now_merged = sum(1 for r in merge_results.values() if r["merged"])

    _blocked = None          # why combined.db was not replaced, if it wasn't
    if _prev_merged and _now_merged < _prev_merged:
        _blocked = (f"merged {_now_merged} site(s), the published one has "
                    f"{_prev_merged}")
        click.echo()
        click.echo(click.style(
            f"  Merged {_now_merged} site(s) but the existing combined.db has "
            f"{_prev_merged} — not replacing it.", fg="yellow", bold=True))
        for _s, _r in merge_results.items():
            if not _r["merged"]:
                click.echo(click.style(
                    f"    {_s} FAILED: {_r['error']}", fg="red"))
        for _s, _why in sorted(pull_errors.items()):
            if _s not in from_cache:
                click.echo(click.style(
                    f"    {_s}: pull failed, no cached copy: {_why}", fg="red"))
        click.echo(click.style(
            "  The current combined.db is left intact; fix the failing "
            "site(s) and re-run.", fg="yellow"))
        try:
            combined_tmp_path.unlink()
        except Exception:
            pass
    elif total_records == 0:
        _blocked = "the merge produced no records"
        click.echo()
        click.echo(click.style(
            "  Sync produced 0 records — not replacing existing combined.db",
            fg="yellow"))
        try:
            combined_tmp_path.unlink()
        except Exception:
            pass
    else:
        # The sites' copies are not kept: later syncs ask only for changes
        # (and the room they take is wanted while the new build goes in).
        for _name, _copy in pulled:
            for _p in (Path(_copy), Path(f"{_copy}-wal"), Path(f"{_copy}-shm")):
                try:
                    _p.unlink()
                except OSError:
                    pass
        try:
            _publish_combined(combined_tmp_path, combined_path)
        except Exception as swap_err:
            _blocked = f"replacing it failed: {swap_err}"
            click.echo()
            click.echo(click.style(
                f"  Putting the new build in place failed: {swap_err}",
                fg="red"))
            click.echo(click.style(
                f"  The new build remains at: {combined_tmp_path}",
                fg="yellow"))

    # Summary
    click.echo()
    click.echo(click.style(
        "  ══════════════════════════════════════", fg="cyan"))
    _ok = [s for s, r in merge_results.items() if r["merged"]]
    _bad = [(s, r["error"]) for s, r in merge_results.items() if not r["merged"]]
    # A site whose pull failed is either missing (no cached copy) or merged
    # from its cached copy, and so as old as that copy: say so either way.
    _missing = [(s, w) for s, w in sorted(pull_errors.items()) if s not in from_cache]
    _cached = [(s, w) for s, w in sorted(pull_errors.items()) if s in from_cache]
    if _bad or _missing or _cached:
        click.echo(click.style(
            f"  Done: {len(_ok)} of {len(sites)} site(s) merged"
            + (f", {len(_cached)} from a cached copy" if _cached else ""),
            fg="yellow", bold=True))
        for _s, _err in _bad:
            click.echo(click.style(f"    {_s} FAILED: {_err}", fg="red"))
        for _s, _why in _missing:
            click.echo(click.style(f"    {_s}: not pulled: {_why}", fg="red"))
        for _s, _why in _cached:
            click.echo(click.style(
                f"    {_s}: from its cached copy (live pull failed: {_why})", fg="yellow"))
    else:
        click.echo(click.style(
            f"  Done: {len(_ok)} site(s) merged", fg="green", bold=True))
    click.echo()
    size_mb = combined_path.stat().st_size / (1024 * 1024)
    click.echo(f"  Combined DB: {combined_path} ({size_mb:.1f} MB)")
    click.echo(f"  Total records: {total_records:,}")
    click.echo()
    click.echo("  View with:")
    click.echo(f"    nomad status --db {combined_path}")
    click.echo(f"    nomad dashboard --db {combined_path}")
    click.echo()
    _failing = dict(pull_errors)
    for _s, _err in _bad:
        _failing.setdefault(_s, f"merge failed: {_err}")
    try:
        _sync_alerts(combined_path, _failing, cache_dir,
                     after=hub_cfg.get('alert_after_minutes'), blocked=_blocked,
                     config=ctx.obj.get('config') or None)
    except Exception as _alert_err:          # never let an alert stop a sync
        logging.getLogger("nomad.sync").warning(f"sync alert not sent: {_alert_err}")
    # Sites that sync but have stopped collecting, collectors, GPU nodes
    # (1.14.5); not on a combined database this run did not replace.
    if not _blocked:
        try:
            from nomad.collection_health import collection_alerts
            _cfg = dict(ctx.obj.get('config') or {})
            if _cfg and hub_cfg.get('alert_after_minutes') is not None:
                _cfg['hub'] = {**(_cfg.get('hub') or {}),
                               'alert_after_minutes': hub_cfg['alert_after_minutes']}
            collection_alerts(combined_path, cache_dir, failing=_failing, config=_cfg or None)
        except Exception as _alert_err:      # never let an alert stop a sync
            logging.getLogger("nomad.sync").warning(f"collection alert not sent: {_alert_err}")
        # Node alerts for the sites that leave them to the hub (1.17.3).
        try:
            from nomad.alerts.hub_nodes import hub_node_alerts
            hub_node_alerts(combined_path, cache_dir, config=ctx.obj.get('config') or None,
                            failing=_failing, hub_sites=hub_cfg.get('sites'))
        except Exception as _alert_err:      # never let an alert stop a sync
            logging.getLogger("nomad.sync").warning(f"node alert not sent: {_alert_err}")
        # Power alerts for the same sites (1.25.8).
        try:
            from nomad.alerts.hub_power import hub_power_alerts
            hub_power_alerts(combined_path, cache_dir, config=ctx.obj.get('config') or None,
                             failing=_failing, hub_sites=hub_cfg.get('sites'))
        except Exception as _alert_err:      # never let an alert stop a sync
            logging.getLogger("nomad.sync").warning(f"power alert not sent: {_alert_err}")
        # CPU clock alerts for the same sites (1.27.0).
        try:
            from nomad.alerts.hub_clock import hub_clock_alerts
            hub_clock_alerts(combined_path, cache_dir, config=ctx.obj.get('config') or None,
                             failing=_failing, hub_sites=hub_cfg.get('sites'))
        except Exception as _alert_err:      # never let an alert stop a sync
            logging.getLogger("nomad.sync").warning(f"clock alert not sent: {_alert_err}")
        # Telling people their job was preempted (1.28.0; [submit.preemption] notices).
        try:
            from nomad.alerts.hub_preemptions import hub_preemption_notices
            hub_preemption_notices(combined_path, cache_dir, config=ctx.obj.get('config') or None,
                                   config_target=ctx.obj.get('config_target'))
        except Exception as _alert_err:      # never let a notice stop a sync
            logging.getLogger("nomad.sync").warning(f"preemption notice not sent: {_alert_err}")


# Asking a site for its changes failing this many times in a row: it is copied
# whole instead (an exporter that stopped working there would otherwise leave
# the hub's copy of it frozen, however many syncs ran).
FAILURES_BEFORE_COPY = 3


@sync.command('timer')
@click.option('--unit', default='nomad-sync.timer', show_default=True, help="The hub's sync timer.")
@click.option('--apply', is_flag=True, help='Write it, reload systemd and restart the timer (as root).')
@click.pass_context
def sync_timer_cmd(ctx, unit, apply):
    """Set the hub's sync timer to [hub] sync_interval_minutes (1.40.0): every
    that many minutes, two minutes after the five-minute marks the sites read
    themselves on. Without --apply, says what it would be."""
    import re

    from nomad.sync_timer import apply as apply_timer
    from nomad.sync_timer import plan
    if not re.fullmatch(r"[A-Za-z0-9@_.-]+\.timer", unit):
        raise click.UsageError(f"--unit {unit!r}: a timer's name (nomad-sync.timer)")
    source = str(Path(ctx.obj.get('config_target') or resolve_config_path()).expanduser())
    p = plan(ctx.obj.get('config') or {}, source, unit)
    if p["problem"]:
        raise click.ClickException(p["problem"])
    if p["same"]:
        click.echo(f"{unit} reads the sites every {p['every']} minutes already ({p['when']}): nothing to change.")
        return
    if not apply:
        click.echo(f"Would write {p['path']}:")
        click.echo("".join(f"  {ln}\n" for ln in p["text"].splitlines()), nl=False)
        click.echo(f"so {unit} runs every {p['every']} minutes ({p['when']}). Run again with --apply (as root).")
        return
    try:
        now = apply_timer(p, unit)
    except (OSError, RuntimeError) as e:
        raise click.ClickException(str(e)) from None
    click.echo(f"{unit}: every {p['every']} minutes ({now or p['when']}).")


@sync.command('status')
@click.option('--db', type=click.Path(dir_okay=False),
              help="The combined database (default: the hub's, from [hub] output_db).")
@click.pass_context
def sync_status(ctx, db):
    """How each site's last syncs went: when its data was last brought up to
    date, how (only what changed, or copied whole), how many rows, and why
    the last one failed. Reads only; on the hub."""
    import sqlite3
    from nomad.actions.remote import hub_settings
    from nomad.config import combined_db_path
    from nomad.db import delta_hub
    config_file, output = ctx.obj.get("sync_config_file"), ctx.obj.get("sync_output")
    if config_file:
        cfg = _load_hub_config(config_file, ctx.obj.get('config_target'))
        if not cfg:
            raise click.ClickException(f"no hub settings in {config_file}")
        hub = {"sites": [s for s in cfg["sites"] if s.get("name")],
               "combined_db": combined_db_path(cfg.get("output_db"))}
    else:
        hub = hub_settings(ctx.obj.get('config_target'))
    db = db or output
    path = Path(db).expanduser() if db else hub["combined_db"]
    if not path.exists():
        raise click.ClickException(f"no combined database at {path}" + (
            "" if db or hub["sites"] else ": this host is no hub (no [hub] sites in nomad.toml)"))
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=30)
        conn.execute("PRAGMA busy_timeout = 30000")
        cols = {r[1] for r in conn.execute("PRAGMA table_info(sync_sites)")}
    except sqlite3.Error as e:
        raise click.ClickException(f"{path}: {e}") from None
    try:
        rows = {}
        if "name" in cols:
            want = ("synced_at", "merged", "records", "error", "source", "last_success")
            sel = ", ".join(c if c in cols else "NULL" for c in want)
            rows = {r[0]: dict(zip(want, r[1:])) for r in conn.execute(f"SELECT name, {sel} FROM sync_sites")}
        state = {}
        try:
            for site, mode, failures, updated in conn.execute(
                    f"SELECT site, mode, failures, updated_at FROM {delta_hub.STATE}"):
                state[site] = {"mode": mode, "failures": failures or 0, "updated_at": updated}
        except sqlite3.Error:
            pass                            # a combined database rebuilt whole (before 1.17)
        synced = delta_hub.get_meta(conn, "synced_at")
    finally:
        conn.close()
    cfg = ctx.obj.get('config') or {}
    try:
        after = float(((cfg.get("hub") or {}) if isinstance(cfg.get("hub"), dict) else {})
                      .get("alert_after_minutes", 120))
    except (TypeError, ValueError):
        after = 120.0

    def at(t):
        return str(t)[:16].replace("T", " ") if t else "never"

    def mb(p):
        try:
            return f"{p.stat().st_size / 1e6:,.0f} MB"
        except OSError:
            return "-"
    wal = Path(str(path) + "-wal")
    click.echo(f"{path}: {mb(path)}" + (f", write-ahead log {mb(wal)}" if wal.exists() else "")
               + (f"; updated in place, last sync {at(synced)}" if synced or state else
                  "; rebuilt whole at each sync (before 1.17)"))
    named = [s["name"] for s in hub["sites"]]
    how = {"delta": "only what changed", "copy": "copied whole", "whole": "sent whole by its exporter",
           "live": "copied whole", "cache": "from the hub's cached copy", "kept": "kept what the hub had"}
    now = datetime.now()
    late = 0
    for name in named + sorted(n for n in set(rows) | set(state) if n not in named):
        r, st = rows.get(name, {}), state.get(name, {})
        if not r and not st:
            click.echo(f"  {name}: never synced")
            late += 1
            continue
        line = f"  {name}: brought up to date {at(r.get('synced_at'))}"
        if r.get("source"):
            line += f" ({how.get(r['source'], r['source'])}"
            line += f", {r['records']:,} rows)" if r.get("records") else ")"
        if r.get("last_success") and r.get("last_success") != r.get("synced_at"):
            line += f"; last live pull {at(r['last_success'])}"
        try:
            ok = datetime.fromisoformat(str(r.get("last_success") or r.get("synced_at")))
            if (now - ok).total_seconds() / 60 >= after:
                line += f"; late (over {after:.0f} minutes)"
                late += 1
        except ValueError:
            pass
        if name not in named:
            line += "; no longer in [hub] sites (its rows go at the next sync)"
        click.echo(line)
        if st.get("mode"):
            nxt = "only what changed" if st["mode"] == "delta" else "a whole copy"
            click.echo(f"    next sync asks for {nxt}" + (f"; {st['failures']} failed in a row"
                                                          if st.get("failures") else ""))
        if r.get("error"):
            click.echo(f"    last error: {str(r['error'])[:300]}")
    click.echo(f"{len(named)} site(s) in [hub]" + (f", {late} late or never synced" if late else ", all up to date"))


def _sync_usernames(ctx, conn) -> dict:
    """[usernames] for this sync (1.70.0): told to the hub's database (whole
    copies file each site's usernames under people's names), and its
    problems shown. {site: {username there: person}}."""
    from nomad import people
    from nomad.db import delta_hub
    config = ctx.obj.get('config') if isinstance(ctx.obj.get('config'), dict) else {}
    _found, problems = people.parse(config)
    for problem in problems:
        click.echo(click.style(f"  {problem}", fg="yellow"))
    for site in people.unknown_sites(config):
        click.echo(click.style(f"  [usernames] names {site}, which isn't one of [[hub.sites]]: "
                               "nothing is renamed there", fg="yellow"))
    wanted = people.by_site(config)
    delta_hub.want_usernames(conn, wanted)
    return wanted


def _sync_copy_site(conn, site, cache_dir, hub=None) -> dict:
    """One site copied whole into the combined database in place (the first
    time, when its log started over, or when its changes can't be had): its
    log set up first, so the copy says where in it it stands. The copy's
    place is taken only when that worked and the copy is a snapshot (not the
    live file); otherwise the site is copied whole again next time
    (``why_whole`` says why). The copy is removed once applied."""
    import os
    from nomad.db import delta_hub, delta_site
    name = site.get('name', 'unknown')
    hub = hub or delta_site.DEFAULT_HUB
    why_whole, token = None, None
    try:
        token = delta_hub.init_site(site, hub=hub).get("token")
    except Exception as e:                    # never stops the copy
        why_whole = f"its change log can't be set up there ({e})"
        logging.getLogger("nomad.sync").info(f"{name}: no change log there ({e}); copied whole each time")
    # This run's own (another hub on this host may be copying the same site).
    local_copy = cache_dir / f"{name}.{os.getpid()}.copy.db"
    why, how = [], []
    # A whole export that failed lately is not tried again for a day (it can
    # run for an hour, holding up the other sites): the live file instead.
    whole_failed = delta_hub.get_meta(conn, f"whole_failed:{name}")
    try:
        whole_ok = whole_failed is None or (
            datetime.now() - datetime.fromisoformat(whole_failed) > timedelta(days=1))
    except ValueError:
        whole_ok = True
    path = site.get('db_path', '~/.local/share/nomad/nomad.db')
    user = site.get('ssh_user') or site.get('user')
    ok = _pull_via_backup(user, site.get('host'), path, local_copy, site.get('ssh_key'), why=why,
                          how=how, refuse_live=why_whole is None and whole_ok)
    if not ok and "no snapshot" in how:
        # No snapshot can be taken there (no sqlite3 command, and a python3
        # older than 3.7): its exporter sends every table whole instead, as
        # of a place in its log, so from then on only changes come.
        try:
            with delta_hub.fetch_whole(site, hub=hub, spool_dir=cache_dir) as answer:
                got = delta_hub.apply_delta(conn, name, answer.records(), whole=True)
            state = delta_hub.get_state(conn, name) or {}
            return {"records": got["rows"], "epoch": state.get("epoch"), "seq": got["to"],
                    "why_whole": None, "via": "its exporter (no snapshot can be taken there)"}
        except delta_hub.DeltaError as e:
            logging.getLogger("nomad.sync").warning(
                f"{name}: its exporter could not send it whole ({e}); copying its live file")
            delta_hub.set_meta(conn, f"whole_failed:{name}", datetime.now().isoformat())
            why_whole = f"its exporter could not send it whole ({e})"
            why, how = [], []
            ok = _pull_via_backup(user, site.get('host'), path, local_copy, site.get('ssh_key'),
                                  why=why, how=how)
    if not ok:
        raise delta_hub.DeltaError(why[-1] if why else "the copy failed")
    if "live" in how and why_whole is None:
        why_whole = ("it has no sqlite3 command, nor a python3 that can take a snapshot, so its "
                     "live file is copied (install sqlite there)")
    try:
        for suffix in ("-wal", "-shm"):
            stale = Path(f"{local_copy}{suffix}")
            if stale.exists():
                stale.unlink()
        got = delta_hub.apply_snapshot(conn, name, local_copy, trust_log=why_whole is None,
                                       token=token)
        got["why_whole"] = why_whole or ("its copy has no change log (a nomad older than 1.17 "
                                         "copied it)" if not got["epoch"] else None)
        return got
    finally:
        for p in (local_copy, Path(f"{local_copy}-wal"), Path(f"{local_copy}-shm")):
            try:
                p.unlink()
            except OSError:
                pass


def _sync_incremental(ctx, hub_cfg, sites, combined_path, cache_dir, copy_all=False):
    """`nomad sync` on a combined database this version updates in place: each
    site's changes since the last sync (nomad.db.delta_hub), in one
    transaction per site; a site that fails keeps what the hub had of it, and
    is asked again next time. A site seen for the first time, or whose log
    started over, is copied whole once; one whose changes can't be had (no
    python3 there, or asking keeps failing) is copied whole until they can.
    ``copy_all`` (--full): every site copied whole, in place."""
    import os
    import sqlite3
    from nomad.db import delta_hub, delta_site
    log = logging.getLogger("nomad.sync")
    click.echo(click.style("  Every site copied whole, in place" if copy_all
                           else "  Changes since the last sync", bold=True))
    click.echo()
    hub = delta_hub.hub_id(combined_path)
    delta_hub.remove_old_spools(cache_dir)
    results, pull_errors, total = {}, {}, 0
    conn = delta_hub.connect(combined_path)
    try:
        delta_hub.ensure_bookkeeping(conn)
        _sync_usernames(ctx, conn)
        configured = {s.get('name', 'unknown') for s in sites}
        for (gone,) in conn.execute(f"SELECT site FROM {delta_hub.STATE}").fetchall():
            if gone in configured:
                continue
            told = ""
            where = delta_hub.stored_site(conn, gone)
            if where:
                try:
                    n = delta_hub.forget_at_site(where, hub)
                    told = ("; its change log taken out there" if n
                            else "; told it this hub no longer reads it")
                except Exception as e:
                    told = (f"; it could not be told ({e}): its own nomad takes its change log out "
                            f"after {delta_site.EXPIRE_DAYS} days unread")
            n = delta_hub.forget_site(conn, gone)
            click.echo(click.style(f"  {gone}: no longer in [hub] sites; its {n:,} rows removed{told}",
                                   fg="yellow"))
        for site in sites:
            name = site.get('name', 'unknown')
            click.echo(f"  {name}: ", nl=False)
            state = delta_hub.get_state(conn, name)
            try:
                got, why_copy = None, None
                if copy_all:
                    why_copy = None
                elif state and delta_hub.usernames_changed(conn, name):
                    # Its rows here are filed under another [usernames] than now.
                    why_copy = "its usernames in [usernames] changed"
                elif state and state.get("mode") == "delta" and state.get("epoch"):
                    try:
                        with delta_hub.fetch_delta(site, state, hub=hub, spool_dir=cache_dir) as answer:
                            got = delta_hub.apply_delta(conn, name, answer.records())
                            size = answer.size
                    except delta_hub.DeltaError as e:
                        n = delta_hub.note_failure(conn, name)
                        if not (e.cant_run or n >= FAILURES_BEFORE_COPY):
                            raise
                        why_copy = (f"its exporter can't run there: {e}" if e.cant_run else
                                    f"asking for its changes failed {n} times in a row: {e}")
                        got = None
                    if got is not None and "need_copy" in got:
                        why_copy, got = got["need_copy"], None
                    elif got is not None:
                        n = got["rows"] + got["deleted"]
                        total += n
                        note = f"; sent whole: {', '.join(got['reset'])}" if got["reset"] else ""
                        click.echo(click.style(
                            f"OK ({got['rows']:,} rows, {got['deleted']:,} removed, "
                            f"{size / 1024:,.0f} KB{note})", fg="green"))
                        results[name] = {"merged": 1, "records": n, "error": None, "source": "delta"}
                if got is None:
                    if why_copy:
                        click.echo(click.style(f"copying it whole ({why_copy})... ", fg="yellow"), nl=False)
                    got = _sync_copy_site(conn, site, cache_dir, hub=hub)
                    total += got["records"]
                    how = ((f"copied whole, by {got['via']}" if got.get("via") else "copied whole")
                           + "; from now on only its changes" if got["epoch"] else
                           f"copied whole, and again at each sync while {got['why_whole']}")
                    click.echo(click.style(f"OK ({got['records']:,} records, {how})",
                                           fg="green" if got["epoch"] else "yellow"))
                    results[name] = {"merged": 1, "records": got["records"], "error": None,
                                     "source": "copy"}
                delta_hub.remember_site(conn, site)
                # The copy the full rebuild kept as a fallback: not needed now.
                old = cache_dir / f"{name}.db"
                if old.exists():
                    try:
                        old.unlink()
                    except OSError:
                        pass
            except Exception as e:
                why = str(e) or type(e).__name__
                pull_errors[name] = why
                results[name] = {"merged": 0, "records": 0, "error": why[:200], "source": None}
                click.echo(click.style(f"FAILED, the hub keeps what it had: {why}", fg="red"))

        site_configs = _site_configs(sites, cache_dir, ctx)
        now = datetime.now().isoformat()
        conn.execute(
            'CREATE TABLE IF NOT EXISTS sync_sites (name TEXT PRIMARY KEY, partitions TEXT, '
            'filesystems TEXT, cluster_type TEXT, synced_at TEXT, merged INTEGER, records INTEGER, '
            'error TEXT, source TEXT, last_success TEXT)')
        prior = {r[0]: r[1:] for r in conn.execute(
            'SELECT name, last_success, synced_at, partitions, filesystems, cluster_type '
            'FROM sync_sites').fetchall()}
        conn.execute("BEGIN IMMEDIATE")
        for sname in sorted(set(results) | set(site_configs)):
            res = results.get(sname, {})
            meta = site_configs.get(sname)
            last_ok, synced, *pm = prior.get(sname, (None, None, None, None, None))
            merged = int(res.get("merged", 0))
            conn.execute(
                'INSERT OR REPLACE INTO sync_sites (name, partitions, filesystems, cluster_type, '
                'synced_at, merged, records, error, source, last_success) '
                'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                (sname, meta['partitions'] if meta else pm[0], meta['filesystems'] if meta else pm[1],
                 meta['cluster_type'] if meta else pm[2],
                 # when its data was last brought up to date: a site that
                 # failed keeps its time (what the hub's own alert reads)
                 now if merged else synced, merged, res.get("records", 0),
                 res.get("error"), res.get("source") or "kept",
                 now if merged else last_ok))
        conn.execute("COMMIT")

        for table, cols in SYNC_INDEXES:
            name = "idx_{}_{}".format(table, cols.replace(", ", "_").replace(" ", ""))
            try:
                conn.execute(f"CREATE INDEX IF NOT EXISTS {name} ON {table}({cols})")
            except sqlite3.Error:
                pass            # table absent at every site
        last = delta_hub.get_meta(conn, "analyzed_at")
        try:
            stale = last is None or datetime.now() - datetime.fromisoformat(last) > timedelta(days=1)
        except ValueError:
            stale = True
        if stale:
            try:
                conn.execute("ANALYZE")
                delta_hub.set_meta(conn, "analyzed_at", now)
            except sqlite3.Error as e:
                log.warning(f"ANALYZE skipped: {e}")
        delta_hub.set_meta(conn, "synced_at", now)
        # Folded in and cut back (a whole copy leaves it a site's size).
        delta_hub.shrink_wal(conn)
    finally:
        conn.close()
    ok = [s for s, r in results.items() if r["merged"]]
    # Whatever caches on the file's time (the Console, nomad edu) sees it changed.
    if ok:
        try:
            os.utime(combined_path)
        except OSError:
            pass

    bad = [(s, r["error"]) for s, r in results.items() if not r["merged"]]
    click.echo()
    click.echo(click.style("  ══════════════════════════════════════", fg="cyan"))
    if bad:
        click.echo(click.style(f"  Done: {len(ok)} of {len(sites)} site(s) updated", fg="yellow", bold=True))
        for s, err in bad:
            click.echo(click.style(f"    {s}: not updated: {err}", fg="red"))
    else:
        click.echo(click.style(f"  Done: {len(ok)} site(s) updated", fg="green", bold=True))
    click.echo()
    size_mb = combined_path.stat().st_size / (1024 * 1024)
    click.echo(f"  Combined DB: {combined_path} ({size_mb:.1f} MB)")
    click.echo(f"  Rows applied: {total:,}")
    click.echo()
    blocked = None if ok else "no site could be synced"
    try:
        _sync_alerts(combined_path, dict(pull_errors), cache_dir,
                     after=hub_cfg.get('alert_after_minutes'), blocked=blocked,
                     config=ctx.obj.get('config') or None)
    except Exception as e:                   # never let an alert stop a sync
        log.warning(f"sync alert not sent: {e}")
    if ok:
        try:
            from nomad.collection_health import collection_alerts
            cfg = dict(ctx.obj.get('config') or {})
            if cfg and hub_cfg.get('alert_after_minutes') is not None:
                cfg['hub'] = {**(cfg.get('hub') or {}), 'alert_after_minutes': hub_cfg['alert_after_minutes']}
            collection_alerts(combined_path, cache_dir, failing=dict(pull_errors), config=cfg or None)
        except Exception as e:               # never let an alert stop a sync
            log.warning(f"collection alert not sent: {e}")
        # Node alerts for the sites that leave them to the hub (1.17.3).
        try:
            from nomad.alerts.hub_nodes import hub_node_alerts
            hub_node_alerts(combined_path, cache_dir, config=ctx.obj.get('config') or None,
                            failing=dict(pull_errors), hub_sites=hub_cfg.get('sites'))
        except Exception as e:               # never let an alert stop a sync
            log.warning(f"node alert not sent: {e}")
        # Power alerts for the same sites (1.25.8).
        try:
            from nomad.alerts.hub_power import hub_power_alerts
            hub_power_alerts(combined_path, cache_dir, config=ctx.obj.get('config') or None,
                             failing=dict(pull_errors), hub_sites=hub_cfg.get('sites'))
        except Exception as e:               # never let an alert stop a sync
            log.warning(f"power alert not sent: {e}")
        # CPU clock alerts for the same sites (1.27.0).
        try:
            from nomad.alerts.hub_clock import hub_clock_alerts
            hub_clock_alerts(combined_path, cache_dir, config=ctx.obj.get('config') or None,
                             failing=dict(pull_errors), hub_sites=hub_cfg.get('sites'))
        except Exception as e:               # never let an alert stop a sync
            log.warning(f"clock alert not sent: {e}")
        # Telling people their job was preempted (1.28.0; [submit.preemption] notices).
        try:
            from nomad.alerts.hub_preemptions import hub_preemption_notices
            hub_preemption_notices(combined_path, cache_dir, config=ctx.obj.get('config') or None,
                                   config_target=ctx.obj.get('config_target'))
        except Exception as e:               # never let a notice stop a sync
            log.warning(f"preemption notice not sent: {e}")


def _sync_alerts(combined_path, failing, cache_dir=None, after=None, blocked=None,
                 now=None, config=None):
    """Raise an alert for each site that has not synced for a while, and for
    the hub when its combined database has not been replaced for as long.

    A site that kept failing used to leave every page showing old data with
    nothing said anywhere but the hub's sync log. Now, once a site's last
    live pull is ``alert_after_minutes`` old (in the hub's settings, [hub]
    in nomad.toml or the sync file; 120 by default): a warning, critical
    after a day, with the reason. So is the hub's own combined.db when it has
    not been replaced for that long (a merge that keeps failing, or the
    completeness guard holding back a build that left a site out).

    Each is sent once, again when it becomes critical, then every
    ``[alerts] reminder_hours`` (24) while it lasts; a site that syncs again
    is forgotten, so its next failure is news. That is kept in a small file
    beside the hub's cached copies, so it holds whether or not the hub's
    nomad.toml names a database for alert_state. Returns what was sent.
    """
    import socket
    if config is None:
        from nomad.config import load_config
        config = load_config() or {}
    hub = config.get("hub") if isinstance(config.get("hub"), dict) else {}
    try:
        after = float(after if after is not None else hub.get("alert_after_minutes", 120))
    except (TypeError, ValueError):
        after = 120.0
    now = now or datetime.now()
    combined_path = Path(combined_path)

    last = {}
    try:
        conn = sqlite3.connect(f"file:{combined_path}?mode=ro", uri=True)
        last = dict(conn.execute("SELECT name, last_success FROM sync_sites").fetchall())
        conn.close()
    except Exception:
        pass

    def parse(when):
        try:
            return datetime.fromisoformat(str(when)) if when else None
        except ValueError:
            return None

    def age_text(minutes):
        hours = minutes / 60
        return f"{hours:.0f} h" if hours < 48 else f"{hours / 24:.0f} days"

    def minutes_since(when):
        # By the clock, not the calendar: local times an hour apart across a
        # change of daylight saving time are that hour apart (1.25.3).
        return (now.timestamp() - when.timestamp()) / 60 if when else None

    due = []      # (key, subject, severity, message, details, the site it is about)
    for name, why in sorted(failing.items()):
        # The last live pull: what the combined DB says, or the cached copy's
        # own time (a complete copy is the only thing that replaces it).
        times = [t for t in (parse(last.get(name)),) if t]
        if cache_dir is not None:
            try:
                times.append(datetime.fromtimestamp(
                    (Path(cache_dir) / f"{name}.db").stat().st_mtime))
            except OSError:
                pass
        since = max(times) if times else None
        minutes = minutes_since(since)
        if minutes is not None and minutes < after:
            continue
        if minutes is None:
            severity, age = "warning", "never synced"
        else:
            severity = "critical" if minutes >= 24 * 60 else "warning"
            age = f"not synced for {age_text(minutes)}"
        due.append((f"site:{name}", name, severity,
                    f"Site {name}: {age}; the hub shows its data as of its last pull. "
                    f"Why: {why}",
                    {"metric": "pull", "site": name,
                     "last_success": since.isoformat() if since else None, "reason": why}, name))
    if blocked:
        # When the published build was made: its own record of it (the file's
        # time could be moved by anything else writing to it).
        built = None
        try:
            conn = sqlite3.connect(f"file:{combined_path}?mode=ro", uri=True)
            built = parse(conn.execute("SELECT MAX(synced_at) FROM sync_sites").fetchone()[0])
            conn.close()
        except Exception:
            pass
        if built is None:
            try:
                built = datetime.fromtimestamp(combined_path.stat().st_mtime)
            except OSError:
                built = None
        minutes = minutes_since(built)
        if minutes is not None and minutes >= after:
            due.append(("hub:combined", "combined.db",
                        "critical" if minutes >= 24 * 60 else "warning",
                        f"The hub's combined database has not been replaced for "
                        f"{age_text(minutes)}: every page shows data from then. "
                        f"Why: {blocked}",
                        {"metric": "combined", "reason": blocked}, None))

    stamp = (Path(cache_dir) if cache_dir is not None else combined_path.parent) / "sync_alerts.json"
    from nomad.alerts.once import send_once
    host = socket.gethostname().split(".")[0]
    # cluster: the site it is about, so one in a declared maintenance window
    # is held (nomad.alerts.once, 1.37.0).
    items = [{"key": key, "host": host, "subject": subject, "severity": severity,
              "message": message, "details": details, **({"cluster": about} if about else {})}
             for key, subject, severity, message, details, about in due]
    return [{"site": i["subject"], "severity": i["severity"], "message": i["message"]}
            for i in send_once(items, stamp, "sync", config, now)]


@cli.command()
@click.option('--jobs', '-n', type=click.IntRange(1, 100_000), default=None,
              help='About how many jobs (default: as many as its people send; 1000 with --dashboard or --no-launch)')
@click.option('--days', '-d', type=click.IntRange(1, 365), default=None,
              help='Days of history (default 30; 7 with --dashboard or --no-launch)')
@click.option('--seed', '-s', type=int, default=None, help='Random seed for reproducibility')
@click.option('--port', '-p', type=int, default=None,
              help="The Console's port (default: the first free from 8800); the dashboard's with "
                   "--dashboard (default 5000)")
@click.option('--dir', 'demo_dir', type=click.Path(file_okay=False), default=None,
              help="Where the Console's demo is made (default ~/nomad-demo)")
@click.option('--as-is', is_flag=True, help="Start the Console on the demo already in --dir, without making it again")
@click.option('--dashboard', is_flag=True, help='The older dashboard on the demo database, instead of the Console')
@click.option('--no-launch', is_flag=True,
              help='Only the demo database (~/nomad_demo.db), for nomad commands with --db')
@click.option('--console', 'console_dir', type=click.Path(file_okay=False), default=None,
              help='Only make the Console\'s demo in this folder (the data with a cast: a student, a '
                   'research assistant, a PI, an instructor, an operator, an admin, and their nomad.toml)')
def demo(jobs, days, seed, port, demo_dir, as_is, dashboard, no_launch, console_dir):
    """Try NØMAÐ on made-up data: the Console, with people to sign in as.

    `nomad demo` makes the demo (~/nomad-demo) and starts the Console on it,
    on this machine; its sign-in page offers each of the demo's people, with
    no password. Ctrl-C stops it.

    Examples:
        nomad demo                  # the Console, on a new demo
        nomad demo --as-is          # the Console, on the demo made before
        nomad demo --no-launch      # only ~/nomad_demo.db, for nomad commands with --db
        nomad demo --dashboard      # the older dashboard instead
        nomad demo --seed 42        # the same made-up data each time
    """
    plain = dashboard or no_launch
    if console_dir is None and plain:
        jobs, days = jobs or 1000, days or 7
    else:
        days = days or 30
    if not (console_dir is not None or dashboard or no_launch):
        from nomad.demo import make_console_demo, serve_console_demo
        from nomad.demo_cast import CAST
        where = demo_dir or str(Path.home() / "nomad-demo")
        from nomad.console import serve as S
        gone = S.missing_packages()
        if gone:                              # said before the demo is made, not after
            raise click.ClickException(f"the Console needs {', '.join(gone)}, which this Python lacks: "
                                       f"{S.EXTRA}  (or nomad demo --no-launch: only the data)")
        try:
            if not as_is:
                click.echo(f"  Making the demo in {where} ...")
                made = make_console_demo(where, n_jobs=jobs, days=days, seed=seed)
                where = made["dir"]
                click.echo(f"  Made: {made.get('renumbered') or jobs} jobs over {days} days on a 10-node cluster with a "
                           "lab's condo, workstations, storage, cloud, a lab, a course, and what has happened in them.")
            click.echo()
            click.echo("  The Console's demo: made-up people and machines. Sign in as one of them:")
            for p in CAST:
                click.echo(f"    {p.user:<7} {p.label}: {p.about}")
            click.echo()
            serve_console_demo(where, port, echo=click.echo)
        except (ValueError, OSError) as e:
            raise click.ClickException(str(e))
        return
    if console_dir is not None:
        import shlex
        from click.core import ParameterSource
        from nomad.demo import make_console_demo
        from nomad.demo_cast import CAST
        if not str(console_dir).strip():
            raise click.UsageError("--console needs a folder: nomad demo --console ~/nomad-demo")
        ctx = click.get_current_context()
        for name in ("port", "no_launch"):
            if ctx.get_parameter_source(name) is not ParameterSource.DEFAULT:
                click.echo(f"  (--{name.replace('_', '-')} isn't used with --console, which only makes the demo)")
        try:
            click.echo(f"  Making the demo in {console_dir} ...")
            made = make_console_demo(console_dir, n_jobs=jobs, days=days, seed=seed)
        except (ValueError, OSError) as e:
            raise click.ClickException(str(e))
        home = shlex.quote(made["dir"])
        click.echo()
        click.echo(f"  The Console's demo is in {made['dir']}:")
        click.echo(f"    {made['db']}   the demo cluster, with its cast")
        click.echo(f"    {made['toml']}   their lab, course and roles")
        click.echo()
        click.echo("  Start the Console on it:")
        click.echo(f"    nomad demo --dir {home} --as-is")
        click.echo("  The demo is \"now\" as it was made: make it again for another day.")
        click.echo()
        click.echo("  Its sign-in page then offers, with no password:")
        for p in CAST:
            click.echo(f"    {p.user:<7} {p.label}: {p.about}")
        return
    from nomad.demo import run_demo
    run_demo(
        n_jobs=jobs,
        days=days,
        seed=seed,
        launch_dashboard=not no_launch,
        port=port or 5000,
    )




# =============================================================================
# EDU COMMANDS
# =============================================================================

@cli.command('demo-visit', hidden=True)
@click.option('--port', type=click.IntRange(1024, 65535), help="Its port, on 127.0.0.1")
@click.option('--minutes', type=click.IntRange(5, 480), default=60, show_default=True, help='At most this long')
@click.option('--idle', type=click.IntRange(2, 120), default=20, show_default=True,
              help='Ended when its visitor has been gone this long')
@click.option('--instance', metavar='PORT-MINUTES-IDLE',
              help="All three at once: the systemd unit's instance (nomad-demo-visit@%i)")
def demo_visit_command(port, minutes, idle, instance):
    """One visitor's demo, for a hub's /demo (1.87.0): a fresh copy of this
    account's template demo, on 127.0.0.1:PORT until the visitor has gone.
    The hub's Console starts it as a systemd unit that runs it as an
    account of its own (nomad-demo)."""
    from nomad import demo_visit as DV
    if instance is not None:
        try:
            port, minutes, idle = DV.parse_instance(instance)
        except ValueError as e:
            raise click.BadParameter(str(e), param_hint="--instance")
    elif port is None:
        raise click.UsageError("give --port, or --instance PORT-MINUTES-IDLE")
    raise SystemExit(DV.visit(port, minutes=minutes, idle=idle, echo=click.echo))


@cli.command('app')
@click.option('--no-browser', is_flag=True, help="Don't open the browser; only print the page's link")
@click.pass_context
def app_command(ctx, no_browser):
    """NØMAÐ's app: a start page in the browser (what its icon opens).

    \b
    The demo, made and shown on this computer; setting up your own lab
    (Linux and macOS); and your Console, when this account has one. It
    stops by itself when its page has been closed for ten minutes.
    \b
      nomad app                 the page, in your browser
      nomad shortcut            the icon that opens it (Start menu, Applications, the menu)
    """
    from nomad import app as A
    ctx.exit(A.run(echo=click.echo, browser=not no_browser))


@cli.command('shortcut')
@click.option('--remove', is_flag=True, help='Take the icon away again')
def shortcut_command(remove):
    """NØMAÐ's icon, which opens its app: in the Start menu and on the desktop
    (Windows), in ~/Applications (macOS), in the menu (Linux).

    \b
      nomad shortcut            make it (again: it is replaced)
      nomad shortcut --remove   take it away
    """
    import subprocess

    from nomad.app import shortcut as SC
    try:
        made = SC.make(remove=remove)
    except (OSError, subprocess.SubprocessError) as e:
        raise click.ClickException(str(e)) from None
    if not made:
        click.echo("  No NØMAÐ icon was there." if remove else "  No icon was made.")
    for path in made:
        click.echo(f"  {'removed' if remove else 'made'}: {path}")
    if made and not remove:
        click.echo("  Open NØMAÐ from it: the demo, your lab, your Console, in your browser.")


@cli.group(invoke_without_command=True)
@click.option('--key-setup', is_flag=True,
              help='Print the one-time setup for your own computer: a key just for '
                   'the Console, so `ssh -N nomad-console` opens it with no password. '
                   'Run it there with:  bash -c "$(ssh NETID@THIS-MACHINE nomad console --key-setup)"')
@click.pass_context
def console(ctx, key_setup):
    """The NØMAÐ Console, the web interface.

    `nomad console` alone is `nomad console launch`.
    """
    if key_setup:
        from nomad.console.launch import LaunchError, key_setup_script, resolve
        try:
            click.echo(key_setup_script(resolve(None, None, None)), nl=False)
        except LaunchError as e:
            raise click.ClickException(str(e))
        return
    if ctx.invoked_subcommand is None:
        ctx.invoke(console_launch)


def _console_config_path(ctx):
    """The nomad.toml this run reads, for the Console: none when it is only
    the packaged defaults (no file of the site's)."""
    from nomad.config import get_default_config_path
    path = ctx.obj.get('config_path') or (ctx.obj.get('config_target')
                                          if Path(ctx.obj.get('config_target') or '').exists() else None)
    if path and Path(path).expanduser().resolve() == get_default_config_path().resolve():
        return None
    return path


@console.command('serve')
@click.option('--host', default='127.0.0.1', show_default=True,
              help='The address to listen on. 127.0.0.1: only this machine (an ssh tunnel '
                   'or a web server in front reaches it).')
@click.option('--port', default=8000, show_default=True, type=click.IntRange(1, 65535),
              help='The port to listen on.')
@click.pass_context
def console_serve(ctx, host, port):
    """Run the Console on this machine (1.68.0; pip install "nomad-hpc[console]").

    It reads the same nomad.toml as nomad here (-c, else where nomad looks),
    and the database nomad keeps here: the combined one where [[hub.sites]]
    lists sites, else this machine's own. Runs until stopped; `nomad console
    service` keeps it running.
    """
    from nomad.console.serve import ServeError, serve
    path = _console_config_path(ctx)
    try:
        serve(path, host, port, echo=click.echo)
    except ServeError as e:
        raise click.ClickException(str(e))


@console.command('service')
@click.option('--host', default='127.0.0.1', show_default=True, help='As for `nomad console serve`.')
@click.option('--port', default=8000, show_default=True, type=click.IntRange(1, 65535),
              help='As for `nomad console serve`.')
@click.option('--apply', is_flag=True, help="Write and start this account's systemd unit.")
@click.pass_context
def console_service(ctx, host, port, apply):
    """Keep the Console running, as this account (1.68.0).

    Without --apply, shows the systemd unit (systemctl --user) and the
    crontab line that would do it. With --apply, writes and starts the unit;
    where systemd won't keep it running with nobody signed in, it says to add
    the crontab line instead.
    """
    from nomad.console import serve as S
    path = _console_config_path(ctx)
    gone = S.missing_packages()
    if gone:
        raise click.ClickException(f"the Console needs {', '.join(gone)}, which this Python lacks: {S.EXTRA}")
    if not apply:
        click.echo(f"~/.config/systemd/user/{S.UNIT}:\n")
        click.echo(S.user_unit(path, host, port))
        click.echo("Or, where systemd won't keep a user's services running, in this account's crontab:\n")
        click.echo("  " + S.cron_line(path, host, port))
        click.echo("\nRerun with --apply to write and start the systemd unit.")
        return
    if not S.install_user_service(path, host, port, echo=click.echo):
        click.echo("\nAdd this line to the account's crontab (crontab -e) so the Console starts at boot:\n")
        click.echo("  " + S.cron_line(path, host, port))


@console.command('demo-files')
@click.option('--account', default='nomad-demo', show_default=True,
              help="The account the visitors' demos run as: one that holds nothing else.")
@click.option('--console-account', default=None,
              help="The account the Console runs as (default: this one).")
@click.option('--print', 'only', type=click.Choice(['unit', 'polkit']),
              help='Print that file alone, to write it where it goes.')
def console_demo_files(account, console_account, only):
    """The files a Console's /demo needs, for root to put in place (1.87.0).

    A Console at a web address can offer people on campus a demo of their
    own ([console.demo]). Each visitor's demo is a systemd unit that runs it
    as ACCOUNT, an account that holds nothing else, with no network but this
    machine's own; one polkit rule lets the Console's account start those
    units and nothing else. This shows both files and the commands that put
    them in place; it changes nothing.
    """
    import getpass

    from nomad.console import demo_visits as D
    console_account = console_account or getpass.getuser()
    for name, what in ((account, '--account'), (console_account, '--console-account')):
        if not D._account_name(name):
            raise click.BadParameter(f"{name!r} isn't an account's name", param_hint=what)
    # This install's nomad: its script, or its Python with -m nomad.cli where
    # pip put the script elsewhere (1.87.1: /usr/local/bin with a system Python).
    nomad_bin = D.command_line(D.nomad_script())
    unit, rule = D.unit_file(D.nomad_script(), account), D.polkit_rule(console_account)
    if only:
        click.echo(unit if only == 'unit' else rule, nl=False)
        return
    me = f"cd / && sudo -u {console_account} -H {nomad_bin} console demo-files"
    click.echo("As root:\n")
    click.echo(f"  id {account} || useradd --system --create-home --home-dir /var/lib/{account} "
               f"--shell /sbin/nologin {account}")
    click.echo(f"  chmod 700 /var/lib/{account}")
    click.echo(f"  {me} --account {account} --print unit > /etc/systemd/system/{D.UNIT}@.service")
    click.echo(f"  {me} --account {account} --print polkit > /etc/polkit-1/rules.d/50-nomad-demo.rules")
    click.echo("  systemctl daemon-reload")
    click.echo(f"\n/etc/systemd/system/{D.UNIT}@.service:\n")
    click.echo(unit)
    click.echo("/etc/polkit-1/rules.d/50-nomad-demo.rules:\n")
    click.echo(rule)
    click.echo("Then [console.demo] in the Console's nomad.toml (enabled = true, campus = [...]), and restart it.")


@console.command('launch')
@click.argument('destination', required=False)
@click.option('--via', metavar='[USER@]HOST',
              help='Go through this machine first (as ssh -J).')
@click.option('--port', 'local_port', type=click.IntRange(1, 65535),
              help="Port on this computer (default: the Console's own number if free, "
                   "else any free one).")
@click.option('--remote-port', type=click.IntRange(1, 65535),
              help="The Console's port on its machine (default 8000).")
@click.option('--no-browser', is_flag=True, help='Do not open the browser.')
@click.option('--print', 'print_only', is_flag=True,
              help='Only print the ssh command to run by hand.')
@click.option('--here', is_flag=True,
              help='Open the tunnel and browser on this machine even over SSH.')
def console_launch(destination, via, local_port, remote_port, no_browser, print_only,
                   here):
    """Open the Console in your browser, through an SSH tunnel.

    Run it on the computer you are sitting at, the one with the browser.
    DESTINATION is [USER@]HOST of the machine that serves the Console:

    \b
        nomad console launch NETID@hub.example.edu
        nomad console launch NETID@hub.example.edu --via NETID@WORKSTATION

    ssh asks for your password itself; nomad never sees it. The tunnel stays
    open until you press Ctrl-C. The machine names of the last launch that
    worked are remembered, so next time `nomad console launch` is enough.

    On a cluster over SSH, a browser would not be on your screen: it prints
    the one ssh line to run on your own computer instead (NOMAD_CONSOLE_HOST
    and NOMAD_LOGIN_HOST name the machines; the shared `nomad` sets them).
    """
    from nomad.console.launch import LaunchError, launch, resolve
    try:
        target = resolve(destination, via, remote_port)
        code = launch(target, local_port=local_port, open_browser=not no_browser,
                      print_only=print_only, out=click.echo, here=True if here else None)
    except LaunchError as e:
        raise click.ClickException(str(e))
    sys.exit(code)


# A machine's latest record older than this: its collection has stopped
# (collected every 5 minutes, merged into the hub every 20).
STALE_AFTER_MINUTES = 60


def _now():
    """The time a record's age is judged by (tests set it)."""
    from datetime import datetime
    return datetime.now()


def _stale(when, now=None):
    """True when a record of ``when`` (ISO) is older than STALE_AFTER_MINUTES."""
    from datetime import datetime, timedelta
    try:
        t = datetime.fromisoformat(str(when)[:19])
    except ValueError:
        return False
    return (now or _now()) - t > timedelta(minutes=STALE_AFTER_MINUTES)


def _machine_state(conn, kind, name, now=None):
    """How a lab's workstation or storage looks in the data, in a few words;
    None when it is not there at all."""
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if kind == 'workstations':
        if 'workstation_state' not in tables:
            return None
        row = conn.execute("SELECT status, timestamp FROM workstation_state WHERE hostname = ? "
                           "ORDER BY timestamp DESC LIMIT 1", (name,)).fetchone()
        if not row:
            return None
        status, when = row[0] or 'unknown', str(row[1])[:16]
        if _stale(row[1], now):
            return f"no report since {when} (it was {status} then)"
        if status in ('online', 'degraded'):
            return f"{status}, {when}"
        online = conn.execute("SELECT MAX(timestamp) FROM workstation_state WHERE hostname = ? "
                              "AND status IN ('online', 'degraded')", (name,)).fetchone()[0]
        return (f"{status} at {when}; " +
                (f"last online {str(online)[:16]}" if online else "never online"))
    host, _, export = name.partition(':')
    if not export:
        from nomad.config.access import server_state
        s = server_state(conn, host)
        if s is not None:
            return _server_shown(s, now)
    if 'workstation_mount_state' in tables:
        where, args = (("source = ?", (name,)) if export else
                       ("source LIKE ?", (f"{name}:%",)))
        seen, ok = conn.execute(
            f"SELECT MAX(timestamp), MAX(CASE WHEN is_mounted = 1 AND is_responsive = 1 "
            f"THEN timestamp END) FROM workstation_mount_state WHERE {where}", args).fetchone()
        if seen and _stale(seen, now):
            return f"no report since {str(seen)[:16]}"
        if seen:
            return (f"mounted and responding, {str(ok)[:16]}" if ok and str(ok) >= str(seen)
                    else f"not responding at {str(seen)[:16]}" +
                    (f"; last responding {str(ok)[:16]}" if ok else ""))
    return None


def _server_shown(s, now=None):
    """A NAS the storage collector reads, in a few words: its state, space
    and pools' health."""
    when = s.when[:16]
    if _stale(s.when, now):
        return f"no report since {when} (it was {s.status} then)"
    if s.status not in ('online', 'degraded'):
        return (f"{s.status} at {when}; " +
                (f"last online {s.last_online[:16]}" if s.last_online else "never online"))
    text = f"{s.status}, {when}"
    if s.total:
        pct = s.used_pct
        text += (f"; {pct}% used ({_bytes_shown(s.used)} of {_bytes_shown(s.total)}), "
                 f"{_bytes_shown(s.free)} free")
    from nomad.collectors.storage import BOOT_POOLS
    pools = [(n, h) for n, h in s.pools if n not in BOOT_POOLS]
    if pools:
        text += "; " + ", ".join(f"pool {n} {h or '?'}" for n, h in pools)
    return text


def _bytes_shown(n):
    """A size in decimal units, as disks are sold (``df -H``'s units),
    rounded before the unit is chosen: 999,950 bytes is "1.0 MB"."""
    units = ('B', 'kB', 'MB', 'GB', 'TB', 'PB')
    for i, unit in enumerate(units):
        value = n / 1000 ** i
        shown = f"{value:.0f}" if i == 0 or round(value, 1) >= 100 else f"{value:.1f}"
        if float(shown) < 1000 or unit == units[-1]:
            return f"{shown} {unit}"


def _size_shown(size, state, label):
    """The size part of a storage line: "; 8% used (3.1 TB of 40.0 TB), 36.9
    TB free", dated when older than the state's time. For an export that
    shares its free space, no "of": its total overlaps the others'."""
    pct = size.used_pct
    used = _bytes_shown(size.used)
    if not size.shares_free_with:
        used += f" of {_bytes_shown(size.total)}"
    text = (f"; {pct}% used ({used}), " if pct is not None else f"; {used} used, ")
    text += f"{_bytes_shown(size.avail)} free"
    if not state or size.when[:16] not in state:
        text += f" at {size.when[:16]}"
    if size.shares_free_with:
        text += "; free space shared with " + ", ".join(label(o) for o in size.shares_free_with)
    return text


def _storage_lines(conn, acc, names, mask):
    """A lab's storage for `nomad console roles`, by server: a line naming
    the server (its name and note from [console.storage]), then each listed
    export of it, then the space together of exports that share their free
    space (always of one server)."""
    from nomad.config.access import export_sizes, shared_free
    missing = "not in the data" if conn is not None else "(no database)"
    sizes = export_sizes(conn, names) if conn is not None else {}
    groups = shared_free(conn, sizes) if conn is not None else []
    exports: dict[str, list] = {}
    for n in names:
        server, _, path = n.partition(':')
        exports.setdefault(server, []).append(path)       # '' for the server itself

    def shown(server):
        return (acc.servers.get(server, ('', ''))[0] or server).lower()

    lines = []
    for i, server in enumerate(sorted(exports, key=lambda s: (shown(s), s)), 1):
        name, note = acc.servers.get(server, ('', ''))
        head = (f"storage server #{i}" if mask else
                (f"{name} ({server})" if name and name != server else server)
                + (f", {note}" if note else ""))
        # A NAS the storage collector reads, under this address or under the
        # name [console.storage] gives it: its state goes on the heading.
        nas = None
        if conn is not None:
            from nomad.config.access import server_state
            nas = server_state(conn, server) or (server_state(conn, name) if name else None)
        if nas is not None:
            lines.append(f"    {head}: {_server_shown(nas)}")
        elif '' in exports[server]:
            state = _machine_state(conn, 'storage', server) if conn is not None else None
            lines.append(f"    {head}: {state or missing}")
        else:
            lines.append(f"    {head}:")
        paths = sorted(p for p in exports[server] if p)
        label = {f"{server}:{p}": (f"export #{j}" if mask else p)
                 for j, p in enumerate(paths, 1)}
        for full, shown_as in label.items():
            state = _machine_state(conn, 'storage', full) if conn is not None else None
            line = state or missing
            if full in sizes:
                line += _size_shown(sizes[full], state, lambda o, label=label: label.get(o, o))
            lines.append(f"      {shown_as}: {line}")
        # Exports of one pool: their space together, counted once.
        for group in groups:
            if group.exports[0].partition(':')[0] != server:
                continue
            pct = group.used_pct
            newest = max(sizes[e].when for e in group.exports)
            lines.append(f"      {' + '.join(label[e] for e in group.exports)}, together: "
                         + (f"{pct}% used ({_bytes_shown(group.used)}), "
                            if pct is not None else f"{_bytes_shown(group.used)} used, ")
                         + f"{_bytes_shown(group.avail)} free"
                         + ("" if group.when[:16] == newest[:16]
                            else f" at {group.when[:16]}"))
    return lines


@console.command('role')
@click.argument('netid')
@click.argument('role', type=click.Choice(['admin', 'operator', 'viewer', 'none']))
@click.option('--apply', is_flag=True, help='Write the change (default: only show it).')
@click.pass_context
def console_role(ctx, netid, role, apply):
    """Give one person a Console role in nomad.toml ([console.roles]).

    \b
    nomad console role jdoe operator            show the change
    nomad console role jdoe operator --apply    write it (with a backup)
    nomad console role jdoe viewer --apply      a viewer: their own work, whatever else says
    nomad console role jdoe none --apply        on no list: the Console's own record decides

    Only that person's name in the admin, operator and viewer lists
    changes; the file's comments and layout stay. Give the file the Console
    reads with -c, as an account that can write it and its folder (the
    backup and the new file go there), or as root (e.g. sudo -u nomad nomad
    -c /etc/nomad/nomad.toml console role ...). For anyone the file names, the
    file decides their role in the Console (Console fix 58 on); `nomad
    console roles NETID` shows what they see.
    """
    from nomad.config.access import access_from
    from nomad.config.edit import loads
    from nomad.config.roles import BACKUPS, RoleError, check_for, netid_of, role_of, set_role
    edit = _lab_edit(ctx)
    try:
        n = netid_of(netid)
        was = role_of(edit.data, n)
        changes = set_role(edit, n, role)
    except RoleError as e:
        raise click.ClickException(f"{e}; nothing changed")
    if not changes:
        click.echo(f"{edit.path}: {n} is {'on no list' if role == 'none' else 'listed as ' + role} "
                   "already; nothing to change.")
        return
    before = loads(edit.original) if edit.original.strip() else {}
    click.echo(f"{edit.path}:")
    for c in changes:
        click.echo(f"  + {c}")
    click.echo(f"  (was: {'on no list' if was == 'none' else was})")
    if was == "admin" and not access_from(edit.data, log=False).admins:
        click.echo("  The file names no administrator now: the Console's own (its break-glass "
                   "account) still are.")
    if not apply:
        click.echo("\nNothing changed. Run again with --apply to write it.")
        return
    try:
        backup = edit.save(check_for(before, n, role), tag="role", keep=BACKUPS)
    except ValueError as e:
        raise click.ClickException(f"{e}; nothing changed")
    except OSError as e:
        raise click.ClickException(
            f"can't write {edit.path} ({e.strerror or e}): saving needs its folder writable too (the "
            "backup and the new file go there), so run it as root or as an account that can; "
            "nothing changed")
    click.echo("\nWritten." + (f" Backup: {backup}" if backup else ""))


@console.command('invite')
@click.argument('username')
@click.option('--role', type=click.Choice(['viewer', 'operator', 'admin']), default='viewer', show_default=True,
              help="What they may see: viewer, their own work (a PI's, their lab's too).")
@click.option('--url', default='http://localhost:8000', show_default=True,
              help="The Console's address as they open it: through an ssh tunnel, localhost and "
                   "the port it serves on.")
def console_invite(username, role, url):
    """A one-time link for someone to set their own Console password.

    \b
    nomad console invite kim                  a viewer: their own work
    nomad console invite pat --role admin     the lab's PI, say

    Run it as the account that runs the Console: the invitation is kept in
    its ~/.nomad, as the Console's Settings > People makes them. The link
    works once, for a week; only its hash is kept. Send it however you like:
    anyone holding it can use it until then. A new one for the same person
    replaces theirs.
    """
    import getpass

    from nomad.console import invites as I
    try:
        got = I.make(username, role, by=getpass.getuser())
    except I.InviteError as e:
        raise click.ClickException(f"{e}; nothing changed")
    address = I.link(url, got['token'])
    click.echo(("A new link for " if got['replaced'] else "A link for ") + f"{got['username']} ({role}), "
               f"{I.until_words(got['expires'])}. It is shown only now:")
    click.echo()
    click.echo(f"  {address}")
    click.echo()
    if got['replaced']:
        click.echo("Their earlier link no longer works.")


@console.command('roles')
@click.argument('netid', required=False)
@click.option('--db', type=click.Path(),
              help="Database with group membership (default: the hub's combined one, else this host's)")
@click.option('--mask', is_flag=True, help='Counts only: no NetIDs or group names.')
@click.pass_context
def console_roles(ctx, netid, db, mask):
    """Who may see what in the Console, as nomad.toml says.

    \b
    nomad console roles            the roles and lab rules in the file
    nomad console roles NETID      what that person would see

    Roles and labs live in [console.roles] and [console.labs] of nomad.toml
    on the machine that runs the Console, storage servers' names and notes in
    [console.storage]; see docs/config.md.
    """
    import sqlite3

    from nomad.config.access import (access_from, members_lookup, membership_counts,
                                     visible_people, workstation_tags)
    config = ctx.obj.get('config', {}) or {}
    acc = access_from(config, log=False)
    err = ctx.obj.get('config_error')
    if err is not None:
        click.echo(click.style(f"! {err.path} can't be read -- {err.short}", fg='red'))
        click.echo(click.style("  The Console reads the same file: until it is fixed nobody "
                               "is a PI there, and no lab, role or storage name below "
                               "applies.", fg='red'))
    show = (lambda names: f"{len(names)}") if mask else \
        (lambda names: f"{len(names)}" + (f" ({', '.join(sorted(names))})" if names else ""))
    click.echo("Console access, from " + (ctx.obj.get('config_path') or (
        f"nothing: {err.path} can't be read" if err is not None else 'no config file')))
    click.echo(f"  admin:     {show(acc.admins)}")
    click.echo(f"  operator:  {show(acc.operators)}")
    if acc.viewers:
        click.echo(f"  viewer:    {show(acc.viewers)} (named: their own work, whatever else says)")
    rule = f'group_pattern "{acc.group_pattern}"' if acc.group_pattern else \
        "no group_pattern (labs only from leads)"
    click.echo(f"  labs:      {rule}; leads listed for {len(acc.leads)} "
               f"{'person' if len(acc.leads) == 1 else 'people'}")
    if acc.assistants:
        na = sum(len(v) for v in acc.assistants.values())
        click.echo(f"  assistants: {na} research assistant{'' if na == 1 else 's'} listed for "
                   f"{len(acc.assistants)} lab{'' if len(acc.assistants) == 1 else 's'}")
    if acc.course_groups:
        click.echo(f"  courses:   {len(acc.course_groups)} group{'' if len(acc.course_groups) == 1 else 's'} "
                   "listed as courses this term (and any named like one): classes, not labs")
    if acc.resources:
        nw = sum(len(r.get('workstations', ())) for r in acc.resources.values())
        ns = sum(len(r.get('storage', ())) for r in acc.resources.values())
        click.echo(f"  machines:  listed for {len(acc.resources)} "
                   f"lab{'' if len(acc.resources) == 1 else 's'}: {nw} workstations, "
                   f"{ns} storage")
    if acc.servers:
        named = sorted(name or server for server, (name, _note) in acc.servers.items())
        click.echo(f"  storage:   {len(named)} server{'' if len(named) == 1 else 's'} named"
                   + ("" if mask else f" ({', '.join(named)})"))
    click.echo("  anyone else who signs in: as the Console's own records say (a viewer, their own "
               "work, unless given a role there)")
    for p in acc.problems:
        click.echo(click.style(f"  ! {p}", fg='yellow'))
    db_path = Path(db).expanduser() if db else _groups_db(config, ctx.obj.get('config_path'))
    if not netid:
        if acc.assistants and db_path.exists():
            try:
                conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
                try:
                    exists, members_of = members_lookup(conn)
                    lapsed = acc.lapsed_assistants(members_of)
                finally:
                    conn.close()
            except sqlite3.Error as e:
                click.echo(click.style(f"  ! {db_path} can't be read ({e}): research assistants "
                                       "not checked against the groups", fg='yellow'))
                return
            not_labs = sorted(g for g in acc.assistants if exists(g) and not acc.is_lab(g, members_of))
            lapsed = [(g, n) for g, n in lapsed if g not in not_labs]
            gone = [(g, n) for g, n in lapsed if exists(g)]
            unknown = sorted({g for g, _ in lapsed if not exists(g)})
            if not_labs:
                click.echo(click.style(
                    f"  ! {len(not_labs)} group{'' if len(not_labs) == 1 else 's'} with research "
                    f"assistants listed {'is' if len(not_labs) == 1 else 'are'} not a lab by nomad's "
                    "rules" + ("" if mask else f" ({', '.join(not_labs)})")
                    + ": their assistants apply to no one", fg='yellow'))
            if gone:
                click.echo(click.style(
                    f"  ! {len(gone)} research assistant entr{'y' if len(gone) == 1 else 'ies'} "
                    "for someone no longer in the lab's group: they no longer apply"
                    + ("" if mask else " (" + ", ".join(f"{n} in {g}" for g, n in gone) + ")")
                    + "; `nomad lab assistant LAB NETID --remove` tidies each", fg='yellow'))
            if unknown:
                click.echo(click.style(
                    f"  ! {len(unknown)} lab{'' if len(unknown) == 1 else 's'} with research assistants "
                    f"listed {'has' if len(unknown) == 1 else 'have'} no members in the groups data at "
                    f"{db_path}" + ("" if mask else f" ({', '.join(unknown)})")
                    + ": their assistants apply to no one until it does", fg='yellow'))
        return

    exists = members = tagged = None
    conn = None
    if db_path.exists():
        try:
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            exists, members = members_lookup(conn)
            tagged = workstation_tags(conn, now=_now())
        except sqlite3.Error as e:
            click.echo(click.style(f"  ! {db_path} can't be read ({e}): as with no database",
                                   fg='yellow'))
            if conn is not None:
                conn.close()
            exists = members = tagged = conn = None
    who = "this person" if mask else netid
    click.echo(f"\n{who}:")
    role = acc.role(netid)
    labs = acc.lab_groups(netid, exists, tagged)
    pi = f", and a PI: leads {len(labs)} lab{'' if len(labs) == 1 else 's'}" if labs else ""
    if role:
        line = role
    elif acc.file_role(netid) == "viewer":
        line = "viewer (named one in the file, whatever else says)" + pi
    else:
        line = "as the Console's own record says (a viewer unless given a role there)" + pi
    click.echo(f"  role: {line}")
    if acc.group_pattern:
        own = acc.group_pattern.replace("{netid}", netid.strip().lower())
        if own in acc.not_labs:
            click.echo(f"    {'their own group' if mask else own}: listed in [console.labs] "
                       "not_labs, so not a lab (nomad lab hide LAB --remove makes it one again)")
        elif not acc.lab_now(own) and (exists is None or exists(own)):
            click.echo(f"    {'their own group' if mask else own}: a course this term, a class rather "
                       "than a lab (a lead entry or storage listed for it keeps it a lab as well)")
    # Every group listed for them; the one their name gives only if it exists.
    # One nomad.toml says is never a lab (not_labs) is said, not counted.
    listed = list(acc.leads.get(netid.strip().lower(), ()))
    hidden_leads = [g for g in listed if g in acc.not_labs]
    listed = [g for g in listed if g not in acc.not_labs]
    listed += [g for g in labs if g not in listed]
    for g in hidden_leads:
        click.echo(f"    {'a group listed for them' if mask else g}: listed in [console.labs] "
                   "not_labs, so not a lab (their leads entry doesn't apply)")
    for i, g in enumerate(listed, 1):
        name = f"lab #{i}" if mask else acc.lab_label(g)
        if members is None:
            click.echo(f"    {name}: (no database at {db_path}: size unknown)")
        else:
            counts = membership_counts(conn, g)
            n = counts["members"]
            left = [f"{counts['no_account']} without an account"] if counts["no_account"] else []
            left += [f"{counts['former']} no longer listed"] if counts["former"] else []
            if n or left:
                click.echo(f"    {name}: {n} members"
                           + (f" ({', '.join(left)}: not counted)" if left else ""))
            else:
                click.echo(f"    {name}: not in the groups data")
    led_count = len(listed)
    me = netid.strip().lower()
    helping = sorted(g for g, people in acc.assistants.items() if me in people)
    assisted = [g for g in acc.assisted_groups(me, members) if g not in labs] if members else []
    res = acc.lab_resources(netid, exists, tagged)
    listed = acc.lab_resources(netid, exists)
    # A research assistant sees the lab's machines as its PI does.
    for kind, names in acc.group_resources(assisted, tagged).items():
        res[kind] |= names
    for kind, names in acc.group_resources(assisted).items():
        listed[kind] |= names
    for i, name in enumerate(sorted(res['workstations']), 1):
        label = f"workstation #{i}" if mask else name
        how = "" if name in listed['workstations'] else " [tagged]"
        state = _machine_state(conn, 'workstations', name) if conn is not None else None
        click.echo(f"    {label}{how}: " + (state or
                   ("not in the data" if conn is not None else "(no database)")))
    for line in _storage_lines(conn, acc, res['storage'], mask):
        click.echo(line)
    # Research assistant of: while a member of the group.
    for i, g in enumerate(helping, 1):
        name = f"lab #{led_count + i}" if mask else acc.lab_label(g)
        if members is None:
            click.echo(f"  research assistant of {name}: (no database at {db_path}: can't tell "
                       "whether they are a member, so it doesn't apply here)")
        elif g in assisted or g in acc.assisted_groups(me, members):
            click.echo(f"  research assistant of {name}: sees it as its PI does, but for the "
                       "PI's own work" + (" (and leads it)" if g in labs else ""))
        elif g in acc.not_labs:
            click.echo(f"  research assistant of {name}: listed in [console.labs] not_labs, not a "
                       "lab, so it doesn't apply")
        elif not acc.lab_now(g):
            click.echo(f"  research assistant of {name}: a course this term, a class rather than "
                       "a lab, so it doesn't apply this term")
        elif not exists(g):
            click.echo(f"  research assistant of {name}: the groups data has no members for it, "
                       "so it applies to no one until it does")
        else:
            click.echo(f"  research assistant of {name}: not one of its members now, so it "
                       "doesn't apply (`nomad lab assistant LAB NETID --remove` tidies it)")
    if role:
        click.echo("  sees individually: everyone")
    elif members is not None:
        people = visible_people(acc, netid, members, exists)
        others = len(people - {netid.strip().lower()})
        click.echo("  sees individually: their own work" +
                   (f" and {others} lab members" if others else ""))
    if conn is not None:
        conn.close()


@console.command('policies')
@click.pass_context
def console_policies(ctx):
    """The policy documents in the Console's Help > Policies
    ([[console.policies]] in nomad.toml), and what is wrong with any.

    \b
    nomad console policies
    nomad console policy "Usage policy" --file /etc/nomad/policies/usage.pdf --apply
    nomad console policy "Storage policy" --url https://example.edu/storage --apply

    Each is a PDF, HTML, Markdown or text file the Console serves (only the
    files listed here), or a link to where it lives. The Console reads the
    list each time it is asked: no restart.
    """
    from nomad.config import policies as pol
    path = ctx.obj.get('config_target') or "nomad.toml"
    items, problems = pol.read(ctx.obj.get('config') or {})
    if not items and not problems:
        click.echo(f"{path}: no [[console.policies]]; Help > Policies is empty (staff see how to add one).")
        click.echo('  nomad console policy "Usage policy" --file /etc/nomad/policies/usage.pdf --apply   adds one')
        return
    click.echo(f"{path}: {len(items)} in Help > Policies")
    for p in items:
        when = f", updated {p.updated}" if p.updated else ""
        if p.kind == "link":
            click.echo(f"  {p.title}: a link, {p.url}{when}")
            continue
        state = f"  NOT SHOWN: {p.problem}" if p.problem else (
            "" if pol.open_to_all(p.file) else
            "  (readable here; not by every account: make sure the Console's can read it)")
        click.echo(f"  {p.title}: {p.kind}, {p.file}{when}{state}")
    for line in problems:
        click.echo(f"  ! {line}")


@console.command('policy')
@click.argument('title')
@click.option('--file', 'file_', metavar='PATH', help='The document: a .pdf, .html, .md or .txt file, by its full path.')
@click.option('--url', metavar='URL', help='Or a link to where it lives (https://...).')
@click.option('--about', metavar='TEXT', help='A line on what it covers.')
@click.option('--updated', metavar='YYYY-MM-DD', help="The document's date (default: the file's).")
@click.option('--remove', is_flag=True, help='Take it off the list (only TITLE is needed).')
@click.option('--apply', is_flag=True, help='Write the change (default: only show it).')
@click.pass_context
def console_policy(ctx, title, file_, url, about, updated, remove, apply):
    """Add, change or take off one policy document in the Console's Help >
    Policies ([[console.policies]] in nomad.toml), by its TITLE.

    \b
    nomad console policy "Usage policy" --file /etc/nomad/policies/usage.pdf
    nomad console policy "Usage policy" --file /etc/nomad/policies/usage.pdf \\
        --about "Who may use the clusters, and what each lab gets" --updated 2026-09-01 --apply
    nomad console policy "Storage policy" --url https://example.edu/storage --apply
    nomad console policy "Usage policy" --remove --apply

    The same entry again changes nothing. Give the file the Console reads
    with -c, as an account that can write it and its folder (the backup goes
    there), or as root. Put the documents where the Console's account can
    read them (e.g. /etc/nomad/policies, 644).
    """
    from nomad.config import policies as pol
    edit = _lab_edit(ctx)
    try:
        if remove and (file_ or url or about or updated):
            raise pol.PolicyError("--remove takes only the title")
        body = None if remove else pol.entry(title, file=file_, url=url, about=about, updated=updated)
        changes = pol.set_policy(edit, body, title)
    except pol.PolicyError as e:
        raise click.ClickException(f"{e}; nothing changed")
    if not changes:
        click.echo(f"{edit.path}: " + (f"no policy titled {title!r}; nothing to take off." if remove
                                       else "that entry is there already; nothing to change."))
        return
    click.echo(f"{edit.path}:")
    for c in changes:
        for line in c.splitlines():
            click.echo(f"  {line}")
    if body and body.get("file"):
        problem = pol.file_problem(body["file"])
        if problem:
            click.echo(f"  note: {body['file']}: {problem}; the Console will say so until it is there")
        elif not pol.open_to_all(body["file"]):
            click.echo(f"  note: {body['file']} isn't readable by every account: make sure the Console's "
                       "can read it (e.g. chmod 644, in folders it can pass through)")
    if not apply:
        click.echo("\nNothing changed. Run again with --apply to write it.")
        return
    try:
        backup = edit.save(pol.check_for(title, body), tag="policy", keep=pol.BACKUPS)
    except ValueError as e:
        raise click.ClickException(f"{e}; nothing changed")
    except OSError as e:
        raise click.ClickException(
            f"can't write {edit.path} ({e.strerror or e}): saving needs its folder writable too (the "
            "backup and the new file go there), so run it as root or as an account that can; "
            "nothing changed")
    click.echo("\nWritten." + (f" Backup: {backup}" if backup else "")
               + " The Console reads it as it is asked: no restart.")


@cli.group('import')
def import_group():
    """Load data nomad didn't collect itself.

    \b
    nomad import sacct EXPORT              jobs from a `sacct -P` export (.gz too)
    nomad import sacct --from 2025-10-01   jobs Slurm still holds, a month at a time
    Nothing is written without --apply.
    """


@import_group.command('sacct')
@click.argument('export', required=False, type=click.Path(exists=True, dir_okay=False))
@click.option('--from', 'since', metavar='YYYY-MM-DD',
              help='Ask sacct for the jobs from this day on.')
@click.option('--to', 'until', metavar='YYYY-MM-DD',
              help='...up to this day (default: tomorrow).')
@click.option('--db', type=click.Path(), help="Database (default: this host's).")
@click.option('--apply', is_flag=True, help='Write. Without it, only say what would change.')
@click.pass_context
def import_sacct(ctx, export, since, until, db, apply):
    """Slurm job records nomad didn't collect, from an export or from sacct.

    EXPORT is the output of `sacct -P` with its header line, e.g.
    `sacct -a -X -P -o ALL -S 2025-10-01`, plain or gzipped; any fields, in
    any order. With --from, sacct is asked directly, a month at a time, for
    jobs it still holds (it deletes them after PurgeJobAfter).

    A job already stored only gets what it lacks (account, allocation,
    working directory, ...), and its memory request as sacct records it
    (1.14.1); a job stored as running or pending that the records show
    ended takes its outcome. Job numbers Slurm gave out again
    are kept apart (an older job as NUMBER@SUBMIT-TIME). Run it on the head
    node, into that site's database; `nomad sync` carries it to the hub.
    """
    from datetime import date, timedelta
    from nomad.collectors import sacct_import as si
    if bool(export) == bool(since):
        raise click.UsageError("give an EXPORT file or --from, not both")
    if until and not since:
        raise click.UsageError("--to goes with --from")
    try:
        start = date.fromisoformat(since) if since else None
        end = date.fromisoformat(until) if until else date.today() + timedelta(days=1)
    except ValueError as e:
        raise click.UsageError(f"dates are YYYY-MM-DD ({e})")
    if start and start >= end:
        raise click.UsageError("--from must come before --to")

    import urllib.parse
    db_path = Path(db).expanduser() if db else get_db_path(ctx.obj['config'])
    if not db_path.exists():
        raise click.ClickException(f"no database at {db_path} (nomad collect makes it; "
                                   f"or give the right one with --db)")
    if apply:
        from nomad.db import ensure_database
        ensure_database(db_path)
        conn = sqlite3.connect(str(db_path), timeout=30)
    else:
        conn = sqlite3.connect(f"file:{urllib.parse.quote(str(db_path))}?mode=ro",
                               uri=True, timeout=30)
    source = export if export else f"sacct, {start} to {end}"
    click.echo(f"nomad import sacct: {source} -> {db_path}"
               + ("" if apply else " (dry run: nothing is written)"))
    stopped = None
    try:
        if export:
            counts = si.import_export(conn, export, apply)
        else:
            try:
                counts = si.import_from_sacct(
                    conn, start, end, apply,
                    progress=lambda m, n: click.echo(f"  {m:%Y-%m}: {n:,} jobs from sacct"))
            except si.SacctStopped as e:
                counts, stopped = e.counts, e
    except si.ExportError as e:
        raise click.ClickException(f"{export}: {e}")
    except Exception as e:
        raise click.ClickException(f"import stopped: {e}"
                                   + (" (what was read before it is written)" if apply else ""))
    finally:
        conn.close()

    c = counts
    skipped = [f"{c.steps:,} job steps", f"{c.unreadable:,} unreadable"]
    if c.ranges:
        skipped.append(f"{c.ranges:,} pending array ranges")
    if c.repeats:
        skipped.append(f"{c.repeats:,} repeated")
    click.echo(f"  records read             {c.records:>9,}   ({', '.join(skipped)})")
    span = f"   submitted {c.first} to {c.last}" if c.first else ""
    click.echo(f"  jobs added               {c.new:>9,}{span}")
    if c.unknown:
        click.echo(f"    of which UNKNOWN       {c.unknown:>9,}   (running or pending in the "
                   f"records: no outcome to vouch for)")
    if c.older:
        click.echo(f"    of which kept apart    {c.older:>9,}   (their number is a newer "
                   f"job's: stored as NUMBER@SUBMIT-TIME)")
    if c.moved:
        click.echo(f"    earlier jobs moved     {c.moved:>9,}   (an older job had the number)")
    click.echo(f"  already stored           {c.same + c.stale:>9,}   ({c.filled:,} given "
               f"something they lacked; {c.ended:,} given their outcome)")
    if c.no_place:
        click.echo(f"  not stored (no free id)  {c.no_place:>9,}")
    if c.months:
        click.echo("  jobs added, by month submitted:")
        for m in sorted(c.months):
            click.echo(f"    {m}  {c.months[m]:>8,}")
    if stopped is not None:
        raise click.ClickException(
            f"{stopped}; "
            + ("the months before it are written" if apply else "nothing was written"))
    if export and not c.records:
        raise click.ClickException("no records in the export")
    if c.records and c.unreadable == c.records:
        raise click.ClickException("no record could be read: is this an sacct -P export?")
    if not apply:
        click.echo("Nothing was written. Run again with --apply to write. (A dry run doesn't "
                   "see what the import itself would change: a number used twice in it, say.)")


def _usage_db(ctx, db, need: bool = True, say: bool = True):
    """--db, else the hub's combined.db (on a hub: [hub] lists sites), else
    this host's database (None if none exists and ``need`` is False). Says on
    stderr which one it chose, unless ``say`` is False.

    On a site, a combined.db is only ever a leftover (an old hub, a test): a
    stale, even empty, one there used to be read instead of the site's own."""
    if db:
        p = Path(db).expanduser()
        if not p.exists():
            raise click.ClickException(f"no database at {p}")
        return p
    from nomad.actions.remote import hub_settings
    hub = hub_settings(ctx.obj.get('config_target'))
    combined = hub["combined_db"]
    if hub["sites"] and combined.exists():
        if say:
            click.echo(f"Reading the hub's combined database, {combined}", err=True)
        return combined
    p = get_db_path(ctx.obj.get('config') or {})
    if p.exists():
        if say:
            click.echo(f"Reading this host's database, {p}", err=True)
        return p
    if need:
        raise click.ClickException(f"no database at {p} (give one with --db)")
    return None


def _usage_period(since, until):
    try:
        t1 = (datetime.fromisoformat(until) if until
              else datetime.now().replace(hour=0, minute=0, second=0, microsecond=0))
        t0 = datetime.fromisoformat(since) if since else t1 - timedelta(days=365)
    except ValueError as e:
        raise click.UsageError(f"dates are YYYY-MM-DD ({e})")
    if t0 >= t1:
        raise click.UsageError("--from must come before --to")
    return t0, t1


def _usage_site(ctx, db_path, cluster):
    """The site to report on, and the name report.toml knows it by: --cluster;
    else the hub database's one site; else, in a site's own database, the
    cluster its node samples name, the database's file name (hpc1.db), or
    the cluster name in nomad.toml."""
    from nomad.usage import sources
    site, name = cluster, cluster
    if db_path is not None:
        conn = sources.open_db(db_path)
        try:
            known = sources.sites(conn)
            if known and site is None:
                if len(known) > 1:
                    raise click.UsageError("this database holds several sites; choose one with --cluster "
                                           f"({', '.join(known)})")
                site = name = known[0]
            if name is None:
                name = sources.cluster_name(conn)
        finally:
            conn.close()
        if name is None and Path(db_path).stem not in ('nomad', 'combined'):
            name = Path(db_path).stem
    if name is None:
        from nomad.config import resolve_cluster_name
        name = resolve_cluster_name(ctx.obj.get('config') or {})
    return site, name


def _usage_config(path, name, config_target=None):
    """report.toml's settings for ``name``; an error when the file names its
    clusters and this isn't one of them (a mistyped --cluster)."""
    from nomad.usage import config as ucfg
    try:
        cfg = ucfg.load(path, name, config_target)
    except ucfg.ReportConfigError as e:
        raise click.ClickException(f"report.toml: {e}")
    if cfg.path is not None and cfg.known_clusters and not cfg.section_found:
        raise click.ClickException(f"{cfg.path} has no [report.clusters.{name}] (it has "
                                   f"{', '.join(cfg.known_clusters)}): give --cluster, or add the section")
    return cfg


@cli.group('usage-report', invoke_without_command=True)
@click.option('--from', 'since', metavar='YYYY-MM-DD', help='First day of the period (default: a year before --to).')
@click.option('--to', 'until', metavar='YYYY-MM-DD',
              help='End of the period, not included (default: today, so the period ends yesterday).')
@click.option('--cluster', help='The site to report on (needed when the database holds several).')
@click.option('--db', type=click.Path(dir_okay=False),
              help="Database (default: the hub's combined.db if there is one, else this host's).")
@click.option('--config', 'report_config', type=click.Path(dir_okay=False),
              help='Site settings (default: report.toml beside nomad.toml, else in '
                   '~/.config/nomad, else /etc/nomad).')
@click.option('--sacct', type=click.Path(exists=True, dir_okay=False),
              help='Read jobs from an `sacct -P` export instead of the database (.gz too).')
@click.option('--user-map', type=click.Path(exists=True, dir_okay=False),
              help='CSV of user, department, school (section 12).')
@click.option('--exclude-users', metavar='A,B', help="Accounts that are not people, added to report.toml's.")
@click.option('--teaching', 'teaching_site', metavar='SITE', help='The teaching server\'s site (section 13).')
@click.option('--format', 'fmt_', type=click.Choice(['md', 'json', 'both']), default='both', show_default=True)
@click.option('--out', type=click.Path(file_okay=False), default='.', show_default=True,
              help='Directory to write the report to.')
@click.option('--min-cell', type=int, default=None,
              help='Show counts of fewer than N people as "fewer than N" (for wider audiences).')
@click.option('--guard-details', type=click.Path(dir_okay=False),
              help='If the report would contain names, write them to this file (readable only by you).')
@click.option('--allow', multiple=True, metavar='WORD',
              help='A word the report may contain although a name in the data is spelled the same '
                   '(repeat for several).')
@click.pass_context
def usage_report(ctx, since, until, cluster, db, report_config, sacct, user_map, exclude_users,
                 teaching_site, fmt_, out, min_cell, guard_details, allow):
    """The administrators' report: use, people, waits, GPUs, storage, capacity.

    \b
    nomad usage-report --from 2025-10-01 --to 2026-10-07 --cluster hpc1
    nomad usage-report init --cluster hpc1      draft ~/.config/nomad/report.toml
    nomad usage-report people --cluster hpc1    the period's usernames, for a user map

    Aggregates only: people are counted, never named, and a report that would
    contain a username, group, job name or condo partition is not written.
    Every figure is also in the JSON file with its source, period and kind
    (measured, estimated, projected).
    """
    if ctx.invoked_subcommand is not None:
        return
    from nomad.collectors.sacct_import import ExportError
    from nomad.usage import guard, run, sources
    t0, t1 = _usage_period(since, until)
    db_path = _usage_db(ctx, db, need=sacct is None)
    site, name = _usage_site(ctx, db_path, cluster)
    cfg = _usage_config(report_config, name, ctx.obj.get('config_target'))
    exclude = {u.strip() for u in (exclude_users or "").split(",") if u.strip()}
    # The account requests (section 15): where [console.labs.check] db keeps
    # them, else beside the database.
    accounts_db = None
    try:
        from nomad import lab_check as _lab_check
        _ls = _lab_check.settings(ctx.obj.get('config') or {})
        if _ls.db is not None:
            accounts_db = _lab_check.db_path(_ls, ctx.obj.get('config_target'))
    except Exception:          # noqa: BLE001 -- the report goes on; section 15 says what it couldn't read
        accounts_db = None
    try:
        report, data = run.build(cfg, t0, t1, db=db_path, site=site, sacct=Path(sacct) if sacct else None,
                                 exclude=exclude, user_map=Path(user_map) if user_map else None,
                                 teaching_site=teaching_site, min_cell=min_cell, accounts_db=accounts_db)
    except (sources.SourceError, ExportError, OSError, sqlite3.DatabaseError) as e:
        raise click.ClickException(str(e))
    formats = ['md', 'json'] if fmt_ == 'both' else [fmt_]
    try:
        paths = run.write(report, data, Path(out), formats, allow=set(allow))
    except guard.GuardError as e:
        if guard_details:
            try:
                run.guard_details(e, Path(guard_details))
            except OSError as err:
                raise click.ClickException(f"{e}. {guard_details}: {err.strerror or err}")
            raise click.ClickException(f"{e}. The names are in {guard_details}; a word that is not a "
                                       "name can be let through with --allow WORD.")
        raise click.ClickException(f"{e}. Add --guard-details FILE to see them (on this machine only).")
    click.echo(f"{name}: usage report, {report.sections[0].period}")
    if not cfg.has_tier_map:
        click.echo("  (no tier map: every node is one tier; `nomad usage-report init` drafts report.toml)")
    for s in report.sections:
        click.echo(f"  {s.number:>2}. {s.title}: {s.finding}")
    for p in paths:
        click.echo(f"wrote {p}")


@usage_report.command('init')
@click.option('--cluster', help='The site (needed when the database holds several).')
@click.option('--db', type=click.Path(dir_okay=False), help="Database (default: as for the report).")
@click.option('--out', 'out_path', type=click.Path(dir_okay=False),
              help='Where to write it (default: beside nomad.toml).')
@click.option('--force', is_flag=True, help='Replace an existing file.')
@click.pass_context
def usage_report_init(ctx, cluster, db, out_path, force):
    """Draft report.toml from the latest node samples: tiers by hardware,
    partitions and their nodes. Edit it before the first report."""
    from nomad.usage import draft, run, sources
    db_path = _usage_db(ctx, db)
    site, name = _usage_site(ctx, db_path, cluster)
    if out_path:
        target = Path(out_path).expanduser()
    else:
        from nomad.config import DEFAULT_CONFIG_PATHS
        target = Path(ctx.obj.get('config_target') or DEFAULT_CONFIG_PATHS[0]).expanduser() \
            .parent / "report.toml"
    if target.exists() and not force:
        raise click.ClickException(f"{target} exists (--force replaces it)")
    conn = sources.open_db(db_path)
    try:
        text = draft.draft(conn, site, name)
    except ValueError as e:
        raise click.ClickException(str(e))
    finally:
        conn.close()
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with run.private_file(target, overwrite=force) as f:
            f.write(text)
    except OSError as e:
        raise click.ClickException(f"{target}: {e.strerror or e}")
    click.echo(f"wrote {target} (readable only by you: it names partitions). Name the tiers, list the "
               "institution's, then run `nomad usage-report`.")


@usage_report.command('people')
@click.option('--from', 'since', metavar='YYYY-MM-DD')
@click.option('--to', 'until', metavar='YYYY-MM-DD')
@click.option('--cluster', help='The site (needed when the database holds several).')
@click.option('--db', type=click.Path(dir_okay=False))
@click.option('--config', 'report_config', type=click.Path(dir_okay=False))
@click.option('--sacct', type=click.Path(exists=True, dir_okay=False))
@click.option('--out', 'out_path', type=click.Path(dir_okay=False), required=True,
              help='CSV to write (readable only by you).')
@click.option('--force', is_flag=True, help='Replace an existing file.')
@click.pass_context
def usage_report_people(ctx, since, until, cluster, db, report_config, sacct, out_path, force):
    """Write the period's usernames to a CSV (user, department, school) for
    someone to fill in; pass it back with --user-map. Names stay in that file:
    nothing is printed."""
    import csv
    from nomad.collectors.sacct_import import ExportError
    from nomad.usage import run, sources
    t0, t1 = _usage_period(since, until)
    db_path = _usage_db(ctx, db, need=sacct is None)
    site, name = _usage_site(ctx, db_path, cluster)
    target = Path(out_path).expanduser()
    if target.exists() and not force:
        raise click.ClickException(f"{target} exists (--force replaces it)")
    cfg = _usage_config(report_config, name, ctx.obj.get('config_target'))
    try:
        data = sources.load(cfg, t0, t1, db=db_path, site=site, sacct=Path(sacct) if sacct else None,
                            keep_people=True)
    except (sources.SourceError, ExportError, OSError, sqlite3.DatabaseError) as e:
        raise click.ClickException(str(e))
    try:
        f = run.private_file(target, overwrite=force)
    except OSError as e:
        raise click.ClickException(f"{target}: {e.strerror or e}")
    with f:
        w = csv.writer(f)
        w.writerow(["user", "department", "school"])
        for u in data.people_names or []:
            w.writerow([u, "", ""])
    click.echo(f"wrote {target}: {len(data.people_names or [])} people (readable only by you).")


def _condo_settings(path, config_target, mask=False, new_ok=False):
    from nomad.condo import config as ccfg
    if new_ok and path and not Path(path).expanduser().exists():
        return ccfg.Settings(path=Path(path).expanduser())
    try:
        return ccfg.load(path, config_target)
    except ccfg.CondoConfigError as e:
        if mask:
            # Its messages name condos and owners.
            raise click.ClickException("report.toml: a condo setting doesn't read "
                                       "(run without --mask to see which)")
        raise click.ClickException(f"report.toml: {e}")


def _condo_month(month):
    import re
    from nomad.condo.figures import previous_month
    if not month:
        return previous_month(datetime.now())
    if not re.match(r"^\d{4}-(0[1-9]|1[0-2])$", month):
        raise click.UsageError("--month is YYYY-MM")
    return month


@usage_report.group('condos', invoke_without_command=True)
@click.option('--month', metavar='YYYY-MM', help='The month (default: last month).')
@click.option('--cluster', 'clusters', multiple=True, help='Only this cluster (repeat for several).')
@click.option('--condo', 'only', multiple=True, help='Only this condo (repeat for several).')
@click.option('--db', type=click.Path(dir_okay=False),
              help="Database (default: the hub's combined.db if there is one, else this host's).")
@click.option('--config', 'report_config', type=click.Path(dir_okay=False),
              help='report.toml (default: beside nomad.toml, else ~/.config/nomad, else /etc/nomad).')
@click.option('--out', type=click.Path(file_okay=False),
              help="Where to write the reports (default: [report.labs] out_dir, else "
                   "the data directory's reports/condos).")
@click.option('--format', 'formats', multiple=True, type=click.Choice(['html', 'pdf', 'json', 'md']),
              help="Formats to write (default: [report.labs] formats).")
@click.option('--send', is_flag=True, help='Mail them ([mail] in nomad.toml; review_to while it is set).')
@click.option('--resend', is_flag=True, help='Mail reports already sent for this month again.')
@click.option('--mask', is_flag=True, help='Print stand-ins for condos and owners (for sharing the output).')
@click.pass_context
def usage_report_condos(ctx, month, clusters, only, db, report_config, out, formats, send, resend, mask):
    """Each condo's monthly report for its owner, and the summary.

    \b
    nomad usage-report condos init               draft the condos into report.toml
    nomad usage-report condos                    last month's reports, written
    nomad usage-report condos --send             ... and mailed
    nomad usage-report condos --month 2026-09 --cluster c1 --mask

    An owner's report names the members of their lab (name_members); guests
    on their nodes are totals only. The files are readable only by you.
    """
    if ctx.invoked_subcommand is not None:
        return
    from nomad.condo import figures, pdf as cpdf, run as crun
    from nomad.usage import sources
    month = _condo_month(month)
    settings = _condo_settings(report_config, ctx.obj.get('config_target'), mask)
    db_path = _usage_db(ctx, db)
    nomad_config = ctx.obj.get('config') or {}
    conn = sources.open_db(db_path)
    try:
        data = figures.build(conn, settings, month, nomad_config=nomad_config,
                             clusters=list(clusters) or None, only=list(only) or None)
    except (sqlite3.DatabaseError, ValueError) as e:
        raise click.ClickException(str(e))
    finally:
        conn.close()
    fmts = list(formats) or settings.delivery.formats
    if "pdf" in fmts and not cpdf.available():
        click.echo("  (no PDF: fpdf2 isn't installed here; pip install 'nomad-hpc[report]')")
    from nomad.condo import branding as cbrand
    brand = cbrand.read(nomad_config, settings.delivery.branding)
    for w in brand.warnings:
        click.echo(f"  (no logo: {w})")
    owners, summary = crun.build_all(data, settings, fmts, brand)
    if data.get("partial"):
        # A summary of some condos would stand for the month's, and be sent.
        summary = None
    target = Path(out).expanduser() if out else crun.default_out(settings, nomad_config)
    try:
        paths = crun.write(target, month, owners, summary, fmts)
    except OSError as e:
        raise click.ClickException(f"{target}: {e.strerror or e}")
    stand_in: dict = {}

    def shown(name):
        if not mask or name is None:
            return name
        return stand_in.setdefault(name, f"condo {len(stand_in) + 1}")
    click.echo(f"{data['month_name']}: condo reports")
    for cl in data["clusters"]:
        guests = ", ".join(cl["guest_partitions"]) if not mask else str(len(cl["guest_partitions"]))
        if not cl["condos"]:
            click.echo(f"{cl['label']}: no condos" + (f" (guest partitions: {guests})" if cl["guest_partitions"] else ""))
        else:
            click.echo(f"{cl['label']}: {len(cl['condos'])} condos (guest partitions: {guests})")
        for r in cl["condos"]:
            def p(x):
                return "-" if x is None else f"{x:.0f}%"
            names = ", ".join(r.get("owners") or []) or r["owner"] or "owner ?"
            who = "" if mask else f" ({names}{'' if r['confirmed'] else ', unconfirmed'})"
            start = (f"{p(r['within_pct'])} of {r['owner_jobs']} owner job{'' if r['owner_jobs'] == 1 else 's'} "
                     "started within "
                     f"{settings.policy.owner_start_minutes:g} min" if r["owner_jobs"] else "no owner jobs")
            nodes = f"{r['nodes']} node{'' if r['nodes'] == 1 else 's'}"
            click.echo(f"  {shown(r['label'])}{who}: {nodes}; lab {p(r['owner_pct'])}, "
                       f"guests {p(r['guest_pct'])}, idle {p(r['idle_pct'])}; {start}; "
                       f"{r['preempted']} preempted; {r['out_node_hours']:,.0f} node-hours out")
        for f in cl["flags"]:
            items = f.get("partitions") or f.get("condos") or []
            items = [shown(x) for x in items]
            words = {"new": "on the nodes, not in report.toml", "not_configured": "not in report.toml yet",
                     "partition_gone": "in report.toml, gone from the nodes",
                     "unconfirmed": "owner not confirmed",
                     "no_readings": "in report.toml, but the cluster has no node readings"}[f["kind"]]
            click.echo(f"  ! {words}: {', '.join(items)}")
    click.echo(f"wrote {len(paths)} files under {target} (readable only by you)"
               + ("; no summary, as --cluster or --condo leaves condos out" if summary is None else ""))
    if send:
        try:
            results = crun.send(owners, summary, settings, nomad_config, month, target, resend=resend)
        except ValueError as e:
            raise click.ClickException(str(e))
        for r in results:
            key = r["key"] if not mask else ("summary" if r["key"] == "summary"
                                             else shown(r["key"].split("/", 1)[1]))
            if r["status"] == "sent":
                to = "review" if r["review_of"] is not None else ("owner" if mask else ", ".join(r["to"] + r["cc"]))
                click.echo(f"  sent {key} to {to if mask else ', '.join(r['to'])}")
            elif r["status"] == "skipped":
                click.echo(f"  not sent {key}: {r['skip']}")
            elif r["status"] == "already sent":
                click.echo(f"  {key}: already sent {r.get('when', '')} (--resend sends it again)")
            else:
                click.echo(f"  FAILED {key}: {r.get('error')}")
        if any(r["status"] == "failed" for r in results):
            raise SystemExit(1)
    elif settings.delivery.reviewing or settings.delivery.summary_recipients():
        click.echo("not mailed (--send mails them)")


def _term_span(settings, term, since, until, now):
    """(t0, t1, name) of the term asked for: --from/--to (the last day
    included), else the last term that ended (--term last) or the one under
    way (--term current), by [report.labs] terms."""
    from nomad.condo import term as cterm
    if since or until:
        if not (since and until):
            raise click.UsageError("--from and --to go together")
        try:
            t0 = datetime.strptime(since, "%Y-%m-%d")
            t1 = datetime.strptime(until, "%Y-%m-%d") + timedelta(days=1)
        except ValueError:
            raise click.UsageError("--from and --to are YYYY-MM-DD")
        if t1 <= t0:
            raise click.UsageError("--to is before --from")
        a, b, name = cterm.term_of(settings.delivery.terms, t0)
        return t0, t1, (name if (a, b) == (t0, t1) else None)
    if term == "current":
        return cterm.term_of(settings.delivery.terms, now)
    return cterm.last_term(settings.delivery.terms, now)


@usage_report.group('labs', invoke_without_command=True)
@click.option('--term', type=click.Choice(['last', 'current']), default='last', show_default=True,
              help="The last term that ended, or the one under way (its figures so far).")
@click.option('--from', 'since', metavar='YYYY-MM-DD', help='Another period: its first day (with --to).')
@click.option('--to', 'until', metavar='YYYY-MM-DD', help='... and its last day.')
@click.option('--lab', 'only', multiple=True, help='Only this lab, by its group or name (repeat for several).')
@click.option('--condo-owners', is_flag=True, default=None,
              help='Labs that hold condos too (default: term_condo_owners; they get a monthly report).')
@click.option('--db', type=click.Path(dir_okay=False),
              help="Database (default: the hub's combined.db if there is one, else this host's).")
@click.option('--config', 'report_config', type=click.Path(dir_okay=False),
              help='report.toml (default: beside nomad.toml, else ~/.config/nomad, else /etc/nomad).')
@click.option('--out', type=click.Path(file_okay=False),
              help="Where to write them (default: [report.labs] term_out_dir, else the data "
                   "directory's reports/labs).")
@click.option('--format', 'formats', multiple=True, type=click.Choice(['html', 'pdf', 'json', 'md']),
              help="Formats to write (default: [report.labs] formats).")
@click.option('--send', is_flag=True, help='Mail them ([mail] in nomad.toml; review_to while it is set).')
@click.option('--resend', is_flag=True, help="Mail reports already sent for this term again.")
@click.option('--mask', is_flag=True, help='Print stand-ins for labs and PIs (for sharing the output).')
@click.pass_context
def usage_report_labs(ctx, term, since, until, only, condo_owners, db, report_config, out, formats, send,
                      resend, mask):
    """Each lab's term report for its PI, and a summary of every lab.

    \b
    nomad usage-report labs                       the last term that ended, written
    nomad usage-report labs --send                ... and mailed (review_to while it is set)
    nomad usage-report labs --term current --lab smith$
    nomad usage-report labs --from 2026-08-25 --to 2027-01-09
    sudo nomad usage-report labs timer --apply    make and mail them as each term begins

    A lab's report has its core-hours, GPU-hours, jobs and how they ended,
    waits, how much of the cores and memory its jobs asked for they used,
    and its storage, by cluster and for each member by NetID (name_members);
    and the term before, for comparison. Labs and their members are the lab
    check's ([console.labs] in nomad.toml); terms are [report.labs] terms.
    Labs that hold condos get a monthly report instead (--condo-owners adds
    them). The files are readable only by you.
    """
    if ctx.invoked_subcommand is not None:
        return
    from nomad.condo import branding as cbrand, pdf as cpdf, run as crun, term as cterm
    from nomad.usage import sources
    settings = _condo_settings(report_config, ctx.obj.get('config_target'), mask)
    now = datetime.now()
    t0, t1, name = _term_span(settings, term, since, until, now)
    if send and t1 > now:
        raise click.UsageError(f"{cterm.label(t0, t1, name)} isn't over until {cterm.day(t1)}: "
                               "its reports are sent once it is (without --send, they are written)")
    db_path = _usage_db(ctx, db)
    nomad_config = ctx.obj.get('config') or {}
    conn = sources.open_db(db_path)
    try:
        data = cterm.build(conn, settings, t0, t1, name=name, nomad_config=nomad_config,
                           only=list(only) or None, condo_owners=condo_owners, now=now)
    except (sqlite3.DatabaseError, ValueError) as e:
        if mask:
            raise click.ClickException("the lab reports couldn't be made (run without --mask to see why)")
        raise click.ClickException(str(e))
    finally:
        conn.close()
    fmts = list(formats) or settings.delivery.formats
    if "pdf" in fmts and not cpdf.available():
        click.echo("  (no PDF: fpdf2 isn't installed here; pip install 'nomad-hpc[report]')")
    brand = cbrand.read(nomad_config, settings.delivery.branding)
    for w in brand.warnings:
        click.echo(f"  (no logo: {w})")
    labs, summary = cterm.build_all(data, settings, fmts, brand)
    if data.get("partial"):
        # A summary of some labs would stand for the term's, and be sent.
        summary = None
    target = Path(out).expanduser() if out else cterm.default_out(settings, nomad_config)
    try:
        paths = crun.write(target, data["period"]["key"], labs, summary, fmts)
    except OSError as e:
        raise click.ClickException(f"{target}: {e.strerror or e}")
    stand_in: dict = {}

    def shown(lab_name):
        if not mask:
            return lab_name
        return stand_in.setdefault(lab_name, f"lab {len(stand_in) + 1}")
    per = data["period"]
    far = " so far" if per["so_far"] else ""
    head = f"{per['label']}{far} ({per['span']})" if per["name"] else f"{per['span']}{far}"
    click.echo(f"{head}: lab reports")
    if not data["reports"]:
        click.echo("  no lab to report on: none has a PI by [console.labs] in nomad.toml")
    for f in data["reports"]:
        t = f["total"]
        lab = f["lab"]

        def p(x):
            return "-" if x is None else f"{x:.0f}%"
        who = "" if mask else f" ({', '.join(lab['leaders'])})"
        space = sum(x["used_bytes"] for x in f["storage"]["paths"]) if f["storage"]["measured"] else None
        click.echo(f"  {shown(lab['name'])}{who}: {t['people']} of {f['members']['count']} ran jobs; "
                   f"{cterm.hours_with(t['core_hours'], 'core-hour')}, {cterm.hours_with(t['gpu_hours'], 'GPU-hour')}; "
                   f"{cterm.failed_line(t)}; CPU used {p(t['cpu_used_pct'])}, "
                   f"memory used {p(t['memory_used_pct'])}; storage "
                   + ("not measured" if space is None else cterm._bytes(space) if space else "none"))
    condo = [x for x in data["left_out"] if x["why"] == "condo"]
    if condo:
        names = "" if mask else ": " + ", ".join(x["name"] for x in condo)
        click.echo(f"  not here: {len(condo)} lab{'' if len(condo) == 1 else 's'} holding condos{names} "
                   "(monthly reports; --condo-owners adds them)")
    quiet = [x for x in data["left_out"] if x["why"] == "quiet"]
    if quiet:
        names = "" if mask else ": " + ", ".join(x["name"] for x in quiet)
        click.echo(f"  no report: {len(quiet)} lab{'' if len(quiet) == 1 else 's'} with no job all term that "
                   f"{cterm.quiet_words(data, len(quiet))}{names} (--lab writes one anyway)")
    if data.get("shared_people"):
        k = data["shared_people"]
        click.echo(f"  {k} {'person is' if k == 1 else 'people are'} in more than one of these labs and "
                   f"count{'s' if k == 1 else ''} in each")
    click.echo(f"wrote {len(paths)} files under {target} (readable only by you)"
               + ("; no summary, as --lab leaves labs out" if summary is None else ""))
    if not data.get("partial"):
        gone = cterm.clear_stale(target, data["period"]["key"], paths)
        if gone:
            folders = len({p.parent for p in gone})
            click.echo(f"removed this term's earlier files of {folders} lab{'' if folders == 1 else 's'} "
                       "with no report now")
    if send:
        plan = cterm.plan_mail(labs, summary, settings, data)
        try:
            results = crun.send(labs, summary, settings, nomad_config, per["key"], target, resend=resend,
                                plan=plan)
        except ValueError as e:
            raise click.ClickException(str(e))
        by_key = {f["lab"]["group"]: f["lab"]["name"] for f in data["reports"]}
        for r in results:
            k = "summary" if r["key"] == "summary" else shown(by_key.get(r["key"], r["key"]))
            if r["status"] == "sent":
                click.echo(f"  sent {k} to " + ("review" if mask and r["review_of"] is not None
                                                else "the PI" if mask else ", ".join(r["to"])))
            elif r["status"] == "skipped":
                click.echo(f"  not sent {k}: {r['skip']}")
            elif r["status"] == "already sent":
                click.echo(f"  {k}: already sent {r.get('when', '')} (--resend sends it again)")
            else:
                click.echo(f"  FAILED {k}: {r.get('error')}")
        if any(r["status"] == "failed" for r in results):
            raise SystemExit(1)
    elif per["so_far"]:
        click.echo("not mailed: the term isn't over")
    else:
        click.echo("not mailed (--send mails them)")


def _term_timer_units(nomad_exe: str, config: str | None, account: str, terms, at: str) -> tuple[str, str]:
    """The service and timer of `labs timer`: on the first day of each term,
    the reports of the term that ended."""
    run = f"{nomad_exe}" + (f" -c {config}" if config else "") + " usage-report labs --send"
    service = ("[Unit]\nDescription=NOMAD lab reports, each term\nAfter=network-online.target\n\n"
               f"[Service]\nType=oneshot\nUser={account}\nExecStart={run}\n")
    when = "".join(f"OnCalendar=*-{m:02d}-{d:02d} {at}\n" for m, d, _ in terms)
    days = ", ".join(f"{m:02d}-{d:02d}" for m, d, _ in terms)
    timer = (f"[Unit]\nDescription=NOMAD lab reports, as each term begins ({days})\n\n"
             f"[Timer]\n{when}Persistent=true\n\n[Install]\nWantedBy=timers.target\n")
    return service, timer


@usage_report_labs.command('timer')
@click.option('--user', 'account', help='The account the reports run as (default: nomad, if there is one).')
@click.option('--at', 'at', default='07:30', show_default=True,
              help="The time of day, on the first day of each term (after the night's sync).")
@click.option('--config', 'report_config', type=click.Path(dir_okay=False),
              help='report.toml, for its terms (default: as `nomad usage-report labs` finds it).')
@click.option('--apply', is_flag=True, help='Install and start it (as root).')
@click.option('--force', is_flag=True, help='Replace a timer installed with other settings.')
@click.pass_context
def usage_report_labs_timer(ctx, account, at, report_config, apply, force):
    """A systemd timer that makes and mails each lab's report for the term
    that ended, on the first day of the next (the days in [report.labs]
    terms; run it again after changing them).

    It runs `nomad usage-report labs --send` as the nomad account (or
    --user), with the nomad.toml in use: while review_to is set, everything
    goes there. Without --apply it prints the two files.
    """
    import os
    import pwd
    import re
    import shutil
    import subprocess
    if not re.match(r"^([01]\d|2[0-3]):[0-5]\d$", at or ""):
        raise click.UsageError("--at is a time of day, HH:MM")
    settings = _condo_settings(report_config, ctx.obj.get('config_target'))
    if account is None:
        try:
            pwd.getpwnam("nomad")
            account = "nomad"
        except KeyError:
            if apply:
                raise click.ClickException("there is no nomad account here: say which account makes "
                                           "the reports with --user (not root)")
            account = pwd.getpwuid(os.geteuid()).pw_name
            click.echo(f"(no nomad account here: written for {account}; --user names another)")
    else:
        if any(ch in account for ch in "\n\r"):
            raise click.UsageError("--user is one line")
        try:
            pwd.getpwnam(account)
        except KeyError:
            raise click.ClickException(f"no account {account} here")
    _unit_safe(account, "--user")
    exe = Path(sys.executable).with_name("nomad")
    nomad_exe = _unit_safe(str(exe) if exe.exists() else (shutil.which("nomad") or "nomad"), "nomad")
    target = Path(ctx.obj.get('config_target') or resolve_config_path()).expanduser()
    config = _unit_safe(str(target.resolve()), "nomad.toml") if target.exists() else None
    if config and not _readable_by(Path(config), account):
        msg = f"{account} can't read {config}, so the reports would fail"
        if apply:
            raise click.ClickException(msg + " (make it readable by that account, or --user another)")
        click.echo(f"(note: {msg})")
    service, timer = _term_timer_units(nomad_exe, config, account, settings.delivery.terms, at)
    unit_dir = Path("/etc/systemd/system")
    paths = {unit_dir / "nomad-lab-reports.service": service, unit_dir / "nomad-lab-reports.timer": timer}
    if not apply:
        for p, text in paths.items():
            click.echo(f"# {p}")
            click.echo(text)
        click.echo("Install with --apply (as root), or by hand:")
        click.echo("  sudo systemctl daemon-reload")
        click.echo("  sudo systemctl enable --now nomad-lab-reports.timer")
        return
    if not shutil.which("systemctl"):
        run = service.split("ExecStart=", 1)[1].strip()
        hh, mm = at.split(":")
        lines = "\n".join(f"  {int(mm)} {int(hh)} {d} {m} * {run}" for m, d, _ in settings.delivery.terms)
        raise click.ClickException(f"no systemctl here: run it from cron instead, as {account}:\n{lines}")
    if os.geteuid() != 0:
        raise click.ClickException("--apply writes to /etc/systemd/system: run it as root (sudo)")
    same = [p for p, text in paths.items() if p.exists() and _unit_settings(p.read_text()) == _unit_settings(text)]
    other = [p for p, text in paths.items() if p.exists() and p not in same]
    if other and not force:
        raise click.ClickException(f"{', '.join(map(str, other))} already there with other settings "
                                   "(--force replaces it; without --apply this prints the new one)")
    for p, text in paths.items():
        if p not in same:
            p.write_text(text)
            p.chmod(0o644)
    for cmd in (["systemctl", "daemon-reload"], ["systemctl", "enable", "--now", "nomad-lab-reports.timer"]):
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            raise click.ClickException(f"{' '.join(cmd)}: {(r.stderr or r.stdout).strip()}")
    click.echo("already installed; enabled" if len(same) == len(paths) else "installed and enabled")
    r = subprocess.run(["systemctl", "list-timers", "nomad-lab-reports.timer", "--no-pager"],
                       capture_output=True, text=True)
    lines = r.stdout.strip().splitlines()
    if lines:
        click.echo(lines[1] if len(lines) > 1 else lines[0])


@usage_report_condos.command('init')
@click.option('--cluster', 'clusters', multiple=True, help='Only this cluster (repeat for several).')
@click.option('--db', type=click.Path(dir_okay=False), help="Database (default: as for the reports).")
@click.option('--config', 'report_config', type=click.Path(dir_okay=False),
              help='report.toml to add to (default: as for the reports).')
@click.option('--apply', is_flag=True, help='Add the draft to report.toml (a copy of the file is kept first).')
@click.option('--mask', is_flag=True, help='Print counts instead of the draft (for sharing the output).')
@click.option('--no-input', is_flag=True, help="Don't ask how the reports go out (in a terminal, --apply asks).")
@click.pass_context
def usage_report_condos_init(ctx, clusters, db, report_config, apply, mask, no_input):
    """Draft each cluster's condos into report.toml from the nodes' partitions.

    A condo is a partition whose nodes all sit in a guest partition (one
    named like "condo", or guest_partitions in report.toml); its owner is
    guessed from its name (owner_patterns: smith, smithlab, smith_lab ->
    a NetID ending in "smith") and from the lab groups of the people who
    ran in it. Check each, then set confirmed = true.
    Without --apply the draft is printed, and nothing changes. With it, in
    a terminal, it also asks how the reports go out (the owners' mail
    domain, who reviews them first, the sender) for those not set yet.
    """
    from nomad.condo import config as ccfg, discover
    from nomad.config import read_toml
    from nomad.config.access import access_from
    from nomad.usage import sources
    settings = _condo_settings(report_config, ctx.obj.get('config_target'), mask, new_ok=True)
    path = settings.path or ccfg.load(None, ctx.obj.get('config_target')).path
    existing_text = path.read_text() if path and path.exists() else ""
    try:
        existing = read_toml(path) if existing_text else {}
    except (OSError, ValueError) as e:
        raise click.ClickException(f"{path}: {e}")
    db_path = _usage_db(ctx, db)
    acc = access_from(ctx.obj.get('config') or {}, log=False)
    conn = sources.open_db(db_path)
    layouts = []
    try:
        for site in discover.node_sites(conn):
            name = site if site is not None else discover.local_name(settings, ctx.obj.get('config') or {})
            cc = settings.cluster(name)
            found = discover.find(discover.read_nodes(conn, site), cc.guest_partitions)
            # --cluster limits which condos are drafted; every cluster still
            # gets its section, so the usage report finds them all.
            if clusters and name not in clusters:
                layouts.append((name, found, None))
                continue
            condos = []
            for part in found.condos:
                condos.append((part, discover.guess_owners(
                    conn, part, acc, site, settings.delivery.owner_patterns,
                    settings.delivery.netid_max_length)))
            layouts.append((name, found, condos))
    finally:
        conn.close()
    if not layouts:
        raise click.ClickException("no node readings in this database: nothing to find condos in")
    text, said = discover.draft(existing_text, existing, layouts, settings)
    try:
        ccfg.from_dict(read_toml_text(existing_text + text))
    except (ValueError, ccfg.CondoConfigError) as e:
        raise click.ClickException(f"the draft wouldn't read ({e}); report.toml is unchanged")
    if mask:
        for name, found, condos in layouts:
            if condos is None:
                continue
            owners = sum(1 for _, g in condos if g.owners)
            two = sum(1 for _, g in condos if len(g.owners) > 1)
            disagree = sum(1 for _, g in condos if g.disagree)
            click.echo(f"{name}: {len(found.guest_partitions)} guest partition(s), {len(condos)} condos, "
                       f"an owner guessed for {owners}" + (f" ({two} with two owners)" if two else "")
                       + (f"; the name and the users disagree for {disagree}" if disagree else ""))
    elif not apply:
        click.echo(text)
    if not apply:
        click.echo(f"(not written: --apply adds this to {path})")
        return
    if path.exists():
        backup = path.with_name(f"{path.name}.bak-{datetime.now():%Y%m%d-%H%M%S}")
        from nomad.usage.run import private_file
        with private_file(backup) as f:
            f.write(existing_text)
        with open(path, "a", encoding="utf-8") as f:
            f.write(text)
        click.echo(f"added to {path} ({'; '.join(said)}); the old file is {backup}")
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        from nomad.usage.run import private_file
        with private_file(path) as f:
            f.write(text.lstrip("\n"))
        click.echo(f"wrote {path} ({'; '.join(said)}), readable only by you")
    if not no_input and not mask and sys.stdin.isatty() and sys.stdout.isatty():
        _ask_delivery(path)
    click.echo("Next:")
    click.echo("  1. check each owner, then confirm it: nomad usage-report condos set --confirm NAME --apply")
    click.echo("     (or in the Console: Settings > Condo reports)")
    click.echo("  2. look at last month's reports: nomad usage-report condos")
    click.echo("  3. send them on the 1st: nomad usage-report condos timer --apply (as root)")
    click.echo("  what is left at any time: nomad usage-report condos status")


def _ask_delivery(path):
    """In a terminal: the [report.labs] settings a first setup needs, those
    not set yet; written through condos set's own checks."""
    from nomad.condo import config as ccfg, edit as cedit
    try:
        d = ccfg.load(path).delivery
    except ccfg.CondoConfigError:
        return
    questions = [
        ("mail_domain", not d.mail_domain, "Owners' mail domain (an owner's address is NETID@this)"),
        ("review_to", not d.review_to, "Send every report here first, for review (addresses, commas "
                                       "between; blank: straight to owners once confirmed)"),
        ("send_from", not d.send_from, "Sender, e.g. Research Computing <rc@example.edu> "
                                       "(blank: [mail] from in nomad.toml)"),
        ("contact", not d.contact, "A line at the foot of each report, e.g. Questions: rc@example.edu"),
    ]
    asked = [q for q in questions if q[1]]
    if not asked:
        return
    click.echo()
    click.echo("How the reports go out ([report.labs]; Enter leaves one unset):")
    labs = {}
    for key, _, words in asked:
        while True:
            v = click.prompt(f"  {words}", default="", show_default=False).strip()
            if not v:
                if key == "review_to":
                    click.echo("    (no review: once an owner is confirmed, --send mails their report "
                               "straight to them)")
                break
            value = cedit.parse_value(key, v)
            try:
                cedit.plan(path, cedit.Changes(labs={key: value}))   # this answer alone
            except cedit.EditError as e:
                click.echo(f"    {e}; again, or Enter to leave it")
                continue
            labs[key] = value
            break
    if not labs:
        return
    try:
        plan = cedit.plan(path, cedit.Changes(labs=labs))
    except cedit.EditError as e:
        click.echo(f"  not written: {e}")
        click.echo("  set them later with: nomad usage-report condos set --labs KEY=VALUE --apply")
        return
    click.echo(plan.diff.rstrip("\n"))
    if click.confirm("  Write these?", default=True):
        try:
            cedit.save(plan)
        except cedit.EditError as e:
            click.echo(f"  not written: {e}")


@usage_report_condos.command('set')
@click.option('--config', 'report_config', type=click.Path(dir_okay=False),
              help='report.toml (default: as for the reports).')
@click.option('--labs', 'labs', multiple=True, metavar='KEY=VALUE',
              help='A [report.labs] setting (lists as A,B). Repeat for several.')
@click.option('--policy', 'policy', multiple=True, metavar='KEY=VALUE',
              help='A [report.policy] setting. Repeat for several.')
@click.option('--confirm', multiple=True, metavar='A,B', help='Set confirmed = true on these condos.')
@click.option('--unconfirm', multiple=True, metavar='A,B', help='Set confirmed = false on these condos.')
@click.option('--owner', 'owner', multiple=True, metavar='CONDO=NETID[,NETID]',
              help="Set a condo's owner (two or more: a list). Repeat for several condos.")
@click.option('--apply', is_flag=True, help='Write it (a copy of the file is kept first).')
@click.option('--mask', is_flag=True, help='Print counts instead of the changes (for sharing the output).')
@click.pass_context
def usage_report_condos_set(ctx, report_config, labs, policy, confirm, unconfirm, owner, apply, mask):
    """Change the condo settings in report.toml: [report.labs] and
    [report.policy] values, owners, and which condos are confirmed.

    \b
    nomad usage-report condos set --labs mail_domain=example.edu --labs review_to=rc@example.edu
    nomad usage-report condos set --confirm smith,jones --owner lee=klee,dkim --apply

    Without --apply it shows what would change, and writes nothing. The file
    keeps its owner and permissions; nothing is written unless the result
    reads as condo settings. A condo is NAME, or CLUSTER/NAME when two
    clusters have one of that name.
    """
    from nomad.condo import config as ccfg, edit as cedit
    try:
        changes = cedit.Changes(
            labs=cedit.parse_pairs(labs, "--labs"), policy=cedit.parse_pairs(policy, "--policy"),
            confirm=[x.strip() for x in ",".join(confirm).split(",") if x.strip()],
            unconfirm=[x.strip() for x in ",".join(unconfirm).split(",") if x.strip()])
        for item in owner:
            name, sep, people = item.partition("=")
            if not sep or not name.strip():
                raise cedit.EditError(f"--owner {item!r}: CONDO=NETID[,NETID]")
            changes.owners[name.strip()] = [p.strip() for p in people.split(",") if p.strip()]
    except cedit.EditError as e:
        raise click.ClickException(str(e))
    if changes.empty():
        raise click.UsageError("nothing to change: give --labs, --policy, --confirm, --unconfirm or --owner")
    path = Path(report_config).expanduser() if report_config else \
        ccfg.load(None, ctx.obj.get('config_target')).path
    try:
        plan = cedit.plan(path, changes)
    except cedit.EditError as e:
        raise click.ClickException("report.toml: a setting doesn't read (run without --mask to see which)"
                                   if mask else str(e))
    if not plan.changed:
        click.echo("nothing to change: report.toml already says so")
        return
    if mask:
        n = sum(1 for line in plan.diff.splitlines() if line.startswith("+") and not line.startswith("+++"))
        click.echo(f"{n} line{'s' if n != 1 else ''} would change in {path}")
    else:
        click.echo(plan.diff.rstrip("\n"))
    if not apply:
        click.echo("(not written: --apply writes it)")
        return
    try:
        backup = cedit.save(plan)
    except cedit.EditError as e:
        raise click.ClickException(str(e))
    click.echo(f"written; the old file is {backup}")
    d = plan.settings.delivery
    click.echo(f"review_to: {', '.join(d.review_to) or '(none: reports go to their owners)'}")
    every = [(cname, c) for cname, cc in sorted(plan.settings.clusters.items()) for c in cc.condos.values()]
    for i, (cname, c) in enumerate(every, 1):
        who = f"condo {i}" if mask else f"{cname}/{c.name}: {', '.join(c.owners) or '(no owner)'}"
        click.echo(f"  {who}{'' if c.confirmed else '  (not confirmed)'}")


def _condo_status(ctx, db=None, report_config=None):
    """(items, settings, database path) of what is left to set up."""
    from nomad.condo import config as ccfg, status as cstatus
    from nomad.usage import sources
    problem = None
    try:
        settings = ccfg.load(report_config, ctx.obj.get('config_target'))
    except ccfg.CondoConfigError as e:
        problem = str(e)
        from nomad.usage.config import default_path
        settings = ccfg.Settings(path=Path(report_config).expanduser() if report_config
                                 else default_path(ctx.obj.get('config_target')))
    db_path = None
    conn = None
    try:
        db_path = _usage_db(ctx, db, need=False, say=False)
        conn = sources.open_db(db_path) if db_path else None
        items = cstatus.check(conn, settings, ctx.obj.get('config') or {}, problem=problem)
    except (OSError, sqlite3.Error) as e:
        where = db_path or "the database"
        denied = isinstance(e, PermissionError) or "unable to open" in str(e)
        if denied:
            # The hub's database is often the nomad account's alone.
            raise click.ClickException(f"{where} can't be read here ({getattr(e, 'strerror', None) or e}); "
                                       "run this as the account that owns it (sudo -u nomad ...)")
        if "locked" in str(e):
            raise click.ClickException(f"{where} is busy (a sync writing it?): try again in a minute")
        raise click.ClickException(f"{where} can't be read: {e}")
    finally:
        if conn is not None:
            conn.close()
    return items, settings, db_path


@usage_report_condos.command('idle')
@click.option('--month', metavar='YYYY-MM', help='The month (default: last month).')
@click.option('--cluster', 'clusters', multiple=True, help='Only this cluster (repeat for several).')
@click.option('--condo', 'only', multiple=True, help='Only this condo (repeat for several).')
@click.option('--db', type=click.Path(dir_okay=False), help="Database (default: as for the reports).")
@click.option('--config', 'report_config', type=click.Path(dir_okay=False),
              help='report.toml (default: as for the reports).')
@click.option('--json', 'as_json', is_flag=True, help='As JSON.')
@click.option('--mask', is_flag=True, help='Stand-ins for condo names (for sharing the output).')
@click.pass_context
def usage_report_condos_idle(ctx, month, clusters, only, db, report_config, as_json, mask):
    """Idle condo capacity while jobs that would have fit waited elsewhere.

    \b
    nomad usage-report condos idle                    last month
    nomad usage-report condos idle --month 2026-09 --json

    Elsewhere: in partitions that don't reach the condo's nodes. Would have
    fit: one node's cores, memory and GPUs free at that moment, within
    guest_max_days. Counts and hours only. The figures are the opportunity
    at each moment, not a simulation of what would have happened.
    """
    import json as _json
    from nomad.condo import idle as cidle
    from nomad.usage import sources
    month = _condo_month(month)
    settings = _condo_settings(report_config, ctx.obj.get('config_target'), mask)
    conn = sources.open_db(_usage_db(ctx, db))
    try:
        data = cidle.build(conn, settings, month, nomad_config=ctx.obj.get('config') or {},
                           clusters=list(clusters) or None, only=list(only) or None)
    except (sqlite3.DatabaseError, ValueError) as e:
        raise click.ClickException(str(e))
    finally:
        conn.close()
    stand_in: dict = {}

    def shown(name):
        return stand_in.setdefault(name, f"condo {len(stand_in) + 1}") if mask else name
    if as_json:
        if mask:
            for cl in data["clusters"]:
                for r in cl["condos"]:
                    r["condo"] = r["label"] = shown(r["condo"])
        click.echo(_json.dumps(data, indent=2))
        return

    def h(x):
        return "-" if x is None else f"{x:,.0f}"
    click.echo(f"{data['month_name']}: idle condo capacity while jobs waited elsewhere "
               f"(guest jobs up to {data['guest_max_days']:g} days)")
    for cl in data["clusters"]:
        if not cl["condos"]:
            click.echo(f"{cl['label']}: no condos")
            continue
        click.echo(f"{cl['label']}: {cl['earlier_jobs_any']} job"
                   f"{'' if cl['earlier_jobs_any'] == 1 else 's'} waiting elsewhere could have started "
                   "earlier on a condo")
        for r in cl["condos"]:
            pct = r["usable_pct_of_open"]
            share = r["stretch_share_pct"]
            shut = r["idle_core_hours"] - r["open_core_hours"]
            click.echo(f"  {shown(r['label'])}: {r['nodes']} node{'' if r['nodes'] == 1 else 's'}, idle {h(r['idle_core_hours'])} core-hours"
                       + (f" ({r['idle_pct']:.0f}%)" if r["idle_pct"] is not None else "")
                       + (f", {h(shut)} of them on nodes taking no jobs (draining, reserved)" if shut >= 1 else "")
                       + f"; {h(r['usable_core_hours'])} wanted by a waiting job"
                       + (f" ({pct:.0f}% of the open ones)" if pct is not None else "")
                       + f", over {h(r['hours_with_taker'])} hours")
            if r["earlier_jobs"]:
                click.echo(f"    {r['earlier_jobs']} job{'' if r['earlier_jobs'] == 1 else 's'} could have "
                           f"started earlier, by a median {r['earlier_hours_median']:g} h (at most "
                           f"{h(r['earlier_hours_total'])} job-hours in all)"
                           + (f"; {r['reason_unknown']} without a recorded waiting reason"
                              if r["reason_unknown"] else ""))
            lo = r["left_out"]
            out = [f"{v} {k.replace('_', ' ')}" for k, v in lo.items() if v]
            if out:
                click.echo(f"    left out: {', '.join(out)}")
            if r["idle_node_hours"]:
                click.echo(f"    wholly idle and open {h(r['idle_node_hours'])} node-hours; in stretches of "
                           + ", ".join(f">= {k} h: {v:.0f}%" for k, v in share.items() if v is not None)
                           + (f"; half in stretches of {r['stretch_median_hours']:g} h or more"
                              if r["stretch_median_hours"] is not None else ""))


@usage_report_condos.command('status')
@click.option('--db', type=click.Path(dir_okay=False), help="Database (default: as for the reports).")
@click.option('--config', 'report_config', type=click.Path(dir_okay=False),
              help='report.toml (default: as for the reports).')
@click.option('--mask', is_flag=True, help='Counts instead of condo and owner names (for sharing the output).')
@click.pass_context
def usage_report_condos_status(ctx, db, report_config, mask):
    """What is left to set up before the reports go out as meant.

    Condo partitions on the nodes that report.toml doesn't list, condos it
    lists that are gone, owners not confirmed, reports without an address or
    a sender, and the monthly timer; then what is worth knowing (review mode,
    no PDF). The Console's Settings > Condo reports shows the same list.
    """
    items, settings, db_path = _condo_status(ctx, db, report_config)
    click.echo(f"condo reports: {settings.path}" + (f", nodes from {db_path}" if db_path else ", no database"))
    if not items:
        click.echo(click.style("✓ nothing left to set up", fg='green'))
        return
    for it in items:
        mark = click.style("!", fg='yellow') if it.level == "todo" else "·"
        click.echo(f"  {mark} {it.masked if mask else it.text}")
        if it.how and not mask:
            click.echo(f"      {it.how}")
    todo = sum(1 for i in items if i.level == "todo")
    click.echo(f"{todo} to do" if todo else "nothing to do; notes only")


def _unit_settings(text: str) -> list[str]:
    """A unit's settings that decide what runs and when (its Description
    and After lines aside), to tell a unit set up by hand from another."""
    return sorted(line.strip() for line in text.splitlines()
                  if line.strip() and not line.lstrip().startswith(("Description=", "After=", "#", ";")))


def _unit_safe(value: str, what: str) -> str:
    """A path or name written into a unit: systemd splits ExecStart at
    spaces and expands % and $ in it, and a line break would add a line."""
    bad = [ch for ch in value if ch.isspace() or ord(ch) < 32 or ch in '%$"\'\\;']
    if bad:
        raise click.ClickException(f"{what} {value!r} has {bad[0]!r} in it, which a systemd unit would "
                                   "read otherwise: use a path without spaces, quotes, %, $ or ;")
    return value


def _readable_by(path: Path, account: str) -> bool:
    """Whether ``account`` can read ``path``: the file by its mode, and every
    folder above it by its search bit (os.getgrouplist knows directory
    groups that grp.getgrall doesn't list)."""
    import os
    import pwd
    pw = pwd.getpwnam(account)
    if pw.pw_uid == 0:
        return True
    try:
        groups = set(os.getgrouplist(account, pw.pw_gid))
    except OSError:
        groups = {pw.pw_gid}

    def allowed(st, owner_bit, group_bit, other_bit):
        if st.st_uid == pw.pw_uid:
            return bool(st.st_mode & owner_bit)
        if st.st_gid in groups:
            return bool(st.st_mode & group_bit)
        return bool(st.st_mode & other_bit)
    path = Path(path).resolve()
    for folder in reversed(path.parents):
        if not allowed(folder.stat(), 0o100, 0o010, 0o001):
            return False
    return allowed(path.stat(), 0o400, 0o040, 0o004)


def _timer_units(nomad_exe: str, config: str | None, account: str, when: str) -> tuple[str, str]:
    """The service and the timer, as `condos timer` installs them."""
    run = f"{nomad_exe}" + (f" -c {config}" if config else "") + " usage-report condos --send"
    service = ("[Unit]\nDescription=NOMAD condo reports\nAfter=network-online.target\n\n"
               f"[Service]\nType=oneshot\nUser={account}\nExecStart={run}\n")
    said = "on the 1st" if when == "*-*-01 07:00" else when
    timer = (f"[Unit]\nDescription=NOMAD condo reports, {said}\n\n"
             f"[Timer]\nOnCalendar={when}\nPersistent=true\n\n"
             "[Install]\nWantedBy=timers.target\n")
    return service, timer


@usage_report_condos.command('timer')
@click.option('--user', 'account', help='The account the reports run as (default: nomad, if there is one).')
@click.option('--at', 'when', default='*-*-01 07:00', show_default=True,
              help='When, as systemd writes it (OnCalendar): after the night\'s sync on the 1st.')
@click.option('--apply', is_flag=True, help='Install and start it (as root).')
@click.option('--force', is_flag=True, help='Replace a timer installed with other settings.')
@click.pass_context
def usage_report_condos_timer(ctx, account, when, apply, force):
    """A systemd timer that makes and mails last month's reports on the 1st.

    It runs `nomad usage-report condos --send` as the nomad account (or
    --user), with the nomad.toml in use: while review_to is set, everything
    goes there. A timer set up with the same settings is left as it is.
    Without --apply it prints the two files and how to install them.
    """
    import os
    import pwd
    import shutil
    import subprocess
    if any(ch in (when + (account or "")) for ch in "\n\r"):
        raise click.UsageError("--at and --user are one line")
    if account is None:
        try:
            pwd.getpwnam("nomad")
            account = "nomad"
        except KeyError:
            if apply:
                raise click.ClickException("there is no nomad account here: say which account makes "
                                           "the reports with --user (not root)")
            account = pwd.getpwuid(os.geteuid()).pw_name
            click.echo(f"(no nomad account here: written for {account}; --user names another)")
    else:
        try:
            pwd.getpwnam(account)
        except KeyError:
            raise click.ClickException(f"no account {account} here")
    if shutil.which("systemd-analyze"):
        r = subprocess.run(["systemd-analyze", "calendar", when], capture_output=True, text=True)
        if r.returncode != 0:
            raise click.ClickException(f"--at {when!r}: systemd doesn't read it ({(r.stderr or r.stdout).strip()})")
    _unit_safe(account, "--user")
    exe = Path(sys.executable).with_name("nomad")
    nomad_exe = _unit_safe(str(exe) if exe.exists() else (shutil.which("nomad") or "nomad"), "nomad")
    target = Path(ctx.obj.get('config_target') or resolve_config_path()).expanduser()
    config = _unit_safe(str(target.resolve()), "nomad.toml") if target.exists() else None
    if config and not _readable_by(Path(config), account):
        msg = f"{account} can't read {config}, so the reports would fail on the 1st"
        if apply:
            raise click.ClickException(msg + " (make it readable by that account, or --user another)")
        click.echo(f"(note: {msg})")
    service, timer = _timer_units(nomad_exe, config, account, when)
    unit_dir = Path("/etc/systemd/system")
    paths = {unit_dir / "nomad-condo-reports.service": service, unit_dir / "nomad-condo-reports.timer": timer}
    if not apply:
        for p, text in paths.items():
            click.echo(f"# {p}")
            click.echo(text)
        click.echo("Install with --apply (as root), or by hand:")
        click.echo("  sudo systemctl daemon-reload")
        click.echo("  sudo systemctl enable --now nomad-condo-reports.timer")
        return
    if not shutil.which("systemctl"):
        run = service.split("ExecStart=", 1)[1].strip()
        raise click.ClickException(f"no systemctl here: run it from cron on the 1st instead, as {account}:\n"
                                   f"  0 7 1 * * {run}")
    if os.geteuid() != 0:
        raise click.ClickException("--apply writes to /etc/systemd/system: run it as root (sudo)")
    # A unit set up by hand with the same settings (another Description, say)
    # is the same timer.
    same = [p for p, text in paths.items() if p.exists() and _unit_settings(p.read_text()) == _unit_settings(text)]
    other = [p for p, text in paths.items() if p.exists() and p not in same]
    if other and not force:
        raise click.ClickException(f"{', '.join(map(str, other))} already there with other settings "
                                   "(--force replaces it; without --apply this prints the new one)")
    for p, text in paths.items():
        if p not in same:
            p.write_text(text)
            p.chmod(0o644)
    for cmd in (["systemctl", "daemon-reload"], ["systemctl", "enable", "--now", "nomad-condo-reports.timer"]):
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            raise click.ClickException(f"{' '.join(cmd)}: {(r.stderr or r.stdout).strip()}")
    click.echo("already installed; enabled" if len(same) == len(paths) else "installed and enabled")
    r = subprocess.run(["systemctl", "list-timers", "nomad-condo-reports.timer", "--no-pager"],
                       capture_output=True, text=True)
    if r.stdout.strip():
        click.echo(r.stdout.strip().splitlines()[1] if len(r.stdout.strip().splitlines()) > 1 else r.stdout.strip())


def read_toml_text(text: str) -> dict:
    """TOML text as nomad reads files (tomllib, else toml)."""
    try:
        import tomllib
    except ImportError:            # Python 3.10
        import toml
        return toml.loads(text)
    return tomllib.loads(text)


@cli.group('config')
def config_group():
    """nomad.toml: does it read, and if not, where it goes wrong.

    \b
    nomad config check              the file nomad reads here
    nomad -c FILE config check      another file
    """


@config_group.command('check')
@click.pass_context
def config_check(ctx):
    """Whether nomad.toml reads; if not, the line and what is wrong there.

    A file that can't be read is not used at all: nomad runs with none of its
    settings (database, collectors, roles, labs), and the Console shows no
    PIs or labs. Exit status 1 then, 0 otherwise. Run it after editing the
    file by hand.
    """
    from nomad.config import ConfigError, read_toml
    from nomad.config.access import access_from
    from nomad.config.problems import excerpt_lines, unreadable
    target = Path(ctx.obj.get('config_target') or resolve_config_path()).expanduser()
    if not target.exists():
        click.echo(f"No nomad.toml at {target}: nomad uses its packaged defaults. "
                   "Create one with `nomad init`.")
        return
    lenient = None
    try:
        data = read_toml(target, strict=True)
    except (ConfigError, OSError) as exc:
        err = exc if isinstance(exc, ConfigError) else unreadable(target, exc)
        try:
            lenient = read_toml(target) if isinstance(exc, ConfigError) else None
        except (ConfigError, OSError):
            lenient = None
        if lenient is None:
            click.echo(click.style(f"✗ {err.path} can't be read", fg='red', bold=True))
            click.echo(f"  {err.short}")
            for line in excerpt_lines(err):
                click.echo(line)
            click.echo("  Until it reads, nomad runs without it: none of its settings apply "
                       "(database, collectors, roles, labs), and the Console shows no PIs "
                       "or labs. Fix the file and run this again.")
            ctx.exit(1)
        click.echo(click.style(f"⚠ {err.path}: {err.short}", fg='yellow'))
        for line in excerpt_lines(err):
            click.echo(line)
        click.echo("  nomad reads it anyway, with the older toml parser; please fix it.")
        data = lenient
    else:
        click.echo(click.style(f"✓ {target} reads", fg='green'))
    sections = sorted(k for k, v in data.items() if isinstance(v, dict))
    if sections:
        click.echo(f"  sections: {', '.join(sections)}")
    for problem in access_from(data, log=False).problems:
        click.echo(click.style(f"  ! {problem}", fg='yellow'))
    from nomad.config.problems import quoted_switches
    try:
        text = target.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        text = ""
    for problem in quoted_switches(data, text):
        click.echo(click.style(f"  ! {problem}", fg='yellow'))
    from nomad.impact import impact_from
    for problem in impact_from(data).problems:
        click.echo(click.style(f"  ! {problem}", fg='yellow'))
    from nomad.edu.login_node import config_problems as _login_node_problems
    for problem in _login_node_problems(data):
        click.echo(click.style(f"  ! {problem}", fg='yellow'))
    from nomad.notices import config_problems as _notices_problems
    for problem in _notices_problems(data):
        click.echo(click.style(f"  ! {problem}", fg='yellow'))
    from nomad.licenses import config_problems as _licenses_problems
    for problem in _licenses_problems(data):
        click.echo(click.style(f"  ! {problem}", fg='yellow'))
    from nomad.sync_timer import config_problems as _sync_timer_problems
    for problem in _sync_timer_problems(data):
        click.echo(click.style(f"  ! {problem}", fg='yellow'))
    from nomad.edu.scoring import read_weights
    edu = data.get('edu') if isinstance(data.get('edu'), dict) else {}
    for problem in read_weights(edu.get('weights'))[1]:
        click.echo(click.style(f"  ! {problem}", fg='yellow'))
    _config_check_policy_watch(data)
    _config_check_usernames(data)
    _config_check_condos(ctx)


def _config_check_usernames(data):
    """[usernames] (1.70.0): how many people have other usernames, and its
    problems (counts only: the names stay in the file)."""
    if not isinstance(data, dict) or "usernames" not in data:
        return
    from nomad import people
    found, problems = people.parse(data)
    if found:
        n = len(found)
        sites = sorted({s for m in found.values() for s in m})
        click.echo(f"  usernames: {n} {'person has' if n == 1 else 'people have'} another username "
                   f"at {', '.join(sites)}")
    if problems:
        # Counts only here (its output travels in logs); `nomad sync` says which, on the hub.
        click.echo(click.style(f"  ! [usernames]: {len(problems)} entr{'y' if len(problems) == 1 else 'ies'} "
                               "left out (each one is named when `nomad sync` runs)", fg='yellow'))
    hub = data.get("hub") if isinstance(data.get("hub"), dict) else {}
    if hub.get("sites"):
        for site in people.unknown_sites(data):
            click.echo(click.style(f"  ! [usernames] names {site}, which isn't one of [[hub.sites]]", fg='yellow'))


def _config_check_policy_watch(data):
    """The policy watch's part of `nomad config check`: settings it doesn't
    know, and what trusted_hosts resolve to here."""
    conf = (data.get('collectors') or {}).get('policy_watch') if isinstance(data.get('collectors'), dict) else None
    if conf is None:
        return
    try:
        from nomad.collectors.policy_watch import config_problems
        problems, info = config_problems(conf)
    except Exception:              # noqa: BLE001 -- config check itself must not fail here
        return
    for line in info:
        click.echo(f"  policy_watch: {line}")
    for problem in problems:
        click.echo(click.style(f"  ! {problem}", fg='yellow'))


def _config_check_condos(ctx):
    """The condo reports' part of `nomad config check`: counts only (the
    details name condos and owners: `nomad usage-report condos status`)."""
    from nomad.actions.remote import hub_settings
    from nomad.condo import config as ccfg
    try:
        hub = bool(hub_settings(ctx.obj.get('config_target'))["sites"])
        try:
            listed = any(cc.configured for cc in ccfg.load(None, ctx.obj.get('config_target')).clusters.values())
        except ccfg.CondoConfigError:
            listed = True               # said below, as report.toml not reading
    except Exception:              # noqa: BLE001 -- config check itself must not fail here
        return
    if not hub and not listed:
        # A site whose reports are made at the hub: nothing to set up here.
        return
    try:
        items, settings, _ = _condo_status(ctx)
    except click.ClickException as e:
        click.echo(f"  · condo reports not checked: {e.message}")
        return
    except Exception as e:         # noqa: BLE001
        click.echo(f"  · condo reports not checked: {type(e).__name__}")
        return
    todo = [i for i in items if i.level == "todo"]
    if not todo:
        click.echo(click.style("✓ condo reports: nothing left to set up", fg='green'))
    else:
        click.echo(click.style(f"⚠ condo reports: {len(todo)} to do "
                               "(details and what to run: nomad usage-report condos status)", fg='yellow'))
    for it in items:
        click.echo(("  ! " if it.level == "todo" else "  · ") + it.masked)


@cli.group('impact')
def impact_group():
    """What changed after NØMAÐ: [impact] in nomad.toml, jobs before and after launch.

    \b
    nomad impact status             what each period has, and what to run
    nomad impact report             month by month, and before vs after
    nomad impact backfill           the before period measured again (site)

    \b
    [impact]
    launch = 2026-10-19             when people started getting NØMAÐ's feedback
    baseline_from = 2025-08-24      where "before" starts (default: a year earlier)
    events = [ { date = 2027-01-11, what = "nodes added" } ]
    """


def _impact_db(ctx, db, hub=True):
    """--db, else (hub=True) the hub's combined database when there is one,
    else this host's own, as nomad facts does. The backfill writes this
    host's own (hub=False)."""
    config = ctx.obj['config']
    if db:
        db_path = Path(db).expanduser()
    else:
        db_path = None
        if hub:
            from nomad.facts.cli import _db
            db_path = _db(ctx, None)
        db_path = db_path or get_db_path(config)
    if not db_path.exists():
        raise click.ClickException(f"{db_path} does not exist")
    return config, db_path


@impact_group.command('status')
@click.option('--db', type=click.Path(), help='Database (default: the hub\'s, else this host\'s)')
@click.option('--json', 'as_json', is_flag=True, help='As JSON')
@click.pass_context
def impact_status(ctx, db, as_json):
    """The launch, the periods and events, and for each site what the jobs
    before and after launch have: measured, measured the 1.13 way, with an
    eligible time. Then what to run so the before period can be compared."""
    import json as _json

    from nomad.impact import advice, coverage, impact_from, sites
    from nomad.impact_advice import advice_db_path
    from nomad.impact_sources import data_from
    config, db_path = _impact_db(ctx, db)
    imp = impact_from(config)
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        found = sites(conn)
        hub = found != [None]
        has_jobs = conn.execute("SELECT 1 FROM jobs LIMIT 1").fetchone() is not None \
            if "jobs" in {r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")} else False
        covs = [coverage(conn, imp, site) for site in found] if has_jobs else []
        other = data_from(conn)
    finally:
        conn.close()
    advice_path = advice_db_path(imp)
    if as_json:
        click.echo(_json.dumps({"launch": imp.launch and imp.launch.isoformat(),
                                "baseline_from": imp.baseline_from and imp.baseline_from.isoformat(),
                                "events": [{"date": e.when.isoformat(), "what": e.what}
                                           for e in imp.events],
                                "problems": list(imp.problems), "sites": covs,
                                "excluded_accounts": len(imp.exclude_users),
                                "other_sources": other,
                                "advice_db": str(advice_path) if advice_path else None},
                               indent=2))
        return
    for p in imp.problems:
        click.echo(click.style(f"! {p}", fg='yellow'))
    if not imp.set:
        click.echo("[impact] launch is not set in nomad.toml: the day people started getting "
                   "NØMAÐ's feedback. Until then there is no before and after.")
        return
    click.echo(f"Launch {imp.launch}; before from {imp.baseline_from}.")
    for e in imp.events:
        click.echo(f"  {e.when}  {e.what}")
    if imp.exclude_users:
        n = len(imp.exclude_users)
        click.echo(f"  {n} account{'' if n == 1 else 's'} left out of every figure "
                   "([impact] exclude_users)")
    for cov in covs:
        click.echo(f"\n{cov['site'] or 'This site'}: jobs from {cov['first_job_end'] or '—'}")
        if "after" not in cov:
            click.echo(f"  (launch is {imp.launch}: no after yet)")
        for key in ("before", "after"):
            if key not in cov:
                continue
            p = cov[key]
            click.echo(f"  {key:<6} {p['from']} to {p['to']}: {p['jobs']:,} jobs; "
                       f"{p['measured']:,} measured, {p['measured_113']:,} the 1.13 way; "
                       f"{p['eligible']:,} with an eligible time")
        for line in advice(cov, imp, hub):
            click.echo(f"  → {line}")
    if other:
        click.echo("\nBeyond the clusters (nomad impact report has them too):")
        names = {"interactive": "interactive servers", "workstations": "lab workstations",
                 "login_hosts": "shared login hosts"}
        for what, by_site in other.items():
            for s, first in sorted(by_site.items(), key=lambda kv: str(kv[0])):
                short = " (a short before period)" if first > imp.baseline_from.isoformat() else ""
                click.echo(f"  {names.get(what, what):<20} {s or 'this site'}: from {first}{short}")
    click.echo("\nAdvice shown (the Console's record): "
               + (f"{advice_path}" if advice_path else "none found here; [impact] advice_db "
                  "names it (the Console account's ~/.nomad-console/activity.db)"))


@impact_group.command('report')
@click.option('--db', type=click.Path(), help='Database (default: the hub\'s, else this host\'s)')
@click.option('--site', help='One site of a combined database')
@click.option('--source', type=click.Choice(['all', 'clusters', 'interactive', 'workstations',
                                             'login', 'advice']), default='all',
              show_default=True, help='Which part')
@click.option('--advice-db', type=click.Path(),
              help="The Console's record of advice shown (default: [impact] advice_db, else "
                   "~/.nomad-console/activity.db)")
@click.option('--json', 'as_json', is_flag=True, help='As JSON')
@click.pass_context
def impact_report(ctx, db, site, source, advice_db, as_json):
    """Month by month from baseline_from, then before launch, after it and
    the same days a year earlier, for each part that has data:

    \b
    clusters       jobs, people (new ones too), CPU, memory and time used of
                   what was asked for, failures, out-of-memory jobs, wait
    interactive    people, hours open, share computing, idle hours
    workstations   sessions, hours, core-hours, long CPU-heavy runs, sessions
                   that filled the machine's memory
    login          flagged heavy use on shared login hosts, people, core-hours
    advice         advice the Console showed people, and whether their next
                   jobs (or runs) followed it

    Events appear in their month. Counts and shares only: no names.
    """
    import json as _json

    from nomad import impact_advice, impact_sources
    from nomad.impact import impact_from, render, report, sites
    config, db_path = _impact_db(ctx, db)
    imp = impact_from(config)
    for p in imp.problems:
        click.echo(click.style(f"! {p}", fg='yellow'), err=True)
    if not imp.set:
        click.echo(render({"site": site, "set": False})[0])
        return
    want = (lambda part: source in ('all', part))
    out: dict = {"launch": imp.launch.isoformat(), "baseline_from": imp.baseline_from.isoformat(),
                 "events": [{"date": e.when.isoformat(), "what": e.what} for e in imp.events]}
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        if want('clusters'):
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            job_sites = sites(conn) if "jobs" in tables and conn.execute(
                "SELECT 1 FROM jobs LIMIT 1").fetchone() else []
            if site is not None:
                job_sites = [s for s in job_sites if s == site]
            out["clusters"] = [report(conn, imp, s) for s in job_sites]
        if want('interactive'):
            out["interactive"] = impact_sources.interactive(conn, imp, site)
        if want('workstations'):
            out["workstations"] = impact_sources.workstations(conn, imp, site)
        if want('login'):
            out["login_hosts"] = impact_sources.login_hosts(conn, imp, site)
        if want('advice'):
            out["advice"] = impact_advice.report(
                conn, imp, site, path=Path(advice_db).expanduser() if advice_db else None)
    finally:
        conn.close()
    if site is not None and not any(out.get(k) for k in
                                    ("clusters", "interactive", "workstations", "login_hosts")) \
            and source != 'advice':
        raise click.ClickException(f"nothing from {site} here")
    if as_json:
        click.echo(_json.dumps(out, indent=2))
        return
    blocks = []
    for rep in out.get("clusters", []):
        blocks.append(render(rep))
    for key, kind in (("interactive", "interactive"), ("workstations", "workstations"),
                      ("login_hosts", "login_hosts")):
        if out.get(key) or (key in out and source != 'all'):
            blocks.append(impact_sources.render(kind, out[key]))
    if "advice" in out:
        blocks.append(impact_advice.render(out["advice"]))
    for i, lines in enumerate(blocks):
        if i:
            click.echo("")
        for line in lines:
            click.echo(line)


@impact_group.command('extract')
@click.option('--from', 'src', required=True, type=click.Path(exists=True, dir_okay=False),
              help='An older copy of a database (a site\'s, or a hub\'s combined one)')
@click.option('--site', help='With a combined database: whose jobs')
@click.option('--out', 'out', required=True, type=click.Path(dir_okay=False),
              help='The file to write (it must not exist)')
@click.pass_context
def impact_extract(ctx, src, site, out):
    """The measured jobs of an older copy, into a small file for `nomad
    impact restore` on the site: job numbers, submit times and the
    measurements, no names. Read-only on the copy.

    \b
    nomad impact extract --from OLD/combined.db --site SITE --out SITE-measurements.db
    """
    from nomad.impact import extract
    try:
        n = extract(src, out, site)
    except (ValueError, sqlite3.Error) as e:
        raise click.ClickException(str(e))
    click.echo(f"{n:,} measured jobs written to {out}.")


@impact_group.command('restore')
@click.option('--from', 'src', required=True, type=click.Path(exists=True, dir_okay=False),
              help='An extract (nomad impact extract) or an older copy of this site\'s database')
@click.option('--site', help='With a combined database: whose jobs')
@click.option('--db', type=click.Path(), help='Database (default: this host\'s)')
@click.option('--apply', is_flag=True, help='Write (default: count only)')
@click.option('--backup', 'backup_to', type=click.Path(dir_okay=False),
              help='With --apply: where the copy taken first goes (default: next to the '
                   'database)')
@click.option('--no-backup', is_flag=True, help='With --apply: take no copy first')
@click.pass_context
def impact_restore(ctx, src, site, db, apply, backup_to, no_backup):
    """Bring back measurements an older copy has for jobs this site now
    holds unmeasured: those 1.13.0's and 1.13.1's backfill wrote "not
    measured" over where Slurm no longer kept the steps' usage. Only jobs
    without a measurement now, and only the same job (the submit times
    agree). With --apply, a copy of the database is taken first (SQLite's
    backup: safe while the collector writes). On the site; the next sync
    brings them to the hub.
    """
    from datetime import datetime as _dt

    from nomad.impact import restore
    config, db_path = _impact_db(ctx, db, hub=False)
    try:
        c = restore(str(db_path), src, site, False)
        if apply and c["restored"] and not no_backup:
            dest = Path(backup_to).expanduser() if backup_to else db_path.with_name(
                f"{db_path.stem}.before-restore-{_dt.now():%Y%m%d-%H%M%S}{db_path.suffix}")
            if dest.exists():
                raise click.ClickException(f"{dest} exists; nothing restored")
            click.echo(f"Copying {db_path} to {dest} first ...")
            try:
                s_conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
                d_conn = sqlite3.connect(dest)
                try:
                    s_conn.backup(d_conn)
                finally:
                    d_conn.close()
                    s_conn.close()
            except (sqlite3.Error, OSError) as e:
                dest.unlink(missing_ok=True)
                raise click.ClickException(
                    f"couldn't copy the database first ({e}); nothing restored. --backup "
                    f"PATH puts the copy elsewhere; --no-backup takes none")
            click.echo(f"  done ({dest.stat().st_size / 2 ** 30:.1f} GB).")
        if apply:
            c = restore(str(db_path), src, site, True)
    except (ValueError, sqlite3.Error) as e:
        raise click.ClickException(str(e))
    if c["copy_site"]:
        click.echo(f"An extract of {c['copy_site']}'s jobs.")
    click.echo(f"{c['in_copy']:,} measured jobs in the copy: {c['restored']:,} "
               f"{'restored' if apply else 'to restore'} (unmeasured here now); "
               f"{c['measured_now']:,} measured here already, {c['other_job']:,} another job "
               f"under the same number, {c['unsure']:,} without a submit time to tell (left "
               f"alone), {c['not_here']:,} not here.")
    if not apply:
        click.echo("A dry run: nothing was written. --apply writes them.")


@impact_group.command('backfill')
@click.option('--db', type=click.Path(), help='Database (default: this host\'s)')
@click.option('--from', 'since', help='Start (default: [impact] baseline_from)')
@click.option('--to', 'until', help='End, not included (default: [impact] launch)')
@click.option('--apply', is_flag=True, help='Ask Slurm and store (default: count only)')
@click.pass_context
def impact_backfill(ctx, db, since, until, apply):
    """Measure the before period again from Slurm's accounting, the 1.13 way.

    CPU use measured before 1.13 came from AveCPU and undercounts jobs that
    run several tasks; set against 1.13's figures it would look like an
    improvement. This reads the jobs that ended between --from and --to
    from sacct, a week at a time, and stores their CPU and memory as the
    collector does now: those measured before 1.13 and those never measured.
    Jobs the database doesn't hold yet come in too (`nomad import sacct
    --from` first brings their accounts, work directories and eligible
    times). A dry run only counts. On a site, not on the hub: the next sync
    brings the measurements to the hub.
    """
    from datetime import date as _date

    from nomad.impact import _as_date, backfill, impact_from
    config, db_path = _impact_db(ctx, db, hub=False)
    imp = impact_from(config)
    start = _as_date(since) if since else imp.baseline_from
    end = _as_date(until) if until else imp.launch
    if start is None or end is None:
        raise click.ClickException("give --from and --to, or set [impact] launch in nomad.toml")
    if start >= end:
        raise click.ClickException(f"--from {start} is not before --to {end}")
    end = min(end, _date.today())
    try:
        counts = backfill(str(db_path), config, start, end, apply,
                          progress=lambda a, n, kept: click.echo(
                              f"  week of {a}: {n:,} jobs read"
                              + (f", {kept:,} with no usage left in Slurm (left as stored)"
                                 if kept else "")))
    except ValueError as e:
        raise click.ClickException(str(e))
    click.echo(f"{counts['from']} to {counts['to']}: {counts['jobs']:,} jobs here, "
               f"{counts['to_read']:,} to read again; {counts['windows']} weeks of sacct.")
    if apply:
        click.echo(f"Read {counts['read']:,} jobs from Slurm; {counts['kept']:,} had no usage "
                   f"left there: what was stored for them, if anything, stays. `nomad impact status` "
                   f"shows what the "
                   f"period has now.")
    else:
        click.echo("A dry run: nothing was asked or stored. --apply reads them (it can take "
                   "a while: one sacct call a week).")


@cli.group()
def lab():
    """A lab's machines and storage: what nomad collects for it, and what
    its PI sees. Edits nomad.toml here (a backup first): each command shows
    the change, and --apply writes it.

    \b
    nomad lab show [LAB]
    nomad lab add-machine LAB HOST     a workstation collected here, tagged with the lab
    nomad lab add-nas LAB HOST         a NAS collected here (its pools), listed as the lab's
    nomad lab add-storage LAB SERVER[:/export]
                                       storage the lab's machines mount, listed as the lab's
    nomad lab name LAB "NAME"          how the lab is shown, e.g. "Smith Lab"
    nomad lab lead LAB NETID           NETID leads LAB too (--remove: no longer)
    nomad lab assistant LAB NETID      NETID sees LAB as its PI does while one of its
                                       members: a research assistant (--remove: no longer)
    nomad lab remove LAB HOST
    nomad lab check ...                each term, a lab's PI says who is still in it

    For storage that is everyone's, LAB is "shared": add-nas shared HOST.

    LAB is the PI's NetID (with group_pattern set) or the lab's group, e.g.
    jdoe or jdoe$. A workstation's lab travels with its data, so add it
    where it is collected; the storage listing and server names are read on
    the Console's machine. See docs/config.md.
    """


def _lab_edit(ctx):
    from nomad.config import get_default_config_path
    from nomad.config.edit import TomlEdit
    path = ctx.obj.get('config_target')
    if not path or Path(path).expanduser().resolve() == get_default_config_path().resolve():
        raise click.ClickException(
            "no nomad.toml of yours to edit (only the packaged defaults); give it with -c, "
            "e.g. nomad -c ~/.config/nomad/nomad.toml lab ...")
    if not Path(path).expanduser().exists():
        # A file holding only the lab's tables would replace the packaged
        # defaults wherever nomad then reads it.
        raise click.ClickException(
            f"{path} doesn't exist; create it first (`nomad init`, or from "
            "nomad.toml.example), then add labs to it")
    edit = TomlEdit(path)
    try:
        _ = edit.data                  # reading it is the check
    except Exception as exc:
        from nomad.config.problems import describe_safely
        err = describe_safely(edit.path, edit.text, exc)
        raise click.ClickException(f"{err}. Fix that first (nomad config check); "
                                   "nothing changed")
    return edit


def _lab_known(config, group, config_path=None, db=None) -> bool:
    """Is GROUP a lab nomad knows here: listed machines or storage, a
    workstation tagged with it, a lead already, or members in the groups
    data -- this host's database, or the hub's combined.db (in this
    account's home, and in the home of whoever owns nomad.toml: under sudo
    HOME is root's)? Anything unreadable just doesn't count."""
    import sqlite3
    import urllib.parse
    from nomad.config.access import members_lookup, workstation_tags
    from nomad.config.labs import (RESOURCES, WS_SECTION, _entries, _get, _list_path,
                                   leads_of)
    if group in (_get(config, RESOURCES) or {}):
        return True
    if any(e.get("department") == group
           for e in _entries(config, _list_path(config, WS_SECTION, "workstations"))):
        return True
    if any(group in gs for gs in leads_of(config).values()):
        return True
    homes = [Path.home()]
    try:
        import pwd
        if config_path is not None:
            homes.append(Path(pwd.getpwuid(Path(config_path).stat().st_uid).pw_dir))
    except (ImportError, KeyError, OSError):
        pass
    candidates = [Path(db).expanduser()] if db else []
    try:
        candidates.append(get_db_path(config))
    except Exception:
        pass
    try:
        from nomad.actions.remote import hub_settings
        candidates.append(hub_settings(config_path)["combined_db"])
    except Exception:
        pass
    candidates += [h / ".local" / "share" / "nomad" / "combined.db" for h in homes]
    for db in candidates:
        try:
            if not db.exists():
                continue
            uri = "file:" + urllib.parse.quote(str(db)) + "?mode=ro"
            conn = sqlite3.connect(uri, uri=True)
            try:
                exists, _ = members_lookup(conn)
                if exists(group) or workstation_tags(conn)(group):
                    return True
            finally:
                conn.close()
        except Exception:
            continue
    return False


def _lab_reach(host, nas=False):
    """How HOST answers over ssh, in a few words (and its pools, for a NAS)."""
    import socket
    import subprocess
    from nomad.collectors.workstation import OUTPUT_MARK, _after_mark
    if host in ('localhost', '127.0.0.1', socket.gethostname(),
                socket.gethostname().split('.')[0]):
        return "this host: collected here, without ssh"
    cmd = f"echo {OUTPUT_MARK}; echo ok" + ("; zpool list -H -o name,health" if nas else "")
    try:
        r = subprocess.run(["ssh", "-n", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
                            host, cmd], capture_output=True, text=True, timeout=30)
    except subprocess.TimeoutExpired:
        r = None
    except OSError:
        # No ssh on this machine (1.14.7: the command used to stop here).
        return "not checked: there is no ssh here to try it with"
    out = _after_mark(r.stdout).splitlines() if r is not None else []
    if not out or out[0].strip() != "ok":
        return ("NOT reachable over ssh with a key now: it will be recorded as offline "
                "until it is")
    pools = [" ".join(line.split()) for line in out[1:] if line.strip()]
    return "reachable over ssh" + (f"; pools: {', '.join(pools)}" if pools else
                                   ("; no zpool answered (not ZFS?)" if nas else ""))


def _lab_finish(edit, changes, apply, check, notes=(), tag="lab", keep=None):
    from nomad.config.labs import LabError  # noqa: F401
    if not changes:
        click.echo("Nothing to change: nomad.toml already says so.")
        return
    click.echo(f"{edit.path}:")
    for c in changes:
        click.echo(f"  + {c}")
    for n in notes:
        click.echo(f"  {n}")
    if not apply:
        click.echo("\nNothing changed. Run again with --apply to write it.")
        return
    try:
        backup = edit.save(check, tag=tag, keep=keep)
    except ValueError as e:
        raise click.ClickException(f"{e}; nothing changed")
    except OSError as e:
        raise click.ClickException(f"can't write {edit.path} ({e.strerror or e}); "
                                   "nothing changed")
    click.echo("\nWritten." + (f" Backup: {backup}" if backup else ""))


def _lab_run(ctx, lab_name, action, check, apply, notes=()):
    """``notes``: lines to show with the change, or a function giving them,
    called only once nomad.toml reads (it may try the host over ssh)."""
    from nomad.config.labs import LabError, lab_group
    edit = _lab_edit(ctx)
    if callable(notes):
        notes = notes()
    group = lab_group(edit.data, lab_name)
    try:
        changes = action(edit, group)
    except LabError as e:
        raise click.ClickException(str(e))
    _lab_finish(edit, changes, apply, lambda d: check(d, group), notes)
    return group


@cli.group()
def machine():
    """What each machine is: a line nomad and the Console show beside its name."""


@machine.command('note')
@click.argument('name')
@click.argument('note', required=False)
@click.option('--remove', is_flag=True, help='Take the description away.')
@click.option('--apply', is_flag=True, help='Write the change (default: only show it).')
@click.pass_context
def machine_note(ctx, name, note, remove, apply):
    """What NAME is (a head node, the hub, a NAS), shown beside its name.

    nomad machine note labhead1 "the Smith lab's head node" --apply.
    Written to [console.machines."NAME"] in nomad.toml (on the Console's
    machine, the hub). Without NOTE, says what nomad.toml says of NAME now."""
    from nomad.config.access import access_from, clean_note
    from nomad.config.labs import LabError, check_machine_note, set_machine_note
    if ctx.obj.get('config_error') is not None:
        raise click.ClickException(f"{ctx.obj['config_error']}; fix that first (nomad config check)")
    target = ctx.obj.get('config_target')
    if target and not Path(target).expanduser().exists():
        raise click.ClickException(f"{target} doesn't exist")
    before = access_from(ctx.obj.get('config', {}) or {}, log=False)
    if note is None and not remove:
        if apply:
            raise click.ClickException("give a note to write, or --remove to take it away")
        said = before.note_of(name)
        click.echo(f"{name}: {said}" if said else f"{name}: nomad.toml says nothing of it "
                   "(nomad machine note NAME \"...\" --apply)")
        return
    if remove and note:
        raise click.ClickException("give a note or --remove, not both")
    if not remove and not clean_note(note):
        raise click.ClickException("the note is empty: give one, or --remove to take it away")
    text = "" if remove else note
    edit = _lab_edit(ctx)
    try:
        changes = set_machine_note(edit, name, text)
    except (LabError, ValueError) as e:
        raise click.ClickException(f"{e}; nothing changed")
    import json as _json
    try:
        after = access_from(edit.data, log=False).note_of(name)
    except Exception:
        after = None
    notes = []
    if after is not None and after != clean_note(text):
        # Something else still describes it: a storage server's [console.storage] note.
        notes.append(f"{name} will read: {_json.dumps(after, ensure_ascii=False)} "
                     "(from [console.storage]; change it there)" if after else f"{name}: no description")
    if text:
        for server, (shown, old) in (before.servers or {}).items():
            if old and old != clean_note(text) and before.aliases(name) & (
                    {server.lower(), (shown or "").lower()} - {""}):
                notes.append(f'[console.storage."{server}"]\'s note, {_json.dumps(old, ensure_ascii=False)}, '
                             "is no longer shown")
    if not changes and remove and after:
        click.echo(f"{name}: no [console.machines] note to take away; " + notes[0])
        return
    # Backups as nomad.toml.bak-machine-*, the newest 20 kept (a note is a small change, often made).
    _lab_finish(edit, changes, apply, check_machine_note(name, text), notes, tag="machine", keep=20)


@machine.command('list')
@click.pass_context
def machine_list(ctx):
    """Every machine nomad.toml describes here."""
    from nomad.config.access import access_from
    if ctx.obj.get('config_error') is not None:
        raise click.ClickException(f"{ctx.obj['config_error']}; fix that first (nomad config check)")
    acc = access_from(ctx.obj.get('config', {}) or {}, log=False)
    notes = acc.notes()
    for p in acc.problems:
        if "[console.machines" in p:
            click.echo(f"  ! {p}")
    if not notes:
        click.echo("nomad.toml describes no machine here (nomad machine note NAME \"...\" --apply)")
        return
    width = max(len(k) for k in notes)
    for name in sorted(notes):
        click.echo(f"  {name:<{width}}  {notes[name]}")


@lab.command('show')
@click.argument('lab_name', metavar='[LAB]', required=False)
@click.pass_context
def lab_show(ctx, lab_name):
    """What nomad.toml here says about labs (or about one)."""
    from nomad.config.labs import lab_group, summary
    config = ctx.obj.get('config', {}) or {}
    if ctx.obj.get('config_error') is not None:
        raise click.ClickException(f"{ctx.obj['config_error']}; no labs can be shown "
                                   "until it reads (nomad config check)")
    click.echo(f"{ctx.obj.get('config_path') or 'no config file'}:")
    lines = summary(config, lab_group(config, lab_name) if lab_name else None)
    for line in lines or ["  no labs here"]:
        click.echo(f"  {line}")


@lab.command('add-machine')
@click.argument('lab_name', metavar='LAB')
@click.argument('host')
@click.option('--apply', is_flag=True, help='Write the change (default: only show it).')
@click.pass_context
def lab_add_machine(ctx, lab_name, host, apply):
    """A workstation collected here, tagged with LAB (its PI sees it)."""
    from nomad.config.labs import WS_SECTION, _entries, _list_path, add_machine

    def check(d, group):
        ws = _entries(d, _list_path(d, WS_SECTION, "workstations"))
        return ([e for e in ws if e.get("hostname") == host.strip()]
                == [{"hostname": host.strip(), "department": group}])
    _lab_run(ctx, lab_name, lambda e, g: add_machine(e, g, host), check, apply,
             lambda: [f"{host}: {_lab_reach(host)}"])


@lab.command('add-nas')
@click.argument('lab_name', metavar='LAB')
@click.argument('host')
@click.option('--type', 'kind', type=click.Choice(['zfs', 'nfs']), default='zfs',
              show_default=True, help='zfs: pool health and space; nfs: df of --path.')
@click.option('--path', 'paths', multiple=True, help='An exported path, for df (type nfs).')
@click.option('--name', help='The name the Console shows for it.')
@click.option('--note', help='A note shown with it, e.g. "the lab NAS".')
@click.option('--apply', is_flag=True, help='Write the change (default: only show it).')
@click.pass_context
def lab_add_nas(ctx, lab_name, host, kind, paths, name, note, apply):
    """A NAS collected here over ssh (the storage collector), listed as LAB's
    (LAB "shared": everyone's storage, listed for no lab)."""
    import subprocess
    from nomad.config.labs import (SHARED, ST_SECTION, WS_SECTION, _entries, _list_path,
                                   add_nas)

    def check(d, group):
        nas = _entries(d, _list_path(d, ST_SECTION, "storage_devices"))
        ws = _entries(d, _list_path(d, WS_SECTION, "workstations"))
        listed = (((d.get("console") or {}).get("labs") or {}).get("resources") or {})
        return (len([e for e in nas if e.get("hostname") == host.strip()]) == 1
                and not any(e.get("hostname") == host.strip() for e in ws)
                and (group == SHARED
                     or host.strip() in (listed.get(group) or {}).get("storage", [])))
    def notes():
        out = [f"{host}: {_lab_reach(host, nas=(kind == 'zfs'))}"]
        try:
            cron = subprocess.run(["crontab", "-l"], capture_output=True, text=True).stdout
        except OSError:
            cron = ""
        runs = [line for line in cron.splitlines()
                if "nomad" in line and " collect" in line and not line.lstrip().startswith("#")]
        if runs and all("-C" in line and "storage" not in line for line in runs):
            out.append("cron here runs `nomad collect -C ...` without the storage collector; "
                       "add `-C storage` to that line, e.g.:")
            out.append("  crontab -l | sed 's/collect -C workstation --once/collect -C "
                       "workstation -C storage --once/' | crontab -")
        elif not runs:
            out.append("no `nomad collect` in this host's crontab: the NAS is read only when "
                       "`nomad collect -C storage --once` runs (every 5 minutes, say)")
        return out
    _lab_run(ctx, lab_name,
             lambda e, g: add_nas(e, g, host, kind, list(paths), name, note), check, apply,
             notes)


@lab.command('add-storage')
@click.argument('lab_name', metavar='LAB')
@click.argument('target', metavar='SERVER[:/export]')
@click.option('--name', help="The server's name in the Console.")
@click.option('--note', help='A note shown with it, e.g. "community $HOME, all users".')
@click.option('--apply', is_flag=True, help='Write the change (default: only show it).')
@click.pass_context
def lab_add_storage(ctx, lab_name, target, name, note, apply):
    """Storage LAB's machines mount, listed as LAB's (on the Console's machine)."""
    from nomad.config.labs import add_storage

    def check(d, group):
        listed = (((d.get("console") or {}).get("labs") or {}).get("resources") or {})
        return target in (listed.get(group) or {}).get("storage", [])
    _lab_run(ctx, lab_name, lambda e, g: add_storage(e, g, target, name, note), check, apply)


@lab.command('name')
@click.argument('lab_name', metavar='LAB')
@click.argument('shown', metavar='NAME')
@click.option('--apply', is_flag=True, help='Write the change (default: only show it).')
@click.pass_context
def lab_name_cmd(ctx, lab_name, shown, apply):
    """How LAB is shown, e.g. "Smith Lab" ("" goes back to its group)."""
    from nomad.config.labs import RESOURCES, _get, set_name

    def check(d, group):
        got = (_get(d, RESOURCES + (group,)) or {}).get("name")
        return got == (" ".join(shown.split()) or None)
    _lab_run(ctx, lab_name, lambda e, g: set_name(e, g, shown), check, apply)


@lab.command('hide')
@click.argument('lab_name', metavar='LAB')
@click.option('--remove', is_flag=True, help="Off the list: a lab again by nomad's rules.")
@click.option('--db', type=click.Path(), help="The groups data to look LAB up in (default: this "
              "host's database, else the hub's).")
@click.option('--apply', is_flag=True, help='Write the change (default: only show it).')
@click.pass_context
def lab_hide(ctx, lab_name, remove, db, apply):
    """LAB is not a lab, whatever nomad's rules say (1.17.10): a service
    account's group, a mistyped one, someone's who left. The Console doesn't
    show it (Labs, search, Groups), nobody leads it or assists it; nothing on
    the clusters changes, and its data stays. --remove: a lab again.

    LAB is the lab's group, the PI's NetID with group_pattern set
    (svc is svc$ with "{netid}$"; a group nomad knows by that
    very name, as a workstation tag, is taken as it is), or the lab's name
    as `nomad lab show` prints it. Written to [console.labs] not_labs on the
    Console's machine. The condo reports count its members as before.
    """
    from nomad.config.access import access_from
    from nomad.config.labs import LabError, check_not_lab, lab_group, not_labs_of, set_not_lab
    if db and not Path(db).expanduser().exists():
        raise click.ClickException(f"no database at {db}")
    edit = _lab_edit(ctx)
    before = edit.data
    acc = access_from(before, log=False)
    exact = lab_name.strip()
    group = lab_group(before, lab_name)
    listed = not_labs_of(before)
    named = sorted(g for g, shown in acc.lab_names.items()
                   if " ".join(shown.split()).lower() == " ".join(exact.split()).lower())
    if remove and exact in listed:
        group = exact                       # off the list as written
    elif "$" not in exact and len(named) == 1 and not _lab_known(before, group, edit.path, db):
        group = named[0]                    # the lab's name, as `nomad lab show` prints it
    elif "$" not in exact and len(named) > 1:
        raise click.ClickException(f"several labs are named {exact!r} ({', '.join(named)}): "
                                   "give the group")
    elif not remove and group != exact and _lab_known(before, exact, edit.path, db) \
            and not _lab_known(before, group, edit.path, db):
        # A group not named like a lab ("research", a workstation tag "Physics"):
        # the one nomad knows, not the pattern's "research$".
        group = exact
    try:
        changes = set_not_lab(edit, group, remove=remove)
    except LabError as e:
        raise click.ClickException(f"{e}; nothing changed")
    notes = []
    if changes and not remove:
        said = [what for what, hit in (
            ("a name", group in acc.lab_names), ("machines or storage", group in acc.resources),
            ("a lead", any(group in gs for gs in acc.leads.values())),
            ("research assistants", group in acc.assistants)) if hit]
        if said:
            notes.append(f"nomad.toml also gives {group} {' and '.join(said)}: kept, but not shown "
                         "while it is no lab")
        if not _lab_known(before, group, edit.path, db):
            notes.append(f"nomad knows no {group} here (no members in the groups data, no machines): "
                         "check the name")
    if changes:
        notes.append("The Console reads nomad.toml on every request: no restart.")
    _lab_finish(edit, changes, apply, check_not_lab(before, group, remove), notes)


def _lab_target(edit, before, acc, lab_name, remove, new_group):
    """The lab's group for `nomad lab lead` and `nomad lab assistant`: LAB as
    the PI's NetID (with group_pattern), the lab's group, or its name as
    `nomad lab show` prints it; one nomad knows here unless --new-group."""
    import re as _re
    from nomad.config.labs import SHARED, lab_group
    direct = lab_group(before, lab_name)
    group = direct
    if "$" not in lab_name:
        # A lab's name ("Smith Lab"), only when it can't mean anything else.
        key = " ".join(lab_name.split()).lower()
        named = sorted(g for g, shown in acc.lab_names.items()
                       if " ".join(shown.split()).lower() == key)
        if len(named) > 1:
            raise click.ClickException(f"several labs are named {lab_name!r} "
                                       f"({', '.join(named)}): give the group")
        if named and named[0] != direct:
            if direct and _lab_known(before, direct, edit.path):
                raise click.ClickException(
                    f"{lab_name!r} could be the lab named so ({named[0]}) or {direct}: "
                    "give the group")
            group = named[0]
    if group == SHARED:
        raise click.ClickException('"shared" is not a lab; give the PI\'s NetID, the lab\'s '
                                   'group or its name')
    if (not group or group.strip() in ("", "$")
            or (not remove and _re.search(r"\s", group))):
        raise click.ClickException(f"{lab_name!r}: not a lab here; give the PI's NetID, the "
                                   "lab's group, or its name as `nomad lab show` prints it")
    if not remove and not new_group and not _lab_known(before, group, edit.path):
        raise click.ClickException(
            f"{group} is not a lab nomad knows here: no machines or storage are listed for "
            "it, no workstation is tagged with it, and the groups data has no members for "
            "it. Check the spelling (nomad lab show), or give --new-group to add it anyway.")
    return group


@lab.command('lead')
@click.argument('lab_name', metavar='LAB')
@click.argument('netid')
@click.option('--remove', is_flag=True, help='NETID no longer leads LAB.')
@click.option('--new-group', is_flag=True,
              help="LAB is a group nomad doesn't know yet (no machines, storage or members).")
@click.option('--apply', is_flag=True, help='Write the change (default: only show it).')
@click.pass_context
def lab_lead(ctx, lab_name, netid, remove, new_group, apply):
    """NETID leads LAB too (a co-PI, a lab manager, a test account): in the
    Console they see LAB's machines and, one by one, its members. The PI
    group_pattern names needs no entry. --remove: no longer.

    LAB is the PI's NetID (with group_pattern), the lab's group, or its name
    as `nomad lab show` prints it ("Smith Lab"); it must be a lab nomad knows
    here -- listed machines or storage, tagged workstations, or members in
    the groups data -- unless --new-group says otherwise: a mistyped NetID
    could otherwise be another PI's lab.

    Written as [console.labs.leads] (a `leads = {...}` line in
    [console.labs] becomes that table), so nobody edits it by hand.
    """
    import copy
    from nomad.config.access import access_from
    from nomad.config.labs import LabError, leads_of, set_lead
    edit = _lab_edit(ctx)
    before = edit.data
    import dataclasses
    acc = access_from(before, log=False)
    group = _lab_target(edit, before, acc, lab_name, remove, new_group)
    hidden = group in acc.not_labs
    # Lab or class by the rules, whether or not not_labs hides it (1.17.10):
    # a lead entry stays right when the group is shown again.
    acc = dataclasses.replace(acc, not_labs=frozenset())
    n = netid.strip().lower()
    pattern_pi = bool(acc.group_pattern) and acc.group_pattern.replace("{netid}", n) == group
    # Through group_pattern only while the group is a lab this term (not a class).
    by_pattern = pattern_pi and acc.lab_now(group)

    def without_leads(d):
        d = copy.deepcopy(d)
        console = d.get("console")
        labs_t = console.get("labs") if isinstance(console, dict) else None
        if isinstance(labs_t, dict):
            labs_t.pop("leads", None)
            if not labs_t:
                console.pop("labs")
        if isinstance(console, dict) and not console:
            d.pop("console")
        return d
    try:
        changes = set_lead(edit, group, netid, remove)
    except LabError as e:
        raise click.ClickException(str(e))
    if not changes and by_pattern:
        click.echo(f"Nothing to change: {n} leads {group} through group_pattern"
                   + (", not leads; to stop that, the group itself must change."
                      if remove else "."))
        return
    notes = []
    if changes and not remove and hidden:
        notes.append(f"[console.labs] not_labs lists {group}: while it does, it is no lab and "
                     f"{n} sees nothing of it in the Console (nomad lab hide {group} --remove).")
    elif changes and not remove:
        notes.append(f"In the Console {n} will see {acc.lab_label(group)}: its workstations "
                     "and storage (My Lab), and each of its members on Trajectory, "
                     "Recommendations and the job pages.")
        if acc.role(n):
            notes.append(f"{n} is {'an' if acc.role(n)[0] in 'aeiou' else 'a'} "
                         f"{acc.role(n)} here: they see everything anyway.")
    after = dataclasses.replace(access_from(edit.data, log=False), not_labs=frozenset())
    if changes and remove and pattern_pi and after.lab_now(group):
        notes.append(f"{n} still leads {group} through group_pattern.")
    if changes and acc.lab_now(group) != after.lab_now(group):
        n_ra = len(acc.assistants.get(group, ()))
        if after.lab_now(group):
            notes.append(f"{group} is a course this term: with this entry it is a lab as well, so "
                         "whoever leads it" + (f" and its {n_ra} research assistant"
                                               f"{'' if n_ra == 1 else 's'}" if n_ra else "")
                         + " will see its members -- the class's students -- one by one.")
        else:
            notes.append(f"{group} is a course this term: with no lead entry left it is a class "
                         "rather than a lab, so neither its PI nor any research assistant sees it "
                         "as one this term.")
    if changes and remove and acc.role(n):
        notes.append(f"{n} is {'an' if acc.role(n)[0] in 'aeiou' else 'a'} {acc.role(n)} "
                     "here: they still see everything.")
    if changes:
        notes.append("The Console reads nomad.toml on every request: no restart.")

    def check(d):
        # The lead changed as asked, and nothing else in the file did.
        got = leads_of(d).get(n, [])
        return (((group not in got) if remove else (group in got))
                and without_leads(d) == without_leads(before))
    _lab_finish(edit, changes, apply, check, notes)


@lab.command('assistant')
@click.argument('lab_name', metavar='LAB')
@click.argument('netid')
@click.option('--remove', is_flag=True, help='NETID is no longer a research assistant of LAB.')
@click.option('--new-group', is_flag=True,
              help="LAB is a group nomad doesn't know yet (no machines, storage or members).")
@click.option('--apply', is_flag=True, help='Write the change (default: only show it).')
@click.pass_context
def lab_assistant(ctx, lab_name, netid, remove, new_group, apply):
    """NETID is a research assistant of LAB: in the Console they see LAB as
    its PI does -- its members one by one (not the PI's own work), their
    jobs, the lab's machines and storage -- while they are one of its
    members. LAB must be a lab by nomad's rules, not any group. Someone who leaves the group stops
    being its assistant with no edit; `nomad console roles` lists entries
    that no longer apply. --remove: no longer. The PI can do the same from
    the lab's Members page in the Console.

    LAB as for `nomad lab lead`. Written as [console.labs.assistants].
    """
    from nomad.config.access import access_from
    from nomad.config.labs import LabError, check_assistant, set_assistant
    edit = _lab_edit(ctx)
    before = edit.data
    acc = access_from(before, log=False)
    group = _lab_target(edit, before, acc, lab_name, remove, new_group)
    n = netid.strip().lower()
    if not remove:
        # A lab by nomad's rules, not any group with members ("faculty").
        listed = (group in acc.resources or group in acc.lab_names
                  or any(group in gs for gs in acc.leads.values()))
        pattern = acc.group_pattern or ""
        named = False
        if "{netid}" in pattern and not listed:
            # The group named for someone who is one of its members (as
            # Access.is_lab): a pattern with no suffix names every group.
            pi = [x for x in acc.leaders(group) if pattern.replace("{netid}", x) == group]
            member = _lab_member(before, group, pi[0], edit.path) if pi else False
            named = member is True or (member is None and new_group)
        if not (listed or named):
            raise click.ClickException(
                f"{group} is not a lab by nomad's rules: group_pattern names it for none of its "
                "members, and no machines, storage, name or lead entry is listed for it. A "
                "research assistant is for a lab; if it is one, name it first (nomad lab name) "
                "or give it a lead (nomad lab lead).")
    try:
        changes = set_assistant(edit, group, netid, remove)
    except LabError as e:
        raise click.ClickException(str(e))
    notes = []
    if changes and not remove:
        size = _lab_size(before, group, edit.path)
        if group not in acc.not_labs:
            notes.append(f"In the Console {n} will see {acc.lab_label(group)}'s members one by one, "
                         "as its PI does but for the PI's own work"
                         + (f" ({size} members in the groups data)" if size else "")
                         + ", while they are one of them.")
        member = _lab_member(before, group, n, edit.path)
        if member is False:
            notes.append(f"{n} isn't one of {group}'s members in the groups data now: the role "
                         "applies once they are.")
        elif member is None:
            notes.append(f"The groups data here has no members for {group}: the role applies "
                         f"once it shows {n} in it.")
        if group in acc.not_labs:
            notes.append(f"[console.labs] not_labs lists {group}: while it does, it is no lab, so "
                         f"this applies once it is shown again (nomad lab hide {group} --remove).")
        elif not acc.lab_now(group):
            notes.append(f"{group} is a course this term: a class rather than a lab, so this "
                         "applies from a term it isn't one (or once a lead entry or storage listed "
                         "for it keeps it a lab as well).")
        if acc.role(n):
            notes.append(f"{n} is {'an' if acc.role(n)[0] in 'aeiou' else 'a'} {acc.role(n)} "
                         "here: they see everything anyway.")
    if changes:
        notes.append("The Console reads nomad.toml on every request: no restart.")

    _lab_finish(edit, changes, apply, check_assistant(before, group, n, remove), notes)


def _lab_size(config, group, config_path):
    """How many members GROUP has in the groups data the Console reads, or
    None when that can't be told."""
    import sqlite3
    import urllib.parse
    from nomad.config.access import members_lookup
    try:
        db = _groups_db(config, config_path)
        if not db.exists():
            return None
        conn = sqlite3.connect("file:" + urllib.parse.quote(str(db)) + "?mode=ro", uri=True)
        try:
            return len(members_lookup(conn)[1](group)) or None
        finally:
            conn.close()
    except Exception:
        return None


def _groups_db(config, config_path) -> Path:
    """The database with the groups data the Console reads: a hub's combined
    one when this is a hub and it exists, else this host's."""
    try:
        from nomad.actions.remote import hub_settings
        combined = Path(hub_settings(config_path)["combined_db"])
        if combined.exists():
            return combined
    except Exception:
        pass
    return Path(get_db_path(config))


def _lab_member(config, group, netid, config_path):
    """Whether NETID is one of GROUP's members in the groups data the Console
    reads (_groups_db); None when that can't be told: no database, or no
    members of GROUP in it."""
    import sqlite3
    import urllib.parse
    from nomad.config.access import members_lookup
    try:
        db = _groups_db(config, config_path)
        if not db.exists():
            return None
        conn = sqlite3.connect("file:" + urllib.parse.quote(str(db)) + "?mode=ro", uri=True)
        try:
            exists, members_of = members_lookup(conn)
            if not exists(group):
                return None
            return netid in {str(u).lower() for u in members_of(group)}
        finally:
            conn.close()
    except Exception:
        return None


@lab.command('remove')
@click.argument('lab_name', metavar='LAB')
@click.argument('host')
@click.option('--apply', is_flag=True, help='Write the change (default: only show it).')
@click.pass_context
def lab_remove(ctx, lab_name, host, apply):
    """HOST out of LAB: no longer collected here, no longer listed."""
    from nomad.config.labs import (SHARED, ST_SECTION, WS_SECTION, _entries, _list_path,
                                   _listing_groups, _resources, remove)

    def check(d, group):
        if group == SHARED:
            nas = _entries(d, _list_path(d, ST_SECTION, "storage_devices"))
            return not any(e.get("hostname") == host for e in nas)
        ws = _entries(d, _list_path(d, WS_SECTION, "workstations"))
        nas = _entries(d, _list_path(d, ST_SECTION, "storage_devices"))
        res = _resources(d, group)
        # A NAS another lab still lists, or a shared one, stays collected.
        return (not any(e.get("hostname") == host for e in ws)
                and (not any(e.get("hostname") == host for e in nas)
                     or bool(_listing_groups(d, host))
                     or any(e.get("hostname") == host and e.get("shared") is True
                            for e in nas))
                and not any(x == host or x.startswith(host + ":")
                            for v in res.values() for x in v))
    _lab_run(ctx, lab_name, lambda e, g: remove(e, g, host), check, apply)


@cli.group()
def edu():
    """NØMAÐ Edu — Educational analytics for HPC.

    Measures the development of computational proficiency over time
    by analyzing per-job behavioral fingerprints.
    """
    pass


@edu.command('explain')
@click.argument('job_id')
@click.option('--cluster', '-c', default=None, help='Cluster name (required if multiple clusters)')
@click.option('--db', 'db_path', type=click.Path(exists=True), help='Database path')
@click.option('--json', 'output_json', is_flag=True, help='Output as JSON')
@click.option('--no-progress', is_flag=True, help='Skip progress comparison')
@click.pass_context
def edu_explain(ctx, job_id, cluster, db_path, output_json, no_progress):
    """Explain a job in plain language with proficiency scores.

    Analyzes a completed job across five dimensions of computational
    proficiency: CPU efficiency, memory sizing, time estimation,
    I/O awareness, and GPU utilization.

    Examples:
        nomad edu explain 12345
        nomad edu explain 12345 --cluster hpc-main
        nomad edu explain 12345 -c gpu-cluster --json
    """
    from nomad.edu.explain import explain_job

    if not db_path:
        config = ctx.obj.get('config', {}) if ctx.obj else {}
        db_path = get_db_path(config)

    result = explain_job(
        job_id=job_id,
        cluster=cluster,
        db_path=db_path,
        show_progress=not no_progress,
        output_format='json' if output_json else 'terminal',
    )

    if result is None:
        click.echo(f"Job {job_id} not found in database.", err=True)
        click.echo("\nHint: Specify a database with --db or run 'nomad init' to configure.", err=True)
        click.echo("  Example: nomad edu explain {job_id} --db ~/nomad_demo.db", err=True)
        raise SystemExit(1)

    click.echo(result)


@edu.command('trajectory')
@click.argument('username')
@click.option('--db', 'db_path', type=click.Path(exists=True), help='Database path')
@click.option('--days', default=90, help='Lookback period in days (default: 90)')
@click.option('--json', 'output_json', is_flag=True, help='Output as JSON')
@click.pass_context
def edu_trajectory(ctx, username, db_path, days, output_json):
    """Show a user's proficiency development over time.

    Tracks how a student or researcher's HPC skills evolve across
    their job submissions, highlighting areas of improvement and
    dimensions that need attention.

    Examples:
        nomad edu trajectory student01
        nomad edu trajectory student01 --days 30
    """
    from nomad.edu.progress import format_trajectory, user_trajectory

    if not db_path:
        config = ctx.obj.get('config', {}) if ctx.obj else {}
        db_path = get_db_path(config)

    traj = user_trajectory(db_path, username, days)

    if traj is None:
        click.echo(f"Not enough data for {username} (need at least 3 completed jobs).", err=True)
        click.echo("\nHint: Specify a database with --db or run 'nomad init' to configure.", err=True)
        click.echo(f"  Example: nomad edu trajectory {username} --db ~/nomad_demo.db", err=True)
        raise SystemExit(1)

    if output_json:
        result = {
            "username": traj.username,
            "total_jobs": traj.total_jobs,
            "date_range": traj.date_range,
            "overall_improvement": traj.overall_improvement,
            "summary": traj.summary,
            "current_scores": traj.current_scores,
            "improvement": traj.improvement,
            "windows": [
                {"start": w.start, "end": w.end, "job_count": w.job_count,
                 "scores": w.scores, "overall": w.overall}
                for w in traj.windows
            ],
        }
        click.echo(json.dumps(result, indent=2))
    else:
        click.echo(format_trajectory(traj))


@edu.command('me')
@click.option('--db', 'db_path', type=click.Path(exists=True), help='Database path')
@click.option('--days', default=90, help='Lookback period in days (default: 90)')
@click.option('--user', 'username', default=None,
              help='User to analyze (default: $USER). Admins can specify any user.')
@click.option('--detailed', is_flag=True,
              help='Also show your score in each dimension.')
@click.option('--json', 'output_json', is_flag=True, help='Output as JSON')
@click.pass_context
def edu_me(ctx, db_path, days, username, detailed, output_json):
    """Show your computational profile across recent jobs.

    Aggregates per-job recommendations into a structured summary, surfacing
    only the dimensions where most of your jobs have efficiency issues
    (>50% of jobs scoring below the recommendation threshold). Use this
    to find systemic patterns; use 'nomad edu explain <job>' for one job.

    Also: what of yours a login node's monitoring caught lately (a long
    computation, many programs busy, a lot of memory), and the better way
    ([notices.login_node]).

    Examples:
        nomad edu me
        nomad edu me --days 30
        nomad edu me --detailed
        nomad edu me --user other_user      (admin)
        nomad edu me --json                  (machine-readable)
    """
    import getpass
    import json as _json
    from dataclasses import asdict
    from nomad.edu import login_node
    from nomad.edu.insights import user_insights, format_user_insights

    if not db_path:
        config = ctx.obj.get('config', {}) if ctx.obj else {}
        db_path = get_db_path(config)

    if username is None:
        username = getpass.getuser()

    config = ctx.obj.get('config', {}) if ctx.obj else {}
    insights = user_insights(
        db_path=db_path,
        username=username,
        days=days,
        config=config,
    )
    # Their own heavy use of a login node (1.38.0): what ran, and the better way.
    _login = login_node.findings(db_path, username, config)
    _login_days = login_node.settings(config).days

    if output_json:
        out = asdict(insights)
        out["login_node"] = login_node.summary(_login, _login_days)
        click.echo(_json.dumps(out, indent=2, default=str))
        return

    text = format_user_insights(insights, detailed=detailed)
    click.echo(text)
    if _login:
        click.echo(login_node.text(_login, _login_days), nl=False)

    if any(i.severity == "critical" for i in insights.issues):
        raise SystemExit(2)


@edu.command('report')
@click.argument('group_name')
@click.option('--db', 'db_path', type=click.Path(exists=True), help='Database path')
@click.option('--days', default=90, help='Lookback period in days (default: 90)')
@click.option('--json', 'output_json', is_flag=True, help='Output as JSON')
@click.pass_context
def edu_report(ctx, group_name, db_path, days, output_json):
    """Generate a proficiency report for a course or lab group.

    Aggregates per-student proficiency data to produce insights like
    "15/20 students improved memory efficiency over the semester."

    The group_name maps to a Linux group (from SLURM accounting or
    LDAP). Configure group filters in nomad.toml.

    Examples:
        nomad edu report bio301
        nomad edu report bio301 --days 120
        nomad edu report physics-lab --json
    """
    from nomad.edu.population import format_group_report, group_known, group_report

    if not db_path:
        config = ctx.obj.get('config', {}) if ctx.obj else {}
        db_path = get_db_path(config)

    gr = group_report(str(db_path), group_name, days)

    if gr is None and group_known(str(db_path), group_name):
        click.echo(f"{group_name} has no members now: no one it lists in the groups collector's "
                   "latest run has an account here (its former members aren't counted).", err=True)
        raise SystemExit(1)
    if gr is None:
        click.echo(f"No data found for group '{group_name}'.", err=True)
        click.echo("Ensure group membership data has been collected:")
        click.echo("  nomad collect -C groups --once")
        click.echo("\nOr specify a database with --db:", err=True)
        click.echo(f"  nomad edu report {group_name} --db ~/nomad_demo.db", err=True)
        raise SystemExit(1)

    if output_json:
        from dataclasses import asdict
        result = asdict(gr)
        result.update(members_with_jobs=gr.members_with_jobs,
                      members_scored=gr.members_scored, jobs=gr.jobs,
                      scored_jobs=gr.scored_jobs, sites=gr.sites, days=days)
        click.echo(json.dumps(result, indent=2))
    else:
        click.echo(format_group_report(gr, days))

# =============================================================================
# DIAGNOSTICS COMMANDS
# =============================================================================


@edu.command('cloud')
@click.option('--db', 'db_path', type=click.Path(exists=True), help='Database path')
@click.option('--instance', 'instance_name', type=str, help='Specific instance')
@click.option('--days', default=7, help='Days to analyze (default: 7)')
@click.option('--json', 'output_json', is_flag=True, help='Output as JSON')
@click.pass_context
def edu_cloud(ctx, db_path, instance_name, days, output_json):
    """Cloud resource proficiency analysis.

    Analyzes how efficiently cloud instances are being used.
    Same proficiency framework as HPC jobs, applied to cloud.

    Examples:
        nomad edu cloud --db ~/nomad.db
        nomad edu cloud --instance ml-train-01
    """
    config = ctx.obj.get('config', {})
    if not db_path:
        db_path = str(get_db_path(config))
    import sqlite3 as _sql
    conn = _sql.connect(db_path)
    conn.row_factory = _sql.Row
    try:
        cloud_check = conn.execute(
            "SELECT COUNT(DISTINCT node_name) as n FROM cloud_metrics WHERE node_name NOT LIKE 'EC2/%'"
        ).fetchone()
    except _sql.OperationalError:
        click.echo("No cloud data found in database.")
        conn.close()
        return
    if not cloud_check or cloud_check['n'] == 0:
        click.echo("No cloud instances found.")
        conn.close()
        return
    cutoff_dt = (datetime.now() - timedelta(days=days)).isoformat()
    if instance_name:
        instances = [{'node_name': instance_name}]
    else:
        instances = conn.execute(
            "SELECT DISTINCT node_name, instance_type FROM cloud_metrics "
            "WHERE node_name NOT LIKE 'EC2/%' AND instance_type IS NOT NULL"
        ).fetchall()
    results = []
    for inst in instances:
        name = inst['node_name']
        cpu_row = conn.execute("SELECT AVG(value) as avg, MAX(value) as peak FROM cloud_metrics WHERE node_name = ? AND metric_name = 'cpu_util' AND timestamp > ?", (name, cutoff_dt)).fetchone()
        mem_row = conn.execute("SELECT AVG(value) as avg, MAX(value) as peak FROM cloud_metrics WHERE node_name = ? AND metric_name = 'mem_util' AND timestamp > ?", (name, cutoff_dt)).fetchone()
        gpu_row = conn.execute("SELECT AVG(value) as avg, MAX(value) as peak FROM cloud_metrics WHERE node_name = ? AND metric_name = 'gpu_util' AND timestamp > ?", (name, cutoff_dt)).fetchone()
        cost_row = conn.execute("SELECT SUM(value) as total, AVG(value) as daily FROM cloud_metrics WHERE (node_name = ? OR node_name = 'EC2/' || ?) AND metric_name = 'daily_cost_usd' AND timestamp > ?", (name, name, cutoff_dt)).fetchone()
        itype_row = conn.execute("SELECT DISTINCT instance_type FROM cloud_metrics WHERE node_name = ? AND instance_type IS NOT NULL LIMIT 1", (name,)).fetchone()
        cpu_avg = cpu_row['avg'] if cpu_row and cpu_row['avg'] else 0
        mem_avg = mem_row['avg'] if mem_row and mem_row['avg'] else 0
        gpu_avg = gpu_row['avg'] if gpu_row and gpu_row['avg'] else None
        total_cost = cost_row['total'] if cost_row and cost_row['total'] else 0
        daily_cost = cost_row['daily'] if cost_row and cost_row['daily'] else 0
        itype = itype_row['instance_type'] if itype_row else 'unknown'
        def score_util(avg):
            if avg <= 0:
                return 0
            if 60 <= avg <= 85:
                return min(100, 90 + (avg - 60) * 0.4)
            if avg > 85:
                return 85 - (avg - 85) * 0.5
            if avg >= 40:
                return 50 + (avg - 40) * 2.0
            if avg >= 20:
                return 20 + (avg - 20) * 1.5
            return avg
        cpu_score = round(score_util(cpu_avg), 1)
        mem_score = round(score_util(mem_avg), 1)
        gpu_score = round(score_util(gpu_avg), 1) if gpu_avg is not None and gpu_avg > 0 else None
        if gpu_score is not None:
            overall = cpu_score * 0.3 + mem_score * 0.25 + gpu_score * 0.25 + 50 * 0.2
        else:
            overall = cpu_score * 0.35 + mem_score * 0.30 + 50 * 0.35
        overall = round(overall, 1)
        def level(s):
            if s >= 90:
                return 'Excellent'
            if s >= 70:
                return 'Good'
            if s >= 50:
                return 'Developing'
            return 'Needs Work'
        results.append({'instance': name, 'type': itype, 'cpu_avg': round(cpu_avg, 1), 'mem_avg': round(mem_avg, 1),
            'gpu_avg': round(gpu_avg, 1) if gpu_avg else None, 'cpu_score': cpu_score, 'mem_score': mem_score,
            'gpu_score': gpu_score, 'overall_score': overall, 'overall_level': level(overall),
            'total_cost': round(total_cost, 2), 'daily_cost': round(daily_cost, 2)})
    conn.close()
    if output_json:
        import json
        click.echo(json.dumps({'instances': results, 'days': days}, indent=2))
        return
    hline = chr(9472) * 56
    click.echo()
    click.echo(click.style("  NØMAÐ Cloud Proficiency Report", bold=True))
    click.echo(f"  Analysis period: {days} days")
    click.echo("  " + hline)
    click.echo()
    for r in sorted(results, key=lambda x: x['overall_score']):
        lc = 'green' if r['overall_score'] >= 70 else 'yellow' if r['overall_score'] >= 50 else 'red'
        click.echo("  {}  ({})".format(click.style(r['instance'], bold=True), r['type']))
        click.echo("    Overall: {}".format(click.style("{:.1f}% -- {}".format(r['overall_score'], r['overall_level']), fg=lc)))
        for dim, val, score in [('CPU', r['cpu_avg'], r['cpu_score']), ('Memory', r['mem_avg'], r['mem_score'])]:
            color = 'green' if score >= 70 else 'yellow' if score >= 50 else 'red'
            bar_len = int(val / 5)
            bar = chr(9608) * bar_len + chr(9617) * (20 - bar_len)
            click.echo(f"    {dim:<10} [{click.style(bar, fg=color)}] Util: {val:.0f}%  Score: {score:.0f}%")
        if r.get('gpu_avg') is not None and r.get('gpu_score') is not None:
            color = 'green' if r['gpu_score'] >= 70 else 'yellow' if r['gpu_score'] >= 50 else 'red'
            bar_len = int(r['gpu_avg'] / 5)
            bar = chr(9608) * bar_len + chr(9617) * (20 - bar_len)
            click.echo("    {:<10} [{}] Util: {:.0f}%  Score: {:.0f}%".format('GPU', click.style(bar, fg=color), r['gpu_avg'], r['gpu_score']))
        click.echo("    Cost: ${:.2f}/day  (${:.2f} total)".format(r['daily_cost'], r['total_cost']))
        click.echo()
    avg_overall = sum(r['overall_score'] for r in results) / len(results)
    total_cost_all = sum(r['total_cost'] for r in results)
    needs_work = [r for r in results if r['overall_score'] < 50]
    lc = 'green' if avg_overall >= 70 else 'yellow' if avg_overall >= 50 else 'red'
    click.echo("  " + hline)
    click.echo("  Average Score: {}".format(click.style(f"{avg_overall:.1f}%", fg=lc, bold=True)))
    click.echo(f"  Total Cost ({days}d): ${total_cost_all:.2f}")
    if needs_work:
        names = ', '.join(r['instance'] for r in needs_work)
        click.echo(click.style("  Needs attention: " + names, fg='yellow'))
    click.echo()


@cli.group()
def diag():
    """NØMAÐ Diagnostics — Infrastructure troubleshooting.

    Analyze nodes, workstations, and storage devices to identify
    issues and get actionable recommendations.

    Examples:
        nomad diag node hpc-cluster node01
        nomad diag workstation ws-physics-01
        nomad diag nas storage-01
    """
    pass


@diag.command('node')
@click.argument('cluster', required=False, default=None)
@click.argument('node_name', required=False, default=None)
@click.option('--db', 'db_path', type=click.Path(exists=True), help='Database path')
@click.option('--hours', default=24, help='Hours of history to analyze (default: 24)')
@click.option('--json', 'output_json', is_flag=True, help='Output as JSON')
@click.pass_context
def diag_node(ctx, cluster, node_name, db_path, hours, output_json):
    """Diagnose an HPC node.

    Analyzes SLURM state, job history, resource utilization, and failure
    patterns to identify issues and suggest fixes.

    Examples:
        nomad diag node hpc-cluster node01
        nomad diag node gpu-cluster gpu01 --hours 48
        nomad diag node main-cluster node05 --json
    """
    from nomad.diag.node import diagnose_node, format_diagnostic

    # Clear screen for clean output
    if not output_json:
        click.echo("\033[2J\033[H", nl=False)

    if not db_path:
        config = ctx.obj.get('config', {}) if ctx.obj else {}
        db_path = get_db_path(config)

    if not db_path:
        click.echo("Error: No database found. Use --db or run 'nomad init'.", err=True)
        raise SystemExit(1)

    if cluster and "/" in cluster and not node_name:
        cluster, node_name = cluster.split("/", 1)
    if not cluster or not node_name:
        import sqlite3
        conn = sqlite3.connect(db_path)
        rows = conn.execute("SELECT DISTINCT cluster, node_name FROM node_state ORDER BY cluster, node_name").fetchall()
        conn.close()
        if not rows:
            click.echo("No nodes found in database.", err=True)
            raise SystemExit(1)
        click.echo("\nAvailable nodes:")
        for r in rows:
            click.echo(f"  {r[0]}/{r[1]}")
        click.echo("\nUsage: nomad diag node <cluster> <node_name>")
        return
    diag = diagnose_node(db_path, cluster, node_name, hours)

    if not diag:
        click.echo(f"Node {cluster}/{node_name} not found in database.", err=True)
        raise SystemExit(1)

    if output_json:
        import json
        from dataclasses import asdict
        result = asdict(diag)
        # Convert datetime to string
        if result.get('last_seen'):
            result['last_seen'] = str(result['last_seen'])
        click.echo(json.dumps(result, indent=2, default=str))
    else:
        click.echo(format_diagnostic(diag))


@diag.command('workstation')
@click.argument('hostname', required=False, default=None)
@click.option('--db', 'db_path', type=click.Path(exists=True), help='Database path')
@click.option('--hours', default=24, help='Hours of history to analyze (default: 24)')
@click.option('--json', 'output_json', is_flag=True, help='Output as JSON')
@click.pass_context
@click.option('--prereqs', is_flag=True, default=False,
              help='Run collection prerequisite checks (cgroup config, probe, SSH).')
@click.option('--ssh-user', default=None,
              help='Override SSH user for prereq checks. By default, SSH config (~/.ssh/config) decides — match what the collector does.')
def diag_workstation(ctx, hostname, db_path, hours, output_json, prereqs, ssh_user):
    """Diagnose a workstation.

    Analyzes system state, user sessions, resource utilization, and
    issues to identify problems and suggest fixes.

    Features:
    - CPU/memory utilization and bottlenecks
    - Disk usage and I/O performance
    - Active user sessions
    - Process analysis (runaway jobs, zombies)
    - Department/group association

    Examples:
        nomad diag workstation ws-physics-01
        nomad diag workstation lab-desktop-05 --hours 48
        nomad diag workstation chem-workstation --json
    """
    from nomad.diag.workstation import diagnose_workstation, format_diagnostic

    # Clear screen for clean output
    if not output_json:
        click.echo("\033[2J\033[H", nl=False)

    if not db_path:
        config = ctx.obj.get('config', {}) if ctx.obj else {}
        db_path = get_db_path(config)

    if not db_path:
        click.echo("Error: No database found. Use --db or run 'nomad init'.", err=True)
        raise SystemExit(1)

    if not hostname:
        import sqlite3
        conn = sqlite3.connect(db_path)
        rows = conn.execute("SELECT DISTINCT hostname FROM workstation_state ORDER BY hostname").fetchall()
        conn.close()
        if not rows:
            click.echo("No workstations found in database.", err=True)
            raise SystemExit(1)
        click.echo("\nAvailable workstations:")
        for r in rows:
            click.echo(f"  {r[0]}")
        click.echo("\nUsage: nomad diag workstation <hostname>")
        return
    diag = diagnose_workstation(
        db_path, hostname, hours,
        check_prereqs=prereqs,
        ssh_user=ssh_user,
    )

    if not diag:
        click.echo(f"Workstation {hostname} not found in database.", err=True)
        raise SystemExit(1)

    if output_json:
        import json
        from dataclasses import asdict
        result = asdict(diag)
        if result.get('last_seen'):
            result['last_seen'] = str(result['last_seen'])
        click.echo(json.dumps(result, indent=2, default=str))
    else:
        click.echo(format_diagnostic(diag))


@diag.command('nas')
@click.argument('hostname', required=False, default=None)
@click.option('--db', 'db_path', type=click.Path(exists=True), help='Database path')
@click.option('--hours', default=24, help='Hours of history to analyze (default: 24)')
@click.option('--json', 'output_json', is_flag=True, help='Output as JSON')
@click.pass_context
def diag_nas(ctx, hostname, db_path, hours, output_json):
    """Diagnose a NAS/storage device.

    Analyzes storage capacity, I/O throughput, NFS performance, and
    mount issues to identify problems and suggest fixes.

    Supports ZFS-specific diagnostics:
    - Pool health (zpool status)
    - Scrub status and errors
    - ARC hit rates
    - Snapshot usage
    - Quota enforcement

    Examples:
        nomad diag nas storage-01
        nomad diag nas zfs-home --hours 48
        nomad diag nas nfs-server --json
    """
    from nomad.diag.storage import diagnose_storage, format_diagnostic

    # Clear screen for clean output
    if not output_json:
        click.echo("\033[2J\033[H", nl=False)

    if not db_path:
        config = ctx.obj.get('config', {}) if ctx.obj else {}
        db_path = get_db_path(config)

    if not db_path:
        click.echo("Error: No database found. Use --db or run 'nomad init'.", err=True)
        raise SystemExit(1)

    if not hostname:
        import sqlite3
        conn = sqlite3.connect(db_path)
        rows = conn.execute("SELECT DISTINCT hostname FROM storage_state ORDER BY hostname").fetchall()
        conn.close()
        if not rows:
            click.echo("No storage devices found in database.", err=True)
            raise SystemExit(1)
        click.echo("\nAvailable storage devices:")
        for r in rows:
            click.echo(f"  {r[0]}")
        click.echo("\nUsage: nomad diag nas <hostname>")
        return
    diag = diagnose_storage(db_path, hostname, hours)

    if not diag:
        click.echo(f"Storage device {hostname} not found in database.", err=True)
        raise SystemExit(1)

    if output_json:
        import json
        from dataclasses import asdict
        result = asdict(diag)
        if result.get('last_seen'):
            result['last_seen'] = str(result['last_seen'])
        click.echo(json.dumps(result, indent=2, default=str))
    else:
        click.echo(format_diagnostic(diag))



@diag.command('network')
@click.option('--source', '-s', help='Source hostname (optional)')
@click.option('--dest', '-d', help='Destination hostname (optional)')
@click.option('--db', 'db_path', type=click.Path(exists=True), help='Database path')
@click.option('--hours', default=168, help='Hours of history to analyze (default: 168 = 1 week)')
@click.option('--json', 'output_json', is_flag=True, help='Output as JSON')
@click.pass_context
def diag_network(ctx, source, dest, db_path, hours, output_json):
    """Diagnose network performance."""
    from nomad.diag.network import diagnose_network, format_diagnostic
    if not output_json:
        click.echo("\033[2J\033[H", nl=False)
    if not db_path:
        config = ctx.obj.get('config', {}) if ctx.obj else {}
        db_path = get_db_path(config)
    if not db_path:
        click.echo("Error: No database found.", err=True)
        raise SystemExit(1)
    diag = diagnose_network(db_path, source, dest, hours)
    if not diag:
        click.echo("No network data found.", err=True)
        raise SystemExit(1)
    if output_json:
        import json
        from dataclasses import asdict
        result = asdict(diag)
        click.echo(json.dumps(result, indent=2, default=str))
    else:
        click.echo(format_diagnostic(diag))

@diag.command('gpu')
@click.option('--node', '-n', default=None, help='Limit to a specific node.')
@click.option('--health', is_flag=True, default=False, help='Show hardware health only (PCIe, ECC, remap).')
@click.option('--hours', default=24, type=int, show_default=True, help='Hours of history to analyze.')
@click.option('--db', 'db_path', default=None, type=click.Path(), help='Database path override.')
@click.pass_context
def diag_gpu(ctx, node, health, hours, db_path):
    """GPU diagnostic report: current state, workload patterns, hardware health.
 
    Without --health, shows utilization summary, workload classification
    distribution, and temperature status for all GPUs (or a specific node).
 
    With --health, focuses on PCIe replay counters, ECC errors, and row
    remap status — the early-warning signals for hardware degradation.
 
    Examples:
 
      nomad diag gpu
 
      nomad diag gpu --node node51
 
      nomad diag gpu --health
 
      nomad diag gpu --hours 48
    """
    import sqlite3
    from datetime import datetime, timedelta
 
    db_path = db_path or get_db_path(ctx.obj.get("config", {}) if ctx.obj else {})
    if not Path(db_path).exists():
        raise click.ClickException(f"Database not found: {db_path}")
 
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    cutoff = (datetime.now() - timedelta(hours=hours)).isoformat()
 
    # ------------------------------------------------------------------
    # Health-focused report
    # ------------------------------------------------------------------
    if health:
        click.echo(click.style(f"\nGPU Hardware Health ({hours}h window)", bold=True))
        click.echo("=" * 56)
 
        try:
            q = "SELECT * FROM gpu_health WHERE timestamp >= ? ORDER BY timestamp DESC"
            params = [cutoff]
            if node:
                q = "SELECT * FROM gpu_health WHERE timestamp >= ? AND node = ? ORDER BY timestamp DESC"
                params = [cutoff, node]
            rows = conn.execute(q, params).fetchall()
        except sqlite3.OperationalError:
            click.echo("  No gpu_health table found — DCGM not yet active on this cluster.")
            conn.close()
            return
 
        if not rows:
            click.echo("  No health data in the requested window.")
            conn.close()
            return
 
        # Summarise per (node, gpu_id): latest status + worst seen
        summary: dict[tuple, dict] = {}
        for row in rows:
            key = (row['node'], row['gpu_id'])
            if key not in summary:
                summary[key] = dict(row)
                summary[key]['worst_status'] = row['health_status']
            else:
                # Escalate worst status
                rank = {'OK': 0, 'WARN': 1, 'HOT': 2, 'CRIT': 3}
                if rank.get(row['health_status'], 0) > rank.get(summary[key]['worst_status'], 0):
                    summary[key]['worst_status'] = row['health_status']
 
        status_colors = {'OK': 'green', 'WARN': 'yellow', 'HOT': 'yellow', 'CRIT': 'red'}
        for (node_name, gpu_id), s in sorted(summary.items()):
            color = status_colors.get(s['worst_status'], 'white')
            badge = click.style(f"[{s['worst_status']:4s}]", fg=color, bold=True)
            click.echo(f"\n  {badge}  {node_name} GPU {gpu_id}")
            if s['pcie_replay_count'] > 0:
                rate = s.get('pcie_replay_rate_per_sec', 0)
                click.echo(f"         PCIe replay: {s['pcie_replay_count']} total  ({rate:.3f}/s)")
            if s['ecc_correctable_total'] > 0:
                click.echo(f"         ECC correctable: {s['ecc_correctable_total']}")
            if s['ecc_uncorrectable_total'] > 0:
                click.echo(click.style(
                    f"         ECC uncorrectable: {s['ecc_uncorrectable_total']}  (investigate)", fg='red'
                ))
            if s['row_remap_failure'] > 0:
                click.echo(click.style(
                    "         Row remap failure — remove from production", fg='red', bold=True
                ))
 
        conn.close()
        return
 
    # ------------------------------------------------------------------
    # Standard diagnostic report
    # ------------------------------------------------------------------
    click.echo(click.style(f"\nGPU Diagnostic ({hours}h window)", bold=True))
    if node:
        click.echo(f"Node filter: {node}")
    click.echo("=" * 56)
 
    try:
        q = """
            SELECT node_name, gpu_index, gpu_name,
                   AVG(gpu_util_percent) AS avg_util,
                   MAX(gpu_util_percent) AS max_util,
                   AVG(real_util_pct)    AS avg_real_util,
                   AVG(temperature_c)    AS avg_temp,
                   MAX(temperature_c)    AS max_temp,
                   AVG(memory_used_mb)   AS avg_mem_used,
                   MAX(memory_total_mb)  AS mem_total,
                   data_source,
                   COUNT(*) AS samples
            FROM gpu_stats
            WHERE timestamp >= ?
        """
        params: list = [cutoff]
        if node:
            q += " AND node_name = ?"
            params.append(node)
        q += " GROUP BY node_name, gpu_index ORDER BY node_name, gpu_index"
        rows = conn.execute(q, params).fetchall()
    except sqlite3.OperationalError as e:
        click.echo(f"  Database error: {e}")
        conn.close()
        return
 
    if not rows:
        click.echo("  No GPU data in the requested window.")
        conn.close()
        return
 
    for row in rows:
        avg_util = row['avg_util'] or 0
        avg_real = row['avg_real_util']
        avg_temp = row['avg_temp'] or 0
        max_temp = row['max_temp'] or 0
        mem_pct = (row['avg_mem_used'] / row['mem_total'] * 100) if row['mem_total'] else 0
        source = row['data_source'] or 'nvidia-smi'
 
        click.echo(f"\n  {row['node_name']}  GPU {row['gpu_index']}  {row['gpu_name']}")
        click.echo(f"    Data source : {source}  ({row['samples']} samples)")
        click.echo(f"    Util (smi)  : avg {avg_util:5.1f}%  max {row['max_util'] or 0:5.1f}%")
        if avg_real is not None:
            click.echo(f"    Real Util   : avg {avg_real:5.1f}%")
        click.echo(f"    Memory      : {mem_pct:5.1f}% avg used")
        temp_color = 'red' if max_temp >= 93 else ('yellow' if max_temp >= 85 else 'green')
        click.echo(f"    Temperature : avg {avg_temp:4.0f}°C  max {click.style(f'{max_temp}°C', fg=temp_color)}")
 
    # Workload classification distribution
    try:
        wq = """
            SELECT node_name, workload_class, COUNT(*) AS n
            FROM gpu_stats
            WHERE timestamp >= ? AND workload_class IS NOT NULL
        """
        wparams: list = [cutoff]
        if node:
            wq += " AND node_name = ?"
            wparams.append(node)
        wq += " GROUP BY node_name, workload_class ORDER BY node_name, n DESC"
        wrows = conn.execute(wq, wparams).fetchall()
    except sqlite3.OperationalError:
        wrows = []
 
    if wrows:
        click.echo(click.style("\n  Workload distribution", bold=True))
        current_node = None
        for wr in wrows:
            if wr['node_name'] != current_node:
                current_node = wr['node_name']
                click.echo(f"\n    {current_node}")
            click.echo(f"      {wr['workload_class']:30s}  {wr['n']:4d} samples")
 
    conn.close()
 

# =============================================================================
# INSIGHT ENGINE COMMANDS
# =============================================================================

@cli.group()
def insights():
    """NØMAÐ Insight Engine — operational narratives and analysis."""
    pass


@insights.command('brief')
@click.option('--db', 'db_path', type=click.Path(exists=True), help='Database path')
@click.option('--site', default=None, help='On a combined database (nomad sync), the site to read')
@click.option('--hours', type=int, default=24, help='Lookback window (hours)')
@click.option('--cluster', default=None, help='Cluster name for display')
@click.pass_context
def insights_brief(ctx, db_path, hours, cluster, site):
    """Print a concise operational briefing."""
    from nomad.insights import InsightEngine

    if not db_path:
        config = ctx.obj.get('config', {}) if ctx.obj else {}
        db_path = str(get_db_path(config))

    if not Path(db_path).exists():
        click.echo(f"Error: Database not found at {db_path}. Run 'nomad collect --once' first.", err=True)
        raise SystemExit(1)

    if cluster:
        cluster_name = cluster
    elif site:
        cluster_name = site
    else:
        from nomad.config import resolve_cluster_name
        cluster_name = resolve_cluster_name(ctx.obj.get('config', {}))
    try:
        engine = InsightEngine(db_path, hours=hours, cluster_name=cluster_name, site=site)
    except ValueError as e:
        click.echo(f"Error: {e}", err=True)
        raise SystemExit(1)
    click.echo(engine.brief())


@insights.command('detail')
@click.option('--db', 'db_path', type=click.Path(exists=True), help='Database path')
@click.option('--site', default=None, help='On a combined database (nomad sync), the site to read')
@click.option('--hours', type=int, default=24, help='Lookback window (hours)')
@click.option('--cluster', default=None, help='Cluster name for display')
@click.pass_context
def insights_detail(ctx, db_path, hours, cluster, site):
    """Print a detailed operational analysis."""
    from nomad.insights import InsightEngine

    if not db_path:
        config = ctx.obj.get('config', {}) if ctx.obj else {}
        db_path = str(get_db_path(config))

    if not Path(db_path).exists():
        click.echo(f"Error: Database not found at {db_path}. Run 'nomad collect --once' first.", err=True)
        raise SystemExit(1)

    if cluster:
        cluster_name = cluster
    elif site:
        cluster_name = site
    else:
        from nomad.config import resolve_cluster_name
        cluster_name = resolve_cluster_name(ctx.obj.get('config', {}))
    try:
        engine = InsightEngine(db_path, hours=hours, cluster_name=cluster_name, site=site)
    except ValueError as e:
        click.echo(f"Error: {e}", err=True)
        raise SystemExit(1)
    click.echo(engine.detail())


@insights.command('json')
@click.option('--db', 'db_path', type=click.Path(exists=True), help='Database path')
@click.option('--site', default=None, help='On a combined database (nomad sync), the site to read')
@click.option('--hours', type=int, default=24, help='Lookback window (hours)')
@click.option('--cluster', default=None, help='Cluster name for display')
@click.pass_context
def insights_json(ctx, db_path, hours, cluster, site):
    """Output insights as JSON (for API/Console integration)."""
    from nomad.insights import InsightEngine

    if not db_path:
        config = ctx.obj.get('config', {}) if ctx.obj else {}
        db_path = str(get_db_path(config))

    if not Path(db_path).exists():
        click.echo(f"Error: Database not found at {db_path}. Run 'nomad collect --once' first.", err=True)
        raise SystemExit(1)

    if cluster:
        cluster_name = cluster
    elif site:
        cluster_name = site
    else:
        from nomad.config import resolve_cluster_name
        cluster_name = resolve_cluster_name(ctx.obj.get('config', {}))
    try:
        engine = InsightEngine(db_path, hours=hours, cluster_name=cluster_name, site=site)
    except ValueError as e:
        click.echo(f"Error: {e}", err=True)
        raise SystemExit(1)
    click.echo(engine.to_json())


@insights.command('slack')
@click.option('--db', 'db_path', type=click.Path(exists=True), help='Database path')
@click.option('--site', default=None, help='On a combined database (nomad sync), the site to read')
@click.option('--hours', type=int, default=24, help='Lookback window (hours)')
@click.option('--cluster', default=None, help='Cluster name for display')
@click.option('--webhook', help='Slack webhook URL (if provided, posts directly)')
@click.pass_context
def insights_slack(ctx, db_path, hours, cluster, webhook, site):
    """Generate a Slack-formatted insight message."""
    from nomad.insights import InsightEngine

    if not db_path:
        config = ctx.obj.get('config', {}) if ctx.obj else {}
        db_path = str(get_db_path(config))

    if not Path(db_path).exists():
        click.echo(f"Error: Database not found at {db_path}. Run 'nomad collect --once' first.", err=True)
        raise SystemExit(1)

    if cluster:
        cluster_name = cluster
    elif site:
        cluster_name = site
    else:
        from nomad.config import resolve_cluster_name
        cluster_name = resolve_cluster_name(ctx.obj.get('config', {}))
    try:
        engine = InsightEngine(db_path, hours=hours, cluster_name=cluster_name, site=site)
    except ValueError as e:
        click.echo(f"Error: {e}", err=True)
        raise SystemExit(1)
    message = engine.to_slack()

    if webhook:
        import urllib.request
        import json as json_mod
        req = urllib.request.Request(
            webhook,
            data=json_mod.dumps({"text": message}).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            urllib.request.urlopen(req)
            click.echo("Posted to Slack.")
        except Exception as e:
            click.echo(f"Failed to post: {e}", err=True)
            click.echo(message)
    else:
        click.echo(message)


@insights.command('digest')
@click.option('--db', 'db_path', type=click.Path(exists=True), help='Database path')
@click.option('--site', default=None, help='On a combined database (nomad sync), the site to read')
@click.option('--hours', type=int, default=24, help='Lookback window (hours)')
@click.option('--cluster', default=None, help='Cluster name for display')
@click.option('--period', type=click.Choice(['daily', 'weekly']), default='daily', help='Digest period')
@click.option('--email', 'email_addr', help='Send via email (requires configured SMTP)')
@click.pass_context
def insights_digest(ctx, db_path, hours, cluster, period, email_addr, site):
    """Generate an email digest of insights."""
    from nomad.insights import InsightEngine

    if not db_path:
        config = ctx.obj.get('config', {}) if ctx.obj else {}
        db_path = str(get_db_path(config))

    if not Path(db_path).exists():
        click.echo(f"Error: Database not found at {db_path}. Run 'nomad collect --once' first.", err=True)
        raise SystemExit(1)

    if period == 'weekly':
        hours = max(hours, 168)

    if cluster:
        cluster_name = cluster
    elif site:
        cluster_name = site
    else:
        from nomad.config import resolve_cluster_name
        cluster_name = resolve_cluster_name(ctx.obj.get('config', {}))
    try:
        engine = InsightEngine(db_path, hours=hours, cluster_name=cluster_name, site=site)
    except ValueError as e:
        click.echo(f"Error: {e}", err=True)
        raise SystemExit(1)
    subject, body = engine.to_email(period=period)

    if email_addr:
        click.echo("Email delivery not yet configured. Subject and body below:")

    click.echo(f"Subject: {subject}")
    click.echo("")
    click.echo(body)

@insights.command('gpu')
@click.option('--node', '-n', default=None, help='Limit to a specific node.')
@click.option('--hours', default=6, type=int, show_default=True, help='Hours of history to summarize.')
@click.option('--db', 'db_path', default=None, type=click.Path(), help='Database path override.')
@click.pass_context
def insights_gpu(ctx, node, hours, db_path):
    """Narrative summary of GPU usage patterns and health concerns.
 
    Produces a human-readable summary of what the cluster's GPUs have
    been doing over the specified window. Highlights workload patterns,
    potential inefficiency (high nvidia-smi util but low Real Util),
    and any hardware health concerns from DCGM.
 
    Examples:
 
      nomad insights gpu
 
      nomad insights gpu --hours 12
 
      nomad insights gpu --node nd16
    """
    import sqlite3
    from datetime import datetime, timedelta
 
    db_path = db_path or get_db_path(ctx.obj.get("config", {}) if ctx.obj else {})
    if not Path(db_path).exists():
        raise click.ClickException(f"Database not found: {db_path}")
 
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    cutoff = (datetime.now() - timedelta(hours=hours)).isoformat()
 
    try:
        q = """
            SELECT node_name, gpu_index, gpu_name,
                   AVG(gpu_util_percent) AS avg_smi_util,
                   AVG(real_util_pct)    AS avg_real_util,
                   AVG(temperature_c)    AS avg_temp,
                   MAX(temperature_c)    AS max_temp,
                   data_source
            FROM gpu_stats
            WHERE timestamp >= ?
        """
        params: list = [cutoff]
        if node:
            q += " AND node_name = ?"
            params.append(node)
        q += " GROUP BY node_name, gpu_index"
        rows = conn.execute(q, params).fetchall()
    except sqlite3.OperationalError:
        click.echo("No GPU data found.")
        conn.close()
        return
 
    if not rows:
        click.echo(f"No GPU data in the last {hours}h.")
        conn.close()
        return
 
    # Dominant workload per node
    try:
        wq = """
            SELECT node_name, gpu_index, workload_class, COUNT(*) AS n
            FROM gpu_stats
            WHERE timestamp >= ? AND workload_class IS NOT NULL
        """
        wparams: list = [cutoff]
        if node:
            wq += " AND node_name = ?"
            wparams.append(node)
        wq += " GROUP BY node_name, gpu_index, workload_class ORDER BY n DESC"
        wrows = conn.execute(wq, wparams).fetchall()
        dominant: dict[tuple, str] = {}
        seen: set = set()
        for wr in wrows:
            key = (wr['node_name'], wr['gpu_index'])
            if key not in seen:
                dominant[key] = wr['workload_class']
                seen.add(key)
    except sqlite3.OperationalError:
        dominant = {}
 
    # Health summary
    try:
        hrows = conn.execute(
            "SELECT node, gpu_id, health_status FROM gpu_health "
            "WHERE timestamp >= ? ORDER BY timestamp DESC",
            [cutoff]
        ).fetchall()
        health_latest: dict[tuple, str] = {}
        for hr in hrows:
            key = (hr['node'], hr['gpu_id'])
            if key not in health_latest:
                health_latest[key] = hr['health_status']
    except sqlite3.OperationalError:
        health_latest = {}
 
    # ------------------------------------------------------------------
    # Generate narrative
    # ------------------------------------------------------------------
    click.echo(click.style(f"\nGPU Insights — last {hours}h", bold=True))
    if node:
        click.echo(f"Scope: {node}")
    click.echo()
 
    issues: list[str] = []
    narratives: list[str] = []
 
    for row in rows:
        node_name = row['node_name']
        gpu_id = row['gpu_index']
        gpu_name = row['gpu_name']
        avg_smi = row['avg_smi_util'] or 0
        avg_real = row['avg_real_util']
        avg_temp = row['avg_temp'] or 0
        max_temp = row['max_temp'] or 0
        source = row['data_source'] or 'nvidia-smi'
        key = (node_name, gpu_id)
        workload = dominant.get(key)
        health = health_latest.get(key, 'OK')
 
        # Build narrative sentence
        if workload and workload != 'idle':
            narrative = f"{node_name} GPU {gpu_id} has been running {workload}"
        elif avg_smi > 5:
            narrative = f"{node_name} GPU {gpu_id} is active ({avg_smi:.0f}% avg utilization)"
        else:
            narrative = f"{node_name} GPU {gpu_id} is idle"
 
        narratives.append(f"  {narrative}.")
 
        # Flag utilization gap (nvidia-smi high, Real Util low — suggests idle tensor cores)
        if avg_real is not None and avg_smi > 40 and avg_real < avg_smi * 0.6:
            gap = avg_smi - avg_real
            issues.append(
                f"  {node_name} GPU {gpu_id}: nvidia-smi reports {avg_smi:.0f}% but "
                f"Real Util is {avg_real:.0f}% — {gap:.0f}pt gap suggests kernel-launch overhead "
                f"or idle pipeline stages."
            )
 
        # Temperature warning
        if max_temp >= 90:
            issues.append(f"  {node_name} GPU {gpu_id}: peak temperature {max_temp}°C.")
 
        # Health issues
        if health == 'CRIT':
            issues.append(click.style(
                f"  {node_name} GPU {gpu_id}: CRITICAL health status — row remap failure or "
                f"uncorrectable ECC errors. Remove from production.", fg='red', bold=True
            ))
        elif health == 'HOT':
            issues.append(f"  {node_name} GPU {gpu_id}: HOT — temperature at or above warning threshold.")
        elif health == 'WARN':
            issues.append(f"  {node_name} GPU {gpu_id}: PCIe replay errors detected — monitor link health.")
 
    for line in narratives:
        click.echo(line)
 
    if issues:
        click.echo(click.style("\n  Attention:", bold=True))
        for issue in issues:
            click.echo(issue)
    else:
        click.echo(click.style("\n  No issues detected.", fg='green'))
 
    # DCGM coverage note
    sources = {row['data_source'] for row in rows if row['data_source']}
    if 'dcgm' not in sources:
        click.echo(
            "\n  Note: DCGM is not active on this cluster. Real Util, workload classification,\n"
            "  and hardware health metrics are unavailable. Install dcgm and set dcgmi in PATH\n"
            "  on GPU nodes to enable enhanced metrics."
        )
 
    conn.close()
 

# =============================================================================
# DYNAMICS COMMANDS
# =============================================================================
# ── CLI commands for `nomad energy` ──────────────────────────────────
# Paste this block into nomad/cli.py alongside the other command groups
# (e.g. immediately after the `dyn` group block). It relies on names already
# defined in cli.py: `cli`, `get_db_path`, and `click`. `resolve_cluster_name`
# and `EnergyEngine` are imported lazily inside the functions, mirroring how
# the dynamics commands are written.
#
# Commands wired here: energy (bare -> summary), report, user, carbon.
# Held for later (need engine support not yet built): forecast, predict, compare.
# =============================================================================
# ENERGY COMMANDS
# =============================================================================

def _energy_engine(ctx, db_path, hours, cluster_name, mode, region):
    """Build an EnergyEngine, resolving db/cluster from config like `dyn`.

    Includes the cluster-match safety net: if the resolved cluster name
    matches no jobs (common on the demo database, whose cluster is
    'demo-cluster'), fall back to all clusters with a one-line notice rather
    than silently reporting zeros.
    """
    from nomad.energy.engine import EnergyEngine

    config = ctx.obj.get('config', {})
    if db_path is None:
        db_path = str(get_db_path(config))
    if cluster_name is None:
        from nomad.config import resolve_cluster_name
        cluster_name = resolve_cluster_name(config)

    engine = EnergyEngine(db_path, hours=hours, cluster_name=cluster_name,
                          config=config, region=region, mode=mode)
    if engine.snapshot().n_jobs == 0:
        engine_all = EnergyEngine(db_path, hours=hours, cluster_name=None,
                                  config=config, region=region, mode=mode)
        if engine_all.snapshot().n_jobs > 0:
            click.echo(f"  (no jobs found for cluster '{cluster_name}'; "
                       f"showing all clusters)", err=True)
            return engine_all
    return engine


def _mode_option(fn):
    return click.option('--mode', type=click.Choice(['physical', 'allocation']),
                        default='physical', show_default=True,
                        help="Waste valuation: physical (carbon basis) or "
                             "allocation (capacity reserved).")(fn)


@cli.group(invoke_without_command=True)
@click.pass_context
def energy(ctx):
    """Energy consumption, waste, and carbon-footprint monitoring.

    \b
    Commands:
      nomad energy            Cluster energy + sustainability summary
      nomad energy report     Breakdown by partition / group / user
      nomad energy user NAME  Per-user energy profile and recommendations
      nomad energy carbon     CO2 view with configurable carbon intensity

    Running `nomad energy` with no subcommand shows the summary.
    """
    if ctx.invoked_subcommand is None:
        ctx.invoke(energy_summary)


@energy.command('summary')
@click.option('--db', 'db_path', type=click.Path(exists=True), help='Database path')
@click.option('--hours', type=int, default=168, show_default=True,
              help='Analysis window (hours)')
@click.option('--cluster', 'cluster_name', default=None, help='Cluster name')
@click.option('--region', default=None,
              help='Carbon region override (e.g. eGRID subregion SRVC)')
@_mode_option
@click.option('--explain', is_flag=True, help='Show the watts->CO2 chain and provenance')
@click.option('--json', 'output_json', is_flag=True, help='JSON output')
@click.pass_context
def energy_summary(ctx, db_path, hours, cluster_name, region, mode, explain, output_json):
    """Cluster-wide energy and sustainability summary."""
    engine = _energy_engine(ctx, db_path, hours, cluster_name, mode, region)
    if output_json:
        click.echo(engine.to_json())
    else:
        click.echo(engine.full_summary(explain=explain))


@energy.command('report')
@click.option('--db', 'db_path', type=click.Path(exists=True), help='Database path')
@click.option('--hours', type=int, default=168, show_default=True,
              help='Analysis window (hours)')
@click.option('--by', 'group_by', type=click.Choice(['partition', 'group', 'user']),
              default='partition', show_default=True, help='Breakdown dimension')
@click.option('--cluster', 'cluster_name', default=None, help='Cluster name')
@click.option('--region', default=None, help='Carbon region override')
@_mode_option
@click.pass_context
def energy_report(ctx, db_path, hours, group_by, cluster_name, region, mode):
    """Detailed energy report broken down by partition, group, or user.

    Ranked by recoverable energy -- the report admins send to leadership and
    the data behind the per-group figures.
    """
    engine = _energy_engine(ctx, db_path, hours, cluster_name, mode, region)
    click.echo(engine.report(group_by=group_by))


@energy.command('user')
@click.argument('username')
@click.option('--db', 'db_path', type=click.Path(exists=True), help='Database path')
@click.option('--hours', type=int, default=168, show_default=True,
              help='Analysis window (hours)')
@click.option('--cluster', 'cluster_name', default=None, help='Cluster name')
@click.option('--region', default=None, help='Carbon region override')
@_mode_option
@click.option('--explain', is_flag=True, help='Show provenance')
@click.pass_context
def energy_user(ctx, username, db_path, hours, cluster_name, region, mode, explain):
    """Per-user energy profile: footprint, efficiency score, recommendations.

    Output is framed as opportunities, not failures.
    """
    engine = _energy_engine(ctx, db_path, hours, cluster_name, mode, region)
    click.echo(engine.user_profile(username, explain=explain))


@energy.command('carbon')
@click.option('--db', 'db_path', type=click.Path(exists=True), help='Database path')
@click.option('--hours', type=int, default=168, show_default=True,
              help='Analysis window (hours)')
@click.option('--cluster', 'cluster_name', default=None, help='Cluster name')
@click.option('--region', default=None,
              help='Carbon region override (e.g. SRVC, CAMX, or country code)')
@_mode_option
@click.option('--explain', is_flag=True, help='Show the carbon-intensity source and chain')
@click.pass_context
def energy_carbon(ctx, db_path, hours, cluster_name, region, mode, explain):
    """CO2 view with configurable regional carbon intensity.

    Use --region to compare the same workload across grids
    (e.g. --region CAMX vs --region SRVC vs --region IN).
    """
    engine = _energy_engine(ctx, db_path, hours, cluster_name, mode, region)
    click.echo(engine.carbon_report(explain=explain))


@energy.command('compare')
@click.option('--db', 'db_path', type=click.Path(exists=True), help='Database path')
@click.option('--split', default=None,
              help='Split date (YYYY-MM-DD) for before vs after. '
                   'Default: midpoint of the data span.')
@click.option('--cluster', 'cluster_name', default=None, help='Cluster name')
@click.option('--region', default=None, help='Carbon region override')
@_mode_option
@click.pass_context
def energy_compare(ctx, db_path, split, cluster_name, region, mode):
    """Compare energy efficiency before vs after a point in time.

    Reads two periods out of one timeline. With an intervention dataset,
    omit --split to split at the data midpoint (the intervention point), or
    pass --split YYYY-MM-DD explicitly. Reports the change in recoverable
    energy, the efficiency shift, and the CO2 avoided.
    """
    from datetime import datetime
    split_dt = datetime.fromisoformat(split) if split else None
    # Large check-window so the cluster-match guard sees the full data span.
    engine = _energy_engine(ctx, db_path, 24 * 90, cluster_name, mode, region)
    click.echo(engine.compare(split=split_dt))


@energy.command('forecast')
@click.option('--db', 'db_path', type=click.Path(exists=True), help='Database path')
@click.option('--horizon', type=click.Choice(['30d', 'quarter', 'semester', 'year']),
              default='semester', show_default=True, help='Projection horizon')
@click.option('--buckets', type=int, default=8, show_default=True,
              help='Number of time buckets to fit the trend over')
@click.option('--cluster', 'cluster_name', default=None, help='Cluster name')
@click.option('--region', default=None, help='Carbon region override')
@_mode_option
@click.pass_context
def energy_forecast(ctx, db_path, horizon, buckets, cluster_name, region, mode):
    """Project consumed and recoverable energy forward via trend analysis.

    Aggregate linear extrapolation over the data span -- shows where
    consumption and waste are heading side by side. This is a trend, not a
    per-job prediction (see future `nomad energy predict`).
    """
    engine = _energy_engine(ctx, db_path, 24 * 365, cluster_name, mode, region)
    click.echo(engine.forecast_report(horizon=horizon))


@energy.command('predict')
@click.option('--db', 'db_path', type=click.Path(exists=True), help='Database path')
@click.option('--method', type=click.Choice(['tessera', 'baseline']), default='tessera',
              show_default=True,
              help='tessera = full topology model (needs nomad-hpc[predict]); '
                   'baseline = logistic regression, always available.')
@click.option('--top', type=int, default=15, show_default=True,
              help='Show the N highest-risk submissions.')
@click.option('--threshold', type=float, default=0.6, show_default=True,
              help='Unused-walltime fraction that counts as high-waste (label).')
@click.option('--cluster', 'cluster_name', default=None, help='Cluster name')
@click.pass_context
def energy_predict(ctx, db_path, method, top, threshold, cluster_name):
    """Predict which job submissions will waste energy, before they run.

    Classifies jobs from request-time features only (requested cores, GPUs,
    walltime, memory, partition, time-of-day) -- no runtime leakage -- so the
    risk score is actionable at submission time. Use it to target right-sizing
    advice at the submissions most likely to over-reserve.

    Output is a risk RANKING, not a calibrated probability.
    """
    from nomad.energy.tessera_bridge import predict_energy_waste
    from nomad.energy import formatters as fmt

    config = ctx.obj.get('config', {})
    # Resolve db/cluster exactly like the other energy commands:
    # get_db_path is module-level in cli.py; resolve_cluster_name is in config.
    if db_path is None:
        db_path = str(get_db_path(config))
    if cluster_name is None:
        from nomad.config import resolve_cluster_name
        cluster_name = resolve_cluster_name(config)

    def _run(cluster):
        return predict_energy_waste(
            db_path, config=config, cluster_name=cluster,
            method=method, waste_threshold=threshold,
        )

    try:
        result = _run(cluster_name)
        # cluster-match safety net (same as _energy_engine): if the resolved
        # cluster matches nothing, fall back to all clusters with a notice.
        if result.n_jobs == 0 and cluster_name:
            alt = _run(None)
            if alt.n_jobs > 0:
                click.echo(f"  (no jobs for cluster '{cluster_name}'; "
                           "showing all clusters)", err=True)
                result = alt
    except ImportError as exc:
        raise click.ClickException(str(exc))

    if result.n_jobs == 0:
        click.echo("No completed jobs found to predict on.")
        return
    click.echo(fmt.format_prediction_cli(result, top=top))


def _dyn_site(db_path, site):
    """The site for a dyn command; exits with the reason on a bad or missing one."""
    from nomad.db import scope
    try:
        return scope.require_site(db_path, site)
    except ValueError as e:
        click.echo(f"Error: {e}", err=True)
        raise SystemExit(1)


@cli.group()
def dyn():
    """System dynamics analysis — ecological and economic metrics.

    Quantitative frameworks from community ecology and economics
    applied to research computing usage patterns.

    \b
    Commands:
      nomad dyn               Full dynamics summary
      nomad dyn diversity     Workload diversity indices
      nomad dyn niche         Resource usage overlap between groups
      nomad dyn capacity      Multi-dimensional carrying capacity
      nomad dyn resilience    Recovery time after disturbance events
      nomad dyn externality   Inter-group impact quantification
    """
    pass



@dyn.command('summary')
@click.option('--db', 'db_path', type=click.Path(exists=True), help='Database path')
@click.option('--site', default=None, help='On a combined database (nomad sync), the site to read')
@click.option('--hours', type=int, default=168, help='Analysis window (hours)')
@click.option('--cluster', 'cluster_name', default=None, help='Cluster name')
@click.option('--json', 'output_json', is_flag=True, help='JSON output')
@click.pass_context
def dyn_summary(ctx, db_path, hours, cluster_name, output_json, site):
    """Full dynamics summary combining all metrics.

    Produces a holistic assessment of workload diversity, niche overlap,
    carrying capacity, resilience, and inter-group externalities.
    """
    from nomad.dynamics.engine import DynamicsEngine

    config = ctx.obj.get('config', {})
    if db_path is None:
        db_path = str(get_db_path(config))
    if cluster_name is None:
        cluster_name = site or config.get('cluster', {}).get('name', 'cluster')

    try:
        engine = DynamicsEngine(db_path, hours=hours, cluster_name=cluster_name, site=site)
    except ValueError as e:
        click.echo(f"Error: {e}", err=True)
        raise SystemExit(1)

    if output_json:
        click.echo(engine.to_json())
    else:
        click.echo(engine.full_summary())


@dyn.command('diversity')
@click.option('--db', 'db_path', type=click.Path(exists=True), help='Database path')
@click.option('--site', default=None, help='On a combined database (nomad sync), the site to read')
@click.option('--hours', type=int, default=168, help='Analysis window (hours)')
@click.option('--by', 'dimension', type=click.Choice(['group', 'partition', 'user']),
              default='group', help='Dimension to measure diversity over')
@click.option('--json', 'output_json', is_flag=True, help='JSON output')
@click.pass_context
def dyn_diversity(ctx, db_path, hours, dimension, output_json, site):
    """Workload diversity indices (Shannon, Simpson).

    \b
    Measures how evenly workload is distributed across groups,
    partitions, or users. Tracks trends over time and warns
    when diversity drops below safe levels.

    \b
    Examples:
      nomad dyn diversity                # diversity by group
      nomad dyn diversity --by partition  # diversity by partition
      nomad dyn diversity --hours 720    # 30-day window
    """
    from nomad.dynamics.engine import DynamicsEngine
    from nomad.dynamics.formatters import format_diversity_json

    config = ctx.obj.get('config', {})
    if db_path is None:
        db_path = str(get_db_path(config))

    try:
        engine = DynamicsEngine(db_path, hours=hours, site=site)
    except ValueError as e:
        click.echo(f"Error: {e}", err=True)
        raise SystemExit(1)

    if output_json:
        import json
        click.echo(json.dumps(format_diversity_json(engine.diversity), indent=2))
    else:
        click.echo(engine.diversity_report(dimension=dimension))


@dyn.command('niche')
@click.option('--db', 'db_path', type=click.Path(exists=True), help='Database path')
@click.option('--site', default=None, help='On a combined database (nomad sync), the site to read')
@click.option('--hours', type=int, default=168, help='Analysis window (hours)')
@click.option('--threshold', type=float, default=0.6, help='Overlap threshold for flagging')
@click.option('--json', 'output_json', is_flag=True, help='JSON output')
@click.pass_context
def dyn_niche(ctx, db_path, hours, threshold, output_json, site):
    """Resource usage overlap between user communities.

    \b
    Computes pairwise niche overlap (Pianka's index) between groups.
    Flags pairs of groups whose average requests are similar. Similar
    requests are not the same as running at the same time. Needs each job
    placed in one group (see docs/dynamics.md).

    \b
    Examples:
      nomad dyn niche                    # default threshold 0.6
      nomad dyn niche --threshold 0.5    # more sensitive
      nomad dyn niche --json             # JSON output for Console
    """
    from nomad.dynamics.niche import compute_niche_overlap
    from nomad.dynamics.formatters import format_niche_cli, format_niche_json

    config = ctx.obj.get('config', {})
    if db_path is None:
        db_path = str(get_db_path(config))

    site = _dyn_site(db_path, site)
    result = compute_niche_overlap(db_path, hours=hours, overlap_threshold=threshold, site=site)

    if output_json:
        import json
        click.echo(json.dumps(format_niche_json(result), indent=2))
    else:
        click.echo(format_niche_cli(result))


@dyn.command('capacity')
@click.option('--db', 'db_path', type=click.Path(exists=True), help='Database path')
@click.option('--site', default=None, help='On a combined database (nomad sync), the site to read')
@click.option('--hours', type=int, default=168, help='Analysis window (hours)')
@click.option('--json', 'output_json', is_flag=True, help='JSON output')
@click.pass_context
def dyn_capacity(ctx, db_path, hours, output_json, site):
    """Multi-dimensional carrying capacity utilization.

    \b
    Analyzes utilization across CPU, memory, GPU, I/O, and scheduler
    queue. Identifies the binding constraint (Liebig's law of the
    minimum) and projects time to saturation.

    \b
    Examples:
      nomad dyn capacity            # current capacity report
      nomad dyn capacity --json     # JSON output for Console
    """
    from nomad.dynamics.capacity import compute_capacity
    from nomad.dynamics.formatters import format_capacity_cli, format_capacity_json

    config = ctx.obj.get('config', {})
    if db_path is None:
        db_path = str(get_db_path(config))

    site = _dyn_site(db_path, site)
    result = compute_capacity(db_path, hours=hours, site=site)

    if output_json:
        import json
        click.echo(json.dumps(format_capacity_json(result), indent=2))
    else:
        click.echo(format_capacity_cli(result))


@dyn.command('resilience')
@click.option('--db', 'db_path', type=click.Path(exists=True), help='Database path')
@click.option('--site', default=None, help='On a combined database (nomad sync), the site to read')
@click.option('--hours', type=int, default=720, help='Analysis window (hours, default 30 days)')
@click.option('--json', 'output_json', is_flag=True, help='JSON output')
@click.pass_context
def dyn_resilience(ctx, db_path, hours, output_json, site):
    """Recovery time after disturbance events.

    \b
    Detects disturbance events (node failures, job failure spikes)
    and computes mean/median recovery time. Tracks whether the
    cluster is becoming more or less resilient over time.

    \b
    Requires historical data — longer time windows produce better
    resilience estimates.

    \b
    Examples:
      nomad dyn resilience               # 30-day window
      nomad dyn resilience --hours 2160  # 90-day window
    """
    from nomad.dynamics.resilience import compute_resilience
    from nomad.dynamics.formatters import format_resilience_cli, format_resilience_json

    config = ctx.obj.get('config', {})
    if db_path is None:
        db_path = str(get_db_path(config))

    site = _dyn_site(db_path, site)
    result = compute_resilience(db_path, hours=hours, site=site)

    if output_json:
        import json
        click.echo(json.dumps(format_resilience_json(result), indent=2))
    else:
        click.echo(format_resilience_cli(result))


@dyn.command('externality')
@click.option('--db', 'db_path', type=click.Path(exists=True), help='Database path')
@click.option('--site', default=None, help='On a combined database (nomad sync), the site to read')
@click.option('--hours', type=int, default=168, help='Analysis window (hours)')
@click.option('--threshold', type=float, default=0.3, help='Minimum correlation to report')
@click.option('--json', 'output_json', is_flag=True, help='JSON output')
@click.pass_context
def dyn_externality(ctx, db_path, hours, threshold, output_json, site):
    """Inter-user/group impact quantification.

    \b
    Correlates each group's resource-intensive behavior with other
    groups' job failure rates. Answers: "whose jobs are hurting
    other people's jobs?"

    \b
    Examples:
      nomad dyn externality                  # default threshold
      nomad dyn externality --threshold 0.2  # more sensitive
    """
    from nomad.dynamics.externality import compute_externalities
    from nomad.dynamics.formatters import format_externality_cli, format_externality_json

    config = ctx.obj.get('config', {})
    if db_path is None:
        db_path = str(get_db_path(config))

    site = _dyn_site(db_path, site)
    result = compute_externalities(db_path, hours=hours, correlation_threshold=threshold, site=site)

    if output_json:
        import json
        click.echo(json.dumps(format_externality_json(result), indent=2))
    else:
        click.echo(format_externality_cli(result))

# =============================================================================
# REFERENCE COMMANDS
# =============================================================================

@cli.command('ref')
@click.argument('topic_parts', nargs=-1)
def ref(topic_parts):
    """Built-in reference and documentation.

    Look up any NØMAÐ command, module, configuration option, or concept.

    \b
    Examples:
      nomad ref                          Browse all topics
      nomad ref alerts                   Alert system overview
      nomad ref dyn diversity            Dynamics diversity command
      nomad ref collectors disk          Disk collector details
      nomad ref config                   Configuration reference
      nomad ref search regime divergence Search all documentation
      nomad ref tessera                  TESSERA methodology
      nomad ref concepts governance      Ostrom governance framework
    """
    from nomad.reference import KnowledgeBase, ReferenceFormatter

    kb = KnowledgeBase()
    fmt = ReferenceFormatter()

    if not topic_parts:
        # No arguments — show index
        categories = {}
        for entry in kb.list_topics():
            cat = entry.category or "other"
            if cat not in categories:
                categories[cat] = []
            categories[cat].append(entry)
        click.echo(fmt.format_index(categories))
        return

    # Handle 'search' as special first word
    if topic_parts[0] == "search":
        query = " ".join(topic_parts[1:]) if len(topic_parts) > 1 else ""
        if not query:
            click.echo("\nUsage: nomad ref search <query>")
            click.echo("Example: nomad ref search regime divergence\n")
            return
        results = kb.search(query, max_results=10)
        click.echo(fmt.format_search_results(query, results))
        return

    # Build the topic key from parts
    # Try increasingly specific keys: "dyn.diversity", then "dyn", etc.
    # For "dyn diversity" -> try "dyn.diversity" first, then "dyn"
    # For "collectors disk" -> try "collectors.disk" first
    # For "concepts regime_divergence" -> try "concepts.regime_divergence"

    # Strategy: join all parts with dots and try exact match first
    full_key = ".".join(topic_parts)
    entry = kb.get(full_key)
    if entry:
        click.echo(fmt.format_entry(entry))
        children = kb.get_children(full_key)
        if children:
            click.echo(fmt.format_topic_list(children, heading="Subtopics"))
        return

    # Try with underscores instead of dots for multi-word concepts
    # e.g., "concepts regime divergence" -> "concepts.regime_divergence"
    if len(topic_parts) >= 2:
        prefix = topic_parts[0]
        rest = "_".join(topic_parts[1:])
        underscore_key = f"{prefix}.{rest}"
        entry = kb.get(underscore_key)
        if entry:
            click.echo(fmt.format_entry(entry))
            return

    # Try just the first word as the key
    first = topic_parts[0]
    entry = kb.get(first)
    if entry:
        click.echo(fmt.format_entry(entry))
        children = kb.get_children(first)
        if children:
            click.echo(fmt.format_topic_list(children, heading="Subtopics"))

        # If there were additional words, they might be a subtopic we missed
        if len(topic_parts) > 1:
            sub_key = first + "." + ".".join(topic_parts[1:])
            sub_entry = kb.get(sub_key)
            if sub_entry and sub_entry.key != entry.key:
                click.echo("\n" + "=" * 40 + "\n")
                click.echo(fmt.format_entry(sub_entry))
        return

    # Nothing found by key — fall back to search
    query = " ".join(topic_parts)
    results = kb.search(query, max_results=5)
    if results:
        click.echo(fmt.format_search_results(query, results))
    else:
        click.echo(f"\nNo reference entry found for '{query}'.")
        click.echo("Use 'nomad ref' to browse topics or 'nomad ref search <query>' to search.\n")



# =============================================================================
# DEVELOPER TOOLCHAIN COMMANDS
# =============================================================================

from nomad.dev.cli_commands import dev
cli.add_command(dev)

# Actions the Console can start, on the hub or through a site's agent.
from nomad.actions.cli import actions_group, agent_group  # noqa: E402
cli.add_command(actions_group)
cli.add_command(agent_group)
# Draining a node and resuming it (1.31), by hand or as the Console's actions.
from nomad.node_cli import node_group  # noqa: E402
cli.add_command(node_group)

# Declared maintenance windows (1.37.0): alerts held, the Console says so.
from nomad.maintenance_cli import maintenance_group  # noqa: E402
cli.add_command(maintenance_group)

# The weekly email to each person about their own use (1.39.0).
from nomad.notices_cli import notices_group  # noqa: E402
cli.add_command(notices_group)
from nomad.licenses_cli import licenses_group  # noqa: E402
cli.add_command(licenses_group)

# What the Console's /api/v1 answers: sites, a person, a lab.
from nomad.facts.cli import facts_group  # noqa: E402
cli.add_command(facts_group)
# What nomad publishes for Prometheus (1.52.0).
from nomad.metrics_cli import metrics_group  # noqa: E402
cli.add_command(metrics_group)
from nomad.config.course_cli import course_group, interactive_group  # noqa: E402
cli.add_command(course_group)
cli.add_command(interactive_group)
# Acting on an interactive server's sessions (1.43.0): sessions, stop, clear, restart.
import nomad.interactive_cli  # noqa: E402,F401  (its commands join `nomad interactive`)
# What a job should ask for, before it runs (1.18).
from nomad.submit.cli import size_cmd, submit_cmd  # noqa: E402
from nomad.submit.gate_cli import gate_group  # noqa: E402
cli.add_command(size_cmd)
cli.add_command(submit_cmd)
cli.add_command(gate_group)
# Who the Console's My files is open to (1.60.0).
from nomad.submit.files_cli import files_group  # noqa: E402
cli.add_command(files_group)
# nomad's own databases (1.61.0): status, tidy, vacuum.
from nomad.db_cli import db_group  # noqa: E402
cli.add_command(db_group)
# What the policy watch found on login and compute nodes (1.19).
from nomad.watch.cli import watch_group  # noqa: E402
cli.add_command(watch_group)
# Each term, a lab's PI says who is still in it (1.33).
from nomad.lab_check_cli import check_group as lab_check_group  # noqa: E402
lab.add_command(lab_check_group)
# A lab's PI asks research computing for accounts (1.42).
from nomad.lab_accounts_cli import accounts_group as lab_accounts_group  # noqa: E402
lab.add_command(lab_accounts_group)

from nomad.condo.access_check import condo_check_command  # noqa: E402
lab.add_command(condo_check_command)
from nomad.storage.cold_cli import cold_group  # noqa: E402
storage_group.add_command(cold_group)
from nomad.learn.cli import ml_group  # noqa: E402
cli.add_command(ml_group)
# Practice runs: small inputs that show how a job runs (1.34).
from nomad.demos.cli import demos_group  # noqa: E402
cli.add_command(demos_group)

# =============================================================================
# COMMUNITY COMMANDS
# =============================================================================

@cli.group()
def community():
    """NØMAÐ Community Dataset commands."""
    pass


@community.command('export')
@click.option('--db', 'db_path', type=click.Path(exists=True), help='Database path')
@click.option('--output', '-o', required=True, type=click.Path(), help='Output file (.parquet or .json)')
@click.option('--salt-file', type=click.Path(exists=True), help='File containing institution salt')
@click.option('--salt', help='Institution salt (use --salt-file for security)')
@click.option('--institution-type', type=click.Choice(['academic', 'government', 'industry', 'nonprofit']),
              default='academic', help='Institution type')
@click.option('--cluster-type', type=click.Choice([
    'cpu_small', 'cpu_medium', 'cpu_large',
    'gpu_small', 'gpu_medium', 'gpu_large',
    'mixed_small', 'mixed_medium', 'mixed_large'
]), default='mixed_small', help='Cluster type')
@click.option('--start-date', help='Start date (YYYY-MM-DD)')
@click.option('--end-date', help='End date (YYYY-MM-DD)')
@click.pass_context
def community_export(ctx, db_path, output, salt_file, salt, institution_type, cluster_type, start_date, end_date):
    """Export anonymized data for community dataset."""
    from pathlib import Path

    from nomad.community import export_community_data

    if salt_file:
        with open(salt_file) as f:
            salt = f.read().strip()
    elif not salt:
        click.echo("Error: Either --salt or --salt-file is required", err=True)
        raise SystemExit(1)

    if not db_path:
        config = ctx.obj.get('config', {}) if ctx.obj else {}
        db_path = str(get_db_path(config))

    if not Path(db_path).exists():
        click.echo(f"Error: Database not found at {db_path}. Run 'nomad collect --once' first.", err=True)
        raise SystemExit(1)

    try:
        export_community_data(
            db_path=Path(db_path),
            output_path=Path(output),
            salt=salt,
            institution_type=institution_type,
            cluster_type=cluster_type,
            start_date=start_date,
            end_date=end_date,
        )
    except ValueError as e:
        click.echo(f"Error: {e}", err=True)
        raise SystemExit(1) from None


@community.command('verify')
@click.argument('file_path', type=click.Path(exists=True))
def community_verify(file_path):
    """Verify an export file meets community standards."""
    from pathlib import Path

    from nomad.community import verify_export
    result = verify_export(Path(file_path))
    raise SystemExit(0 if result['valid'] else 1)


@community.command('preview')
@click.argument('file_path', type=click.Path(exists=True))
@click.option('-n', 'n_samples', default=5, help='Number of sample records')
def community_preview(file_path, n_samples):
    """Preview an export file."""
    from pathlib import Path

    from nomad.community import preview_export
    preview_export(Path(file_path), n_samples=n_samples)



def main() -> None:
    """Entry point for CLI."""
    cli(obj={})



cli.add_command(issue_group, 'issue')

if __name__ == '__main__':
    main()


@cli.command('report-interactive')
@click.option('--server-id', default='local', help='Server identifier')
@click.option('--idle-hours', type=int, default=24, help='Hours to consider session stale')
@click.option('--memory-threshold', type=int, default=4096, help='Memory hog threshold (MB)')
@click.option('--max-idle', type=int, default=5, help='Max idle sessions per user before alert')
@click.option('--json', 'as_json', is_flag=True, help='Output as JSON')
@click.option('--quiet', '-q', is_flag=True, help='Only show alerts')
def report_interactive(server_id, idle_hours, memory_threshold, max_idle, as_json, quiet):
    """Report on interactive sessions (RStudio/Jupyter).
    
    Monitors running sessions and identifies:
    - Users with many idle sessions
    - Sessions idle for extended periods (stale)
    - Sessions consuming excessive memory (memory hogs)
    
    Examples:
        nomad report-interactive              # Full report
        nomad report-interactive --json       # JSON output
        nomad report-interactive --quiet      # Only show alerts
    """
    import json as json_module

    try:
        from nomad.collectors.interactive import get_report, print_report
    except (ImportError, SyntaxError):
        click.echo("Error: Interactive collector requires Python 3.7+", err=True)
        raise SystemExit(1) from None

    data = get_report(
        server_id=server_id,
        idle_hours=idle_hours,
        memory_hog_mb=memory_threshold,
        max_idle=max_idle
    )

    if as_json:
        click.echo(json_module.dumps(data, indent=2))
        return

    if quiet:
        alerts = data.get('alerts', {})
        has_alerts = False

        if alerts.get('idle_session_hogs'):
            has_alerts = True
            click.echo(f"[!] Users with >{max_idle} idle sessions:")
            for u in alerts['idle_session_hogs']:
                click.echo(f"    {u['user']}: {u['idle']} idle ({u['rstudio']} RStudio, {u['jupyter']} Jupyter), {u['memory_mb']:.0f} MB")

        if alerts.get('stale_sessions'):
            has_alerts = True
            click.echo(f"\n[!] Stale sessions (idle >{idle_hours}h): {len(alerts['stale_sessions'])}")
            for s in alerts['stale_sessions'][:10]:
                click.echo(f"    {s['user']}: {s['session_type']}, {s['age_hours']:.0f}h old, {s['mem_mb']:.0f} MB")

        if alerts.get('memory_hogs'):
            has_alerts = True
            click.echo(f"\n[!] Memory hogs (>{memory_threshold/1024:.0f}GB): {len(alerts['memory_hogs'])}")
            for s in alerts['memory_hogs'][:10]:
                click.echo(f"    {s['user']}: {s['session_type']}, {s['mem_mb']/1024:.1f} GB")

        if not has_alerts:
            click.echo("No alerts - all sessions within thresholds")
        return

    print_report(data)



@diag.command('cloud')
@click.argument('instance_name')
@click.option('--db', 'db_path', type=click.Path(exists=True), help='Database path')
@click.option('--days', default=7, help='Days of history (default: 7)')
@click.option('--json', 'output_json', is_flag=True, help='Output as JSON')
@click.pass_context
def diag_cloud(ctx, instance_name, db_path, days, output_json):
    """Diagnose a cloud instance."""
    config = ctx.obj.get('config', {})
    if not db_path:
        db_path = str(get_db_path(config))
    import sqlite3 as _sql
    conn = _sql.connect(db_path)
    conn.row_factory = _sql.Row
    cutoff_dt = (datetime.now() - timedelta(days=days)).isoformat()
    check = conn.execute('SELECT COUNT(*) as n FROM cloud_metrics WHERE node_name = ? AND timestamp > ?', (instance_name, cutoff_dt)).fetchone()
    if not check or check['n'] == 0:
        click.echo(f'No data for {instance_name}'); conn.close(); return
    info = conn.execute("SELECT DISTINCT instance_type, availability_zone FROM cloud_metrics WHERE (node_name = ? OR node_name = 'EC2/' || ?) AND instance_type IS NOT NULL LIMIT 1", (instance_name, instance_name)).fetchone()
    itype = info['instance_type'] if info else 'unknown'
    az = info['availability_zone'] if info else 'unknown'
    metrics = {}
    for m in ['cpu_util','mem_util','gpu_util','gpu_mem_util']:
        row = conn.execute('SELECT AVG(value) as avg, MIN(value) as mn, MAX(value) as mx, COUNT(*) as n FROM cloud_metrics WHERE node_name = ? AND metric_name = ? AND timestamp > ?', (instance_name, m, cutoff_dt)).fetchone()
        if row and row['n'] > 0:
            metrics[m] = {'avg':row['avg'],'min':row['mn'],'max':row['mx'],'n':row['n']}
    cost_row = conn.execute("SELECT SUM(value) as total, AVG(value) as daily FROM cloud_metrics WHERE (node_name = ? OR node_name = 'EC2/' || ?) AND metric_name = 'daily_cost_usd' AND timestamp > ?", (instance_name, instance_name, cutoff_dt)).fetchone()
    total_cost = cost_row['total'] if cost_row and cost_row['total'] else 0
    daily_avg = cost_row['daily'] if cost_row and cost_row['daily'] else 0
    conn.close()
    if output_json:
        import json; click.echo(json.dumps({'instance':instance_name,'type':itype,'zone':az,'days':days,'metrics':{k:{kk:round(vv,2) for kk,vv in v.items()} for k,v in metrics.items()},'total_cost':round(total_cost,2),'daily_avg':round(daily_avg,2)},indent=2)); return
    hl = chr(9472)*56
    click.echo()
    click.echo(click.style(f'  NØMAÐ Cloud Diagnostic -- {instance_name}', bold=True))
    click.echo(f'  Instance type: {itype}')
    click.echo(f'  Availability zone: {az}')
    click.echo('  '+hl); click.echo()
    click.echo(click.style('  Utilization Summary', bold=True)); click.echo('  '+hl)
    for mn,lb in [('cpu_util','CPU'),('mem_util','Memory'),('gpu_util','GPU Compute'),('gpu_mem_util','GPU Memory')]:
        if mn not in metrics:
            continue
        v = metrics[mn]; a = v['avg']
        c = 'green' if a < 50 else 'yellow' if a < 80 else 'red'
        bl = int(a/5); b = chr(9608)*bl + chr(9617)*(20-bl)
        click.echo('    {:<16} [{}] {}'.format(lb, click.style(b,fg=c), click.style(f'{a:.1f}%',fg=c)))
        click.echo('                   Min: {:.1f}%  Max: {:.1f}%  ({} samples)'.format(v['min'],v['max'],v['n']))
    click.echo(); click.echo(click.style('  Cost Analysis', bold=True)); click.echo('  '+hl)
    click.echo(f'    Daily average:     ${daily_avg:.2f}')
    click.echo(f'    {days}-day total:      ${total_cost:.2f}')
    click.echo(f'    30-day projection: ${daily_avg*30:.2f}')
    click.echo(); click.echo(click.style('  Recommendations', bold=True)); click.echo('  '+hl)
    ca = metrics.get('cpu_util',{}).get('avg',0); ma = metrics.get('mem_util',{}).get('avg',0); ga = metrics.get('gpu_util',{}).get('avg',0)
    hr = False
    if ca < 20:
        click.echo(click.style('    [HIGH] ',fg='red')+f'CPU averages {ca:.0f}% -- over-provisioned')
        hr=True
    elif ca < 40:
        click.echo(click.style('    [MEDIUM] ',fg='yellow')+f'CPU averages {ca:.0f}% -- consider downsizing')
        hr=True
    if ma < 20:
        click.echo(click.style('    [HIGH] ',fg='red')+f'Memory averages {ma:.0f}% -- over-provisioned')
        hr=True
    if 'gpu_util' in metrics and ga < 20:
        click.echo(click.style('    [HIGH] ',fg='red')+f'GPU averages {ga:.0f}% -- batch or use CPU')
        hr=True
    if not hr:
        click.echo(click.style('    [OK] ',fg='green')+'Instance is well-utilized')
    click.echo()

# =============================================================================
# CLOUD COMMANDS
# =============================================================================
@cli.group()
@click.pass_context
def cloud(ctx):
    """Cloud provider monitoring commands.

    Manage cloud metric collection from AWS, Azure, and GCP.
    """
    ctx.ensure_object(dict)


@cloud.command('status')
@click.pass_context
def cloud_status(ctx):
    """Check cloud collector connectivity and authentication."""
    config = ctx.obj.get('config', {})
    cloud_cfg = config.get('collectors', {}).get('cloud', {})

    if not cloud_cfg:
        click.echo("No cloud collectors configured in nomad.toml.")
        click.echo("See: nomad/config/cloud_collectors.toml.example")
        return

    click.echo(f"{'Provider':<12} {'Enabled':<10} {'Auth':<12} {'Instances':<12}")
    click.echo("-" * 46)

    for name, pcfg in cloud_cfg.items():
        if not isinstance(pcfg, dict):
            continue

        enabled = pcfg.get('enabled', False)
        enabled_str = "yes" if enabled else "no"

        if not enabled:
            click.echo(f"{name:<12} {enabled_str:<10} {'--':<12} {'--':<12}")
            continue

        if name == 'aws':
            if not HAS_AWS_COLLECTOR:
                click.echo(
                    f"{name:<12} {enabled_str:<10} "
                    f"{'no SDK':<12} {'--':<12}"
                )
                click.echo("  Install with: pip install boto3")
                continue
            try:
                db_path = get_db_path(config)
                collector = AWSCollector(pcfg, db_path=str(db_path))
                collector._ensure_authenticated()
                instances = collector._list_instances()
                click.echo(
                    f"{name:<12} {enabled_str:<10} "
                    f"{click.style('OK', fg='green'):<12} {len(instances):<12}"
                )
            except Exception as exc:
                err = str(exc)[:30]
                click.echo(
                    f"{name:<12} {enabled_str:<10} "
                    f"{click.style('FAIL', fg='red'):<12} {err}"
                )
        else:
            click.echo(
                f"{name:<12} {enabled_str:<10} "
                f"{'planned':<12} {'--':<12}"
            )


@cloud.command('instances')
@click.option('--provider', '-p', type=click.Choice(['aws']), help='Specific provider')
@click.pass_context
def cloud_instances(ctx, provider):
    """List discovered cloud instances."""
    config = ctx.obj.get('config', {})
    cloud_cfg = config.get('collectors', {}).get('cloud', {})

    if not cloud_cfg:
        click.echo("No cloud collectors configured.")
        return

    providers = (
        [(provider, cloud_cfg[provider])]
        if provider and provider in cloud_cfg
        else [
            (n, c) for n, c in cloud_cfg.items()
            if isinstance(c, dict) and c.get('enabled', False)
        ]
    )

    for name, pcfg in providers:
        if name == 'aws':
            if not HAS_AWS_COLLECTOR:
                click.echo(f"{name.upper()} -- boto3 not installed")
                continue
            try:
                db_path = get_db_path(config)
                collector = AWSCollector(pcfg, db_path=str(db_path))
                collector._ensure_authenticated()
                instances = collector._list_instances()

                click.echo(f"\n{name.upper()} -- {len(instances)} instance(s)")
                click.echo(f"{'Name':<30} {'Type':<16} {'AZ':<16} {'State':<10}")
                click.echo("-" * 72)

                for inst in instances:
                    click.echo(
                        f"{inst.get('name', inst['instance_id']):<30} "
                        f"{inst.get('instance_type', '--'):<16} "
                        f"{inst.get('availability_zone', '--'):<16} "
                        f"{inst.get('state', '--'):<10}"
                    )
            except Exception as exc:
                click.echo(f"\n{name.upper()} -- ERROR: {exc}")
        else:
            click.echo(f"\n{name.upper()} -- not yet implemented")


@cloud.command('collect')
@click.option('--provider', '-p', type=click.Choice(['aws']), help='Specific provider')
@click.option('--db', type=click.Path(), help='Database path override')
@click.pass_context
def cloud_collect(ctx, provider, db):
    """Run cloud collectors once."""
    config = ctx.obj.get('config', {})
    cloud_cfg = config.get('collectors', {}).get('cloud', {})

    if db:
        db_path = Path(db)
    else:
        db_path = get_db_path(config)

    if not cloud_cfg:
        click.echo("No cloud collectors configured.")
        return

    providers = (
        [(provider, cloud_cfg[provider])]
        if provider and provider in cloud_cfg
        else [
            (n, c) for n, c in cloud_cfg.items()
            if isinstance(c, dict) and c.get('enabled', False)
        ]
    )

    for name, pcfg in providers:
        click.echo(f"Collecting from {name}... ", nl=False)
        if name == 'aws':
            if not HAS_AWS_COLLECTOR:
                click.echo(click.style("MISSING boto3", fg='yellow'))
                continue
            try:
                collector = AWSCollector(pcfg, db_path=str(db_path))
                result = collector.run()
                if result.success:
                    click.echo(click.style(
                        f"OK ({result.records_collected} metrics "
                        f"in {result.duration_seconds:.1f}s)",
                        fg='green',
                    ))
                else:
                    click.echo(click.style(
                        f"FAILED: {result.error_message}", fg='red'
                    ))
            except Exception as exc:
                click.echo(click.style(f"ERROR: {exc}", fg='red'))
        else:
            click.echo(click.style("not yet implemented", fg='yellow'))
