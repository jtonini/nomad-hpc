"""Alerts endpoints — what needs attention now, site by site.

Every alert names its site and, when the reading is more than two hours
old, its age. What it reads:

  nodes        each site's latest snapshot; down or not responding is
               critical, drained a warning with the reason (drains are
               usually deliberate, so a site's drains are one alert)
  jobs         the last 7 days, jobs that ran to an end: a person whose
               jobs failed or hit a limit at least 15% of the time (20 jobs
               and 5 problems at least); jobs out of memory, per site.
               Cancelled jobs are not failures, and a node that failed or
               failed to boot is not the person's doing
  gpu          on the Slurm clusters (sites reporting nodes), GPUs that ran
               work under 10% of the time, one note per site (DCGM's engine
               activity where it measures, else nvidia-smi); a workstation's
               GPU sitting idle is normal, so workstations are left out
  storage      the filesystems each site reports (one filesystem mounted at
               two paths once), warning at 80%, critical at 95% -- the
               thresholds nomad's own disk alerts use; storage_state and
               ZFS pools where collected
  network, workstations   as before, with site and age

A reading more than 7 days old is history, not the present: a source whose
readings all stopped that long ago gets one note ("stopped reporting"),
not alerts about its last state. Used to: storage "not monitored" while
every site reported filesystems; failure rates and the OOM count over all
time; one notice per idle GPU; a drained node marked critical; no site.
"""

import asyncio
import json
import os
import time
from datetime import datetime, timedelta

import re

from fastapi import APIRouter, Depends, Query
from nomad.console.app.services.access import require_user, visible_users
from nomad.console.app.services.database import get_db_path, query, table_columns

router = APIRouter()

# Beyond this, a reading is old enough that a reader should be told so.
# Alerts still fire -- a site whose collector has stopped is exactly when you
# want to know its last known state -- but the age is stated.
STALE_AFTER_HOURS = 2
# Beyond this, a source has stopped reporting: its last state is history.
STOPPED_AFTER_DAYS = 7

JOB_WINDOW_DAYS = 7
PERSON_MIN_JOBS = 20          # jobs that ran to an end
PERSON_MIN_PROBLEMS = 5
PERSON_RATE = 0.15

DISK_WARNING = 80             # nomad's [alerts.thresholds.disk] defaults
DISK_CRITICAL = 95
GPU_IDLE_PERCENT = 10

CACHE_SECONDS = 30            # the page refreshes every 10 s

# ── What a node's state means (as the Dashboard reads it) ──
# Slurm composes states ("IDLE+DRAIN", "DOWN+NOT_RESPONDING",
# "IDLE+CLOUD+POWERED_DOWN") and marks a node that has stopped responding
# with "*" ("IDLE*", "DOWN*+DRAIN").
_DOWN = {"DOWN", "FAIL", "FAILING", "FAILG", "NOT_RESPONDING", "NO_RESPOND",
         "UNKNOWN", "UNK", "INVALID", "INVALID_REG", "INVAL", "ERROR"}
_DRAIN = {"DRAIN", "DRAINED", "DRAINING", "DRNG"}


def _node_condition(state) -> str:
    """'up', 'drained' or 'down' for a Slurm node state string."""
    s = str(state or "").strip().upper()
    if not s or "*" in s:
        return "down"                        # no state, or not responding
    tokens = {t.strip("~#%$@^!-") for t in s.split("+")}
    if tokens & _DOWN:
        return "down"
    if tokens & _DRAIN:
        return "drained"
    return "up"


# How a job ended. Slurm writes "CANCELLED by 29405" for a job its owner
# cancelled. A node that failed, or failed to boot the job, is the system's
# doing, not the person's: it counts as ended, not as their failure.
_OUTCOME = {
    "COMPLETED": "completed",
    "FAILED": "failed",
    "TIMEOUT": "timeout", "DEADLINE": "timeout",
    "OUT_OF_MEMORY": "oom", "OOM": "oom",
    "NODE_FAIL": "node_fail", "BOOT_FAIL": "node_fail",
}


def _outcome(state) -> str:
    s = str(state or "").strip().upper()
    return _OUTCOME.get(s.split()[0].rstrip("+"), "other") if s else "other"


def _parse(ts):
    try:
        t = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return t.astimezone().replace(tzinfo=None) if t.tzinfo else t


def _age_hours(ts, now: datetime):
    t = _parse(ts)
    return None if t is None else (now - t).total_seconds() / 3600


