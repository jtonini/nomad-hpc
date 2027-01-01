"""Diagnostics endpoints — calls real nomad diag functions."""

import logging
from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException, Query
from starlette.concurrency import run_in_threadpool

from nomad.console.app.services.access import (config_problem, lab_labels, lab_scope, require_operator,
                                 require_user)
from nomad.console.app.services.database import (
    get_db_path, query, query_one, table_columns, table_exists, latest_snapshot_join,
    site_key,
)

log = logging.getLogger(__name__)

# Operators and admins see every machine. A PI (a viewer who leads a lab)
# sees the Workstations and Storage of their own lab -- the "My Lab" page --
# and nothing else here: Network and Nodes stay with operators. The router is
# mounted for any signed-in caller; each route says who may use it.
router = APIRouter()

NOT_YOURS = "Available to operators and administrators, and to a PI for their lab's machines"


async def _scope_or_403(caller: dict) -> dict | None:
    """None: every machine. Else the caller's lab scope; 403 when they lead no lab."""
    scope = await lab_scope(caller)
    if scope is not None and not scope["labs"]:
        raise HTTPException(status_code=403, detail=NOT_YOURS)
    return scope


def _problem(problem) -> dict | None:
    return None if problem is None else {"path": problem.path, "line": problem.line,
                                         "reason": problem.reason, "short": problem.short}


@router.get("/scope")
async def diagnostics_scope(brief: bool = False, caller: dict = Depends(require_user)):
    """What this caller may diagnose: everything (staff), their labs' machines
    (a PI, or a lab's research assistant), or nothing. Also how each lab is named, for the headings, and
    whether nomad.toml can be read: when it can't, none of it applies (no
    PIs, labs or storage names). Staff are told the file, line and reason;
    anyone else only that lab pages are unavailable. brief=1: only that, for
    the banner every page polls (no lab scope worked out, no labels read)."""
    problem = await run_in_threadpool(config_problem)
    if brief:
        if caller.get("role") in ("admin", "operator"):
            return {"staff": True, "config_problem": _problem(problem)}
        return {"staff": False, "settings_unavailable": problem is not None}
    scope = await lab_scope(caller)
    labels = lab_labels()
    if scope is None:
        # The labs a staff member leads themselves (fix 67): the header offers
        # the view they would have as those labs' PI.
        from nomad.console.app.services.access import labs_led
        me = caller.get("username") or ""
        own = ((await labs_led({me})).get(me) or {}) if me else {}
        return {"staff": True, "labs": [], "labels": labels,
                "own_leads": list(own.get("leads") or []),
                "config_problem": _problem(problem)}
    return {
        "staff": False,
        "labs": [lab["name"] for lab in scope["labs"]],
        # Which of them the caller leads, and which they are a research
        # assistant of (fix 59): the header says "PI" or "research assistant".
        "led": [lab["name"] for lab in scope["labs"] if lab.get("as", "pi") == "pi"],
        "assists": [lab["name"] for lab in scope["labs"] if lab.get("as") == "assistant"],
        "labels": {lab["group"]: lab["name"] for lab in scope["labs"]},
        "workstations": len(scope["workstations"]),
        # 1.97.3: the lab's own storage devices (its NAS), each once, not
        # every name of every server its folders are on.
        "storage": len(scope.get("storage_devices") or ()),
        "people": len(scope.get("people", ())),
        "settings_unavailable": problem is not None,
    }


def diag_to_dict(diag):
    """Convert a diagnostic dataclass to a serializable dict."""
    result = {}
    for key, value in diag.__dict__.items():
        if hasattr(value, '__dict__') and not isinstance(value, (str, int, float, bool, list, dict)):
            result[key] = asdict(value) if hasattr(value, '__dataclass_fields__') else str(value)
        elif isinstance(value, list):
            result[key] = [
                asdict(item) if hasattr(item, '__dataclass_fields__') else item
                for item in value
            ]
        else:
            result[key] = value
    # How old the reading is, worked out here (the page and the list use the
    # same hours, whatever the browser's time zone).
    if result.get("last_seen") is not None:
        result["age_hours"] = _age_hours(result["last_seen"])
    return result


