# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""Which collectors run on this host, and why -- one answer for every caller.

``nomad collect`` used to build its own fixed list. Two collectors that exist
(storage, network_perf) were never on it, so enabling them in nomad.toml did
nothing, silently. ``nomad collectors`` needs the same answer to explain it.
Both now ask :func:`plan`.

What decides whether a collector runs is its own table's ``enabled``:

    [collectors.nfs]
    enabled = false

The list ``[collectors] enabled = [...]`` that older configs carry is not
read; :func:`plan` reports it so nobody is misled by it.
"""
from __future__ import annotations

import importlib
import logging
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Spec:
    name: str
    module: str          # nomad.collectors.<module>
    cls: str
    default_on: bool
    where: str           # where it belongs, in a few words
    commands: tuple = () # commands it needs on this host (any one of a group "a|b")
    modules: tuple = ()  # Python modules it needs
    tables: tuple = ()
    log_name: str = ""   # name its runs are logged under, if not `name`

    @property
    def logged_as(self) -> str:
        return self.log_name or self.name


SPECS: tuple[Spec, ...] = (
    Spec("disk", "disk", "DiskCollector", True, "every host",
         ("df",), (), ("filesystems",)),
    Spec("slurm", "slurm", "SlurmCollector", True, "Slurm head node",
         ("squeue", "sacct"), (), ("queue_state", "jobs")),
    Spec("job_metrics", "job_metrics", "JobMetricsCollector", True, "Slurm head node",
         ("sacct",), (), ("jobs", "job_summary")),
    Spec("slurm_usage", "slurm_usage", "SlurmUsageCollector", True,
         "Slurm head node (runs where slurm does)", ("sreport",), (), ("cluster_usage",)),
    Spec("iostat", "iostat", "IOStatCollector", True, "every host (sysstat)",
         ("iostat",), (), ("iostat_device", "iostat_cpu")),
    Spec("mpstat", "mpstat", "MPStatCollector", True, "every host (sysstat)",
         ("mpstat",), (), ("mpstat_summary", "mpstat_core")),
    Spec("vmstat", "vmstat", "VMStatCollector", True, "every host",
         ("vmstat",), (), ("vmstat",)),
    # Pressure stall information (1.25.3): records where the kernel has it on
    # (psi=1), says so where it is off.
    Spec("pressure", "pressure", "PressureCollector", True, "every Linux host (PSI on: psi=1)",
         (), (), ("pressure", "pressure_status")),
    Spec("node_state", "node_state", "NodeStateCollector", True, "Slurm head node",
         ("scontrol",), (), ("node_state", "partition_settings", "partition_changes")),
    Spec("node_disks", "node_disks", "NodeDisksCollector", False,
         "Slurm head node reaching its nodes over SSH", ("ssh", "sinfo"), (), ("node_disks",)),
    Spec("temps", "temps", "TempsCollector", False,
         "any host with temperature sensors, or one reaching workstations over SSH", ("sh",), (),
         ("hw_temps", "hw_temps_hourly")),
    # The jobs Slurm preempted or requeued (1.28.0): a guest on a condo, for the hub to tell the person.
    Spec("preemptions", "preemptions", "PreemptionsCollector", False,
         "a Slurm head node whose account sees every user's jobs", ("sacct",), (), ("job_preemptions",)),
    # What each running job uses now (1.32.0): cores busy and memory held, from sstat as Slurm's account.
    Spec("job_live", "job_live", "JobLiveCollector", False,
         "a Slurm head node whose account may run sstat as Slurm's (sudo)", ("squeue", "sstat"), (),
         ("job_live",)),
    # How fast each CPU really runs when busy (1.27.0): a power brake (PROCHOT) found the day it starts.
    Spec("clock", "clock", "ClockCollector", False,
         "a head node reaching its nodes over SSH, or any host (python3 there)", ("sh",), (),
         ("cpu_clock", "cpu_clock_hosts")),
    # The environment modules a cluster has (1.26.0), for the job scripts nomad makes.
    Spec("modules", "modules", "ModulesCollector", False,
         "a cluster's login or head node with environment modules (Lmod)", ("bash",), (),
         ("modules_available", "modules_status")),
    # When licenses end (1.56.0): read where each is kept (nomad.licenses).
    Spec("licenses", "licenses", "LicensesCollector", False,
         "a machine whose licensed software (or web certificate) is read there", (), (),
         ("license_status",)),
    # Whether licensed programs run on the lab machines (1.59.0): a tiny job on each (nomad.license_tries).
    Spec("license_tries", "license_tries", "LicenseTriesCollector", False,
         "a site that reaches its lab workstations over SSH (as the workstation collector does)", ("ssh",), (),
         ("license_tries", "license_try_hosts")),
    # Power supplies, voltages and fans (1.25.8): the root helper's files (scripts/power_root_probe.py).
    Spec("power", "power", "PowerCollector", False,
         "a host whose root runs the power helper (scripts/power_root_probe.py)", (), (),
         ("power_hosts", "power_sensors", "power_events")),
    # nomad's own databases (1.61.0): size, growth, free space inside, old copies (nomad.db_health).
    Spec("databases", "databases", "DatabasesCollector", True, "every host nomad collects on", (), (),
         ("db_files", "db_tables", "db_vacuums")),
    Spec("gpu", "gpu", "GPUCollector", True, "hosts with NVIDIA GPUs, or a head node "
         "reaching GPU nodes over SSH", ("nvidia-smi|ssh",), (), ("gpu_stats", "gpu_health")),
    Spec("nfs", "nfs", "NFSCollector", True, "hosts that mount NFS (client side)",
         ("nfsiostat",), (), ("nfs_stats",)),
    Spec("groups", "groups", "GroupCollector", True, "every site (membership); "
         "accounting needs Slurm", ("getent",), (), ("group_membership", "job_accounting")),
    Spec("interactive", "interactive", "InteractiveCollector", False,
         "hosts running RStudio or Jupyter", (), (),
         ("interactive_sessions", "interactive_summary", "interactive_daily",
          "interactive_hourly", "interactive_person_hourly", "interactive_env_daily",
          "interactive_idle")),
    Spec("workstation", "workstation", "WorkstationCollector", False,
         "a hub that reaches workstations over SSH", ("ssh",), (),
         ("workstation_state", "workstation_user_snapshot", "workstation_mount_state")),
    Spec("per_user", "per_user", "PerUserCollector", False,
         "login nodes and shared interactive hosts", (), ("psutil",),
         ("per_user_sample", "per_user_alert")),
    Spec("oom", "oom", "OOMCollector", False,
         "shared hosts without per-user memory limits (login nodes, interactive servers)",
         ("journalctl",), (), ("oom_kills",)),
    Spec("storage", "storage", "StorageCollector", False,
         "a host that reaches ZFS/NFS servers over SSH", (), (), ("storage_state",)),
    Spec("storage_use", "storage_use", "StorageUseCollector", False,
         "a site or the hub reading nomad-storage.sh's files (over SSH or here)", (), (),
         ("storage_owners", "storage_folders", "storage_tops", "storage_paths")),
    # Backups another tool makes (1.79.0): each run's result file, person by person.
    Spec("backup_results", "backup_results", "BackupResultsCollector", False,
         "the host where another backup tool leaves its results (its account may read them)", (), (),
         ("backup_results", "backup_runs", "backup_systems")),
    Spec("policy_watch", "policy_watch", "PolicyWatchCollector", False,
         "login nodes, reaching compute nodes over SSH", (), (),
         ("policy_findings", "policy_watch_hosts")),
    Spec("network_perf", "network_perf", "NetworkPerfCollector", False,
         "any host; tests paths that start here", ("ping",), (), ("network_perf",)),
    Spec("cloud", "cloud.aws", "AWSCollector", False, "sites with AWS resources",
         (), ("boto3",), ("cloud_metrics",), log_name="aws"),
)
NAMES = tuple(s.name for s in SPECS)


@dataclass
class Planned:
    spec: Spec
    enabled: bool
    why: str                       # how the decision was made
    config: dict = field(default_factory=dict)
    warnings: list = field(default_factory=list)

    @property
    def name(self) -> str:
        return self.spec.name

    def missing(self) -> list[str]:
        """Commands and modules this collector needs that this host lacks."""
        out = []
        from nomad.collectors.base import find_tool
        for c in self.spec.commands:
            if not any(find_tool(alt) for alt in c.split("|")):
                out.append(c.replace("|", " or "))
        for m in self.spec.modules:
            try:
                importlib.import_module(m)
            except ImportError:
                out.append(f"Python module {m}")
        return out


def _section(config: dict, name: str) -> tuple[dict, str]:
    """A collector's settings and where they came from."""
    collectors = config.get("collectors", {}) or {}
    if name == "interactive" and config.get("interactive"):
        return dict(config["interactive"]), "[interactive]"
    if name == "cloud":
        return dict((collectors.get("cloud", {}) or {}).get("aws", {}) or {}), \
            "[collectors.cloud.aws]"
    return dict(collectors.get(name, {}) or {}), f"[collectors.{name}]"