def _age_suffix(ts, now: datetime) -> str:
    """" (as of Nh ago)" when the reading is stale, else empty."""
    hours = _age_hours(ts, now)
    if hours is None or hours <= STALE_AFTER_HOURS:
        return ""
    if hours >= 48:
        return f" (as of {round(hours / 24)}d ago)"
    return f" (as of {round(hours)}h ago)"


def _fmt_bytes(b) -> str:
    """Decimal units, as the Dashboard shows them (1 TB = 10^12 bytes)."""
    b = b or 0
    if b >= 1e12:
        return f"{b / 1e12:.1f} TB"
    if b >= 1e9:
        return f"{b / 1e9:.0f} GB"
    return f"{b / 1e6:.0f} MB"


def _alert(severity, category, site, title, detail, concerns=None, **private) -> dict:
    """``concerns``: what the alert is about, for the page to open its detail
    (fix 53): {"kind": "node"|"nodes"|"filesystem"|"storage_server"|
    "workstation"|"network"|"gpu"|"person"|"oom"|"site", ...}."""
    a = {"severity": severity, "category": category, "site": site,
         "title": f"{site}: {title}" if site else title, "detail": detail,
         "concerns": {"site": site, **(concerns or {})}}
    a.update({f"_{k}": v for k, v in private.items()})
    return a


EPISODES_SHOWN = 5
# Alerts worked out from the jobs of the last days, or about a network path:
# nomad's alert log has nothing that names what they are about.
UNTRACKED = ("person", "oom", "network")


async def _attach_episodes(alerts: list[dict]) -> None:
    """What nomad itself raised about the same thing (alert_state: each
    condition's episode, when it was first and last seen, how often it was
    sent): the alert's history (fix 53). Matched by what the alert concerns
    -- a filesystem's path, a node's or a machine's name, a site -- at its
    site where the hub says which site each record came from."""
    cols = await table_columns("alert_state")
    if not {"subject", "first_seen", "last_seen", "severity"} <= cols:
        return
    want = [c for c in ("source", "host", "subject", "severity", "first_seen", "last_seen",
                        "last_raised", "raised_count", "worst_seen", "message", "source_site")
            if c in cols]
    rows = await query(f"SELECT {', '.join(want)} FROM alert_state ORDER BY last_seen DESC LIMIT 2000")
    for a in alerts:
        c = a.get("concerns") or {}
        kind = c.get("kind")
        if kind in UNTRACKED:
            a["episodes"] = None        # nothing in nomad's log names what these are about
            continue
        names = set()
        if kind == "filesystem":
            names = set(c.get("paths") or [])
        elif kind == "node":
            names = {c.get("node")}
        elif kind in ("nodes", "gpu"):
            names = set(c.get("nodes") or [])
        elif kind in ("workstation", "storage_server"):
            names = {c.get("host")}
        names.discard(None)
        found = []
        for r in rows:
            if kind == "site":
                hit = r.get("source") in ("sync", "collection") and c.get("site") in (r.get("host"), r.get("subject"))
            else:
                if not names:
                    break
                here = "source_site" not in r or r["source_site"] is None or c.get("site") is None \
                    or r["source_site"] == c.get("site")
                subject = r.get("subject")
                # nomad names a GPU "node:index"
                if kind == "gpu" and subject and ":" in subject:
                    subject = subject.rsplit(":", 1)[0]
                hit = here and (subject in names
                                or (kind in ("workstation", "storage_server") and r.get("host") in names))
            if hit:
                found.append({k: r.get(k) for k in ("source", "severity", "first_seen", "last_seen",
                                                     "last_raised", "raised_count", "worst_seen")}
                             | {"message": (r.get("message") or "")[:300]})
                if len(found) >= EPISODES_SHOWN:
                    break
        a["episodes"] = found


async def _site_indexed(table: str, column: str) -> bool:
    """True when an index starts (source_site, column) -- nomad sync builds
    them -- so a per-site query reads only that site's recent rows."""
    try:
        for ix in await query(f"PRAGMA index_list({table})"):
            cols = [r["name"] for r in sorted(await query(f"PRAGMA index_info({ix['name']})"),
                                              key=lambda r: r["seqno"])]
            if cols[:2] == ["source_site", column]:
                return True
    except Exception:
        pass
    return False