@router.get("/network", dependencies=[Depends(require_operator)])
async def network_diagnostics(source: str = None, dest: str = None, hours: int = 168):
    """Network diagnostics using real nomad diag module."""
    from nomad.diag.network import diagnose_network
    if not await table_exists("network_perf"):
        return {"error": "No network data: no site is running the network collector.",
                "diag": None, "not_monitored": True}
    db_path = str(get_db_path())

    diag = diagnose_network(db_path=db_path, source=source, dest=dest, hours=hours)
    if diag is None:
        return {"error": "No network data found", "diag": None}

    return {"diag": diag_to_dict(diag)}


@router.get("/network/paths", dependencies=[Depends(require_operator)])
async def network_paths():
    """List available network paths."""
    # No site runs the network collector at every deployment. Say so, rather
    # than failing: a category with no data source is "not monitored", which
    # is different information from "nothing to report".
    if not await table_exists("network_perf"):
        return {"paths": [], "not_monitored": True,
                "reason": "No site is running the network collector, "
                          "so there is no path data to diagnose."}
    rows = await query(
        "SELECT DISTINCT source_host, dest_host, path_type FROM network_perf ORDER BY source_host"
    )
    # A storage server is often recorded by its address; show the name it has
    # in [console.storage] beside it.
    names = _server_names()
    for r in rows:
        r["source_name"] = names.get(r.get("source_host"))
        r["dest_name"] = names.get(r.get("dest_host"))
    return {"paths": rows}


def _server_names() -> dict:
    """Storage servers' names from [console.storage] in nomad.toml, by address."""
    try:
        from nomad.config.access import access_from

        from nomad.console.app.services.access import _nomad_config
        acc = access_from(_nomad_config(), log=False)
        return {addr: named[0] for addr, named in (acc.servers or {}).items()
                if named and named[0] and named[0] != addr}
    except Exception:
        return {}


@router.get("/storage")
async def storage_diagnostics(hostname: str = None, hours: int = 24,
                              caller: dict = Depends(require_user)):
    """Storage diagnostics using real nomad diag module."""
    scope = await _scope_or_403(caller)
    db_path = str(get_db_path())

    if hostname and scope is not None and hostname not in scope["storage"]:
        raise HTTPException(status_code=403, detail="Not one of your lab's storage servers")
    if hostname:
        if not await table_exists("storage_state"):
            return {"error": "No storage data: no site is running the storage collector.",
                    "diag": None, "not_monitored": True}
        from nomad.diag.storage import diagnose_storage
        diag = diagnose_storage(db_path=db_path, hostname=hostname, hours=hours)
        if diag is None:
            return {"error": f"Storage device {hostname} not found", "diag": None}
        return {"diag": diag_to_dict(diag)}

    # List all storage devices
    if not await table_exists("storage_state"):
        return {"devices": [], "not_monitored": True,
                "reason": "No site is running the storage collector, "
                          "so there are no devices to diagnose."}
    rows = await query(
        "SELECT DISTINCT hostname, storage_type FROM storage_state ORDER BY hostname"
    )
    if scope is not None:
        rows = [r for r in rows if r["hostname"] in scope["storage"]]
    names = _server_names()
    for r in rows:
        r["name"] = names.get(r.get("hostname"))
    return {"devices": rows}


