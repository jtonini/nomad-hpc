"""Submit a job, and Run it again (fix 75; nomad 1.25+ on the Console and the
cluster): sizing, sending, listing and cancelling the signed-in person's own
jobs on a cluster, as that person, through the cluster's nomad-gate.

    GET  /api/submit/clusters      the hub's clusters, and how this person sends jobs to each:
                                   "gate" (from here) or "copy" (the command to paste there)
    POST /api/submit/ask           one request to a cluster's gate, as the caller:
                                   {site, op, script?, job?, dir?, cpus?, mem?, time?, gpus?,
                                    partition?, keep?, localscratch?, sha256?}; answers {id} at once
    GET  /api/submit/ask/{id}      that request's answer, once it has one (the caller's own)
    GET  /api/submit/machine-runs  the caller's jobs on lab machines started from here lately (fix 148)
    GET  /api/submit/templates     the job script templates a site offers (fix 81, nomad 1.26.0)
    POST /api/submit/make          a job script from one of them: its text, nothing saved (fix 81)

Fix 76 (nomad 1.25.1): a send carries the sha256 of the script text the
person was shown (the gate and nomad refuse a script changed since, and
sbatch is given nomad's own copy of that text); `job` gives one of their
jobs' details (Slurm's view, its steps, the end of its output).

Fix 78 (nomad 1.25.3): `save` writes a script of theirs, as them, over the
very text they opened (`sha256`) or as a new file (`new`), with its text
(`text`); `versions` and `recall` give back the texts kept before. Only
where the site's [[hub.sites]] says edit = true, only within CONFIRM_MINUTES
of them saying it is them (their password again, or a fresh campus
sign-in), audited before it is sent and one at a time.

Fix 79 (nomad 1.25.4): `where` -- where the job would start soonest. The
hub sorts the cluster's partitions (its own records and report.toml's
condos: the person's lab's condo, the shared ones, other labs' condos as a
guest, the few big-memory nodes last; nomad.submit.where) and asks the gate,
as the person, when Slurm would start that very text in each (`starts`:
sbatch --test-only, nothing submitted); answered with the usual waits, why
any can't be suggested, the recommended one, and the one "Fastest start"
takes. A read, like `size`. And `read`: a text file of the person's to edit
besides job scripts (.py, .R, .inp, ...; nomad's TEXT_EXTENSIONS), only where
saving is on (both sides, as `save`), saved through `save` as a script is.

Fix 81 (nomad 1.26.0): for someone with no job script, `templates` lists
the programs a site has templates for (the hub's [[submit.templates]]), each
with the versions the cluster really has (its modules collector's list) and
the one chosen first; `make` writes the script for a program, a version and
an input of theirs (a file, or a folder of inputs) -- text only, shown in
full and editable, saved as a new file beside the input through `save`, as
any script (their password, never over a file that is there).

Fix 91 (nomad 1.35.0, there and here): practice runs from this page. `kits`
lists the practice kits ready at the cluster (a read: nomad's own, and the
site's built ones in the hub's [submit.demos] site_dirs for it); `practice`
copies one, as the person, into a new or empty folder of theirs, and `mkdir`
makes a new folder of theirs. Both write, so both are audited, one at a time,
and only where editing is on (as `read`); neither ever writes over a file.
`make` with `practice` (the kit as the cluster's gate described it: its
name, program, size and choices -- the hub may not have a site's own kit)
writes that kit's script: the kit's own small size, the partition practice
runs go to there, its choice of the template's options (or the person's: a
different choice sized as the template sizes it, AMBER's one CPU core with no
GPU), and two lines saying it is a practice run. Nothing is trusted that
the caller couldn't ask of an ordinary script anyway.

Fix 98: the clusters offered are the ones that take jobs: a site with a
gate, or whose [[hub.sites]] says submit = "copy"; never one that says
submit = "no"; otherwise one whose Slurm nodes nomad read in the last
LATELY_DAYS (a cluster, not the hub, an interactive server or a lab's
workstations). Where the hub's records can't say, every site, as before.

Fix 148 (nomad 1.67.0): jobs on lab machines. The machines of
[[console.files.machines]] (lab workstations with the gate alone, no Slurm)
are offered too, where [console.machine_runs] open says so ("staff", or
"labs": each lab's members on their own lab's machines, as My files offers
them): `machine` (what nomad's jobs may hold there), `start` (a script of
theirs started now, as them: cores, memory, time; the hub's share, never the
caller's; at most most_hours), `runs`, `run` (one, with the end of its
output) and `stop`, besides `version`, `ls` and `show` to pick the script.
A machine has its say too (its gate's serve --runs), and starts nothing where
Slurm is. Starting and stopping are audited and one at a time, as sending a
job is; the Console keeps which machine each job it started is on
(machine_runs.db beside its activity log), so Home asks only those.

Who is acted as is always the caller, never a name in the request: their
Console name is their name on the cluster, so only a session that signed in
through the campus directory or SSO may (the token says how it signed in),
for a record with no local password -- never a local account, a session from
before this fix, or a View as (read only, and not them). nomad checks every
value before anything is logged or sent (nomad.submit.remote), the gate as
the cluster's account and again as the person. Sending, sending again and
cancelling are written to the audit log before they are asked, one at a
time per person; at most four requests of a person's, and twenty-four in
all, are going at once. The hub reaches the gate with its own gate key only
(nomad gate key), which can run nothing but the gate on the cluster.
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
import uuid
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from nomad.console.app.models.activity import log_action
from nomad.console.app.services.access import require_user

router = APIRouter()
log = logging.getLogger(__name__)

OPS = ("version", "size", "submit", "again", "jobs", "job", "cancel", "ls", "show",   # job: fix 76
       "save", "versions", "recall",                                                 # fix 78
       "where", "read",                                                              # fix 79
       "kits", "practice", "mkdir")                                                  # fix 91
CHANGES = ("submit", "again", "cancel", "save", "practice", "mkdir",   # audited, one at a time per person
           "start", "stop")                                              # fix 148: jobs on lab machines
# Fix 148 (nomad 1.67.0): what a lab machine is asked; and of them, its jobs' own.
MACHINE_OPS = ("version", "ls", "show", "machine", "start", "runs", "run", "stop")
RUN_OPS = ("machine", "start", "runs", "run", "stop")
EDITING = ("read", "versions", "recall", "practice", "mkdir")   # only where the site may be edited from here
# The nomad-gate an op needs on the cluster (an older one answers "not something the gate does: OP").
GATE_NEEDS = {"save": "1.25.3", "versions": "1.25.3", "recall": "1.25.3", "read": "1.25.4", "starts": "1.25.4",
              "kits": "1.35.0", "practice": "1.35.0", "mkdir": "1.35.0"}
KITS_DIR_OPS = ("kits", "practice")            # the hub names the site's own kits (never the caller)
MAX_TEXT = 256 * 1024                          # a script's text, as the gate takes it
_bearer = HTTPBearer(auto_error=False)
PER_PERSON = 4                                 # requests of one person's going at once
IN_ALL = 24                                    # and of everyone's
WHERE_IN_ALL = 2                               # of them "where" (minutes each; the gate takes 2 at once)
KEEP_S = 900                                   # an answer is kept this long for its asker
MAX_KEPT = 500                                 # answers kept (requests still going are never dropped)
NEED = "nomad 1.25 or later in the Console's environment (nomad.submit.remote)"
SIGNED_IN = ("directory", "sso")

_LOCK = threading.Lock()
_ASKED: dict = {}                              # id -> {"user", "op", "site", "t", "answer"}


def _remote():
    try:
        from nomad.submit import remote
        return remote
    except ImportError:
        return None


# Who may submit from the Console (fix 122): [console] submit in nomad.toml,
# "staff" (the default, while Submit is polished) or "everyone" signed in.
# Read each time it is asked, so a change to nomad.toml needs no restart.
SUBMIT_OPEN = ("staff", "everyone")


def submit_open() -> str:
    try:
        from nomad.config import load_config
        console = (load_config() or {}).get("console")
    except Exception as exc:                   # an unreadable nomad.toml: the default
        log.warning("[console] submit not read from nomad.toml: %s", type(exc).__name__)
        console = None
    v = console.get("submit") if isinstance(console, dict) else None
    v = v.strip().lower() if isinstance(v, str) else "staff"
    return v if v in SUBMIT_OPEN else "staff"


def _open_to(caller: dict) -> bool:
    return caller.get("role") in ("admin", "operator") or submit_open() == "everyone"


@router.get("/open")
async def is_open(caller: dict = Depends(require_user)):
    """Whether Submit a job (and Run it again) is open to this person (fix
    122), for the menu: staff always; everyone else when [console] submit =
    "everyone"."""
    return {"open": submit_open(), "me": _open_to(caller)}


def _may_act(caller: dict) -> str | None:
    """Why this caller may not act on a cluster as themselves, else None."""
    if caller.get("view_as_by") or caller.get("read_only"):
        return "Viewing as someone is read only, and it isn't them asking: go back to your own view."
    if not _open_to(caller):
        return ("Submitting from the Console is open to staff for now. Send your job with sbatch on the cluster, "
                "as before: its page here shows how it did and what to ask for next time.")
    return _signed_in_why(caller)


def _signed_in_why(caller: dict) -> str | None:
    """Why this session can't act as its person (a Console account, not a campus sign-in), else None."""
    if caller.get("view_as_by") or caller.get("read_only"):
        return "Viewing as someone is read only, and it isn't them asking: go back to your own view."
    if caller.get("via") not in SIGNED_IN:
        return ("Sending jobs from here needs a session signed in with the campus sign-in (its name is "
                "your name on the clusters): sign out and sign in again with it. A Console account can't.")
    from nomad.console.app.api.routes.auth import _load_users
    record = _load_users().get(caller.get("username") or "")
    if not record or record.get("password_hash") or record.get("source") not in (None, *SIGNED_IN):
        return "This is a Console account, not a campus one: it can't send jobs from here."
    return None