# Lists the example config used to put at the top level, where the
# collectors never looked. Read from either place; the old one warns.
_MOVED_LISTS = {"storage": "storage_devices", "network_perf": "network_tests"}


def plan(config: dict) -> list[Planned]:
    """Every collector nomad has, whether it runs here, and why."""
    from nomad.config import resolve_cluster_name
    out = []
    decided: dict[str, bool] = {}
    for spec in SPECS:
        cfg, where = _section(config, spec.name)
        warnings = []
        if spec.name == "backup_results" and isinstance(config.get("nas_backups"), dict):
            cfg.setdefault("nas_backups", config["nas_backups"])   # a lab's NAS copying folders here (1.80.1)
        if "enabled" in cfg:
            enabled = bool(cfg["enabled"])
            why = f"{'enabled' if enabled else 'disabled'} in {where}"
        elif spec.name == "backup_results" and cfg.get("nas_backups"):
            enabled, why = True, "on: [nas_backups] sets a NAS's copy of folders here"
        elif spec.name == "slurm_usage" and "slurm" in decided:
            # Slurm's monthly totals belong where its jobs are read.
            enabled = decided["slurm"]
            why = f"{'on' if enabled else 'off'}, as the slurm collector is"
        else:
            enabled = spec.default_on
            why = "on by default" if enabled else f"off unless enabled in {where}"
        decided[spec.name] = enabled

        key = _MOVED_LISTS.get(spec.name)
        if key and not cfg.get(key) and config.get(key):
            cfg[key] = config[key]
            warnings.append(f"[[{key}]] is at the top level of nomad.toml; move it to "
                            f"[[collectors.{spec.name}.{key}]]")
        if spec.name == "node_state" and "cluster_name" not in cfg:
            cfg["cluster_name"] = resolve_cluster_name(config)
        if spec.name == "node_state":
            # [alerts.node_state] and [alerts.node_jobs] are in [alerts], where the docs put them; the
            # collector read them from its own table, so they never applied (1.25.6)
            mine = cfg.get("alerts") if isinstance(cfg.get("alerts"), dict) else {}
            top = config.get("alerts") if isinstance(config.get("alerts"), dict) else {}
            cfg["alerts"] = {**{k: top[k] for k in ("node_state", "node_jobs") if isinstance(top.get(k), dict)},
                             **mine}
        if spec.name == "power":
            cfg.setdefault("alert_rules", (config.get("alerts") or {}).get("power") or {})
        if spec.name in ("temps", "clock"):
            cfg.setdefault("alert_rules", (config.get("alerts") or {}).get(spec.name) or {})
            # workstations = true: the workstation collector's own list (its table's, or the top level's)
            ws = (config.get("collectors", {}) or {}).get("workstation", {}) or {}
            listed = ws.get("workstations") or config.get("workstations") or []
            cfg.setdefault("workstation_hosts", [w.get("hostname") for w in listed
                                                 if isinstance(w, dict) and w.get("hostname")])
        if spec.name == "databases":
            # where the site's and the hub's databases are: what nomad.toml says of them
            for key in ("general", "database", "hub"):
                if isinstance(config.get(key), dict):
                    cfg.setdefault(key, config[key])
        if spec.name == "license_tries":
            # machines: its own list, else the workstation collector's
            ws = (config.get("collectors", {}) or {}).get("workstation", {}) or {}
            listed = ws.get("workstations") or config.get("workstations") or []
            cfg.setdefault("workstation_hosts", [w.get("hostname") for w in listed
                                                 if isinstance(w, dict) and w.get("hostname")])
        if spec.name == "job_live":
            # who runs sstat: its own sstat_as, else who runs scontrol for drain/resume (1.31)
            acts = config.get("actions") if isinstance(config.get("actions"), dict) else {}
            cfg.setdefault("sstat_as", acts.get("slurm_as"))
        if spec.name == "groups":
            cfg["clusters"] = config.get("clusters", {})
            cfg.setdefault("local_name", resolve_cluster_name(config))
        out.append(Planned(spec, enabled, why, cfg, warnings))
    return out