@router.get("/workstation")
async def workstation_diagnostics(hostname: str = None, hours: int = 24,
                                  caller: dict = Depends(require_user)):
    """Workstation diagnostics using real nomad diag module."""
    scope = await _scope_or_403(caller)
    db_path = str(get_db_path())

    if hostname and scope is not None and hostname not in scope["workstations"]:
        raise HTTPException(status_code=403, detail="Not one of your lab's workstations")
    if hostname:
        from nomad.diag.workstation import diagnose_workstation
        diag = diagnose_workstation(db_path=db_path, hostname=hostname, hours=hours)
        if diag is None:
            return {"error": f"Workstation {hostname} not found", "diag": None}
        d = diag_to_dict(diag)
        d["users_now"] = await _users_now(hostname, scope)
        d["local_disks"] = await _local_disks(hostname)
        return {"diag": d}

    # List all workstations, from every site's own latest snapshot. A single
    # global MAX(timestamp) kept only the site that reported last.
    if not await table_exists("workstation_state"):
        return {"workstations": [], "not_monitored": True,
                "reason": "No site is running the workstation collector, "
                          "so there are no workstations to diagnose."}
    # Each site's latest snapshot, however old: a site whose workstation
    # collector stopped months ago still has one. Say how old each reading is,
    # so the page can set those apart instead of showing the status they had
    # back then as if it were now.
    key = await site_key("workstation_state")
    site_sql = f", w.{key} AS site" if key else ", NULL AS site"
    # How each machine was at that reading (1.83.0), for a line under its name: how many
    # people were logged in, its cores busy, its memory in use.
    have = await table_columns("workstation_state")
    figures = "".join(f", w.{c}" for c in ("users_logged_in", "cpu_count", "cpu_idle_pct", "memory_used_mb",
                                          "memory_total_mb") if c in have)
    rows = await query(
        "SELECT DISTINCT w.hostname, w.department, w.status, w.timestamp AS last_seen"
        + figures + site_sql + " FROM workstation_state w "
        + await latest_snapshot_join("workstation_state", "w") +
        "ORDER BY w.department, w.hostname"
    )
    if scope is not None:
        rows = [r for r in rows if r["hostname"] in scope["workstations"]]
    for r in rows:
        r["age_hours"] = _age_hours(r.get("last_seen"))
    return {"workstations": rows, "late_hours": LATE_HOURS, "stopped_hours": STOPPED_HOURS}


# A reading older than this is "no recent reading"; older than STOPPED_HOURS,
# the source has stopped reporting. Collectors run every few minutes and the
# hub syncs every 20, so two hours is well past a normal delay.
LATE_HOURS = 2
STOPPED_HOURS = 7 * 24


def _age_hours(ts) -> float | None:
    """Hours since a stored timestamp. nomad writes local time without a zone
    (as nomad's own diagnosis reads it); a zone, if present, is honoured."""
    from datetime import datetime
    if not ts:
        return None
    try:
        t = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None
    now = datetime.now(t.tzinfo) if t.tzinfo else datetime.now()
    return round(max(0.0, (now - t).total_seconds() / 3600), 1)


async def _users_now(hostname: str, scope: dict | None) -> dict:
    """Who had a session on a workstation at its latest per-person reading,
    with their memory. Staff see every name. A PI sees the names of their
    lab's people and only a count of anyone else (someone from another lab
    using the machine is not the PI's to see). System accounts (uid < 1000)
    are left out. ``as_of`` and ``age_hours`` say when that reading was, so
    an old one isn't taken for now."""
    cols = await table_columns("workstation_user_snapshot")
    if not {"hostname", "username", "timestamp"} <= cols:
        return {"available": False, "people": [], "others": 0}
    last = await query_one(
        "SELECT MAX(timestamp) AS t FROM workstation_user_snapshot WHERE hostname = ?", (hostname,))
    as_of = last["t"] if last else None
    if not as_of:
        return {"available": False, "people": [], "others": 0}
    mem = "MAX(memory_current_bytes)" if "memory_current_bytes" in cols else "NULL"
    uid = " AND (uid IS NULL OR uid >= 1000)" if "uid" in cols else ""
    rows = await query(
        f"SELECT username, {mem} AS memory_bytes FROM workstation_user_snapshot "
        "WHERE hostname = ? AND timestamp = ?" + uid + " GROUP BY username ORDER BY username",
        (hostname, as_of))
    shown = rows
    if scope is not None:
        lab = set(scope.get("people", ()))
        shown = [r for r in rows if r["username"] in lab]
    return {"available": True, "people": shown, "others": len(rows) - len(shown),
            "as_of": as_of, "age_hours": _age_hours(as_of)}


# A machine's own disks, from the mount probe the workstation collector runs
# (it sizes each mount it checks). Network filesystems are the Storage
# page's, and a fuse mount is more often someone's remote folder
# (sshfs, a cloud drive) than a disk of the machine's.
REMOTE_FSTYPES = {"nfs", "nfs3", "nfs4", "cifs", "smb", "smb3", "smbfs", "9p", "afs",
                  "ceph", "glusterfs", "lustre", "gpfs", "beegfs"}


def _local_disk(fstype, mountpoint) -> bool:
    f = (fstype or "").lower()
    # fuseblk is a local disk read through fuse (NTFS, exFAT): kept.
    if f in REMOTE_FSTYPES or f == "fuse" or f.startswith("fuse.") or f in ("iso9660", "udf"):
        return False
    # A drive someone plugged in mounts under /media/<their name>/: theirs,
    # not the machine's, and its path names them.
    return not str(mountpoint or "").startswith("/media/")