def _sites(remote) -> tuple:
    return remote.hub_sites()


# ── jobs on lab machines (fix 148, nomad 1.67.0) ────────────────────────────

def _runs_settings():
    """(nomad.submit.machine_runs, its settings), or (None, None) with an older nomad."""
    try:
        from nomad.submit import machine_runs as R
    except ImportError:
        return None, None
    try:
        from nomad.config import load_config
        config = load_config() or {}
    except Exception as exc:                   # an unreadable nomad.toml: the defaults (off)
        log.warning("[console.machine_runs] not read from nomad.toml: %s", type(exc).__name__)
        config = {}
    return R, R.settings(config)


def _machines_for(caller: dict) -> tuple:
    """(the lab machines this caller may send jobs to, why none when there are
    none to say why of): [[console.files.machines]] as My files offers them
    (staff: every one; anyone else: their own lab's), where
    [console.machine_runs] open lets this caller in."""
    R, s = _runs_settings()
    if R is None or s.open == "off":
        return [], None
    try:
        from nomad.console.app.api.routes.files import _machines
        machines = _machines(caller)
    except Exception as exc:                   # noqa: BLE001 -- no machines read: none offered
        log.warning("Submit: the lab machines could not be read: %s", type(exc).__name__)
        return [], None
    if not machines:
        return [], None
    if not R.opens_to(s, caller.get("role"), member=True):
        return [], "Sending jobs to lab machines is open to staff for now."
    why = _signed_in_why(caller)
    if why:
        return [], why
    return machines, None


