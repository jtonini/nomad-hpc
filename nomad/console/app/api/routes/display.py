# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""The corridor display (fix 99): the clusters now, this week, and how jobs
have changed since nomad started showing people their own, for a screen in a
hallway.

    GET /api/display        everything the screen shows, and how it runs
    GET /api/display/more   touched (fix 103): a node's last day (?what=node&site=&i=&n=),
                            or a partition's (?what=partition&site=&name=, or &labs=1)

From nomad.toml on this machine, read on every request (an edit needs no
restart):

    [console.display]
    enabled = true               # the screen's key works (admins preview it either way)
    key_file = "~/.config/nomad/display_key"   # the screen's own sign-in, read only
                                 # (or key = "..."; 32 characters or more)
    scenes = ["intro", "now", "week", "start"]   # intro (1.84.0): What it is, for someone who
                                 # has never used a cluster; "better" (Getting better) only when listed
    examples = ["simulate molecules", "read genomes", "train AI models", "teach programming"]
                                 # What it is: "People here use it to ..." (at most 6, 40 characters each)
    seconds = 20                 # each scene
    touch = true                 # touching a cluster opens it; touching anything pauses
    idle_reset_seconds = 60      # back to the tour when no one has touched it for this long
    pulse_seconds = 60           # how often the screen reads again
    reduced_motion = false       # true: no sliding and no pulsing, whatever the screen's own setting
    sites = ["hpc1", "hpc0", "hpc3", "hpc2"]   # default: each site whose Slurm nodes
                                 # nomad read in the last week, the most cores first
    partitions = { hpc1 = ["basic", "cpunodes", "gpunodes"] }   # the partitions named when
                                 # a cluster is opened (default: see below)
    link = "https://nomad.example.edu"   # Start here's QR code (default: the page's own address)
    contact = "hpc@example.edu"          # default: [support] email
    node_names = false           # true: a node touched is named as Slurm names it (anyone
                                 # signed in to the cluster sees the names); else "node 12 of 30"