async def _local_disks(hostname: str) -> dict:
    """The local filesystems at the machine's latest mount reading of the
    past week (/, /home, a data disk), each once: one device mounted at
    several places (btrfs subvolumes, a bind mount) is one disk, listed at
    its first mount point with the others under ``also``. ``used_percent`` is
    df's Use%: used of what can be used (used + available)."""
    none = {"available": False, "disks": []}
    if not await table_exists("workstation_mount_state"):
        return none
    cols = await table_columns("workstation_mount_state")
    if not {"hostname", "timestamp", "mountpoint", "fstype", "source", "total_bytes",
            "used_bytes", "avail_bytes"} <= cols:
        return none
    from datetime import datetime, timedelta
    week = (datetime.now() - timedelta(days=7)).isoformat(timespec="seconds")
    last = await query_one(
        "SELECT MAX(timestamp) AS t FROM workstation_mount_state "
        "WHERE hostname = ? AND timestamp >= ?", (hostname, week))
    as_of = last["t"] if last else None
    if not as_of:
        return none
    rows = await query(
        "SELECT mountpoint, fstype, source, total_bytes, used_bytes, avail_bytes "
        "FROM workstation_mount_state WHERE hostname = ? AND timestamp = ? "
        "AND total_bytes > 0 ORDER BY LENGTH(mountpoint), mountpoint", (hostname, as_of))
    disks, seen = [], {}
    for r in rows:
        if not _local_disk(r["fstype"], r["mountpoint"]):
            continue
        key = (r["source"], r["total_bytes"])
        if r["source"] and key in seen:
            seen[key]["also"].append(r["mountpoint"])
            continue
        used, avail = r["used_bytes"] or 0, r["avail_bytes"] or 0
        d = {"mount": r["mountpoint"], "also": [], "fstype": r["fstype"],
             "total_bytes": r["total_bytes"], "used_bytes": r["used_bytes"],
             "available_bytes": r["avail_bytes"],
             "used_percent": round(100.0 * used / (used + avail), 1) if used + avail > 0 else None,
             "system_disk": r["mountpoint"] == "/"}
        seen[key] = d
        disks.append(d)
    age = _age_hours(as_of)
    return {"available": bool(disks), "disks": disks, "as_of": as_of, "age_hours": age,
            "stale": bool(age is not None and age > LATE_HOURS)}


# Slurm states of a job that hasn't ended. nomad's node diagnosis (to 1.12.6)
# counts every job that isn't COMPLETED as failed, running ones included: a
# node with three jobs running read "100% of recent jobs failed".
NOT_ENDED = {"RUNNING", "PENDING", "REQUEUED", "SUSPENDED", "CONFIGURING",
             "COMPLETING", "RESIZING", "STAGE_OUT", "SIGNALING"}

# A job still marked running after this long is a row whose end was never
# recorded, not a job on the node now.
RUNNING_AT_MOST_DAYS = 60
# Rows read to find a node's last 20 ended jobs: node_list is Slurm's range
# form ("node[01-04]"), so LIKE only narrows the rows and the node is then
# checked on the expanded list, as nomad's own diagnosis does.
ENDED_ROWS = 500


def _ended(state) -> bool:
    return bool(state) and str(state).split()[0].upper() not in NOT_ENDED