async def _latest(table: str, keys: tuple, wanted: tuple, since: str, sites: list):
    """The latest reading per site and key within the last STOPPED_AFTER_DAYS.

    Per key, not per site: hosts and nodes report at their own times, so one
    MAX(timestamp) per site would keep only whichever reported last.
    Returns (rows, cols); each row carries `_site` (None without a site column).
    """
    cols = await table_columns(table)
    if not cols or "timestamp" not in cols:
        return [], cols
    by_site = "source_site" in cols
    # Keys the table lacks are left out: without them, the site's latest
    # snapshot is what is read.
    keys = [k for k in keys if k in cols]
    select = ", ".join(f"t.{c}" if c in cols else f"NULL AS {c}" for c in wanted)
    if by_site and sites and await _site_indexed(table, "timestamp"):
        # One site at a time: the index then covers only its recent rows.
        rows = []
        inner = (f"SELECT {''.join(k + ', ' for k in keys)}MAX(timestamp) AS _m FROM {table} "
                 "WHERE source_site = ? AND timestamp >= ?"
                 + (f" GROUP BY {', '.join(keys)}" if keys else ""))
        on = "".join(f"t.{k} IS l.{k} AND " for k in keys)    # IS: a NULL key still matches
        for site in sites:
            rows += await query(
                f"SELECT t.source_site AS _site, t.timestamp, {select} FROM {table} t "
                f"JOIN ({inner}) l ON t.source_site = ? AND {on}t.timestamp = l._m",
                (site, since, site))
        return rows, cols
    group = (["source_site"] if by_site else []) + keys
    inner = (f"SELECT {', '.join(group)}, MAX(timestamp) AS _m FROM {table} "
             f"WHERE timestamp >= ? GROUP BY {', '.join(group)}" if group else
             f"SELECT MAX(timestamp) AS _m FROM {table} WHERE timestamp >= ?")
    on = "".join(f"t.{k} IS l.{k} AND " for k in group)
    rows = await query(
        f"SELECT {'t.source_site' if by_site else 'NULL'} AS _site, t.timestamp, {select} "
        f"FROM {table} t JOIN ({inner}) l ON {on}t.timestamp = l._m", (since,))
    return rows, cols


async def _newest_by_site(table: str, sites: list) -> dict:
    """{site: newest timestamp} for a table; {None: ...} without a site column.

    With the hub's site list, one index lookup per site (nomad sync indexes
    source_site, timestamp); otherwise one pass over the table.
    """
    cols = await table_columns(table)
    if "timestamp" not in cols:
        return {}
    if "source_site" not in cols:
        rows = await query(f"SELECT NULL AS s, MAX(timestamp) AS m FROM {table}")
    elif sites and await _site_indexed(table, "timestamp"):
        rows = []
        for s in sites:
            rows += await query(f"SELECT ? AS s, MAX(timestamp) AS m FROM {table} "
                                "WHERE source_site = ?", (s, s))
    else:
        rows = await query(f"SELECT source_site AS s, MAX(timestamp) AS m FROM {table} "
                           "GROUP BY source_site")
    return {r["s"]: r["m"] for r in rows if r["m"]}


# What each source is called in a "stopped reporting" note, and the category
# it is "not monitored" under when no site reports it.
_SOURCES = (
    ("node_state", "node", "nodes", "nodes"),
    ("gpu_stats", "gpu", "GPU readings", "gpu"),
    ("filesystems", "storage", "filesystems", "storage"),
    ("storage_state", "storage", "storage servers", "storage"),
    ("network_perf", "network", "network checks", "network"),
    ("workstation_state", "workstation", "workstations", "workstations"),
)