Who may read it: the screen, sending the key in the X-Display-Key header (the
page takes it from its address's #key=..., which no server is sent or logs),
while enabled is true; or an administrator signed in, to preview it, enabled
or not. Anyone else is refused.

What it holds is only what any signed-in person already sees on Overview,
Nodes and Systems and busy times, by the same rules: each cluster's nodes and
cores in use (no node's name, and never a node's reason: free text that can
name people), jobs running and waiting (Slurm shows the queue to every user),
and job figures over a window, leaving out a cluster where MIN_PEOPLE or
fewer people ran jobs in it (v1.MIN_PEOPLE, the Overview's rule), so no
person's own jobs are ever the figure. Never a person, a job, a lab or a
course. A cluster opened on the screen names its partitions: those
``partitions`` lists for it, or else those more than MIN_PEOPLE people ran
jobs in this week; the condos' partitions (report.toml) are counted together
as the labs' nodes and never named, and the rest together as other
partitions. A partition's usual wait is given only when it rests on more
than MIN_PEOPLE people.

Touched (fix 103), a node says its last 24 hours by the same rules: its
cores, memory and GPUs, how busy it was (nomad.facts.node as anyone signed in
sees a node, never Slurm's reason, a note or an alert), when it was out of
service, and how many jobs started and ended on it only when more than
MIN_PEOPLE people ran them there (else "a few people's"); never a job's or a
person's name. A partition touched is one the screen names (or the labs'
nodes, together): its cores in use over the day and, resting on more than
MIN_PEOPLE people, how long jobs waited and ran this week. A day of the week
touched: that day's jobs finished, core-hours and GPU-hours, and how much of
it each cluster did, from the week's figures (the clusters left out stay out).

"Getting better" compares the 30 days before [impact] launch with the last
30 days (the Overview's 30-day window), across the screen's clusters, each
leaving out what rests on MIN_PEOPLE people or fewer, and [impact]
exclude_users. Until there are 30 days on each side it is not shown on the
screen; the preview says how many days there are.
"""
from __future__ import annotations

import asyncio
import hmac
import logging
import re
import time
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.security import HTTPAuthorizationCredentials
from starlette.concurrency import run_in_threadpool

from nomad.console.app.api.routes import v1
from nomad.console.app.services.access import _security, require_user

router = APIRouter()
log = logging.getLogger("nomad.console.display")

API = "nomad.display/1"
SCENES = ("intro", "now", "week", "better", "start")
# Getting better is for the Console's staff more than for a hallway (1.84.0): shown only when listed.
DEFAULT_SCENES = ("intro", "now", "week", "start")
EXAMPLES = ["simulate molecules", "read genomes", "train AI models", "teach programming"]
# "Who computes here" (the departments' shares) waits for a decision on
# whether every signed-in person may see them: the screen shows nothing they can't.
LATER = {"who": "Who computes here waits for a decision on department shares: "
                "they are staff-only in the Console today."}
DEFAULTS = {"enabled": False, "scenes": list(DEFAULT_SCENES), "seconds": 20, "touch": True,
            "idle_reset_seconds": 60, "pulse_seconds": 60, "reduced_motion": False,
            "sites": [], "partitions": {}, "link": "", "contact": "", "node_names": False,
            "examples": list(EXAMPLES)}
LIMITS = {"seconds": (8, 120), "idle_reset_seconds": (15, 600), "pulse_seconds": (30, 600)}
MIN_KEY = 32
MIN_PEOPLE = v1.MIN_PEOPLE
LATELY_DAYS = 7            # Slurm nodes read this lately: a cluster the screen shows by default
WEEK_DAYS = 7
BETTER_DAYS = 30
CACHE = {"now": 50, "week": 600, "better": 1800}     # seconds each part is kept
MORE_HOURS = 24            # a node or a partition touched: its last day
MORE_SECONDS = 60          # each touched answer is kept this long
MORE_KEPT = 64             # and at most this many
RUNNING = ("RUNNING", "COMPLETING", "CONFIGURING")
# Out of service, as Systems and busy times counts it (nomad.facts.busy): down,
# not responding (Slurm's "*"), failing, in maintenance, or drained with
# nothing running. A draining node still running jobs is computing.
_OUT_SQL = ("(state IS NULL OR state LIKE '%*%' OR UPPER(state) LIKE '%DOWN%' "
            "OR UPPER(state) LIKE '%FAIL%' OR UPPER(state) LIKE '%MAINT%' "
            "OR UPPER(state) LIKE '%NOT_RESPONDING%' OR UPPER(state) LIKE '%NO_RESPOND%' "
            "OR (UPPER(state) LIKE '%DRAIN%' AND COALESCE(cpus_alloc, 0) = 0))")
_OUT_WORDS = ("DOWN", "FAIL", "MAINT", "NOT_RESPONDING", "NO_RESPOND")

_KEPT: dict = {}
_LOCKS: dict = {}
_MORE: dict = {}


# ── Settings ──

def _section(config: dict) -> dict:
    console = config.get("console") if isinstance(config.get("console"), dict) else {}
    section = console.get("display")
    return section if isinstance(section, dict) else {}


def _text(value, limit: int = 200) -> str:
    if not isinstance(value, str):
        return ""
    value = " ".join(value.split())
    return "".join(c for c in value if c.isprintable())[:limit]


def settings_of(config: dict) -> tuple[dict, list, str]:
    """(settings, notes, key): [console.display] as nomad.toml has it, what
    in it was set aside and why (for the admin's preview), and the screen's
    key ("" when there is none that would do)."""
    section = _section(config)
    notes: list[str] = []
    out = {k: (list(v) if isinstance(v, list) else dict(v) if isinstance(v, dict) else v)
           for k, v in DEFAULTS.items()}
    for key in ("enabled", "touch", "reduced_motion", "node_names"):
        if key in section:
            if isinstance(section[key], bool):
                out[key] = section[key]
            else:
                notes.append(f"{key} should be true or false; {str(out[key]).lower()} is used")
    for key, (low, high) in LIMITS.items():
        if key in section:
            v = section[key]
            if isinstance(v, bool) or not isinstance(v, int):
                notes.append(f"{key} should be a number of seconds; {out[key]} is used")
            else:
                out[key] = max(low, min(high, v))
                if out[key] != v:
                    notes.append(f"{key} = {v} is outside {low} to {high}; {out[key]} is used")
    if "scenes" in section:
        raw = section["scenes"]
        if not isinstance(raw, list):
            notes.append("scenes should be a list, such as [\"intro\", \"now\", \"week\", \"start\"]; "
                         "the usual ones are shown")
        else:
            chosen = []
            for s in raw:
                name = str(s).strip().lower()
                if name in SCENES and name not in chosen:
                    chosen.append(name)
                elif name in LATER:
                    notes.append(LATER[name])
                elif name not in SCENES:
                    notes.append(f"scenes: {_text(str(s), 40)!r} is not a scene; the scenes are "
                                 f"{', '.join(SCENES)}")
            if chosen:
                out["scenes"] = chosen
            else:
                notes.append("scenes names none of the scenes; the usual ones are shown")
    if "examples" in section:
        raw = section["examples"]
        if isinstance(raw, list) and all(isinstance(x, str) for x in raw):
            kept = [t for t in (_text(x, 40) for x in raw) if t][:6]
            if kept:
                out["examples"] = kept
            if len(kept) < len([x for x in raw if x.strip()]):
                notes.append("examples: at most 6, each 40 characters or fewer; the rest are left out")
        else:
            notes.append("examples should be a list of a few words each, such as [\"read genomes\", "
                         "\"train AI models\"]; the usual ones are shown")
    if "sites" in section:
        raw = section["sites"]
        if isinstance(raw, list) and all(isinstance(s, str) for s in raw):
            out["sites"] = [s.strip() for s in raw if s.strip()]
        else:
            notes.append("sites should be a list of site names; the clusters nomad read lately are shown")
    if "partitions" in section:
        raw = section["partitions"]
        if isinstance(raw, dict) and all(isinstance(v, list) for v in raw.values()):
            out["partitions"] = {str(k): [str(p).strip() for p in v if str(p).strip()]
                                 for k, v in raw.items()}
        else:
            notes.append("partitions should name each cluster's partitions, such as "
                         "{ hpc1 = [\"basic\", \"cpunodes\"] }; the partitions many people use are named")
    link = _text(section.get("link"))
    if link and not link.lower().startswith(("https://", "http://")):
        notes.append("link should start with https://; the page's own address is used")
        link = ""
    out["link"] = link
    contact = _text(section.get("contact"), 120)
    if not contact:
        try:
            from nomad.config import support_settings
            contact = _text(support_settings(config).get("email") or "", 120)
        except Exception:
            contact = ""
    out["contact"] = contact
    from nomad.config import read_secret
    key = read_secret(section, "key").strip()
    if key and len(key) < MIN_KEY:
        notes.append(f"the key is shorter than {MIN_KEY} characters: the screen is refused until "
                     "it is longer (display_settings.py makes one)")
        key = ""
    if section.get("key_file") and not key and not any("shorter" in n for n in notes):
        notes.append("key_file can't be read by the Console (it runs as the nomad account), or is empty")
    if out["enabled"] and not key:
        notes.append("enabled is true but there is no key: only administrators can open the page")
    known = set(DEFAULTS) | {"key", "key_file"}
    for k in section:
        if k not in known:
            notes.append(f"{_text(str(k), 40)} is not a setting of [console.display]")
    return out, notes, key


def _branding() -> dict:
    """The institution's name, first unit line and whether it has a logo
    ([console.branding]; the logo itself from /api/branding/logo, as on the
    sign-in page)."""
    try:
        from nomad.console.app.api.routes.branding import read_logo, settings as branding
        b = branding()
        return {"institution": b.get("institution") or "", "unit": (b.get("units") or [""])[0],
                "logo": bool(b.get("logo")) and read_logo(b["logo"]) is not None,
                "logo_dark": bool(b.get("logo_dark")) and read_logo(b["logo_dark"]) is not None}
    except Exception:
        return {"institution": "", "unit": "", "logo": False, "logo_dark": False}


# ── Who is asking ──

async def viewer(x_display_key: str | None = Header(None),
                 credentials: HTTPAuthorizationCredentials = Depends(_security)) -> dict:
    """The screen (its key, while enabled) or an administrator; else refused."""
    if x_display_key is not None:
        s, _, key = settings_of(v1._config())
        if s["enabled"] and key and hmac.compare_digest(x_display_key.encode(), key.encode()):
            return {"screen": True}
        raise HTTPException(status_code=401, detail="This screen's key is not the display's key, "
                                                    "or the display is off.")
    caller = await require_user(credentials)
    if caller.get("role") != "admin" or caller.get("view_as_by"):
        raise HTTPException(status_code=403, detail="Administrator access required")
    return {"screen": False, "admin": caller}


# ── The figures ──

def _sites_module():
    # nomad.facts.sites, the module: nomad.facts names its function sites() the same.
    import importlib
    return importlib.import_module("nomad.facts.sites")


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _is_out(state, alloc) -> bool:
    s = str(state or "").upper()
    if not s or "*" in s or any(w in s for w in _OUT_WORDS):
        return True
    return "DRAIN" in s and not (alloc or 0)


def _level(alloc, total) -> int:
    if not total or not alloc:
        return 0
    share = alloc / total
    return 1 if share <= 0.25 else 2 if share <= 0.5 else 3 if share <= 0.75 else 4


def _natural(name: str):
    import re
    return [int(p) if p.isdigit() else p for p in re.split(r"(\d+)", str(name or ""))]


def _site_col(cols: set) -> str | None:
    return "source_site" if "source_site" in cols else "cluster" if "cluster" in cols else None


def _newest(conn, cols: set, site) -> str | None:
    """The time of the site's newest node reading. On a hub, through its
    (_sync_site, _src_rowid) index: the site's last row, at once (as Submit
    finds the clusters, fix 98); else the newest timestamp."""
    from nomad.facts._common import fetch
    if site is not None and {"_sync_site", "_src_rowid"} <= cols:
        # the newest of its last rows: a reading's nodes are written together, in order
        got = fetch(conn, "SELECT MAX(t) AS t FROM (SELECT timestamp AS t FROM node_state "
                          "WHERE _sync_site = ? ORDER BY _src_rowid DESC LIMIT 500)", [site])
        if got and got[0]["t"]:
            return got[0]["t"]
    sc = _site_col(cols)
    where, args = (f" WHERE {sc} = ?", [site]) if sc and site is not None else ("", [])
    got = fetch(conn, f"SELECT MAX(timestamp) AS t FROM node_state{where}", args)
    return got[0]["t"] if got else None


def _latest_nodes(conn, cols: set, site) -> list:
    """The site's nodes in its newest reading (one collection writes them all at once)."""
    from nomad.facts._common import fetch
    t = _newest(conn, cols, site)
    if t is None:
        return []
    sc = _site_col(cols)

    def col(c):
        return c if c in cols else f"NULL AS {c}"
    where, args = (f" AND {sc} = ?", [site]) if sc and site is not None else ("", [])
    return fetch(conn,
                 f"SELECT node_name, state, timestamp, {col('cpus_total')}, {col('cpus_alloc')}, "
                 f"{col('gres')}, {col('partitions')}, {col('memory_total_mb')} FROM node_state "
                 f"WHERE timestamp = ?{where}",
                 [t] + args)


def _which_sites(conn, s: dict, now: datetime) -> list:
    """The sites the screen shows: settings' sites, else each site whose Slurm
    nodes nomad read in the last LATELY_DAYS, the most cores first."""
    sf = _sites_module()
    from nomad.facts._common import columns, parse_time
    cols = columns(conn, "node_state")
    if not {"node_name", "timestamp"} <= cols:
        return []
    # One site's own database (a demo's, say: its readings name a cluster,
    # not a site) is that one site (fix 146: it showed "No cluster has
    # reported this week").
    names = [n for n in sf.site_names(conn) if n is not None] or (
        [None] if "source_site" not in cols else [])
    if s["sites"]:
        return [n for n in s["sites"] if n in names or not _site_col(cols)]
    since = now - timedelta(days=LATELY_DAYS)
    found = []
    for name in names:
        t = parse_time(_newest(conn, cols, name))
        if t is not None and t >= since:
            rows = _latest_nodes(conn, cols, name)
            found.append((-sum(_num(r["cpus_total"]) or 0 for r in rows), str(name), name))
    return [n for _, _, n in sorted(found)]


def _condos(sites: list) -> dict:
    """{site: {partition: condo name}} from report.toml's condos."""
    try:
        from nomad.console.app.services.condos import load_settings
        settings, _ = load_settings()
    except Exception:
        return {}
    out: dict = {}
    for site in sites:
        try:
            condos = settings.cluster(site).condos
        except Exception:
            continue
        for c in condos.values():
            out.setdefault(site, {})[c.part] = c.name
    return out


def _parts_of(value) -> list:
    return [p.strip().rstrip("*") for p in str(value or "").split(",") if p.strip().rstrip("*")]


def now_part(conn, s: dict, config: dict, now: datetime) -> dict:
    """Each cluster now: its nodes (busy, idle, out of service), cores and
    GPUs in use, jobs running and waiting, and its partitions."""
    from nomad.config.access import access_from
    from nomad.facts import jobs as jobfacts
    sf = _sites_module()
    from nomad.facts._common import STALE_AFTER_HOURS, age_minutes, columns, fetch, iso
    sites = _which_sites(conn, s, now)
    cols = columns(conn, "node_state")
    jcols = columns(conn, "jobs")
    jsc = _site_col(jcols)
    note_of = access_from(config, log=False).note_of
    active = jobfacts.active(conn) if sites else {}
    gpus_running, pending = {}, {}
    if sites and jsc and "state" in jcols:
        if "req_gpus" in jcols:
            for r in fetch(conn, f"SELECT {jsc} AS site, SUM(CASE WHEN typeof(req_gpus) IN "
                                 f"('integer', 'real') THEN req_gpus END) AS g FROM jobs "
                                 f"WHERE state IN ({','.join('?' * len(RUNNING))}) GROUP BY 1", RUNNING):
                gpus_running[r["site"]] = int(_num(r["g"]) or 0)
        if "partition" in jcols:
            for r in fetch(conn, f"SELECT {jsc} AS site, partition, COUNT(*) AS n FROM jobs "
                                 "WHERE state = 'PENDING' GROUP BY 1, 2"):
                for p in _parts_of(r["partition"]) or [""]:
                    key = (r["site"], p)
                    pending[key] = pending.get(key, 0) + r["n"]
    condos = _condos(sites)
    out, newest = [], None
    for name in sites:
        rows = _latest_nodes(conn, cols, name) if cols else []
        if not rows:
            continue
        rows.sort(key=lambda r: _natural(r["node_name"]))
        as_of = str(rows[0]["timestamp"])
        age = age_minutes(as_of, now)
        stale = age is None or age > STALE_AFTER_HOURS * 60
        if not stale and (newest is None or as_of > newest):
            newest = as_of
        levels, cores, in_use, gpus = [], 0, 0, 0
        node_gpus = []                    # each node's GPUs: [model, how many], or None (fix 105)
        smi = _smi_models(conn, name, now)
        counts = {"busy": 0, "idle": 0, "out": 0}
        by_part: dict = {}
        kinds: dict = {}                  # (cores, memory GB, GPUs, model) -> [nodes, busy, out] (1.84.0)
        for r in rows:
            total, alloc = _num(r["cpus_total"]) or 0, _num(r["cpus_alloc"]) or 0
            g = sf._gpu_count(r["gres"])
            mem = _num(r.get("memory_total_mb")) or 0
            kind = (int(total), int(round(mem / 1024 / 8) * 8) if mem else 0, g,
                    (smi.get(r["node_name"]) or _gpu_model(r["gres"]) or "") if g else "")
            k = kinds.setdefault(kind, [0, 0, 0])
            k[0] += 1
            if _is_out(r["state"], alloc):
                k[2] += 1
            elif _level(alloc, total):
                k[1] += 1
            gpus += g
            node_gpus.append([smi.get(r["node_name"]) or _gpu_model(r["gres"]), g] if g else None)
            out_ = _is_out(r["state"], alloc)
            if out_:
                levels.append("out")
                counts["out"] += 1
            else:
                lv = _level(alloc, total)
                levels.append(lv)
                counts["busy" if lv else "idle"] += 1
                cores += total
                in_use += min(alloc, total)
            for p in _parts_of(r["partitions"]):
                e = by_part.setdefault(p, {"cores": 0, "in_use": 0, "nodes": 0})
                e["nodes"] += 1
                if not out_:
                    e["cores"] += total
                    e["in_use"] += min(alloc, total)
        q = active.get(name, {"running": 0, "pending": 0})
        gpus_on = gpus_running.get(name, 0)
        waiting = {p: pending.get((name, p), 0) for p in by_part}
        if name is None:
            # one site's own database: its jobs, whatever cluster they name (fix 146)
            q = {k: sum((v or {}).get(k, 0) for v in active.values()) for k in ("running", "pending")}
            gpus_on = sum(gpus_running.values())
            waiting = {p: sum(n for (_, part), n in pending.items() if part == p) for p in by_part}
        entry = {
            "name": name if name is not None else "this cluster",
            "note": _text(note_of(name) or "", 80) if name is not None else "",
            "as_of": as_of, "age_minutes": age, "stale": stale,
            "nodes": {"total": len(rows), **counts, "levels": levels, "gpus": node_gpus,
                      # What its nodes are (1.84.0, What a cluster is made of): each kind and how many.
                      # (1.84.1: how many of them run jobs now, and how many are out of service)
                      "kinds": [{"nodes": n, "busy": b, "out": o, "cores": c, "memory_gb": m, "gpus": g,
                                 "gpu_model": gm}
                                for (c, m, g, gm), (n, b, o) in sorted(kinds.items(),
                                                                      key=lambda x: (-x[1][0], x[0][:3]))]},
            "cores": {"in_service": cores, "in_use": in_use},
            "gpus": {"count": gpus, "in_use": min(gpus_on, gpus)},
            "queue": {"running": q.get("running", 0), "pending": q.get("pending", 0)},
            "_parts": {p: {**e, "waiting": waiting.get(p, 0)} for p, e in by_part.items()},
            "_condos": condos.get(name, {}),
        }
        if gpus and not stale:
            g = sf.gpu_use(conn, name, now)
            if g:
                entry["gpus"]["busy_pct"] = g["busy_pct"]
        out.append(entry)
    live = [e for e in out if not e["stale"]]
    return {
        "as_of": newest,
        "read_at": iso(now),
        "sites": out,
        "totals": {
            "clusters": len(live),
            "cores": sum(e["cores"]["in_service"] for e in live),
            "in_use": sum(e["cores"]["in_use"] for e in live),
            "running": sum(e["queue"]["running"] for e in live),
            "pending": sum(e["queue"]["pending"] for e in live),
            "gpus": sum(e["gpus"]["count"] for e in live),
            "gpus_in_use": sum(e["gpus"]["in_use"] for e in live),
        },
    }


def _window_stats(conn, sites: list, since: str, until: str, now: datetime,
                  exclude=frozenset()) -> dict:
    """The jobs that ended in [since, until] at ``sites``, as Overview sums them:
    each site's figures only where more than MIN_PEOPLE people ran them."""
    from nomad.edu.progress import memory_ceilings
    from nomad.facts import jobs as jobfacts
    rows = jobfacts.finished_rows(conn, since, until) or []
    want = set(sites)
    # One site's own database (a demo's): its jobs name a cluster, and the site is None (1.84.0:
    # This week was empty there, as Now was before fix 146).
    own = want == {None}
    by_site: dict = {}
    for r in rows:
        if (own or r.get("site") in want) and r.get("user_name") not in exclude:
            by_site.setdefault(None if own else r["site"], []).append(r)
    kept, left_out = [], []
    for site in sites:
        people = {r.get("user_name") for r in by_site.get(site, ()) if r.get("user_name")}
        if len(people) > MIN_PEOPLE:
            kept += by_site[site]
        elif people:
            left_out.append(site)
    stats = jobfacts.summarize(kept, memory_ceilings(conn, now)) if kept else None
    return {"stats": stats, "rows": kept, "left_out": left_out,
            "sites": len({r.get("site") for r in kept})}


def _hourly(conn, sites: list, now: datetime) -> list:
    """Cores running jobs, hour by hour, over the last WEEK_DAYS: each site's
    readings in the hour averaged, the sites added up. One pass over the
    week's readings, by time."""
    from nomad.facts._common import columns, fetch, iso, parse_time
    cols = columns(conn, "node_state")
    if not {"timestamp", "cpus_total", "cpus_alloc", "state"} <= cols:
        return []
    sc = _site_col(cols)
    start = (now - timedelta(hours=WEEK_DAYS * 24 - 1)).replace(minute=0, second=0, microsecond=0)
    hours = [start + timedelta(hours=i) for i in range(WEEK_DAYS * 24)]
    want = set(sites)
    rows = fetch(conn, f"""
        SELECT site, t, SUM(CASE WHEN out = 0 THEN alloc END) AS alloc
        FROM (SELECT {sc or 'NULL'} AS site, timestamp AS t,
                     CASE WHEN {_OUT_SQL} THEN 1 ELSE 0 END AS out,
                     CASE WHEN typeof(cpus_alloc) IN ('integer', 'real') THEN cpus_alloc END AS alloc
              FROM node_state WHERE timestamp >= ? LIMIT -1)
        GROUP BY 1, 2""", [iso(start)])
    per: dict = {}
    for r in rows:
        if sc and want != {None} and r["site"] not in want:
            continue
        t = parse_time(r["t"])
        if t is None or t < start:
            continue
        i = int((t - start).total_seconds() // 3600)
        if 0 <= i < len(hours):
            per.setdefault((r["site"], i), []).append(_num(r["alloc"]) or 0)
    total = [None] * len(hours)
    for (_, i), values in per.items():
        total[i] = (total[i] or 0) + sum(values) / len(values)
    return [{"hour": h.strftime("%Y-%m-%dT%H:00"), "cores": None if v is None else round(v)}
            for h, v in zip(hours, total)]


def _partitions_week(conn, sites: list, since: str, until: str) -> dict:
    """{(site, partition): {"people": n, "waits": [minutes]}} for the jobs
    that ended in the window."""
    from nomad.db.jobkeys import queue_wait_sql
    from nomad.facts._common import columns, fetch
    jcols = columns(conn, "jobs")
    sc = _site_col(jcols)
    if not sc or not {"partition", "end_time", "user_name"} <= jcols:
        return {}
    wait = queue_wait_sql(jcols) if "wait_time_seconds" in jcols else "NULL"
    ran = "runtime_seconds" if "runtime_seconds" in jcols else "NULL"
    out: dict = {}
    own = set(sites) == {None}            # one site's own database: every job, under site None
    marks = ",".join("?" * len(sites))
    which = "" if own else f" AND {sc} IN ({marks})"
    for r in fetch(conn, f"SELECT {sc} AS site, partition, user_name, {wait} AS w, {ran} AS ran FROM jobs "
                         f"WHERE end_time >= ? AND end_time <= ?{which}",
                   [since, until] + ([] if own else list(sites))):
        for p in _parts_of(r["partition"])[:1]:
            e = out.setdefault((None if own else r["site"], p), {"people": set(), "waits": [], "runs": [], "jobs": 0})
            e["jobs"] += 1
            if r["user_name"]:
                e["people"].add(r["user_name"])
            w = _num(r["w"])
            if w is not None and w >= 0:
                e["waits"].append(w / 60)
            x = _num(r["ran"])
            if x is not None and x >= 0:
                e["runs"].append(x / 60)
    return out


def _days(rows: list, now: datetime) -> list:
    """Each day of the week (touched on the screen): the jobs that ended
    that day at the clusters the week's figures keep, with the core-hours and
    GPU-hours they asked for, and each cluster's share of the core-hours."""
    out = []
    first = (now - timedelta(days=WEEK_DAYS - 1)).date()
    by_day: dict = {}
    for r in rows:
        by_day.setdefault(str(r.get("end_time") or "")[:10], []).append(r)
    for k in range(WEEK_DAYS):
        d = (first + timedelta(days=k)).isoformat()
        day = by_day.get(d, [])
        core = gpu = 0.0
        sites: dict = {}
        for r in day:
            hours = (_num(r.get("runtime")) or 0) / 3600
            c = (_num(r.get("req_cpus")) or 0) * hours
            core += c
            gpu += (_num(r.get("req_gpus")) or 0) * hours
            sites[r.get("site")] = sites.get(r.get("site"), 0) + c
        share = [{"name": s, "pct": round(100 * v / core)} for s, v in
                 sorted(sites.items(), key=lambda x: -x[1]) if core and s] if core else []
        out.append({"date": d, "finished": len(day), "core_hours": round(core), "gpu_hours": round(gpu),
                    "clusters": share})
    return out


def week_part(conn, s: dict, now: datetime) -> dict:
    from nomad.facts._common import iso, window
    sites = _which_sites(conn, s, now)
    since, until, win = window(WEEK_DAYS, now)
    w = _window_stats(conn, sites, since, until, now)
    st = w["stats"] or {}
    hours = _hourly(conn, sites, now)
    seen = [h for h in hours if h["cores"] is not None]
    parts = _partitions_week(conn, sites, since, until)
    # A typical job of the week (1.84.0, What a cluster is made of: a job): its cores and how long it
    # ran, the medians of the jobs the week's figures keep (more than MIN_PEOPLE people's at each site).
    import statistics
    cores = [_num(r.get("req_cpus")) for r in w["rows"] if _num(r.get("req_cpus"))]
    ran = [_num(r.get("runtime")) / 60 for r in w["rows"] if _num(r.get("runtime"))]
    typical = {"cores": statistics.median(cores) if cores else None,
               "minutes": round(statistics.median(ran), 1) if ran else None}
    return {
        "window": {"since": since, "until": iso(now), "days": WEEK_DAYS},
        "days": _days(w["rows"], now),
        "finished": st.get("finished"),
        "core_hours": (st.get("core_hours") or {}).get("requested"),
        "gpu_hours": (st.get("gpus") or {}).get("gpu_hours_requested"),
        "cores_used_pct": (st.get("core_hours") or {}).get("used_pct"),
        "wait_median_minutes": (st.get("wait_minutes") or {}).get("median"),
        "clusters": w["sites"],
        "left_out": len(w["left_out"]),
        "hours": hours,
        "typical": typical,
        "busiest": max(seen, key=lambda h: h["cores"]) if seen else None,
        "quietest": min(seen, key=lambda h: h["cores"]) if seen else None,
        # kept here only, to count people and work out waits: never sent
        "_parts": parts,
    }


def better_part(conn, s: dict, config: dict, now: datetime) -> dict:
    from nomad.facts._common import iso
    from nomad.impact import impact_from
    imp = impact_from(config)
    need = BETTER_DAYS
    if not imp.set:
        return {"ready": False, "need_days": need, "days": 0,
                "why": "[impact] launch is not set in nomad.toml: the day people started getting "
                       "nomad's feedback. Until then the screen leaves this scene out."}
    launch = datetime.combine(imp.launch, datetime.min.time())
    days = max(0, (now - launch).days)
    base = {"launch": imp.launch.isoformat(), "need_days": need, "days": min(days, need)}
    if days < need:
        return {**base, "ready": False,
                "why": (f"{days} of the {need} days after launch so far" if now >= launch
                        else f"launch is {imp.launch.isoformat()}, still to come")
                + ": until there are 30, the screen leaves this scene out."}
    sites = _which_sites(conn, s, now)
    exclude = frozenset(imp.exclude_users)
    before = _window_stats(conn, sites, iso(launch - timedelta(days=need)), iso(launch), now, exclude)
    after = _window_stats(conn, sites, iso(now - timedelta(days=need)), iso(now + timedelta(days=1)),
                          now, exclude)

    def figures(w):
        st = w["stats"] or {}
        return {"cores_used_pct": (st.get("core_hours") or {}).get("used_pct"),
                "memory_used_pct": (st.get("memory") or {}).get("used_pct"),
                "failed_pct": st.get("failed_pct"), "clusters": w["sites"],
                "finished": st.get("finished")}
    b, a = figures(before), figures(after)
    pairs = [k for k in ("cores_used_pct", "memory_used_pct", "failed_pct")
             if b[k] is not None and a[k] is not None]
    if not pairs:
        return {**base, "ready": False,
                "why": "there aren't enough people's jobs measured on both sides to compare"}
    better = sum(1 for k in pairs if (a[k] < b[k] if k == "failed_pct" else a[k] > b[k]))
    return {**base, "ready": True, "before": b, "after": a, "compared": pairs,
            "improved": better}


# ── Touched (fix 103) ──

class Changed(LookupError):
    """The screen's nodes aren't the ones it was shown: it should read again."""


_CONDITION = {"down": "down", "drained": "out of service", "draining": "taking no new jobs"}


def _gres_word(w: str) -> str:
    m = re.fullmatch(r"(rtx|gtx|titan)(\d+)(ti|super)?", w, re.I)
    if m:                                 # "rtx2080ti" -> "RTX 2080 Ti"
        head = "Titan" if m.group(1).lower() == "titan" else m.group(1).upper()
        return " ".join(x for x in (head, m.group(2), (m.group(3) or "").capitalize()) if x)
    return w.capitalize() if w.isalpha() and len(w) > 3 else w.upper()


def _gpu_model(gres) -> str | None:
    """The GPUs' model as Slurm's gres names it, as a person would write it:
    "gpu:a100:4" -> "A100", "gpu:tesla_a100:2" -> "Tesla A100",
    "gpu:rtx_a6000:4" -> "RTX A6000", "gpu:rtx2080ti:4" -> "RTX 2080 Ti";
    None when the gres names no model ("gpu:8")."""
    m = re.search(r"gpu:([A-Za-z][A-Za-z0-9_.-]*):\d", str(gres or ""))
    if not m:
        return None
    words = [w for w in re.split(r"[_.\-\s]+", m.group(1)) if w]
    return " ".join(_gres_word(w) for w in words)[:24] or None


_SMI_DROP = {"nvidia", "geforce", "tesla"}
_SMI_FORM = re.compile(r"(sxm\d*|pcie|hbm\d*e?|nvl|nvlink)", re.I)


def smi_model(name) -> str | None:
    """A GPU's name as nvidia-smi gives it, shortened to its model and memory:
    "NVIDIA A100-SXM4-80GB" -> "A100 80GB", "NVIDIA GeForce RTX 2080 Ti" ->
    "RTX 2080 Ti", "Tesla V100-PCIE-32GB" -> "V100 32GB"."""
    words = [w for w in re.split(r"[\s_-]+", str(name or "")) if w]
    keep = [w for w in words if w.lower() not in _SMI_DROP and not _SMI_FORM.fullmatch(w)]
    return " ".join(keep)[:24] or None


def _smi_models(conn, site, now: datetime) -> dict:
    """{node: its GPUs' model}, as the GPU collector read them over the last
    day (gpu_stats.gpu_name, the name most read on each node): where Slurm's
    gres names no model, this does (fix 105)."""
    from nomad.facts._common import columns, fetch, iso
    cols = columns(conn, "gpu_stats")
    if not {"node_name", "gpu_name", "timestamp"} <= cols:
        return {}
    sc = _site_col(cols)
    where, args = "timestamp >= ?", [iso(now - timedelta(days=1))]
    if sc:
        where += f" AND {sc} = ?"
        args.append(site)
    seen: dict = {}
    for r in fetch(conn, f"SELECT node_name, gpu_name, COUNT(*) AS n FROM gpu_stats WHERE {where} "
                         "AND gpu_name IS NOT NULL GROUP BY 1, 2", args):
        best = seen.get(r["node_name"])
        if best is None or r["n"] > best[1]:
            seen[r["node_name"]] = (r["gpu_name"], r["n"])
    return {node: m for node, (g, _) in seen.items() if (m := smi_model(g))}


def _node_people(conn, site, name: str, since: datetime, until: datetime) -> int:
    """How many people's jobs ran on the node in the window."""
    from nomad.facts._common import columns, fetch, iso
    from nomad.hostlist import expand_hostlist
    jcols = columns(conn, "jobs")
    if not {"node_list", "start_time", "user_name"} <= jcols:
        return 0
    sc = _site_col(jcols)
    people = set()
    for r in fetch(conn, "SELECT user_name, node_list FROM jobs WHERE start_time >= ? AND start_time <= ? "
                         "AND (end_time IS NULL OR end_time >= ?)" + (f" AND {sc} = ?" if sc else ""),
                   [iso(since - timedelta(days=30)), iso(until), iso(since)] + ([site] if sc else [])):
        if r["user_name"] and name in expand_hostlist(r["node_list"]):
            people.add(r["user_name"])
    return len(people)


def _named(site: str, parts: list, week: dict, s: dict, condos: dict) -> tuple[list, bool]:
    """(the node's partitions the screen names, whether it is a lab's own node)."""
    listed = s["partitions"].get(site)
    seen = week.get("_parts", {})
    named = [p for p in parts if p not in condos
             and (p in listed if listed is not None else len(seen.get((site, p), {}).get("people", ())) > MIN_PEOPLE)]
    return named, bool(parts) and all(p in condos for p in parts)


def node_more(conn, s: dict, config: dict, week: dict, site: str, i: int, n: int, now: datetime) -> dict:
    """The node at place ``i`` of the ``n`` the screen shows for ``site``
    (in the order it shows them), over its last MORE_HOURS."""
    from nomad.facts.node import node as node_facts
    from nomad.facts._common import columns, iso
    sf = _sites_module()
    if site not in _which_sites(conn, s, now):
        raise LookupError("not one of the screen's clusters")
    cols = columns(conn, "node_state")
    rows = _latest_nodes(conn, cols, site) if cols else []
    rows.sort(key=lambda r: _natural(r["node_name"]))
    if len(rows) != n:
        raise Changed("the cluster's nodes changed")
    if not 0 <= i < n:
        raise LookupError("no such node")
    row = rows[i]
    name = row["node_name"]
    since = now - timedelta(hours=MORE_HOURS)
    f = node_facts(conn, site, name, since, now, now=now, staff=False, user=None, config=config)
    info = f.get("node") or {}
    cores = int(_num(row["cpus_total"]) or info.get("cpus") or 0)
    alloc = int(min(_num(row["cpus_alloc"]) or 0, cores))
    gpus = sf._gpu_count(row["gres"])
    series = f.get("series") or {}
    step = (f.get("window") or {}).get("step_minutes") or 5
    keep = {k: series[k] for k in ("cpu_alloc_pct", "gpu_busy_pct", "temp_c", "gpu_temp_c") if series.get(k)}
    busy = [v for _, v in keep.get("cpu_alloc_pct", []) if v is not None]

    def warmest(k):
        pts = [(t, v) for t, v in keep.get(k, []) if v is not None]
        if not pts:
            return None
        t, v = max(pts, key=lambda x: x[1])
        return {"at": t, "c": round(v)}
    spans = []
    states = [e for e in f.get("events") or [] if e.get("kind") == "state"]
    # Out of service when the day began (no change to say at its start): from its start.
    first = states[0]["was"] if states else (info.get("condition") or "up")
    if first not in (None, "up") and (not states or states[0]["at"] > iso(since)):
        spans.append({"from": iso(since), "until": states[0]["at"] if states else None,
                      "what": _CONDITION.get(first, "out of service")})
    for e in f.get("events") or []:
        if e.get("kind") == "state" and e.get("condition") != "up":
            spans.append({"from": e["at"], "until": e.get("until"),
                          "what": _CONDITION.get(e.get("condition"), "out of service")})
        elif e.get("kind") == "gap":
            spans.append({"from": e["at"], "until": e.get("until"), "what": "not reporting"})
        elif e.get("kind") == "maintenance":
            spans.append({"from": e["at"], "until": e.get("until"), "what": "planned maintenance"})
    # Its work over the day: how busy its cores were while it was in service, for as long as it was.
    from nomad.facts._common import parse_time
    off = 0.0
    for sp in spans:
        a, z = parse_time(sp["from"]), parse_time(sp.get("until")) or now
        if a and z and sp["what"] != "planned maintenance":
            off += max(0.0, (min(z, now) - max(a, since)).total_seconds() / 3600)
    in_service = max(0.0, MORE_HOURS - off)
    core_hours = round(sum(busy) / len(busy) / 100 * cores * in_service) if busy else 0
    people = _node_people(conn, site, name, since, now)
    counts = f.get("jobs") or {}
    jobs = ({"started": counts.get("started", 0), "ended": counts.get("ended", 0),
             "running": counts.get("running_at_end", 0)}
            if people > MIN_PEOPLE else {"few": people > 0})
    named, lab = _named(site, _parts_of(row["partitions"]), week, s, _condos([site]).get(site, {}))
    return {
        "what": "node", "site": site, "i": i, "n": n,
        "name": name if s["node_names"] else None,
        "kind": "lab" if lab else ("gpu" if gpus else "cpu"),
        "partitions": named,
        "cores": cores, "memory_gb": info.get("memory_gb"), "gpus": gpus,
        "gpu_model": (_smi_models(conn, site, now).get(name) or _gpu_model(row["gres"])) if gpus else None,
        "now": {"in_use": alloc, "out": _is_out(row["state"], alloc), "level": _level(alloc, cores)},
        "window": {"since": iso(since), "until": iso(now), "step_minutes": step},
        "series": keep,
        "busy_pct": round(sum(busy) / len(busy)) if busy else None,
        "core_hours": core_hours, "in_service_hours": round(in_service, 1),
        "warmest": warmest("temp_c"), "warmest_gpu": warmest("gpu_temp_c"),
        "spans": spans,
        "jobs": jobs,
    }


def _percentile(values: list, q: float):
    v = sorted(values)
    if not v:
        return None
    k = (len(v) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(v) - 1)
    return round(v[lo] + (v[hi] - v[lo]) * (k - lo), 1)


def partition_more(conn, s: dict, week: dict, site: str, name: str | None, labs: bool, now: datetime) -> dict:
    """A partition the screen names (or the labs' nodes, together) over its
    last MORE_HOURS, and this week's waits and run times."""
    from nomad.facts._common import columns, fetch, iso, parse_time
    sf = _sites_module()
    if site not in _which_sites(conn, s, now):
        raise LookupError("not one of the screen's clusters")
    condos = _condos([site]).get(site, {})
    cols = columns(conn, "node_state")
    rows = _latest_nodes(conn, cols, site) if cols else []
    present = {p for r in rows for p in _parts_of(r["partitions"])}
    if labs:
        parts = {p for p in present if p in condos}
    else:
        named, _ = _named(site, [name] if name in present else [], week, s, condos)
        parts = set(named)
    if not parts:
        raise LookupError("not a partition the screen names")
    mine = [r for r in rows if set(_parts_of(r["partitions"])) & parts]
    cores = in_use = gpus = out = 0
    for r in mine:
        total, alloc = _num(r["cpus_total"]) or 0, _num(r["cpus_alloc"]) or 0
        gpus += sf._gpu_count(r["gres"])
        if _is_out(r["state"], alloc):
            out += 1
        else:
            cores += total
            in_use += min(alloc, total)
    since = now - timedelta(hours=MORE_HOURS)
    sc = _site_col(cols)
    start = since.replace(minute=0, second=0, microsecond=0)
    per: dict = {}
    for r in fetch(conn, f"SELECT timestamp AS t, partitions, cpus_alloc, cpus_total, "
                         f"CASE WHEN {_OUT_SQL} THEN 1 ELSE 0 END AS out FROM node_state "
                         "WHERE timestamp >= ?" + (f" AND {sc} = ?" if sc else ""),
                   [iso(start)] + ([site] if sc else [])):
        if r["out"] or not set(_parts_of(r["partitions"])) & parts:
            continue
        per.setdefault(str(r["t"]), 0)
        per[str(r["t"])] += min(_num(r["cpus_alloc"]) or 0, _num(r["cpus_total"]) or 0)
    hours: dict = {}
    for ts, v in per.items():
        t = parse_time(ts)
        if t is not None:
            hours.setdefault(t.replace(minute=0, second=0, microsecond=0), []).append(v)
    hourly = []
    for k in range(MORE_HOURS + 1):
        h = start + timedelta(hours=k)
        hourly.append({"hour": h.strftime("%Y-%m-%dT%H:00"),
                       "cores": round(sum(hours[h]) / len(hours[h])) if h in hours else None})
    seen = week.get("_parts", {})
    people, waits, runs, jobs = set(), [], [], 0
    for p in parts:
        e = seen.get((site, p))
        if e:
            people |= e["people"]
            waits += e["waits"]
            runs += e.get("runs", [])
            jobs += e.get("jobs", 0)
    many = len(people) > MIN_PEOPLE
    out_week = {"jobs": jobs, "people": len(people),
                "wait_median": _percentile(waits, 0.5), "wait_p90": _percentile(waits, 0.9),
                "within_minute_pct": round(100 * sum(1 for w in waits if w < 1) / len(waits)) if waits else None,
                "run_median": _percentile(runs, 0.5)} if many else {"few": bool(people)}
    return {
        "what": "partition", "site": site, "name": None if labs else name,
        "labs": len({condos[p] for p in parts}) if labs else None,
        "nodes": len(mine), "out": out, "cores": cores, "in_use": in_use, "gpus": gpus,
        "hours": hourly, "week": out_week,
    }


# ── Kept answers ──

async def _kept(part: str, key, work):
    """``work()`` off the event loop, its answer kept CACHE[part] seconds;
    one worked out at a time for each part."""
    hit = _KEPT.get(part)
    if hit and hit[1] == key and time.monotonic() - hit[0] < CACHE[part]:
        return hit[2]
    lock = _LOCKS.setdefault(part, asyncio.Lock())
    async with lock:
        hit = _KEPT.get(part)
        if hit and hit[1] == key and time.monotonic() - hit[0] < CACHE[part]:
            return hit[2]
        data = await run_in_threadpool(work)
        _KEPT[part] = (time.monotonic(), key, data)
        return data


def _merge_partitions(entry: dict, week: dict, s: dict) -> list:
    """The cluster's partitions as the screen names them (see the top)."""
    from nomad.facts._common import median
    parts, condos = entry.pop("_parts"), entry.pop("_condos")
    listed = s["partitions"].get(entry["name"])
    seen = week.get("_parts", {})
    rows, labs, other = [], {"cores": 0, "in_use": 0, "waiting": 0, "labs": set(), "people": set(),
                             "waits": []}, {"cores": 0, "in_use": 0, "waiting": 0, "count": 0}
    for p in sorted(parts, key=_natural):
        e = parts[p]
        w = seen.get((entry["name"], p), {"people": set(), "waits": []})
        if p in condos:
            labs["cores"] += e["cores"]
            labs["in_use"] += e["in_use"]
            labs["waiting"] += e["waiting"]
            labs["labs"].add(condos[p])
            labs["people"] |= w["people"]
            labs["waits"] += w["waits"]
            continue
        many = len(w["people"]) > MIN_PEOPLE
        named = p in listed if listed is not None else many
        if not named:
            other["cores"] += e["cores"]
            other["in_use"] += e["in_use"]
            other["waiting"] += e["waiting"]
            other["count"] += 1
            continue
        wait = round(median(w["waits"]), 1) if many and w["waits"] else None
        rows.append({"name": p, "cores": e["cores"], "in_use": e["in_use"],
                     "waiting": e["waiting"], "wait_minutes": wait})
    if labs["labs"]:
        rows.append({"name": None, "kind": "labs", "labs": len(labs["labs"]),
                     "cores": labs["cores"], "in_use": labs["in_use"], "waiting": labs["waiting"],
                     "wait_minutes": (round(median(labs["waits"]), 1)
                                      if len(labs["people"]) > MIN_PEOPLE and labs["waits"] else None)})
    if other["count"]:
        rows.append({"name": None, "kind": "other", "partitions": other["count"],
                     "cores": other["cores"], "in_use": other["in_use"], "waiting": other["waiting"],
                     "wait_minutes": None})
    return rows


def _with_conn(facts, path, fn):
    def work():
        conn = facts.open_readonly(path)
        try:
            return fn(conn, datetime.now())
        finally:
            conn.close()
    return work


@router.get("/more")
async def display_more(what: str = Query(..., pattern="^(node|partition)$"),
                       site: str = Query(..., max_length=64), i: int = Query(0, ge=0, le=100000),
                       n: int = Query(0, ge=0, le=100000), name: str | None = Query(None, max_length=64),
                       labs: bool = Query(False), who: dict = Depends(viewer)):
    """What the screen shows when something on it is touched (see the top)."""
    if not touchable(site) or (name is not None and not touchable(name)):
        raise HTTPException(status_code=400, detail="Not a cluster's or a partition's name.")
    config = v1._config()
    s, _, _ = settings_of(config)
    if who["screen"] and not s["touch"]:
        raise HTTPException(status_code=403, detail="Touching is off for this screen.")
    facts = v1._facts()
    if what == "node" and not hasattr(facts, "node"):
        raise HTTPException(status_code=503, detail="A node's day comes with nomad 1.41.0.")
    path = v1._db()
    said = repr(sorted((k, str(v)) for k, v in s.items()))
    key = (what, site, i, n, name, labs, v1._db_identity(path), said)
    hit = _MORE.get(key)
    if hit and time.monotonic() - hit[0] < MORE_SECONDS:
        return hit[1]
    week = await _kept("week", said, _with_conn(facts, path, lambda c, t: week_part(c, s, t)))

    def work(conn, now):
        if what == "node":
            return node_more(conn, s, config, week, site, i, n, now)
        return partition_more(conn, s, week, site, name, labs, now)
    try:
        data = await run_in_threadpool(_with_conn(facts, path, work))
    except Changed:
        raise HTTPException(status_code=409, detail="The cluster changed since the screen last read it.") from None
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e)) from None
    except getattr(facts, "NodeFactsError", LookupError) as e:
        raise HTTPException(status_code=404, detail=str(e)) from None
    _MORE[key] = (time.monotonic(), data)
    while len(_MORE) > MORE_KEPT:
        _MORE.pop(next(iter(_MORE)))
    return data


_TOUCHABLE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


def touchable(value: str) -> bool:
    return bool(_TOUCHABLE.fullmatch(value or ""))


@router.get("")
async def display(who: dict = Depends(viewer)):
    config = v1._config()
    s, notes, key = settings_of(config)
    facts = v1._facts()
    path = v1._db()
    # Now: worked out again when the hub has synced; the week and the 30-day
    # comparison move slowly, and are kept for their time whatever the syncs.
    said = repr(sorted((k, str(v)) for k, v in s.items()))
    identity = (v1._db_identity(path), said)

    def with_conn(fn):
        def work():
            conn = facts.open_readonly(path)
            try:
                return fn(conn, datetime.now())
            finally:
                conn.close()
        return work
    now = await _kept("now", identity, with_conn(lambda c, t: now_part(c, s, config, t)))
    week = await _kept("week", said, with_conn(lambda c, t: week_part(c, s, t)))
    better = await _kept("better", (said, repr(config.get("impact"))), with_conn(lambda c, t: better_part(c, s, config, t)))
    sites = []
    for e in now["sites"]:
        e = dict(e)
        e["partitions"] = _merge_partitions(e, week, s)
        sites.append(e)
    shown_better = {k: v for k, v in better.items() if k != "why"} if better.get("ready") else {
        "ready": False, "need_days": better.get("need_days"), "days": better.get("days")}
    answer = {
        "api": API,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "settings": {k: s[k] for k in ("scenes", "seconds", "touch", "idle_reset_seconds",
                                       "pulse_seconds", "reduced_motion", "link", "contact", "examples")},
        "branding": _branding(),
        "now": {**now, "sites": sites},
        "week": {k: v for k, v in week.items() if not k.startswith("_")},
        "better": shown_better,
    }
    if not who["screen"]:
        # The preview's own: how the screen is set up, and what in it was set aside.
        answer["admin"] = {"enabled": s["enabled"], "key_set": bool(key), "notes": notes,
                           "sites": s["sites"], "partitions": s["partitions"],
                           "better_why": better.get("why")}
        answer["better"] = better
    return answer