async def _node_now(cluster: str, node_name: str) -> dict | None:
    """The node's latest node_state row: size, allocation, load, GRES."""
    cols = await table_columns("node_state")
    want = [c for c in ("timestamp", "state", "reason", "partitions", "cpus_total", "cpus_alloc",
                        "cpu_alloc_percent", "memory_total_mb", "memory_alloc_mb", "memory_alloc_percent",
                        "memory_free_mb", "cpu_load", "gres", "is_healthy", "source_site") if c in cols]
    if not want or "cluster" not in cols:
        return None
    row = await query_one(
        f"SELECT {', '.join(want)} FROM node_state WHERE cluster = ? AND node_name = ? "
        "ORDER BY timestamp DESC LIMIT 1", (cluster, node_name))
    if row is not None:
        # What its memory holds, from the node itself (fix 116, nomad 1.47.1): programs, and
        # the file cache Slurm's FreeMem counts as used. Recent readings only.
        from datetime import datetime, timedelta
        row = dict(row)
        if await table_exists("node_memory"):
            mcols = await table_columns("node_memory")
            where = " AND source_site IS ?" if "source_site" in mcols else ""
            args = (node_name, (datetime.now() - timedelta(hours=2)).isoformat(timespec="seconds"))
            if where:
                args += (row.get("source_site"),)
            m = await query_one(
                "SELECT used_mb, cache_mb, total_mb, timestamp FROM node_memory WHERE node = ? AND timestamp >= ?"
                f"{where} ORDER BY timestamp DESC LIMIT 1", args)
            if m and m["used_mb"] is not None:
                row["memory_used_mb"] = m["used_mb"]
                row["memory_cache_mb"] = m["cache_mb"]
                row["memory_read_at"] = m["timestamp"]
    return row


def _jobs_here(cluster: str, site: str | None, node_name: str, cols: set) -> tuple[str, list]:
    """WHERE clause for the jobs of this node's site that name the node.

    A synced database's jobs carry the site (source_site) and no cluster
    column: nomad's Slurm collector doesn't write one, which is why nomad's
    own diagnosis, asking jobs by cluster, found none there. A demo database
    has a cluster column and no site; a single site's own database neither."""
    from nomad.hostlist import like_clause
    where, pats = like_clause("node_list", node_name)
    if "source_site" in cols and site:
        return f"source_site = ? AND {where}", [site, *pats]
    if "cluster" in cols:
        return f"cluster = ? AND {where}", [cluster, *pats]
    return where, list(pats)


async def _node_jobs(cluster: str, site: str | None, node_name: str) -> tuple[list, list]:
    """(running, ended) on this node: the jobs Slurm reported running there,
    oldest first, and the last 20 that ended there, newest first. Each with
    when it was sent (1.87.3): squeue shows it to anyone, and it tells a job
    from an older one with the same number."""
    try:
        from nomad.hostlist import expand_hostlist, node_in
    except ImportError:                 # nomad before 1.7.43
        return [], []
    cols = await table_columns("jobs")
    if not {"node_list", "state", "job_id"} <= cols:
        return [], []
    where, params = _jobs_here(cluster, site, node_name, cols)
    label = "source_site" if "source_site" in cols else "cluster" if "cluster" in cols else "NULL"
    have = lambda names: [c for c in names if c in cols]

    running_rows = await query(
        f"SELECT {', '.join(have(('job_id', 'user_name', 'job_name', 'partition', 'req_cpus', 'req_mem_mb', 'req_gpus', 'submit_time', 'start_time', 'req_time_seconds')))}, "
        f"node_list, {label} AS site FROM jobs "
        f"WHERE {where} AND state = 'RUNNING' "
        "AND (start_time IS NULL OR start_time >= strftime('%Y-%m-%dT%H:%M:%S', 'now', 'localtime', ?)) "
        "ORDER BY start_time",
        (*params, f"-{RUNNING_AT_MOST_DAYS} days"))
    running = []
    for r in running_rows:
        if node_in(node_name, r.get("node_list")):
            r["nodes"] = len(expand_hostlist(r.pop("node_list")))
            r["site"] = r.get("site") or site or cluster
            running.append(r)

    ended = []
    if "end_time" in cols:
        ended_rows = await query(
            f"SELECT {', '.join(have(('job_id', 'user_name', 'job_name', 'state', 'exit_code', 'submit_time', 'start_time', 'end_time', 'runtime_seconds', 'failure_reason')))}, "
            f"node_list FROM jobs WHERE {where} AND end_time IS NOT NULL "
            "ORDER BY end_time DESC LIMIT ?", (*params, ENDED_ROWS))
        for r in ended_rows:
            if _ended(r.get("state")) and node_in(node_name, r.pop("node_list", None)):
                ended.append(r)
                if len(ended) >= 20:
                    break
    return running, ended