async def _build(now: datetime) -> dict:
    alerts: list[dict] = []
    since = (now - timedelta(days=STOPPED_AFTER_DAYS)).isoformat(timespec="seconds")

    # ── Which sources report, which stopped, which aren't collected ──
    sites = []
    if "name" in await table_columns("sync_sites"):
        sites = [r["name"] for r in await query("SELECT name FROM sync_sites ORDER BY name")]
    reporting: dict[str, bool] = {}
    current_sites: dict[str, set] = {}       # table -> sites reporting it now
    for table, category, words, group in _SOURCES:
        newest = await _newest_by_site(table, sites)
        current = False
        for site, ts in sorted(newest.items(), key=lambda kv: str(kv[0])):
            age = _age_hours(ts, now)
            if age is not None and age <= STOPPED_AFTER_DAYS * 24:
                current = True
                current_sites.setdefault(table, set()).add(site)
                continue
            t = _parse(ts)
            alerts.append(_alert(
                "info", category, site, f"{words.capitalize()} stopped reporting",
                f"Last reading {t:%Y-%m-%d}." if t else "No readable timestamp.",
                concerns={"kind": "site", "source": table}))
        reporting[group] = reporting.get(group, False) or current
    not_monitored = sorted(g for g, ok in reporting.items() if not ok)

    # ── Nodes: each site's latest snapshot ──
    # One collector run writes every node with one timestamp, so the
    # snapshot is the site's latest timestamp.
    ncols = await table_columns("node_state")
    if {"node_name", "state", "timestamp"} <= ncols:
        key = "source_site" if "source_site" in ncols else None
        reason = "ns.reason" if "reason" in ncols else "NULL"
        fields = (f"{'ns.source_site' if key else 'NULL'} AS _site, ns.node_name, ns.state, "
                  f"{reason} AS reason, ns.timestamp")
        if key and sites and await _site_indexed("node_state", "timestamp"):
            nodes = []
            for site in sites:
                nodes += await query(
                    f"SELECT {fields} FROM node_state ns WHERE ns.source_site = ? AND "
                    "ns.timestamp = (SELECT MAX(timestamp) FROM node_state "
                    "WHERE source_site = ? AND timestamp >= ?)", (site, site, since))
        else:
            nodes = await query(
                f"SELECT {fields} FROM node_state ns "
                "JOIN (SELECT " + (f"{key} AS _sk, " if key else "") + "MAX(timestamp) AS _ts "
                "FROM node_state WHERE timestamp >= ?" + (f" GROUP BY {key}" if key else "")
                + ") _latest ON " + (f"ns.{key} = _latest._sk AND " if key else "")
                + "ns.timestamp = _latest._ts", (since,))
        drained: dict = {}
        for n in sorted(nodes, key=lambda r: (str(r["_site"]), str(r["node_name"]))):
            cond = _node_condition(n["state"])
            if cond == "down":
                state = str(n["state"] or "")
                what = ("not responding" if "*" in state or "NOT_RESPOND" in state.upper()
                        else "down")
                why = n["reason"] if n["reason"] and n["reason"].lower() != what else None
                alerts.append(_alert(
                    "critical", "node", n["_site"],
                    f"Node {n['node_name']} {what}{_age_suffix(n['timestamp'], now)}",
                    f"State: {state or 'none'}" + (f" — {why}" if why else ""),
                    concerns={"kind": "node", "node": n["node_name"]}))
            elif cond == "drained":
                drained.setdefault(n["_site"], []).append(n)
        for site, ns in drained.items():
            age = _age_suffix(ns[0]["timestamp"], now)
            if len(ns) == 1:
                title = f"Node {ns[0]['node_name']} drained{age}"
                detail = ns[0]["reason"] or "No reason recorded"
            else:
                title = f"{len(ns)} nodes drained{age}"
                detail = "; ".join(f"{n['node_name']}: {n['reason'] or 'no reason recorded'}"
                                   for n in ns)
            alerts.append(_alert("warning", "node", site, title,
                                 detail + ". Drained nodes take no new jobs.",
                                 concerns={"kind": "node", "node": ns[0]["node_name"]} if len(ns) == 1
                                 else {"kind": "nodes", "nodes": [n["node_name"] for n in ns]}))

    # ── Jobs that ran to an end in the last 7 days ──
    jcols = await table_columns("jobs")
    if {"user_name", "state", "end_time"} <= jcols:
        site_sel = "source_site" if "source_site" in jcols else "NULL"
        span = ((now - timedelta(days=JOB_WINDOW_DAYS)).isoformat(timespec="seconds"),
                now.isoformat(timespec="seconds"))
        if "source_site" in jcols and sites and await _site_indexed("jobs", "end_time"):
            rows = []
            for site in sites:
                rows += await query(
                    "SELECT source_site AS _site, user_name, state, COUNT(*) AS n FROM jobs "
                    "WHERE source_site = ? AND end_time >= ? AND end_time <= ? "
                    "GROUP BY 2, 3", (site, *span))
        else:
            rows = await query(
                f"SELECT {site_sel} AS _site, user_name, state, COUNT(*) AS n FROM jobs "
                "WHERE end_time >= ? AND end_time <= ? GROUP BY 1, 2, 3", span)
        people: dict = {}
        oom: dict = {}
        for r in rows:
            kind = _outcome(r["state"])
            if kind == "other" or not r["user_name"]:   # cancelled, preempted, running
                continue
            p = people.setdefault((r["_site"], r["user_name"]), {
                "completed": 0, "failed": 0, "timeout": 0, "oom": 0, "node_fail": 0})
            p[kind] += r["n"]
            if kind == "oom":
                o = oom.setdefault(r["_site"], {"jobs": 0, "people": set()})
                o["jobs"] += r["n"]
                o["people"].add(r["user_name"])
        for (site, user), p in sorted(people.items(), key=lambda kv: (str(kv[0][0]), str(kv[0][1]))):
            ended = sum(p.values())
            problems = p["failed"] + p["timeout"] + p["oom"]
            if (ended < PERSON_MIN_JOBS or problems < PERSON_MIN_PROBLEMS
                    or problems / ended < PERSON_RATE):
                continue
            parts = [f"{p[k]} {w}" for k, w in (("failed", "failed"),
                     ("timeout", "ran out of time"), ("oom", "ran out of memory")) if p[k]]
            alerts.append(_alert(
                "warning", "jobs", site, f"High failure rate for {user}",
                f"{problems} of {ended} jobs that ended in the last {JOB_WINDOW_DAYS} days "
                f"failed or hit a limit ({100 * problems / ended:.0f}%): {', '.join(parts)}. "
                "Cancelled jobs, and jobs lost to a node, aren't counted against them.",
                concerns={"kind": "person", "user": user, "days": JOB_WINDOW_DAYS},
                user=user))
        for site, o in sorted(oom.items(), key=lambda kv: str(kv[0])):
            n, k = o["jobs"], len(o["people"])
            alerts.append(_alert(
                "warning", "memory", site,
                f"{n} job{'s' if n != 1 else ''} ran out of memory in the last {JOB_WINDOW_DAYS} days",
                f"{'One person' if k == 1 else f'{k} people'}. Their jobs may need more "
                "memory requested (--mem), or less used.",
                concerns={"kind": "oom", "days": JOB_WINDOW_DAYS}))

    # ── GPUs working under 10% of the time, one alert per Slurm cluster ──
    # Only where the site reports nodes: an idle GPU there is capacity
    # nobody is using. A workstation's GPU idles most of the day by design
    # (at one workstation site, 19 of 19), so a note about it says nothing.
    clusters = current_sites.get("node_state", set())
    # Idle means the GPU did little work at all: DCGM's graphics-engine
    # activity (share of time any work ran), or nvidia-smi's utilization
    # (share of time any kernel ran). Not real_util_pct, which weighs how
    # well the work uses the GPU -- a GPU busy with light kernels is not idle.
    gpus, gcols = await _latest("gpu_stats", ("node_name", "gpu_index"),
                                ("node_name", "gpu_index", "gpu_util_percent",
                                 "gr_engine_active_pct", "data_source"), since, sites)
    by_site: dict = {}
    for g in gpus:
        dcgm = g["data_source"] == "dcgm" and g["gr_engine_active_pct"] is not None
        active = g["gr_engine_active_pct"] if dcgm else g["gpu_util_percent"]
        if active is None:
            continue
        s = by_site.setdefault(g["_site"], {"total": 0, "idle": {}, "sources": set(),
                                             "oldest": None})
        s["total"] += 1
        if active < GPU_IDLE_PERCENT:
            s["idle"][g["node_name"]] = s["idle"].get(g["node_name"], 0) + 1
            s["sources"].add("DCGM" if dcgm else "nvidia-smi")
            if s["oldest"] is None or str(g["timestamp"]) < str(s["oldest"]):
                s["oldest"] = g["timestamp"]
    for site, s in sorted(by_site.items(), key=lambda kv: str(kv[0])):
        n = sum(s["idle"].values())
        if not n or site not in clusters:
            continue
        where = ", ".join(f"{node} ({k})" for node, k in sorted(s["idle"].items(),
                                                                 key=lambda kv: str(kv[0])))
        alerts.append(_alert(
            "info", "gpu", site,
            f"{n} of {s['total']} GPUs working under {GPU_IDLE_PERCENT}% of the time"
            f"{_age_suffix(s['oldest'], now)}",
            f"On {where}. Share of time the GPU ran any work, from "
            f"{' and '.join(sorted(s['sources']))}.",
            concerns={"kind": "gpu", "nodes": sorted(s["idle"])}))

    # ── Filesystems each site reports ──
    fs, fcols = await _latest("filesystems", ("path",),
                              ("path", "total_bytes", "used_bytes", "available_bytes",
                               "used_percent"), since, sites)
    seen: list[dict] = []
    for r in sorted(fs, key=lambda r: (str(r["_site"]), str(r["path"]))):
        total, used = r["total_bytes"] or 0, r["used_bytes"] or 0
        free = r["available_bytes"] if r["available_bytes"] is not None else max(total - used, 0)
        pct = r["used_percent"]
        if pct is None and (used + free):
            pct = 100 * used / (used + free)
        # One filesystem mounted at two paths: same size, (nearly) same use.
        twin = next((s for s in seen if s["_site"] == r["_site"] and total
                     and s["total"] == total and abs(s["used"] - used) <= 0.001 * total), None)
        if twin:
            twin["paths"].append(r["path"])
            continue
        seen.append({"_site": r["_site"], "paths": [r["path"]], "total": total, "used": used,
                     "free": free, "pct": pct, "timestamp": r["timestamp"]})
    for s in seen:
        if s["pct"] is None or s["pct"] < DISK_WARNING:
            continue
        paths = " and ".join(s["paths"])
        alerts.append(_alert(
            "critical" if s["pct"] >= DISK_CRITICAL else "warning", "storage", s["_site"],
            f"{paths} {s['pct']:.0f}% full{_age_suffix(s['timestamp'], now)}",
            f"{_fmt_bytes(s['free'])} free of {_fmt_bytes(s['total'])}"
            + (" (one filesystem)" if len(s["paths"]) > 1 else "") + ".",
            concerns={"kind": "filesystem", "paths": s["paths"]}))

    # ── Storage servers and ZFS pools, where collected ──
    st, _ = await _latest("storage_state", ("hostname",),
                          ("hostname", "usage_pct", "usage_percent", "pools_json"), since, sites)
    for s in st:
        # usage_pct from nomad's collector, usage_percent in the demo database
        pct = s["usage_pct"] if s["usage_pct"] is not None else s["usage_percent"]
        if pct is not None and pct >= DISK_WARNING:
            alerts.append(_alert(
                "critical" if pct >= DISK_CRITICAL else "warning", "storage", s["_site"],
                f"Storage {s['hostname']} at {pct:.0f}%{_age_suffix(s['timestamp'], now)}",
                "Consider cleanup or expansion.",
                concerns={"kind": "storage_server", "host": s["hostname"]}))
        try:
            pools = json.loads(s["pools_json"]) if isinstance(s["pools_json"], str) else s["pools_json"]
        except (TypeError, ValueError):
            pools = None
        for pool in pools or []:
            if isinstance(pool, dict) and pool.get("health") not in (None, "ONLINE"):
                alerts.append(_alert(
                    "critical", "storage", s["_site"],
                    f"ZFS pool {pool.get('name')} degraded on {s['hostname']}"
                    f"{_age_suffix(s['timestamp'], now)}",
                    f"Health: {pool.get('health')}",
                    concerns={"kind": "storage_server", "host": s["hostname"]}))

    # ── Network ──
    net, _ = await _latest("network_perf", ("source_host", "dest_host"),
                           ("source_host", "dest_host", "ping_loss_pct", "ping_avg_ms"), since,
                           sites)
    for n in net:
        loss, avg = n["ping_loss_pct"] or 0, n["ping_avg_ms"] or 0
        if loss > 1 or avg > 50:
            alerts.append(_alert(
                "warning", "network", n["_site"],
                f"Network issue: {n['source_host']} → {n['dest_host']}"
                f"{_age_suffix(n['timestamp'], now)}",
                f"Loss: {loss:.1f}%, Latency: {avg:.1f}ms",
                concerns={"kind": "network", "source": n["source_host"], "dest": n["dest_host"]}))

    # ── Workstations ──
    ws, _ = await _latest("workstation_state", ("hostname",),
                          ("hostname", "department", "memory_used_mb", "memory_total_mb",
                           "load_avg_1m", "cpu_count"), since, sites)
    for w in sorted(ws, key=lambda r: (str(r["_site"]), str(r["hostname"]))):
        dept = f" — {w['department']}" if w["department"] else ""
        age = _age_suffix(w["timestamp"], now)
        if w["memory_total_mb"] and w["memory_used_mb"] is not None:
            mem = 100 * w["memory_used_mb"] / w["memory_total_mb"]
            if mem > 90:
                alerts.append(_alert(
                    "critical" if mem > 95 else "warning", "workstation", w["_site"],
                    f"Memory pressure on {w['hostname']}{age}",
                    f"Memory at {mem:.1f}%{dept}",
                    concerns={"kind": "workstation", "host": w["hostname"]}))
        load, cpus = w["load_avg_1m"], w["cpu_count"]
        # More than 1.5 runnable tasks per core (8 when the core count is unknown).
        if load is not None and load > (1.5 * cpus if cpus else 8):
            alerts.append(_alert(
                "warning", "workstation", w["_site"], f"High load on {w['hostname']}{age}",
                f"Load average {load:.1f}" + (f" on {cpus} cores" if cpus else "") + dept,
                concerns={"kind": "workstation", "host": w["hostname"]}))

    order = {"critical": 0, "warning": 1, "info": 2}
    alerts.sort(key=lambda a: (order.get(a["severity"], 3), str(a["site"] or "")))
    try:
        await _attach_episodes(alerts)
    except Exception:                 # history is extra: never lose the alerts for it
        pass
    return {"alerts": alerts, "not_monitored": not_monitored}


