"""Cluster management — SSH connections, DB sync, health.

Commands on the clusters are no longer typed here: the Actions page starts
nomad's own catalog of actions, on the hub or through each site's agent.

Everything here either changes how the Console reaches the clusters or runs
something over ssh with the Console's own key, so it is administrators' work.
The one exception is reading which source is active, which the header shows
to everyone; for anyone but an administrator that answer is reduced to a name.

Every value that reaches an ssh or scp command line is checked against a
strict pattern when it is saved AND when it is used. A hostname or username
beginning with '-' would otherwise be read by ssh as an option, and
'-oProxyCommand=...' runs a command on this machine.
"""

import json
import asyncio
import re
import shlex
import uuid
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from nomad.console.app.services.access import require_admin, require_user
from nomad.console.app.models.activity import log_action
from nomad.console.app.services.database import (
    get_active_cluster, set_active_cluster, list_available_clusters,
    CLUSTERS_FILE, SYNC_DIR,
)

router = APIRouter()


# ── What may reach an ssh or scp command line ──
# None of these can begin with '-', and none can contain whitespace or any
# character a shell treats specially.

_HOSTNAME = r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?"
_USERNAME = r"[A-Za-z_][A-Za-z0-9_.-]{0,31}"
_HOST_RE = re.compile(rf"^{_HOSTNAME}$")
_USER_RE = re.compile(rf"^{_USERNAME}$")
_JUMP_HOP_RE = re.compile(rf"^(?:{_USERNAME}@)?{_HOSTNAME}(?::[0-9]{{1,5}})?$")
_DB_PATH_RE = re.compile(r"^(?:~/|/)?[A-Za-z0-9_.][A-Za-z0-9_./-]{0,510}$")


def _problem(field: str, value) -> str | None:
    """Why this value may not reach a command line, or None if it may."""
    if field == "hostname":
        ok = isinstance(value, str) and bool(_HOST_RE.match(value))
    elif field == "username":
        ok = isinstance(value, str) and bool(_USER_RE.match(value))
    elif field == "jump_host":
        ok = value in (None, "") or (
            isinstance(value, str)
            and all(_JUMP_HOP_RE.match(hop) for hop in value.split(",")))
    elif field == "db_path":
        ok = isinstance(value, str) and bool(_DB_PATH_RE.match(value))
    elif field == "port":
        ok = isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 65535
    else:
        return None
    return None if ok else f"invalid {field}: {value!r}"


def _conf_problem(conf: dict) -> str | None:
    for field in ("hostname", "username", "jump_host", "db_path", "port"):
        why = _problem(field, conf.get(field, 22 if field == "port" else None))
        if why:
            return why
    return None


def _checked(conf: dict) -> dict:
    """The stored configuration, or 400 if it could not safely be used.

    Checked again at use because clusters.json may predate these rules or be
    edited by hand.
    """
    why = _conf_problem(conf)
    if why:
        raise HTTPException(
            status_code=400,
            detail=f"Stored cluster configuration is not usable ({why}). Edit the cluster first.")
    return conf