def _diagnose_node(db_path: str, cluster: str, node_name: str, hours: int,
                   ended: list) -> dict | None:
    """nomad's diagnosis of a node, with its failure summary, causes and
    recommendations worked out (by nomad's own functions) from ``ended``, the
    last jobs that ENDED there, found by site (see _jobs_here)."""
    from nomad.diag import node as nd
    diag = nd.diagnose_node(db_path=db_path, cluster=cluster, node_name=node_name, hours=hours)
    if diag is None:
        return None
    d = diag_to_dict(diag)
    try:
        failures = nd.get_failure_summary(ended)
        state = nd.get_node_state(db_path, cluster, node_name)
        causes = nd.analyze_potential_causes(state, d.get("state_history") or [], ended, failures)
        d.update(recent_jobs=ended[:10], failure_summary=failures, potential_causes=causes,
                 recommendations=nd.generate_recommendations(causes, state, failures),
                 active_users=sorted({j["user_name"] for j in ended[:10] if j.get("user_name")}))
    except Exception as exc:                  # nomad's own answer stands
        log.warning("node diagnosis not recomputed for %s: %s", node_name, exc)
    return d


async def node_answer(node_name: str, cluster: str | None = None, hours: int = 24) -> dict:
    """One node, whole: nomad's diagnosis, the node's size and allocation
    now, and the jobs running on it and lately ended there, with everyone's
    names. For staff as it is; the Nodes page's panel (fix 120) scopes it for
    everyone else (app.api.routes.nodes.for_viewer)."""
    db_path = str(get_db_path())
    # The page asks by node name alone. The old default cluster,
    # "demo-cluster", made every real node "not found"; take the cluster
    # from the node's own most recent state instead.
    if not cluster and "cluster" in await table_columns("node_state"):
        row = await query_one(
            "SELECT cluster FROM node_state WHERE node_name = ? "
            "ORDER BY timestamp DESC LIMIT 1", (node_name,))
        cluster = row["cluster"] if row else None
    if not cluster:
        return {"error": f"Node {node_name} not found", "diag": None}
    # What the page needs beyond nomad's diagnosis: the node's size and
    # allocation now, and the jobs running on it and lately ended there.
    node = await _node_now(cluster, node_name)
    running, ended = await _node_jobs(cluster, (node or {}).get("source_site"), node_name)
    d = await run_in_threadpool(_diagnose_node, db_path, cluster, node_name, hours, ended)
    if d is None:
        return {"error": f"Node {node_name} not found", "diag": None}
    d["node"] = node
    # What each running job uses now, beside what it asked (fix 111): its site's
    # job_live (nomad 1.32), read by sstat there; nothing when the site doesn't send it.
    try:
        from nomad.console.app.api.routes.home import live_of
        for r in running:
            r["running"] = True
        await live_of(str(db_path), running)
    except Exception:                     # what they use is extra: never take the panel down
        log.exception("node %s: job_live not read", node_name)
    d["running_jobs"] = running
    return {"diag": d}


@router.get("/nodes", dependencies=[Depends(require_operator)])
async def node_diagnostics(node_name: str = None, cluster: str = None, hours: int = 24):
    """Node diagnostics using real nomad diag module (staff: everyone's names)."""
    if node_name:
        return await node_answer(node_name, cluster, hours)

    # List every node, from each site's own latest node_state snapshot -- the
    # table the Nodes page reads. The legacy `nodes` table is empty on a synced
    # database and has no cluster column, and a single global MAX(timestamp)
    # kept only the site that reported last.
    if not await table_exists("node_state"):
        return {"nodes": [], "not_monitored": True,
                "reason": "No site is reporting node state, so there are no nodes to diagnose."}
    cols = await table_columns("node_state")

    def col(name, alias=None):
        alias = alias or name
        return f"ns.{name} AS {alias}" if name in cols else f"NULL AS {alias}"

    rows = await query(
        "SELECT " + ", ".join([
            col("node_name", "hostname"), col("cluster"), col("source_site"),
            col("partitions", "partition"), col("state", "status"),
            col("cpus_total", "cpu_count"), "NULL AS gpu_count",
            col("memory_total_mb", "memory_mb"), col("state"), col("cpus_alloc"),
            col("cpu_load"), col("cpu_alloc_percent"), col("memory_alloc_percent"),
            col("is_healthy"),
        ]) + " FROM node_state ns "
        + await latest_snapshot_join("node_state", "ns") +
        "ORDER BY " + ("ns.cluster, " if "cluster" in cols else "") + "ns.node_name"
    )
    return {"nodes": rows}