def _runs_store():
    from nomad.console.app.models.activity import DB_PATH
    from nomad.submit import machine_runs as R
    return R.Store(str(DB_PATH.parent / "machine_runs.db"))


def _kept(user: str, site: dict, op: str, values: dict, a: dict) -> None:
    """The Console's record of the jobs it started on lab machines (so Home
    asks only those machines): a start, and the ends a machine says."""
    if not isinstance(a, dict) or not a.get("ok") or op not in ("start", "runs", "run", "stop"):
        return
    try:
        st = _runs_store()
        name = site["name"]
        if op == "start" and a.get("run"):
            st.add(user, name, a["run"], values.get("script"), values.get("cpus"), a.get("started"))
        for r in (a.get("runs") or []) if op == "runs" else [a]:
            if isinstance(r, dict) and r.get("run") and r.get("state") == "ended":
                st.ended(user, name, r["run"], r.get("ended"))
    except Exception as exc:                   # noqa: BLE001 -- the record is a convenience: the job is the machine's
        log.warning("Submit: the record of jobs on lab machines couldn't be kept: %s", type(exc).__name__)


LATELY_DAYS = 7                                # Slurm read this lately: a cluster that takes jobs
HIDDEN = ("no", "none", "off", "false")        # [[hub.sites]] submit = "no": never offered


async def _takes_jobs(remote, sites: list) -> list:
    """The sites Submit offers (fix 98), in their [[hub.sites]] order: a gate,
    or submit = "copy", always; submit = "no", never; else only a site whose
    Slurm nodes nomad read in the last LATELY_DAYS (node_state, the node
    collector's: only Slurm sites have it). Where the hub's records can't
    say (no combined database, or one without the hub's site columns),
    every site but the hidden ones, as before."""
    from nomad.console.app.services.database import get_combined_db_path, query_db
    said = {s["name"]: str(s.get("submit") or "").strip().lower() for s in sites}
    open_ = [s for s in sites if said[s["name"]] not in HIDDEN]
    undecided = [s for s in open_ if remote.mode(s) != "gate" and said[s["name"]] != "copy"]
    if not undecided:
        return open_
    try:
        db = get_combined_db_path()
        cols = {r["name"] for r in await query_db(db, "PRAGMA table_info(node_state)")}
        if not {"_sync_site", "_src_rowid", "timestamp"} <= cols:
            return open_
        since = datetime.now() - timedelta(days=LATELY_DAYS)
        slurm = set()
        for s in undecided:
            # Through the hub's (site, rowid) index: the site's newest reading, at once.
            got = await query_db(db, "SELECT timestamp FROM node_state WHERE _sync_site = ? "
                                     "ORDER BY _src_rowid DESC LIMIT 1", (s["name"],))
            when = _when(got[0]["timestamp"]) if got else None
            if when is not None and when >= since:
                slurm.add(s["name"])
    except Exception:                          # the records can't say: as before
        log.exception("Submit: which sites take jobs could not be read")
        return open_
    return [s for s in open_ if s not in undecided or s["name"] in slurm]


def _when(value):
    try:
        t = datetime.fromisoformat(str(value).replace("Z", "").replace(" ", "T")[:19])
    except ValueError:
        return None
    return t