# ── Cache: one build at a time, reused for CACHE_SECONDS or until the
# database is replaced (nomad sync rebuilds it) ──
_cache: dict = {}
_lock = asyncio.Lock()


def _db_identity():
    try:
        st = os.stat(get_db_path())
        return (str(get_db_path()), st.st_mtime_ns, st.st_size)
    except OSError:
        return (str(get_db_path()), None, None)


async def _cached() -> dict:
    ident = _db_identity()
    hit = _cache.get("v")
    if hit and hit[0] == ident and time.monotonic() - hit[1] < CACHE_SECONDS:
        return hit[2]
    async with _lock:
        hit = _cache.get("v")
        if hit and hit[0] == ident and time.monotonic() - hit[1] < CACHE_SECONDS:
            return hit[2]
        built = await _build(datetime.now())
        _cache["v"] = (ident, time.monotonic(), built)
        return built


@router.get("/")
async def get_alerts(caller: dict = Depends(require_user)):
    """What needs attention now, from each site's latest readings."""
    built = await _cached()
    # An alert naming a person is that person's business and the operators'.
    # Telling someone their own jobs are failing is the same educational
    # purpose the EDU pages serve; telling them about someone else is not.
    allowed = await visible_users(caller)
    alerts = [{k: v for k, v in a.items() if not k.startswith("_")}
              for a in built["alerts"]
              if allowed is None or "_user" not in a or a["_user"] in allowed]
    return {
        "alerts": alerts,
        "counts": {
            "critical": sum(1 for a in alerts if a["severity"] == "critical"),
            "warning": sum(1 for a in alerts if a["severity"] == "warning"),
            "info": sum(1 for a in alerts if a["severity"] == "info"),
            "total": len(alerts),
        },
        # Categories no site reports in the last STOPPED_AFTER_DAYS. Stated
        # rather than omitted: an absent category must read as "not
        # monitored", not as "all clear".
        "not_monitored": built["not_monitored"],
        "window_days": JOB_WINDOW_DAYS,
    }


