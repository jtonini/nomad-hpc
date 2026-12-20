# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""Nodes view — cluster compute nodes grouped by cluster.

One section per cluster so it's clear where each node lives and it scales to
several clusters. Each cluster carries a health summary (the thing admins scan
for) plus its node grid. Reads the latest node_state per node, and each node's
latest local-disk readings (nomad 1.14's node_disks: df of /localscratch and
the like, read from the head node), when its site collects them, and for
staff, who has the data on each (nomad 1.14.3's counts by owner).
"""

import logging
from fastapi import APIRouter, Depends, Query
from datetime import datetime, timedelta

from nomad.console.app.services.access import require_user
from nomad.console.app.services.database import query, table_columns, table_exists

router = APIRouter()
log = logging.getLogger(__name__)


# A disk reading older than this is shown as old, not as the disk now: the
# collector reads every 30 minutes.
DISK_STALE_HOURS = 2


async def _disks() -> dict:
    """{(site or None, node): [reading, ...]}, each node's latest per path."""
    if not await table_exists("node_disks"):
        return {}
    cols = await table_columns("node_disks")
    site = "d.source_site" if "source_site" in cols else "NULL"
    part = "source_site, node, path" if "source_site" in cols else "node, path"
    rows = await query(
        f"SELECT {site} AS site, d.node, d.path, d.mount, d.total_bytes, d.used_bytes, "
        f"  d.available_bytes, d.used_percent, d.timestamp "
        f"FROM node_disks d JOIN (SELECT {part}, MAX(timestamp) AS ts FROM node_disks "
        f"  WHERE timestamp >= ? GROUP BY {part}) latest "
        f"  ON latest.node = d.node AND latest.path = d.path AND latest.ts = d.timestamp"
        + (" AND latest.source_site IS d.source_site" if "source_site" in cols else ""),
        ((datetime.now() - timedelta(days=7)).isoformat(timespec="seconds"),))
    now = datetime.now()
    out: dict = {}
    for r in rows:
        try:
            age = (now - datetime.fromisoformat(str(r["timestamp"])[:19])).total_seconds() / 3600
        except ValueError:
            age = None
        out.setdefault((r["site"], r["node"]), []).append({
            "path": r["path"], "mount": r["mount"],
            "system_disk": r["mount"] == "/",
            "total_bytes": r["total_bytes"], "used_bytes": r["used_bytes"],
            "available_bytes": r["available_bytes"],
            "used_percent": None if r["used_percent"] is None else round(r["used_percent"], 1),
            "age_hours": None if age is None else round(age, 1),
            "stale": bool(age is not None and age > DISK_STALE_HOURS),
        })
    for v in out.values():
        v.sort(key=lambda d: d["path"])
    return out


# A node's own memory reading (nomad 1.47.1's node_memory, every half hour)
# older than this isn't taken as now.
MEMORY_STALE_HOURS = 2


async def _memory() -> dict:
    """{(site or None, node): {used_mb, cache_mb, total_mb, timestamp}}: each
    node's latest reading of what its memory holds (fix 116). What programs
    hold is total less MemAvailable; Slurm's FreeMem counts the file cache."""
    if not await table_exists("node_memory"):
        return {}
    cols = await table_columns("node_memory")
    site = "m.source_site" if "source_site" in cols else "NULL"
    part = "source_site, node" if "source_site" in cols else "node"
    rows = await query(
        f"SELECT {site} AS site, m.node, m.total_mb, m.used_mb, m.cache_mb, m.timestamp "
        f"FROM node_memory m JOIN (SELECT {part}, MAX(timestamp) AS ts FROM node_memory "
        f"  WHERE timestamp >= ? GROUP BY {part}) latest "
        f"  ON latest.node = m.node AND latest.ts = m.timestamp"
        + (" AND latest.source_site IS m.source_site" if "source_site" in cols else ""),
        ((datetime.now() - timedelta(hours=MEMORY_STALE_HOURS)).isoformat(timespec="seconds"),))
    return {(r["site"], r["node"]): dict(r) for r in rows if r["used_mb"] is not None and r["total_mb"]}


# People shown by name for each disk; the rest are summed as "others".
OWNERS_SHOWN = 3


async def _owners() -> dict:
    """{(site or None, node, path): count}: each node and path's latest count
    by owner (nomad 1.14.3), with its largest owners. Names: staff only."""
    if not (await table_exists("node_disk_owner_counts") and await table_exists("node_disk_owners")):
        return {}
    has_site = ("source_site" in await table_columns("node_disk_owner_counts")
                and "source_site" in await table_columns("node_disk_owners"))
    part = "source_site, node, path" if has_site else "node, path"
    on_site = " AND l.source_site IS {t}.source_site" if has_site else ""
    latest = (f"(SELECT {part}, MAX(timestamp) AS ts FROM node_disk_owner_counts "
              f"WHERE timestamp >= ? GROUP BY {part}) l")
    since = ((datetime.now() - timedelta(days=7)).isoformat(timespec="seconds"),)
    counts = await query(
        f"SELECT {'c.source_site' if has_site else 'NULL'} AS site, c.node, c.path, c.timestamp, "
        f"  c.owners, c.bytes, c.complete, c.stopped "
        f"FROM node_disk_owner_counts c JOIN {latest} "
        f"  ON l.node = c.node AND l.path = c.path AND l.ts = c.timestamp" + on_site.format(t="c"),
        since)
    if not counts:
        return {}
    # Folders the count couldn't read, by owner (nomad 1.14.3's last form).
    unread = "o.unreadable" if "unreadable" in await table_columns("node_disk_owners") else "0"
    people = await query(
        f"SELECT {'o.source_site' if has_site else 'NULL'} AS site, o.node, o.path, o.username, "
        f"  o.bytes, o.files, {unread} AS unreadable "
        f"FROM node_disk_owners o JOIN {latest} "
        f"  ON l.node = o.node AND l.path = o.path AND l.ts = o.timestamp" + on_site.format(t="o"),
        since)
    top: dict = {}
    for r in people:
        top.setdefault((r["site"], r["node"], r["path"]), []).append(
            {"user": r["username"], "bytes": r["bytes"] or 0, "files": r["files"],
             "unreadable": r["unreadable"] or 0})
    now = datetime.now()
    out = {}
    for c in counts:
        key = (c["site"], c["node"], c["path"])
        found = top.get(key, [])
        shown = sorted((o for o in found if o["bytes"] > 0),
                       key=lambda o: (-o["bytes"], o["user"] or ""))[:OWNERS_SHOWN]
        try:
            age = (now - datetime.fromisoformat(str(c["timestamp"])[:19])).total_seconds() / 3600
        except ValueError:
            age = None
        owners, total = c["owners"] or 0, c["bytes"] or 0
        out[key] = {
            "top": shown,
            "owners": owners,
            # Owners known only by folders the count couldn't read are named
            # in unreadable_by, not counted again as "others".
            "others": max(0, owners - len(shown)
                          - sum(1 for o in found if o["unreadable"] and o["bytes"] <= 0)),
            "others_bytes": max(0, total - sum(o["bytes"] for o in shown)),
            "bytes": total,
            "complete": bool(c["complete"]),
            "stopped": c["stopped"],
            # Whose folders weren't counted: named, not guessed at.
            "unreadable_by": sorted(o["user"] for o in found if o["unreadable"] and o["user"]),
            "age_hours": None if age is None else round(age, 1),
        }
    return out


# A GPU reading older than this, at a node's latest, is not "now".
GPU_FRESH_HOURS = 2


async def _site_indexed(table: str, column: str) -> bool:
    """True when an index starts (source_site, column), as nomad sync builds
    them on a hub, so one site's recent rows are read through it."""
    try:
        for ix in await query(f"PRAGMA index_list({table})"):
            cols = [r["name"] for r in sorted(await query(f"PRAGMA index_info({ix['name']})"),
                                              key=lambda r: r["seqno"])]
            if cols[:2] == ["source_site", column]:
                return True
    except Exception:
        pass
    return False


async def _gpu_busy(sites=()) -> dict:
    """{(site, node): share of the time its GPUs ran any work, at its latest
    reading} (fix 53, for the Nodes page's sorting): DCGM's graphics-engine
    activity where it measures, else nvidia-smi's utilization, averaged over
    the node's GPUs -- as the Alerts page reads "idle". On a hub, one site at
    a time through its (source_site, timestamp) index: gpu_stats is large,
    and the page asks every 15 seconds."""
    cols = await table_columns("gpu_stats")
    if not {"node_name", "timestamp", "gpu_util_percent"} <= cols:
        return {}
    by_site = "source_site" in cols
    dcgm = ("CASE WHEN g.data_source = 'dcgm' AND g.gr_engine_active_pct IS NOT NULL "
            "THEN g.gr_engine_active_pct ELSE g.gpu_util_percent END"
            if {"data_source", "gr_engine_active_pct"} <= cols else "g.gpu_util_percent")
    since = (datetime.now() - timedelta(hours=GPU_FRESH_HOURS)).isoformat(timespec="seconds")
    sites = [s for s in sites if s]
    if by_site and sites and await _site_indexed("gpu_stats", "timestamp"):
        rows = []
        for s in sites:
            rows += await query(
                f"SELECT g.source_site AS site, g.node_name, AVG({dcgm}) AS busy FROM gpu_stats g "
                "JOIN (SELECT node_name, MAX(timestamp) AS m FROM gpu_stats "
                "WHERE source_site = ? AND timestamp >= ? GROUP BY node_name) l "
                "ON g.source_site = ? AND g.node_name = l.node_name AND g.timestamp = l.m "
                "GROUP BY 1, 2", (s, since, s))
    else:
        site = "g.source_site" if by_site else "NULL"
        group = ("source_site, " if by_site else "") + "node_name"
        on = ("g.source_site IS l.source_site AND " if by_site else "") + "g.node_name = l.node_name"
        rows = await query(
            f"SELECT {site} AS site, g.node_name, AVG({dcgm}) AS busy FROM gpu_stats g "
            f"JOIN (SELECT {group}, MAX(timestamp) AS m FROM gpu_stats WHERE timestamp >= ? "
            f"GROUP BY {group}) l ON {on} AND g.timestamp = l.m GROUP BY 1, 2", (since,))
    return {(r["site"], r["node_name"]): None if r["busy"] is None else round(r["busy"])
            for r in rows}


def _gpu_count(gres) -> int:
    """GPUs on a node from its GRES ('gpu:a100:4(S:0-1)' -> 4, 'gpu:2,gpu:t4:1' -> 3), as
    nomad's site facts count them; a GPU named without a count is one."""
    total = 0
    for part in str(gres or "").split(","):
        part = part.strip()
        if not part.lower().startswith("gpu"):
            continue
        fields = part.split("(")[0].split(":")
        count = next((f for f in reversed(fields[1:]) if f.isdigit()), None)
        total += int(count) if count else 1
    return total


def _share(part, whole) -> int | None:
    """``part`` of ``whole`` as a whole percent from 0 to 100; None when either isn't known."""
    try:
        if part is None or not whole or whole <= 0:
            return None
        return int(round(max(0.0, min(100.0, 100.0 * float(part) / float(whole)))))
    except (TypeError, ValueError):
        return None


# One node's panel on the Nodes page (fix 120), the same for everyone: what
# a person who isn't staff sees of other people's running jobs there is what
# Slurm's squeue shows anyone signed in to the cluster (fix 123: the job, its
# person and name, partition, cores, memory and times; before, unnamed), but
# not what they use (sstat is each person's own); on a cluster whose Slurm
# hides other people's jobs (PrivateData=jobs: [console] private_queues in
# nomad.toml), only cores, memory and times. Ended jobs of other people stay
# unnamed: sacct may not show them. Their own jobs, and a PI's lab's, as staff
# see them. No diagnosis (nomad's causes name people and their jobs), no drain
# reason (written by whoever drained it).
RUNNING_SEEN = ("site", "partition", "req_cpus", "req_mem_mb", "req_gpus", "start_time", "req_time_seconds",
                "nodes")
SQUEUE_SEEN = RUNNING_SEEN + ("job_id", "user_name", "job_name", "state", "submit_time")
OWN_ENDED = ("job_id", "user_name", "job_name", "state", "exit_code", "start_time", "end_time",
             "runtime_seconds", "failure_reason", "submit_time")


def private_queues() -> set:
    """[console] private_queues in nomad.toml: the clusters whose squeue
    shows people only their own jobs. Read each time; unreadable: none."""
    try:
        from nomad.config import load_config
        console = (load_config() or {}).get("console")
    except Exception as exc:
        log.warning("[console] private_queues not read from nomad.toml: %s", type(exc).__name__)
        return set()
    names = console.get("private_queues") if isinstance(console, dict) else None
    return {n.strip() for n in names if isinstance(n, str) and n.strip()} if isinstance(names, list) else set()


def for_viewer(d: dict, allowed: set, private: set = frozenset()) -> dict:
    """nomad's whole answer about a node (diagnostics.node_answer), as
    someone sees it who may see only ``allowed``'s work by name; ``private``:
    the clusters whose queue hides other people's jobs."""
    mine = lambda j: j.get("user_name") in allowed
    seen = lambda j: RUNNING_SEEN if (j.get("site") or d.get("cluster")) in private else SQUEUE_SEEN
    running = [j if mine(j) else {**{k: j[k] for k in seen(j) if k in j}, "other": True}
               for j in d.get("running_jobs") or []]
    ended = [{k: j[k] for k in OWN_ENDED if k in j} if mine(j)
             else {"state": (str(j.get("state") or "").split() or [None])[0],
                   "end_time": j.get("end_time"), "runtime_seconds": j.get("runtime_seconds"), "other": True}
             for j in d.get("recent_jobs") or []]
    node = {k: v for k, v in (d.get("node") or {}).items() if k != "reason"}
    f = d.get("failure_summary") or {}
    rh = d.get("resource_history") or {}
    return {
        "node_name": d.get("node_name"), "cluster": d.get("cluster"), "current_state": d.get("current_state"),
        "last_seen": d.get("last_seen"), "age_hours": d.get("age_hours"), "node": node,
        "resource_history": {k: rh[k] for k in ("samples", "avg_cpu_load") if k in rh},
        "running_jobs": running,
        "running_people": len({j.get("user_name") for j in d.get("running_jobs") or [] if j.get("user_name")}),
        "recent_jobs": ended,
        "failure_summary": {k: f[k] for k in ("total_jobs", "failed_jobs") if k in f},
        "scoped": True,
    }


@router.get("/detail")
async def node_detail(node_name: str = Query(..., min_length=1, max_length=128),
                      cluster: str | None = Query(None, max_length=128),
                      caller: dict = Depends(require_user)):
    """One node for the Nodes page's panel (fix 120): staff get nomad's whole
    answer, as Diagnostics does; everyone else their own (and their lab's)
    jobs there by name, and the rest as other people's (for_viewer)."""
    from nomad.console.app.api.routes.diagnostics import node_answer
    from nomad.console.app.services.access import visible_users
    answer = await node_answer(node_name, cluster or None, 24)
    allowed = await visible_users(caller)
    if allowed is None or not answer.get("diag"):
        return answer
    return {"diag": for_viewer(answer["diag"], set(allowed), private_queues())}


@router.get("/")
async def get_nodes(caller: dict = Depends(require_user)):
    # Slurm's reason for a node being down or drained is free text an admin
    # wrote ("jsmith's job wedged it"): staff only, as on the Dashboard and
    # /api/v1/sites (fix 24). The Nodes page showed it to everyone.
    staff = caller.get("role") in ("admin", "operator")
    ncols = await table_columns("node_state")
    site = "n.source_site" if "source_site" in ncols else "NULL"
    load = "n.cpu_load" if "cpu_load" in ncols else "NULL"
    free = "n.memory_free_mb" if "memory_free_mb" in ncols else "NULL"
    disks = await _disks()
    memory = await _memory()
    if staff:
        # Who has the data on each disk: other people's names, so staff only
        # (they alone can open a node, too).
        counted = await _owners()
        for (s_, node), readings in disks.items():
            for d in readings:
                got = counted.get((s_, node, d["path"]))
                if got:
                    d["owners"] = got
    # Each cluster's OWN latest snapshot. A single global MAX(timestamp) would
    # drop every cluster except whichever reported most recently — that is how a
    # site whose collector had stopped silently disappeared from this view.
    rows = await query(
        f"SELECT n.cluster, {site} AS site, n.node_name, n.state, n.cpus_total, n.cpus_alloc, "
        "  n.cpu_alloc_percent, n.memory_total_mb, n.memory_alloc_percent, "
        f"  n.gres, n.is_healthy, n.partitions, n.reason, n.timestamp, {load} AS cpu_load, "
        f"  {free} AS memory_free_mb "
        "FROM node_state n "
        "JOIN (SELECT cluster, MAX(timestamp) AS ts FROM node_state "
        "      GROUP BY cluster) latest "
        "  ON n.cluster = latest.cluster AND n.timestamp = latest.ts "
        "ORDER BY n.cluster, n.node_name"
    )
    gpu = await _gpu_busy(sorted({r["site"] for r in rows if r["site"]}))

    clusters = {}
    for r in rows:
        cl = r["cluster"] or "unknown"
        c = clusters.setdefault(cl, {
            # The site it came from: what the Dashboard names it by.
            "cluster": cl, "site": r["site"], "nodes": [],
            "counts": {"idle": 0, "mixed": 0, "allocated": 0, "down": 0, "total": 0},
            "cpus_total": 0, "gpu_nodes": 0, "gpus_total": 0,
            # When this cluster last reported; a source whose collector has
            # stopped must say so rather than present old data as current.
            "last_reported": r["timestamp"],
        })
        state = (r["state"] or "").lower()
        healthy = r["is_healthy"]
        is_gpu = bool(r["gres"] and "gpu" in str(r["gres"]).lower())

        # Bucket the node state for the health summary.
        if not healthy or "down" in state or "drain" in state or "fail" in state:
            bucket = "down"
        elif "alloc" in state:
            bucket = "allocated"
        elif "mix" in state:
            bucket = "mixed"
        else:
            bucket = "idle"
        c["counts"][bucket] += 1
        c["counts"]["total"] += 1
        c["cpus_total"] += r["cpus_total"] or 0
        gpus = _gpu_count(r["gres"]) if is_gpu else 0
        if is_gpu:
            c["gpu_nodes"] += 1
            # The GPUs themselves too (fix 68): "3 GPU nodes" read as 3 GPUs.
            c["gpus_total"] += gpus

        # What its memory holds (fix 116): the node's own reading where nomad
        # 1.47.1 takes one (programs; the cache apart), else Slurm's FreeMem,
        # which counts the file cache: said so (memory_from), never as in use.
        own = memory.get((r["site"], r["node_name"]))
        if own:
            mem_used = _share(own["used_mb"], own["total_mb"])
            mem_cache = _share(own["cache_mb"] or 0, own["total_mb"])
            mem_from = "programs"
        elif r["memory_free_mb"] is not None:
            mem_used = _share((r["memory_total_mb"] or 0) - r["memory_free_mb"], r["memory_total_mb"])
            mem_cache, mem_from = None, "free"
        else:
            mem_used = mem_cache = mem_from = None
        c["nodes"].append({
            "name": r["node_name"],
            "state": r["state"],
            "healthy": bool(healthy),
            "is_gpu": is_gpu,
            "gpus": gpus,
            "cpus_total": r["cpus_total"],
            "cpu_alloc_percent": round(r["cpu_alloc_percent"] or 0, 0),
            "memory_gb": round((r["memory_total_mb"] or 0) / 1024, 0),
            "memory_alloc_percent": round(r["memory_alloc_percent"] or 0, 0),
            "partitions": r["partitions"] or "",
            # What the node is doing, not what Slurm handed out (fix 53, for
            # sorting): its load average, and how busy its GPUs are now.
            "cpu_load": None if r["cpu_load"] is None else round(r["cpu_load"], 1),
            "load_per_cpu": round(r["cpu_load"] / r["cpus_total"], 2)
            if r["cpu_load"] is not None and r["cpus_total"] else None,
            "gpu_busy_percent": gpu.get((r["site"], r["node_name"])) if is_gpu else None,
            # Beside what Slurm allocated, what is in use (fix 111): cores busy, from
            # the load (at most all of them), and memory, the node's less what Slurm
            # reports free (FreeMem: on some Slurm versions the file cache counts as used).
            "cpu_busy_percent": _share(r["cpu_load"], r["cpus_total"]),
            "memory_used_percent": mem_used,
            "memory_cache_percent": mem_cache,
            "memory_from": mem_from,
            "reason": (r["reason"] or "") if staff else "",
            "bucket": bucket,
            # The node's own site only: a reading without one (a site's own
            # database) goes with nodes without one, never with a node of the
            # same name at another site.
            "disks": disks.get((r["site"], r["node_name"]), []),
        })

    # Freshness: collectors run every few minutes, so anything older than a
    # couple of hours means that site has stopped reporting.
    STALE_AFTER_HOURS = 2
    now = datetime.now()
    for c in clusters.values():
        age_hours = None
        ts = c.get("last_reported")
        if ts:
            try:
                age_hours = (now - datetime.fromisoformat(str(ts))).total_seconds() / 3600.0
            except Exception:
                age_hours = None
        c["age_hours"] = round(age_hours, 1) if age_hours is not None else None
        c["stale"] = bool(age_hours is not None and age_hours > STALE_AFTER_HOURS)

    # Sort clusters by size (largest first); nodes already sorted by name.
    result = sorted(clusters.values(), key=lambda c: -c["counts"]["total"])
    return {"clusters": result}