@router.get("/clusters")
async def clusters(request: Request, caller: dict = Depends(require_user)):
    remote = _remote()
    if remote is None:
        return {"available": False, "why": f"Submitting from the Console needs {NEED}.", "clusters": []}
    why = _may_act(caller)
    try:
        sites, _hub = await asyncio.to_thread(_sites, remote)
    except Exception as exc:                   # an unreadable nomad.toml
        return {"available": False, "why": f"The hub's cluster list couldn't be read ({type(exc).__name__}).",
                "clusters": []}
    # edit (fix 78): where scripts may be saved from here (nomad 1.25.3's remote.editing),
    # for someone the Console can ask to say it is them again (not while viewing as someone)
    editing = getattr(remote, "editing", lambda s: False)
    from nomad.console.app.api.routes.auth import _load_users, confirm_how
    can_say = (why is None and confirm_how(request, _load_users().get(caller.get("username") or "")) != "none")
    sites = await _takes_jobs(remote, sites)
    out = [{"name": s["name"], "mode": remote.mode(s), "edit": bool(can_say and editing(s))} for s in sites]
    # Fix 148: the lab machines this person may send jobs to (nomad 1.67.0), and how much of each.
    machines, machines_why = await asyncio.to_thread(_machines_for, caller)
    names = {s["name"] for s in sites}
    machines = [{"name": m["name"], "mode": "machine", "lab": m.get("lab")} for m in machines
                if m["name"] not in names]
    _R, rs = _runs_settings()
    runs = {"share": rs.share, "most_hours": rs.most_hours} if machines and rs else None
    return {"available": True, "me": caller.get("username"), "may": why is None, "why": why,
            "clusters": out, "machines": machines, "machines_why": machines_why, "machine_runs": runs}


class Ask(BaseModel):
    site: str = Field(..., max_length=64)
    op: str = Field(..., max_length=16)
    script: str | None = Field(default=None, max_length=4096)
    path: str | None = Field(default=None, max_length=4096)       # fix 79: read
    job: str | None = Field(default=None, max_length=24)
    dir: str | None = Field(default=None, max_length=4096)
    cpus: int | None = Field(default=None, ge=1, le=4096)
    mem: str | None = Field(default=None, max_length=16)
    time: str | None = Field(default=None, max_length=16)
    gpus: int | None = Field(default=None, ge=0, le=64)
    partition: str | None = Field(default=None, max_length=64)
    keep: bool = False
    localscratch: bool | None = None
    sha256: str | None = Field(default=None, max_length=64)   # fix 76: the script text the person was shown
    # fix 78: a script's new text (save), as a new file, an earlier text kept (recall)
    text: str | None = Field(default=None, max_length=MAX_TEXT)
    new: bool = False
    id: str | None = Field(default=None, max_length=32)
    kit: str | None = Field(default=None, max_length=48)        # fix 91: practice
    run: str | None = Field(default=None, max_length=16)        # fix 148: a job on a lab machine


def _site_kits_dir(site: str) -> str | None:
    """Where ``site`` keeps its own (built) practice kits: the hub's
    [submit.demos] site_dirs (nomad 1.35.0); None: nomad's own only."""
    try:
        from nomad.demos import kits as K
    except ImportError:
        return None
    return K.settings(_hub_config()).site_dirs.get(site)


def _going(v: dict) -> bool:
    return v["answer"] is None


def _forget_old() -> None:
    """Answers older than KEEP_S, then the oldest answers past MAX_KEPT (with
    _LOCK held). A request still going is never dropped."""
    now = time.time()
    for k in [k for k, v in _ASKED.items() if not _going(v) and now - v["t"] > KEEP_S]:
        del _ASKED[k]
    done = sorted((v["t"], k) for k, v in _ASKED.items() if not _going(v))
    for _t, k in done[:max(0, len(_ASKED) - MAX_KEPT)]:
        del _ASKED[k]


def _reserve(user: str, op: str, site: str) -> str:
    """A place for this request, or 429: checked and taken at once."""
    with _LOCK:
        _forget_old()
        going = [v for v in _ASKED.values() if _going(v)]
        mine = [v for v in going if v["user"] == user]
        if op in CHANGES and any(v["op"] in CHANGES for v in mine):
            raise HTTPException(status_code=429, detail="Your last request is still going: wait for its answer.")
        if op == "where" and any(v["op"] == "where" for v in mine):
            # each asks Slurm up to 12 times: one at a time
            raise HTTPException(status_code=429, detail="Nomad is still asking where your last job would start: "
                                                        "wait for its answer.")
        if op == "where" and sum(v["op"] == "where" for v in going) >= WHERE_IN_ALL:
            raise HTTPException(status_code=429, detail="Others are asking where their jobs would start just now: "
                                                        "ask again in a minute.")
        if len(mine) >= PER_PERSON:
            raise HTTPException(status_code=429, detail=f"{len(mine)} requests of yours are going: wait for one.")
        if len(going) >= IN_ALL:
            raise HTTPException(status_code=429, detail="The Console is asking the clusters a lot just now: "
                                                        "try again in a minute.")
        rid = uuid.uuid4().hex
        _ASKED[rid] = {"user": user, "op": op, "site": site, "t": time.time(), "answer": None}
        return rid


def _drop(rid: str) -> None:
    with _LOCK:
        _ASKED.pop(rid, None)