# ── What nomad sent (fix 130, with nomad 1.49.0) ──
# The list above is worked out afresh from the latest readings; nomad's own
# alerts (its CPU clock, power, disks, Policy watch...) reach staff by email.
# These are those of the last days, each condition once: how often it was
# mailed, how often it passed within its wait unmailed (alert_episodes, 1.49.0),
# and whether it is still seen. For operators, as all of /api/alerts.

SENT_ROWS = 200
STILL_MINUTES = 60          # seen this recently: still happening
_IN_CONSOLE = re.compile(r"\s*In the Console: \S+\s*$")


def _site_of(*names) -> str | None:
    for n in names:
        if n:
            return str(n).split("/")[0]
    return None


def _minutes(a, b):
    t0, t1 = _parse(a), _parse(b)
    return None if t0 is None or t1 is None else max(0, round((t1 - t0).total_seconds() / 60))


async def _sent(now: datetime, days: int) -> list[dict]:
    since = (now - timedelta(days=days)).isoformat(timespec="seconds")
    conds: dict = {}

    def cond(site, key):
        return conds.setdefault((site, key), {"site": site, "key": key, "source": None, "host": None,
                                              "subject": None, "severity": None, "message": None, "mails": 0,
                                              "episodes": None, "passed": 0, "first_seen": None,
                                              "last_seen": None, "last_mail": None, "wait_minutes": None})

    ep = await table_columns("alert_episodes")
    if {"key", "first_seen", "last_seen"} <= ep:
        here = "site" if "site" in ep else "NULL"
        sync = "source_site" if "source_site" in ep else "NULL"
        rows = await query(f"SELECT {here} AS here, {sync} AS sync, key, source, host, subject, severity, "
                           "first_seen, last_seen, raised_count, wait_minutes, message FROM alert_episodes "
                           "WHERE last_seen >= ? ORDER BY first_seen", (since,))
        for r in rows:
            c = cond(_site_of(r["here"], r["sync"]), r["key"])
            c["episodes"] = (c["episodes"] or 0) + 1
            if not r.get("raised_count") and (now - (_parse(r["last_seen"]) or now)).total_seconds() > \
                    STILL_MINUTES * 60:
                c["passed"] += 1
            for k in ("source", "host", "subject", "severity", "message", "first_seen", "last_seen",
                      "wait_minutes"):
                if r.get(k) is not None:
                    c[k] = r[k]                     # the latest episode's
    al = await table_columns("alerts")
    if {"timestamp", "message"} <= al:
        key = "dedup_key" if "dedup_key" in al else "NULL"
        sync = "source_site" if "source_site" in al else "NULL"
        rows = await query(f"SELECT {key} AS key, {sync} AS sync, category, source, severity, message, details, "
                           "timestamp FROM alerts WHERE timestamp >= ? ORDER BY timestamp", (since,))
        for r in rows:
            try:
                d = json.loads(r.get("details") or "{}")
            except (TypeError, ValueError):
                d = {}
            d = d if isinstance(d, dict) else {}
            k = r.get("key") or f"{r.get('category')}|{r.get('source')}|{d.get('subject') or ''}"
            c = cond(_site_of(d.get("site"), r.get("sync")), k)
            c["mails"] += 1
            c["last_mail"] = r["timestamp"]
            c["source"] = c["source"] or r.get("category")
            c["host"] = c["host"] or r.get("source")
            c["subject"] = c["subject"] or d.get("subject")
            c["severity"] = r.get("severity") or c["severity"]
            c["message"] = r.get("message") or c["message"]
    st = await table_columns("alert_state")
    if conds and {"key", "first_seen", "last_seen"} <= st:
        sync = "source_site" if "source_site" in st else "NULL"
        rows = await query(f"SELECT key, {sync} AS sync, first_seen, last_seen FROM alert_state "
                           "WHERE last_seen >= ?", (since,))
        for r in rows:
            for (site, k), c in conds.items():
                if k == r["key"] and (r["sync"] is None or site is None or site == r["sync"]):
                    if (_parse(r["last_seen"]) or now) >= (_parse(c["last_seen"]) or datetime.min):
                        c["first_seen"], c["last_seen"] = r["first_seen"], r["last_seen"]
    out = []
    for c in conds.values():
        last = _parse(c["last_seen"])
        c["now"] = bool(last and (now - last).total_seconds() <= STILL_MINUTES * 60)
        c["minutes"] = _minutes(c["first_seen"], c["last_seen"])
        c["message"] = _IN_CONSOLE.sub("", str(c["message"] or ""))[:400] or None
        c.pop("key", None)
        out.append(c)
    def newest(c):
        t = _parse(c["last_seen"] or c["last_mail"])
        return -t.timestamp() if t else 0.0
    out.sort(key=lambda c: (not c["now"], newest(c)))
    return out[:SENT_ROWS]


@router.get("/sent")
async def get_sent(days: int = Query(7, ge=1, le=30)):
    """What nomad itself sent in the last ``days``, each condition once, and
    whether it is still seen (fix 130)."""
    now = datetime.now()
    rows = await _sent(now, days)
    return {"days": days, "as_of": now.isoformat(timespec="seconds"), "still_minutes": STILL_MINUTES,
            "conditions": rows, "episodes_kept": "alert_episodes" in {r.get("name") for r in await query(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'alert_episodes'")}}