def unused_enabled_list(config: dict) -> list | None:
    """The ``[collectors] enabled = [...]`` list, which nothing reads."""
    value = (config.get("collectors", {}) or {}).get("enabled")
    return value if isinstance(value, list) else None


def parse_only(only) -> set[str]:
    """``-C disk -C nfs`` or ``-C disk,nfs``.

    An unknown name is warned about and dropped, as before (a cron line
    with one stale name must not stop collection); only when no name is
    known is it an error.
    """
    names = {n.strip() for item in (only or ()) for n in str(item).split(",") if n.strip()}
    if "aws" in names:
        names = (names - {"aws"}) | {"cloud"}
    unknown = sorted(names - set(NAMES))
    if unknown:
        msg = f"unknown collector(s): {', '.join(unknown)}; known: {', '.join(NAMES)}"
        if unknown == sorted(names):
            raise ValueError(msg)
        logger.warning(msg)
    return names & set(NAMES)


def build(config: dict, db_path: Path, only=()) -> tuple[list, list[Planned]]:
    """Instantiate the collectors that run here (``only`` narrows them)."""
    wanted = parse_only(only)
    collectors, planned = [], plan(config)
    for p in planned:
        if wanted and p.name not in wanted:
            continue
        if not p.enabled:
            continue
        for w in p.warnings:
            logger.warning(f"{p.name}: {w}")
        try:
            mod = importlib.import_module(f"nomad.collectors.{p.spec.module}")
            cls = getattr(mod, p.spec.cls)
        except (ImportError, AttributeError) as e:
            logger.warning(f"{p.name}: cannot load ({e})")
            continue
        try:
            if p.name == "cloud":
                collectors.append(cls(p.config, db_path=str(db_path)))
            else:
                collectors.append(cls(p.config, db_path))
        except Exception as e:
            # One collector's settings must not stop the others.
            logger.warning(f"{p.name}: cannot start ({e})")
    return collectors, planned