@router.post("/ask")
async def ask(req: Ask, request: Request, caller: dict = Depends(require_user),
              credentials: HTTPAuthorizationCredentials = Depends(_bearer)):
    remote = _remote()
    if remote is None:
        raise HTTPException(status_code=503, detail=f"Submitting from the Console needs {NEED}.")
    if req.op not in OPS and req.op not in RUN_OPS:
        raise HTTPException(status_code=400, detail=f"Not something the Console asks a cluster: {req.op[:20]}")
    try:
        sites, hub = await asyncio.to_thread(_sites, remote)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"The hub's cluster list couldn't be read "
                                                    f"({type(exc).__name__}).") from None
    site = remote.site_named(sites, req.site)
    machine = None
    if site is None:
        # Fix 148: a lab machine this person may send jobs to (nomad 1.67.0)
        machines, machines_why = await asyncio.to_thread(_machines_for, caller)
        machine = remote.site_named(machines, req.site)
        if machine is None:
            raise HTTPException(status_code=403 if machines_why else 404,
                                detail=machines_why or f"{req.site!r} isn't one of the hub's clusters.")
        if req.op not in MACHINE_OPS:
            raise HTTPException(status_code=400, detail=f"{req.site} is a lab machine with no Slurm: a job starts "
                                                        f"there now, with no queue to {req.op[:20]} it through.")
        site = machine
    else:
        why = _may_act(caller)
        if why:
            raise HTTPException(status_code=403, detail=why)
        if req.op in RUN_OPS:
            raise HTTPException(status_code=400, detail=f"{req.site} is a cluster: its jobs go through Slurm.")
    user = caller["username"]
    if machine is not None and req.op in ("machine", "start"):
        R, rs = _runs_settings()
        if req.op == "start":
            too = R.within(rs, req.time or "")
            if too:
                raise HTTPException(status_code=400, detail=f"time: {too}")
    if remote.mode(site) != "gate":
        raise HTTPException(status_code=409, detail=f"{req.site} takes jobs by the command pasted there, "
                                                    "not from here.")
    body = None
    if req.op in EDITING:
        editing = getattr(remote, "editing", None)
        if editing is None or not editing(site):
            raise HTTPException(status_code=403, detail=f"Editing files from here isn't turned on for {req.site}.")
    if req.op == "save":
        body = _may_save(req, request, site, remote, credentials)
    elif req.text is not None:
        raise HTTPException(status_code=400, detail="Only a save carries a script's text.")
    opts = {k: v for k, v in req.model_dump().items()
            if k not in ("site", "op", "text") and v is not None and v is not False}
    if req.localscratch is False:
        opts["localscratch"] = False
    if machine is not None and req.op in ("machine", "start"):
        opts["share"] = rs.share                # the hub's say, never the caller's
    if req.op in KITS_DIR_OPS:
        kits_dir = await asyncio.to_thread(_site_kits_dir, req.site)
        if kits_dir:
            opts["kits_dir"] = kits_dir
    checked = dict(opts)
    if req.op == "where":
        # what the gate is asked (starts): checked as nomad would, with a stand-in partition
        if not _has_where():
            raise HTTPException(status_code=409, detail="Where it starts soonest needs nomad 1.25.4 on the hub.")
        # a script, or a job of theirs sent again (Run it again): as the gate's again would send it
        checked = {k: v for k, v in opts.items()
                   if k in ("script", "job", "sha256", "cpus", "mem", "time", "gpus", "keep")}
        if bool(checked.get("script")) == bool(checked.get("job")) or not checked.get("sha256"):
            raise HTTPException(status_code=400, detail="Where it starts needs the script (or the job) and the "
                                                        "sha256 of the text shown.")
        try:
            remote.request("starts", user, partitions="x", **checked)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        rid = _reserve(user, req.op, req.site)
        threading.Thread(target=_where, args=(rid, remote, site, hub, user, req.site, checked), daemon=True,
                         name=f"where-{rid[:12]}").start()
        return {"id": rid}
    if body is not None:
        import hashlib
        checked["body_sha256"] = hashlib.sha256(body.encode("utf-8")).hexdigest()
    try:
        remote.request(req.op, user, **checked)   # nomad's own checks, before anything is logged or sent
    except Exception as exc:                   # gate.Refused: the value said
        said = str(exc)
        if req.op in GATE_NEEDS and f"not something the gate does: {req.op}" in said:
            said = f"the Console's nomad is older than {GATE_NEEDS[req.op]}, which this needs"
        raise HTTPException(status_code=400, detail=said) from None
    rid = _reserve(user, req.op, req.site)
    if req.op in CHANGES:
        try:
            await log_action(user=user, action=f"gate_{req.op}", target=req.site, details=json.dumps(checked))
        except Exception:
            _drop(rid)
            raise HTTPException(status_code=503, detail="The audit log could not be written: nothing was sent.")

    def work():
        try:
            a = (remote.call(site, req.op, user, hub, body=body, **opts) if body is not None
                 else remote.call(site, req.op, user, hub, **opts))
        except Exception as exc:               # never leave the page without an answer
            a = {"ok": False, "error": f"the request could not be made ({type(exc).__name__})", "where": "hub"}
        if not isinstance(a, dict):
            a = {"ok": False, "error": "an answer the Console can't read", "where": "hub"}
        a = _older_gate(a, req.op)
        if machine is not None:
            a = _older_machine(a, req.op)
            _kept(user, machine, req.op, opts, a)
        # The end in the audit log first (1.88.1): a page that has the answer
        # finds it written there (it came a moment after, and a busy machine
        # showed the answer without it).
        if req.op in CHANGES:
            try:
                asyncio.run(log_action(user=user, action=f"gate_{req.op}_end", target=req.site,
                                       details=json.dumps({"ok": bool(a.get("ok")), "job": a.get("job"),
                                                           "maybe": bool(a.get("maybe")),
                                                           **({"sha256": a.get("sha256"), "kept": a.get("kept")}
                                                              if req.op == "save" else {}),
                                                           "error": str(a.get("error") or "")[:300]})))
            except Exception:
                pass
        with _LOCK:
            if rid in _ASKED:
                _ASKED[rid]["answer"] = a

    threading.Thread(target=work, daemon=True, name=f"gate-{rid[:12]}").start()
    return {"id": rid}


