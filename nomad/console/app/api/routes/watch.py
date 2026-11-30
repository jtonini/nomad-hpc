"""The policy watch (nomad 1.19+): what the watch found on the clusters'
login and compute nodes -- tunnels, ssh reverse forwards and SOCKS proxies,
VS Code tunnels, miners, relays, services open to the network, a process
that reached root outside the usual path, and AI-agent programs. Read-only,
for operators and administrators (systems staff); it never changes anything.

    GET /api/watch/   the findings of the last `days` days (default 7), most
                      serious first; ?all=true also what is only listed
                      (info: AI agents, GPU use, job bursts, ports on
                      compute nodes); verified forwards always show.
                      No parameter names anyone.

The rows come from nomad's `policy_findings`, which every site syncs to the
hub, so admins see each site's findings together, with NetIDs as elsewhere
in the Console. `policy_watch_hosts` (which host answered each sweep) stays
on each site and isn't here. Nothing is a verdict: an administrator's own
tunnel, a sanctioned service or a research server may be fine; the site's
`ignore_*` settings leave those out. See the cluster's docs/policy_watch.md.
"""
import logging
import sqlite3
from datetime import datetime, timedelta

from fastapi import APIRouter, Query

from nomad.console.app.services.answers import kept
from nomad.console.app.services.database import get_combined_db_path

log = logging.getLogger(__name__)

router = APIRouter()

NOT_YET = {"available": False,
           "findings": [],
           "message": "The policy watch needs nomad 1.19 or later on a site, with "
                      "[collectors.policy_watch] turned on. Nothing has synced to the hub yet."}

ORDER = {"critical": 0, "warning": 1, "info": 2}
LABELS = {"tunnel": "a tunnel program", "ssh_reverse": "an ssh reverse forward (-R)",
          "ssh_socks": "an ssh SOCKS proxy (-D)", "code_tunnel": "a VS Code tunnel",
          "miner": "a miner", "relay": "a relay or proxy",
          "listening": "a program listening on a port open to the network",
          "escalation": "a process that reached root outside the usual path",
          "agent": "an AI agent", "auth_failures": "repeated failed privilege attempts",
          "setuid_new": "a new setuid or setgid file",
          "gpu": "a process using a GPU", "gpu_served": "a GPU served to the network",
          "heavy": "heavy use of a login node", "job_burst": "a burst of job submissions",
          "fail_fast": "jobs failing within seconds, again and again",
          "job_churn": "the same job cancelled and resubmitted over and over"}
REACH = {"inside": "stays inside", "campus": "on campus", "outside": "connects outside"}
# Columns policy_findings has had since 1.19.0, with those later releases added; the query
# asks only for ones the table actually has, so an older hub database still reads.
WANT = ["host", "role", "username", "uid", "kind", "program", "detail", "reach",
        "verified", "note", "first_seen", "last_seen", "sweeps", "severity"]


def _site_column(cols: set) -> str | None:
    for c in ("source_site", "_sync_site"):
        if c in cols:
            return c
    return None


def _read(db, days: int, everything: bool) -> dict:
    try:
        conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    except sqlite3.Error:
        raise FileNotFoundError(db)
    try:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(policy_findings)")}
        if not cols:
            return dict(NOT_YET)
        have = [c for c in WANT if c in cols]
        site = _site_column(cols)
        select = ", ".join(have + ([site] if site else []))
        since = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
        rows = conn.execute(
            f"SELECT {select} FROM policy_findings WHERE last_seen >= ?", (since,)).fetchall()
    finally:
        conn.close()

    # which site's rows are from its latest sweep (within a minute of the newest last_seen it has)
    idx = {c: i for i, c in enumerate(have)}
    si = len(have) if site else None
    latest: dict = {}
    for r in rows:
        s = r[si] if si is not None else None
        latest[s] = max(latest.get(s, ""), str(r[idx["last_seen"]]))

    out = []
    for r in rows:
        sev = r[idx["severity"]] if "severity" in idx else "warning"
        verified = r[idx["verified"]] if "verified" in idx else None
        if not everything and (sev == "info" and not verified):
            continue
        s = r[si] if si is not None else None
        try:
            now = (datetime.fromisoformat(latest[s][:19])
                   - datetime.fromisoformat(str(r[idx["last_seen"]])[:19])) <= timedelta(minutes=1)
        except (ValueError, KeyError):
            now = False
        f = {k: r[idx[k]] for k in idx}
        f["site"] = s
        f["what"] = LABELS.get(f.get("kind"), f.get("kind"))
        f["reach_label"] = REACH.get(f.get("reach") or "", "")
        f["now"] = now
        out.append(f)
    out.sort(key=lambda f: (ORDER.get(f.get("severity"), 3), _neg_time(f.get("last_seen"))))
    counts = {"critical": 0, "warning": 0, "info": 0}
    for f in out:
        counts[f["severity"]] = counts.get(f["severity"], 0) + 1
    return {"available": True, "findings": out, "counts": counts, "days": days}


def _neg_time(ts) -> float:
    try:
        return -datetime.fromisoformat(str(ts)[:19]).timestamp()
    except (ValueError, TypeError):
        return 0.0


@router.get("/")
async def policy_watch(days: int = Query(7, ge=1, le=3650), all: bool = Query(False)):
    db = get_combined_db_path()
    try:
        return await kept(("policy_watch", days, all), lambda: _read(db, days, all), paths=[db])
    except FileNotFoundError:
        return dict(NOT_YET)
    except sqlite3.Error as e:
        log.warning("policy_watch: %s", e)
        return {"available": False, "findings": [],
                "message": "The policy watch findings couldn't be read just now (the database is busy "
                           "or being rebuilt). Try again in a minute."}
