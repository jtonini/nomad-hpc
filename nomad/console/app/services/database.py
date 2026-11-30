"""Database service — connects to the NØMAÐ SQLite database.

Supports switching between local and synced remote cluster databases.
Active cluster is stored in memory and can be changed via the API.
"""

import aiosqlite
import json
from pathlib import Path

from nomad.console.app.core.config import settings

# All paths come from configuration (NOMAD_CONSOLE_* env vars or .env), with
# the previous hard-coded values as defaults. This is what lets the Console run
# on a different host than the sync hub — pointing COMBINED_DB at an NFS path,
# say — instead of requiring symlinks into ~/.nomad to fake it.
_active_db_path = settings.ACTIVE_DB
_active_cluster_id = "local"
_active_cluster_name = "Local"

CLUSTERS_FILE = settings.CLUSTERS_FILE
SYNC_DIR = settings.SYNC_DIR
# Combined cross-site DB (produced by `nomad sync` on the hub).
# Education/person-centric pages read this; operational pages honor the
# per-site dropdown. See architecture note: recommendations are inherently
# cross-site (workstation sessions in one source vs cluster capacity in another).
COMBINED_DB = settings.COMBINED_DB


def get_db_path() -> Path:
    """Return the current active (per-site) database path.

    Used by operational/site-centric pages (Dashboard, Servers, Diagnostics,
    Network, Alerts, etc.) that honor the cluster dropdown.
    """
    return _active_db_path


def get_combined_db_path() -> Path:
    """Return the combined cross-site database path for person-centric pages.

    Education pages (Recommendations, Trajectory, Reports, Explain) and group
    Dynamics need a view spanning all sites — a recommendation may compare a
    user's workstation sessions (one source) against cluster capacity (another).

    Resolution order:
      1. If a synced combined DB exists at ~/.nomad/combined.db, use it.
      2. Otherwise fall back to the active per-site DB. On the local demo this
         is nomad_demo.db, which already carries the combined-shaped data.
    """
    if COMBINED_DB.exists():
        return COMBINED_DB
    return _active_db_path


def get_active_cluster() -> dict:
    """Return info about the currently active cluster."""
    return {
        "id": _active_cluster_id,
        "name": _active_cluster_name,
        "db_path": str(_active_db_path),
    }


def set_active_cluster(cluster_id: str) -> dict:
    """Switch the active cluster database."""
    global _active_db_path, _active_cluster_id, _active_cluster_name

    if cluster_id == "local":
        _active_db_path = settings.ACTIVE_DB
        _active_cluster_id = "local"
        _active_cluster_name = "Local"
        return get_active_cluster()

    # Load cluster config
    if not CLUSTERS_FILE.exists():
        raise ValueError("No clusters configured")

    clusters = json.loads(CLUSTERS_FILE.read_text())
    if cluster_id not in clusters:
        raise ValueError(f"Cluster {cluster_id} not found")

    conf = clusters[cluster_id]

    # Check for synced database
    synced_db = SYNC_DIR / cluster_id / "nomad.db"
    if synced_db.exists():
        _active_db_path = synced_db
    else:
        raise ValueError(f"Database not synced for {conf['name']}. Run sync first.")

    _active_cluster_id = cluster_id
    _active_cluster_name = conf["name"]
    return get_active_cluster()


def list_available_clusters() -> list[dict]:
    """List all clusters available for switching (local + synced remotes)."""
    result = [{
        "id": "local",
        "name": "Local",
        "db_path": str(settings.ACTIVE_DB),
        "synced": True,
        "is_active": _active_cluster_id == "local",
    }]

    if CLUSTERS_FILE.exists():
        try:
            clusters = json.loads(CLUSTERS_FILE.read_text())
            for cid, conf in clusters.items():
                synced_db = SYNC_DIR / cid / "nomad.db"
                result.append({
                    "id": cid,
                    "name": conf["name"],
                    "hostname": conf.get("hostname", ""),
                    "db_path": str(synced_db),
                    "synced": synced_db.exists(),
                    "synced_at": synced_db.stat().st_mtime if synced_db.exists() else None,
                    "is_active": _active_cluster_id == cid,
                })
        except Exception:
            pass

    return result