def _older_gate(a: dict, op: str) -> dict:
    """An older nomad-gate's "not something the gate does": what it needs."""
    if op in GATE_NEEDS and not a.get("ok") and f"not something the gate does: {op}" in str(a.get("error") or ""):
        return {**a, "error": f"the cluster's nomad is older than {GATE_NEEDS[op]}, which this needs "
                              f"(its nomad-gate doesn't do {op} yet)"}
    return a


RUNS_CACHE_S = 30                              # a machine's list of a person's jobs, kept this long
_RUNS_CACHE: dict = {}
_RUNS_LOCK = threading.Lock()


@router.get("/machine-runs")
async def machine_runs(caller: dict = Depends(require_user)):
    """Fix 148: the caller's jobs on lab machines that the Console started in
    the last week, as each machine says now: asked as them, only the machines
    with one, each answer kept RUNS_CACHE_S seconds. Running ones first."""
    remote = _remote()
    if remote is None:
        return {"runs": []}
    machines, why = await asyncio.to_thread(_machines_for, caller)
    if not machines:
        return {"runs": [], "why": why}
    user = caller["username"]
    try:
        kept = await asyncio.to_thread(lambda: _runs_store().mine(user, days=7))
    except Exception as exc:                   # noqa: BLE001 -- no record: nothing to ask
        log.warning("Submit: the record of jobs on lab machines couldn't be read: %s", type(exc).__name__)
        kept = []
    by = {m["name"]: m for m in machines}
    names = sorted({r["machine"] for r in kept if r["machine"] in by})
    if not names:
        return {"runs": []}
    _s, hub = await asyncio.to_thread(_sites, remote)

    def one(name):
        key = (user, name)
        with _RUNS_LOCK:
            got = _RUNS_CACHE.get(key)
            if got and time.time() - got[0] < RUNS_CACHE_S:
                return got[1]
        try:
            a = remote.call(by[name], "runs", user, hub, timeout=60)
        except Exception as exc:               # noqa: BLE001 -- never leave the page without an answer
            a = {"ok": False, "error": f"it couldn't be asked ({type(exc).__name__})"}
        a = _older_machine(a if isinstance(a, dict) else {"ok": False, "error": "an answer the Console can't read"},
                           "runs")
        _kept(user, by[name], "runs", {}, a)
        with _RUNS_LOCK:
            _RUNS_CACHE[key] = (time.time(), a)
            for k in [k for k, v in _RUNS_CACHE.items() if time.time() - v[0] > 10 * RUNS_CACHE_S]:
                del _RUNS_CACHE[k]
        return a
    answers = await asyncio.gather(*[asyncio.to_thread(one, n) for n in names])
    ours = {(r["machine"], r["run"]) for r in kept}
    out, unread = [], []
    for name, a in zip(names, answers):
        if not a.get("ok"):
            unread.append({"machine": name, "error": str(a.get("error") or "")[:300]})
            continue
        out += [{**r, "machine": name} for r in a.get("runs") or []
                if isinstance(r, dict) and (name, r.get("run")) in ours]
    out.sort(key=lambda r: str(r.get("started") or ""), reverse=True)
    out.sort(key=lambda r: r.get("state") != "running")
    return {"runs": out[:30], "unread": unread}


def _older_machine(a: dict, op: str) -> dict:
    """A lab machine's gate older than nomad 1.67.0: what jobs there need."""
    if op in RUN_OPS and not a.get("ok") and f"not something the gate does: {op}" in str(a.get("error") or ""):
        return {**a, "error": "the machine's nomad-gate is older than 1.67.0, which starting jobs there needs"}
    return a


def _has_where() -> bool:
    try:
        from nomad.submit import where  # noqa: F401
        return True
    except ImportError:
        return False