class ClusterConfig(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    hostname: str
    username: str
    port: int = Field(22, ge=1, le=65535)
    jump_host: str | None = None
    db_path: str = "~/nomad.db"
    description: str = Field("", max_length=500)

    @field_validator("hostname", "username", "jump_host", "db_path")
    @classmethod
    def _safe_for_command_line(cls, value, info):
        if info.field_name == "jump_host" and value == "":
            return None
        why = _problem(info.field_name, value)
        if why:
            raise ValueError(why)
        return value


def _load_clusters() -> dict:
    if not CLUSTERS_FILE.exists():
        return {}
    try:
        return json.loads(CLUSTERS_FILE.read_text())
    except Exception:
        return {}


def _save_clusters(clusters: dict):
    CLUSTERS_FILE.parent.mkdir(parents=True, exist_ok=True)
    CLUSTERS_FILE.write_text(json.dumps(clusters, indent=2))
    CLUSTERS_FILE.chmod(0o600)


def _ssh_options(timeout: int, port) -> list:
    # accept-new records a host's key the first time and refuses a changed
    # one afterwards; "no" accepted any key, so an impostor host would have
    # been handed the Console's commands without complaint.
    return ["-o", f"ConnectTimeout={int(timeout)}",
            "-o", "StrictHostKeyChecking=accept-new",
            "-o", "BatchMode=yes"]


def _build_ssh_cmd(conf: dict, remote_cmd: str, timeout: int = 5) -> list:
    _checked(conf)
    cmd = ["ssh", *_ssh_options(timeout, conf.get("port", 22)),
           "-p", str(int(conf.get("port", 22)))]
    if conf.get("jump_host"):
        cmd.extend(["-J", conf["jump_host"]])
    # "--" ends ssh's options: nothing after it can be read as one.
    cmd.extend(["--", f"{conf['username']}@{conf['hostname']}"])
    user_bin = shlex.quote(f"/home/{conf['username']}/.local/bin")
    cmd.append(f'export PATH={user_bin}:/opt/anaconda/bin:"$PATH" && {remote_cmd}')
    return cmd


def _public_view(entry: dict) -> dict:
    """A source as a non-administrator may see it: what it is called, not
    where it lives or how the Console reaches it."""
    hidden = ("path", "host", "user", "db", "jump", "port")
    return {k: v for k, v in entry.items()
            if not any(h in k.lower() for h in hidden)}


async def _audit(caller: dict, action: str, target: str, details: dict | None = None):
    """Record an administrator's action. A failure to record never blocks it."""
    try:
        await log_action(user=caller.get("username"), action=action, target=target,
                         details=json.dumps(details or {}))
    except Exception:
        pass


# ── Routes ──

@router.get("/", dependencies=[Depends(require_admin)])
async def list_clusters():
    clusters = _load_clusters()
    result = []
    for cid, conf in clusters.items():
        synced_db = SYNC_DIR / cid / "nomad.db"
        result.append({
            "id": cid, **conf,
            "synced": synced_db.exists(),
            "synced_at": datetime.fromtimestamp(synced_db.stat().st_mtime).isoformat() if synced_db.exists() else None,
        })
    return {"clusters": result}


@router.post("/")
async def add_cluster(config: ClusterConfig, caller: dict = Depends(require_admin)):
    clusters = _load_clusters()
    cluster_id = str(uuid.uuid4())[:8]
    clusters[cluster_id] = {
        "name": config.name, "hostname": config.hostname, "username": config.username,
        "port": config.port, "jump_host": config.jump_host, "db_path": config.db_path,
        "description": config.description, "added_at": datetime.now().isoformat(),
        "last_tested": None, "last_status": None,
    }
    _save_clusters(clusters)
    await _audit(caller, "cluster_add", config.name, {"id": cluster_id, "hostname": config.hostname})
    return {"id": cluster_id, "status": "added"}


@router.put("/{cluster_id}")
async def update_cluster(cluster_id: str, config: ClusterConfig, caller: dict = Depends(require_admin)):
    clusters = _load_clusters()
    if cluster_id not in clusters:
        raise HTTPException(status_code=404, detail="Cluster not found")
    clusters[cluster_id].update({
        "name": config.name, "hostname": config.hostname, "username": config.username,
        "port": config.port, "jump_host": config.jump_host, "db_path": config.db_path,
        "description": config.description,
    })
    _save_clusters(clusters)
    await _audit(caller, "cluster_update", config.name, {"id": cluster_id, "hostname": config.hostname})
    return {"id": cluster_id, "status": "updated"}


@router.delete("/{cluster_id}")
async def delete_cluster(cluster_id: str, caller: dict = Depends(require_admin)):
    clusters = _load_clusters()
    if cluster_id not in clusters:
        raise HTTPException(status_code=404, detail="Cluster not found")
    name = clusters[cluster_id]["name"]
    del clusters[cluster_id]
    _save_clusters(clusters)
    synced_dir = SYNC_DIR / cluster_id
    if synced_dir.exists():
        import shutil
        shutil.rmtree(synced_dir, ignore_errors=True)
    await _audit(caller, "cluster_delete", name, {"id": cluster_id})
    return {"id": cluster_id, "name": name, "status": "deleted"}


@router.post("/{cluster_id}/test")
async def test_cluster(cluster_id: str, caller: dict = Depends(require_admin)):
    clusters = _load_clusters()
    if cluster_id not in clusters:
        raise HTTPException(status_code=404, detail="Cluster not found")
    conf = clusters[cluster_id]
    ssh_cmd = _build_ssh_cmd(conf, "echo NOMAD_OK && hostname && which nomad 2>/dev/null || echo NO_NOMAD")
    try:
        proc = await asyncio.create_subprocess_exec(*ssh_cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=15)
        output = stdout.decode().strip()
        connected = "NOMAD_OK" in output
        lines = output.split("\n")
        status = "connected" if connected else "failed"
        detail = {
            "connected": connected,
            "remote_hostname": lines[1] if len(lines) > 1 else "unknown",
            "has_nomad": "NO_NOMAD" not in output,
            "nomad_path": lines[2] if "NO_NOMAD" not in output and len(lines) > 2 else None,
            "error": stderr.decode().strip() if not connected else None,
        }
    except asyncio.TimeoutError:
        status = "timeout"
        detail = {"connected": False, "error": "Connection timed out (15s)"}
    except Exception as e:
        status = "error"
        detail = {"connected": False, "error": str(e)}
    clusters[cluster_id]["last_tested"] = datetime.now().isoformat()
    clusters[cluster_id]["last_status"] = status
    _save_clusters(clusters)
    await _audit(caller, "cluster_test", conf.get("name", cluster_id), {"status": status})
    return {"id": cluster_id, "status": status, "detail": detail}


@router.post("/{cluster_id}/sync")
async def sync_cluster_db(cluster_id: str, caller: dict = Depends(require_admin)):
    clusters = _load_clusters()
    if cluster_id not in clusters:
        raise HTTPException(status_code=404, detail="Cluster not found")
    conf = _checked(clusters[cluster_id])
    local_dir = SYNC_DIR / cluster_id
    local_dir.mkdir(parents=True, exist_ok=True)
    local_db = local_dir / "nomad.db"
    scp_cmd = ["scp", *_ssh_options(10, conf.get("port", 22)),
               "-P", str(int(conf.get("port", 22)))]
    if conf.get("jump_host"):
        scp_cmd.extend(["-J", conf["jump_host"]])
    scp_cmd.append("--")
    scp_cmd.append(f"{conf['username']}@{conf['hostname']}:{conf['db_path']}")
    scp_cmd.append(str(local_db))
    try:
        proc = await asyncio.create_subprocess_exec(*scp_cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=60)
        if proc.returncode == 0 and local_db.exists():
            size_mb = local_db.stat().st_size / (1024 * 1024)
            clusters[cluster_id]["last_synced"] = datetime.now().isoformat()
            _save_clusters(clusters)
            await _audit(caller, "cluster_sync", conf.get("name", cluster_id), {"size_mb": round(size_mb, 2)})
            return {"status": "synced", "size_mb": round(size_mb, 2), "path": str(local_db), "synced_at": datetime.now().isoformat()}
        else:
            return {"status": "failed", "error": stderr.decode().strip() or "SCP failed"}
    except asyncio.TimeoutError:
        return {"status": "failed", "error": "Sync timed out (60s)"}
    except Exception as e:
        return {"status": "failed", "error": str(e)}


@router.get("/active")
async def get_active(caller: dict = Depends(require_user)):
    active = get_active_cluster()
    if caller.get("role") == "admin" or not isinstance(active, dict):
        return active
    return _public_view(active)


@router.post("/active/{cluster_id}")
async def switch_active(cluster_id: str, caller: dict = Depends(require_admin)):
    # The active source is held in the server process, not per session:
    # switching it changes what every user of this Console sees.
    try:
        result = set_active_cluster(cluster_id)
        await _audit(caller, "cluster_switch", cluster_id)
        return {"status": "switched", **result}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/available")
async def available_clusters(caller: dict = Depends(require_user)):
    available = list_available_clusters()
    if caller.get("role") == "admin":
        return {"clusters": available}
    return {"clusters": [_public_view(c) if isinstance(c, dict) else c for c in available]}


@router.get("/health", dependencies=[Depends(require_admin)])
async def check_all_health():
    clusters = _load_clusters()
    results = []
    for cid, conf in clusters.items():
        if _conf_problem(conf):
            results.append({"id": cid, "name": conf.get("name"), "status": "invalid-config"})
            continue
        ssh_cmd = _build_ssh_cmd(conf, "echo OK", timeout=3)
        try:
            proc = await asyncio.create_subprocess_exec(*ssh_cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=8)
            ok = "OK" in stdout.decode()
            results.append({"id": cid, "name": conf["name"], "status": "up" if ok else "down"})
        except Exception:
            results.append({"id": cid, "name": conf["name"], "status": "down"})
    return {"clusters": results}


# ── The hub's sites ──
# What the Sites page shows: the sites `nomad sync` pulls (nomad.toml's
# [hub]) and how each one's last sync went (combined.db's sync_sites, which
# sync rewrites every run). Read-only: sites are set in nomad.toml.

@router.get("/sites", dependencies=[Depends(require_admin)])
async def hub_sites():
    from starlette.concurrency import run_in_threadpool

    from nomad.console.app.services.database import get_combined_db_path, query_db
    configured, problem = [], None
    try:
        from nomad.actions.remote import hub_settings
        configured = (await run_in_threadpool(hub_settings))["sites"]
    except Exception as exc:                 # nomad before 1.9, or no [hub]
        problem = f"The hub's site list could not be read ({type(exc).__name__})."
    db = get_combined_db_path()
    synced: dict = {}
    try:
        cols = {r["name"] for r in await query_db(db, "PRAGMA table_info(sync_sites)")} \
            if db and db.exists() else set()
    except Exception:
        cols = set()
    if "name" in cols:
        for r in await query_db(db, "SELECT * FROM sync_sites"):
            synced[r["name"]] = r
    now = datetime.now()

    def age(ts):
        try:
            return round((now - datetime.fromisoformat(str(ts))).total_seconds() / 3600, 1)
        except (TypeError, ValueError):
            return None

    sites = []
    for s in configured:
        row = synced.pop(s["name"], {})
        sites.append({
            "name": s["name"], "host": s["host"], "user": s.get("user") or None,
            "local": bool(s.get("local")),
            "kind": row.get("cluster_type"), "partitions": row.get("partitions"),
            "filesystems": row.get("filesystems"),
            "synced_at": row.get("synced_at"), "last_success": row.get("last_success"),
            "hours_since_success": age(row.get("last_success")),
            "records": row.get("records"), "merged": row.get("merged"), "error": row.get("error"),
            # "cache": the site couldn't be reached and its last copy was used
            "source": row.get("source"),
        })
    # In the last sync but no longer in nomad.toml: shown, so it isn't a mystery.
    for name, row in synced.items():
        sites.append({"name": name, "host": None, "user": None, "local": False, "removed": True,
                      "kind": row.get("cluster_type"), "synced_at": row.get("synced_at"),
                      "last_success": row.get("last_success"),
                      "hours_since_success": age(row.get("last_success")),
                      "records": row.get("records"), "error": row.get("error")})
    return {"sites": sites, "problem": problem, "combined_db": str(db) if db else None}