async def get_db():
    """Get async database connection to active cluster."""
    db = await aiosqlite.connect(str(_active_db_path))
    db.row_factory = aiosqlite.Row
    return db


async def table_columns(table: str) -> set:
    """Column names present in a table; empty set if the table is absent.

    Lets routes adapt to schema differences between the demo DB and the real
    synced combined.db (e.g. jobs.cluster in the demo vs jobs.source_site in
    production).
    """
    try:
        rows = await query(f"PRAGMA table_info({table})")
        return {r["name"] for r in rows}
    except Exception:
        return set()


async def site_column(table: str = "jobs") -> str:
    """The site-identity column present in this DB: 'source_site' (production
    synced DB), 'cluster' (demo), or None if neither exists.
    """
    cols = await table_columns(table)
    if "source_site" in cols:
        return "source_site"
    if "cluster" in cols:
        return "cluster"
    return None


async def table_exists(table: str) -> bool:
    """True if the table exists in the active DB."""
    return len(await table_columns(table)) > 0


# Site columns a table may carry, in preference order. source_site is written
# by `nomad sync` for every merged table; cluster exists on Slurm-derived ones.
_SITE_KEYS = ("source_site", "cluster")


async def site_key(table: str) -> str:
    """The column identifying which site a row came from, or None."""
    cols = await table_columns(table)
    for key in _SITE_KEYS:
        if key in cols:
            return key
    return None


async def latest_snapshot_join(table: str, alias: str) -> str:
    """SQL joining `table` to each site's OWN most recent snapshot.

    A single global MAX(timestamp) returns only whichever site reported most
    recently, so a site a few hours behind disappears from every count — and,
    worse, from the alert engine. Grouping the max by site keeps every site in
    scope, each evaluated against its own latest data.

    Returns a JOIN clause to follow "FROM <table> <alias>". When the table
    carries no site column, falls back to the global max (single-site
    behaviour, which is correct for a table only one site populates).
    """
    key = await site_key(table)
    if key:
        return (
            f"JOIN (SELECT {key} AS _sk, MAX(timestamp) AS _ts "
            f"      FROM {table} GROUP BY {key}) _latest "
            f"  ON {alias}.{key} = _latest._sk "
            f" AND {alias}.timestamp = _latest._ts "
        )
    return (
        f"JOIN (SELECT MAX(timestamp) AS _ts FROM {table}) _latest "
        f"  ON {alias}.timestamp = _latest._ts "
    )


async def query(sql: str, params: tuple = ()) -> list[dict]:
    """Execute a query and return list of dicts."""
    db = await get_db()
    try:
        cursor = await db.execute(sql, params)
        rows = await cursor.fetchall()
        columns = [d[0] for d in cursor.description]
        return [dict(zip(columns, row)) for row in rows]
    finally:
        await db.close()


async def query_db(db_path, sql: str, params: tuple = ()) -> list[dict]:
    """Execute a query against an explicit DB path and return list of dicts.

    Used by education/person-centric routes that read the combined cross-site
    DB (via get_combined_db_path()) rather than the active per-site DB.
    """
    db = await aiosqlite.connect(str(db_path))
    db.row_factory = aiosqlite.Row
    try:
        cursor = await db.execute(sql, params)
        rows = await cursor.fetchall()
        columns = [d[0] for d in cursor.description]
        return [dict(zip(columns, row)) for row in rows]
    finally:
        await db.close()


async def query_one(sql: str, params: tuple = ()) -> dict | None:
    """Execute a query and return a single dict or None."""
    results = await query(sql, params)
    return results[0] if results else None