def _where(rid: str, remote, site: dict, hub: dict, user: str, name: str, values: dict) -> None:
    """Where the job would start soonest (nomad.submit.where.advise), as the
    answer to request ``rid``."""
    import sqlite3
    from nomad.submit import where
    try:
        from nomad.actions.remote import _config
        config = _config()
    except Exception:
        config = {}
    try:
        from nomad.condo import config as condo_config
        from nomad.config import find_config
        report = condo_config.load(None, find_config())      # beside the nomad.toml in use, as the CLI's
    except Exception:
        report = None                                          # then only the default partition is suggested
    job = where.job_from(values.get("mem"), values.get("time"), values.get("gpus"))

    def ask_starts(names):
        return remote.call(site, "starts", user, hub, partitions=",".join(names), **values)
    try:
        from nomad.console.app.services.database import get_combined_db_path
        conn = sqlite3.connect(f"file:{get_combined_db_path()}?mode=ro", uri=True, timeout=10)
        try:
            a = where.advise(conn, name, user, job, config=config, report=report, ask_starts=ask_starts)
        finally:
            conn.close()
    except Exception as exc:                   # never leave the page without an answer
        a = {"ok": False, "error": f"where it would start couldn't be worked out ({type(exc).__name__})",
             "where": "hub"}
    with _LOCK:
        if rid in _ASKED:
            _ASKED[rid]["answer"] = a


def _may_save(req: Ask, request: Request, site: dict, remote, credentials) -> str:
    """The text to save, once the site lets scripts be saved from here and
    the caller said it is them lately (else 403, or 428 with how to)."""
    editing = getattr(remote, "editing", None)
    if editing is None or not editing(site):
        raise HTTPException(status_code=403, detail=f"Saving scripts from here isn't turned on for {req.site} "
                                                    "(edit = true in its [[hub.sites]], nomad 1.25.3).")
    if req.text is None:
        raise HTTPException(status_code=400, detail="A save needs the script's text.")
    if len(req.text.encode("utf-8")) > MAX_TEXT:
        raise HTTPException(status_code=413, detail="The script is over 256 KB.")
    from nomad.console.app.api.routes.auth import _load_users, _verify_token, confirm_how, recently_confirmed
    payload = _verify_token(credentials.credentials) if credentials else None
    how = confirm_how(request, _load_users().get(payload.get("sub") if payload else ""))
    if how == "none":
        raise HTTPException(status_code=403, detail="Saving scripts asks for your password again, and this Console "
                                                    "can't ask you for it (campus sign-in; CONFIRM_BY_SIGNIN).")
    if not payload or not recently_confirmed(payload):
        raise HTTPException(status_code=428, detail={
            "confirm": how,
            "message": ("Confirm it's you with your password to save files on the cluster."
                        if how == "password" else "Sign in again to save files on the cluster.")})
    return req.text


@router.get("/ask/{rid}")
async def answer(rid: str, caller: dict = Depends(require_user)):
    if caller.get("view_as_by") or caller.get("read_only"):
        raise HTTPException(status_code=403, detail="Viewing as someone is read only.")
    with _LOCK:
        v = _ASKED.get(rid)
        if v is None or v["user"] != caller.get("username"):
            raise HTTPException(status_code=404, detail="No such request of yours (answers are kept 15 minutes).")
        if v["answer"] is None:
            return {"done": False, "op": v["op"], "site": v["site"], "seconds": int(time.time() - v["t"])}
        return {"done": True, "op": v["op"], "site": v["site"], "answer": v["answer"]}


# ── job scripts from a template (fix 81, nomad 1.26.0) ────────────────────

TEMPLATES_NEED = "nomad 1.26.0 or later in the Console's environment (nomad.submit.templates)"


def _templates_mod():
    try:
        from nomad.submit import templates
        return templates
    except ImportError:
        return None


def _hub_config() -> dict:
    try:
        from nomad.actions.remote import _config
        return _config() or {}
    except Exception:
        return {}


def _modules_of(site: str) -> list:
    """The cluster's modules, as its modules collector last read them (synced to the hub)."""
    import sqlite3
    try:
        from nomad.collectors.modules import available
        from nomad.console.app.services.database import get_combined_db_path
        conn = sqlite3.connect(f"file:{get_combined_db_path()}?mode=ro", uri=True, timeout=10)
        try:
            return available(conn, site)
        finally:
            conn.close()
    except Exception:
        return []


async def _known_site(site: str):
    remote = _remote()
    if remote is None:
        raise HTTPException(status_code=503, detail=f"Submitting from the Console needs {NEED}.")
    sites, _hub = await asyncio.to_thread(_sites, remote)
    if site not in {s["name"] for s in sites}:
        raise HTTPException(status_code=404, detail=f"{site[:64]} isn't one of the hub's clusters")


@router.get("/templates")
async def templates_offered(site: str, caller: dict = Depends(require_user)):
    """The programs ``site`` has templates for, each with its versions there."""
    await _known_site(site)
    T = _templates_mod()
    if T is None:
        return {"available": False, "why": f"Making a script needs {TEMPLATES_NEED}.", "programs": []}
    got = await asyncio.to_thread(lambda: T.offer(_hub_config(), site, _modules_of(site)))
    out = {"available": True, "site": site, "programs": got["programs"],
           "module_paths": got["settings"]["module_paths"]}
    if caller.get("role") in ("admin", "operator") and not caller.get("view_as_by"):
        out["problems"] = got["problems"]          # what is wrong in nomad.toml: for those who can fix it
    return out


class Make(BaseModel):
    site: str = Field(..., max_length=64)
    program: str = Field(..., max_length=40)
    module: str = Field(..., max_length=128)
    input: str = Field(..., max_length=1024)
    cpus: int | None = Field(None, ge=1, le=4096)
    mem: str | None = Field(None, max_length=16)
    time: str | None = Field(None, max_length=16)
    gpus: int | None = Field(None, ge=0, le=64)
    # fix 82 (nomad 1.29.0): the template's options, {name: the choice's number, from 1}
    choose: dict[str, int] | None = Field(None, max_length=4)
    # fix 91 (nomad 1.35.0): a practice kit's script -- its own size, partition and choices
    practice: "Practice | None" = None


class Practice(BaseModel):
    """A practice kit, as the cluster's gate described it (its kits answer)."""
    name: str = Field(..., max_length=48)
    program: str = Field(..., max_length=40)
    cpus: int = Field(..., ge=1, le=64)
    mem: str = Field(..., max_length=16)
    time: str = Field(..., max_length=16)
    gpus: int = Field(0, ge=0, le=8)
    choose: dict[str, int] | None = Field(None, max_length=4)


Make.model_rebuild()


CHOOSE_NEED = "nomad 1.29.0 or later in the Console's environment (a template's options)"
PRACTICE_NEED = "nomad 1.35.0 or later in the Console's environment (nomad.demos)"


def _demos_mod():
    try:
        from nomad.demos import kits
        return kits if hasattr(kits, "kit_values") else None
    except ImportError:
        return None


def _takes_choose(T) -> bool:
    import inspect
    try:
        return "choose" in inspect.signature(T.make).parameters
    except (TypeError, ValueError):
        return False


@router.post("/make")
async def make_script(req: Make, caller: dict = Depends(require_user)):
    """A job script for ``program`` at ``site``, for an input of the caller's:
    text only (nothing is read or written on the cluster here)."""
    why = _may_act(caller)
    if why:
        raise HTTPException(status_code=403, detail=why)
    await _known_site(req.site)
    T = _templates_mod()
    if T is None:
        raise HTTPException(status_code=503, detail=f"Making a script needs {TEMPLATES_NEED}.")
    path = req.input
    if not path.startswith("/") or any(ord(c) < 32 or 127 <= ord(c) < 160 for c in path) \
            or any(part in (".", "..") for part in path.split("/")[1:]):
        # nomad's own check is the gate's (no line separators, invisible or direction marks either)
        raise HTTPException(status_code=422, detail="the input is a full path to a file or folder of yours")
    choose = {}
    for k, v in (req.choose or {}).items():
        if not (isinstance(k, str) and 0 < len(k) <= 24 and k.replace("_", "").isalnum()) or not 1 <= v <= 6:
            raise HTTPException(status_code=422, detail="choose: {option: the choice's number, 1 to 6}")
        choose[k] = v
    extra = {}
    if choose:
        if not _takes_choose(T):
            raise HTTPException(status_code=503, detail=f"A template's options need {CHOOSE_NEED}.")
        extra["choose"] = choose
    sizes = {"cpus": req.cpus, "mem": req.mem, "time": req.time, "gpus": req.gpus}
    config = _hub_config()
    kit = K = None
    if req.practice is not None:
        K = _demos_mod()
        if K is None:
            raise HTTPException(status_code=503, detail=f"A practice run's script needs {PRACTICE_NEED}.")
        try:
            kit = K.kit_values(req.practice.model_dump())
        except K.KitError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None
        if kit["program"].lower() != req.program.lower():
            raise HTTPException(status_code=422, detail=f"{kit['name']} is a {kit['program']} kit, "
                                                        f"not {req.program}'s")
        # the kit's size, as the gate described it (the person may edit the text anyway); a choice of
        # theirs that changes a size is sized as the template sizes it
        values = await asyncio.to_thread(lambda: K.job_values(kit, config, req.site, choose=choose or None))
        sizes = {k: values[k] for k in ("cpus", "mem", "time", "gpus")}
        extra = {"partition": values["partition"], **({"choose": values["choose"]} if values["choose"] else {})}
    try:
        made = await asyncio.to_thread(lambda: T.make(config, req.site, req.program, module=req.module,
                                                      input_path=path, available=_modules_of(req.site),
                                                      **sizes, **extra))
    except T.TemplateError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    if kit is not None:
        made = {**made, "text": K.mark(made["text"], kit["name"]), "kit": kit["name"], "practice": K.PRACTICE,
                "partition": extra.get("partition"), "sizes": {k: v for k, v in sizes.items() if v}}
    return {"ok": True, **made}
