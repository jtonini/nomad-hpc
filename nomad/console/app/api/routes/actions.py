"""Actions: nomad commands an administrator starts from the Console, on the
hub or on one of its sites (nomad 1.9.0 or later).

There is no command line here. The page picks an action from nomad's own
catalog and fills in its parameters; nomad checks them, and a site's agent
checks them again on its side (docs/actions.md in nomad). Runs happen in the
background and the page polls for their output. Starting a run and how it
ended both go in the audit log.

Runs are kept in this process only (the latest 50, with the output of the
latest 10): a restart forgets them, and an action started on the hub then
finishes on its own, unrecorded. At most three run at once, and one usage
report at a time. Nothing runs unless its start is in the audit log.

Actions that change something (nomad 1.31: draining a node, resuming it)
apply only after a dry run of exactly the same request, by the same
administrator, said it could be done within the last PREVIEW_SECONDS (the
page shows it and asks first); each dry run allows one apply. Who asked (a
"caller" parameter) is the administrator signed in, whatever the page sent.
One change to a node at a time.
"""
from __future__ import annotations

import asyncio
import threading
import time
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from nomad.console.app.models.activity import log_action
from nomad.console.app.services.access import require_admin

router = APIRouter()

MAX_RUNS_KEPT = 50
MAX_RUNNING = 3
MAX_OUTPUT = 1_000_000            # characters kept while a run streams
KEEP_OUTPUT = 10                  # finished runs whose output is still kept
MAX_FILE = 50_000_000             # bytes: a report file offered for download
PREVIEW_SECONDS = 600             # a dry run allows its apply for this long


def _nomad_actions():
    """nomad's actions module, or None with the reason."""
    try:
        from nomad import actions
        from nomad.actions import spec
    except ImportError:
        try:
            from nomad import __version__ as v
        except Exception:
            v = "unknown"
        return None, None, (f"This Console's nomad ({v}) has no actions: they come with nomad 1.9.0. "
                            "Upgrade nomad in the Console's environment and restart the Console.")
    return actions, spec, None


class _Run:
    def __init__(self, action: dict, site: str | None, params: dict, user: str):
        self.id = uuid.uuid4().hex[:12]
        self.action, self.site, self.params, self.user = action, site, params, user
        self.started = datetime.now().isoformat(timespec="seconds")
        self.t0 = time.time()
        # running, then done, failed, cancelled or refused; written only by the
        # run's own thread ("cancelling" is shown while a stop is under way).
        self.status = "running"
        self.parts: list[str] = []
        self.kept = 0
        self.result: dict | None = None
        self.cancel = threading.Event()
        self.lock = threading.Lock()

    def add_output(self, text: str) -> None:
        with self.lock:
            if self.kept < MAX_OUTPUT:
                text = text[:MAX_OUTPUT - self.kept]
                self.parts.append(text)
                self.kept += len(text)

    def finish(self, result: dict, status: str) -> None:
        with self.lock:
            self.result, self.status = result, status
            self.parts = []                   # the result holds the output now

    def shown_status(self) -> str:
        return "cancelling" if self.status == "running" and self.cancel.is_set() else self.status

    def summary(self) -> dict:
        r = self.result or {}
        return {"id": self.id, "action": self.action["name"], "title": self.action["title"],
                "site": self.site, "params": self.params, "user": self.user, "started": self.started,
                "status": self.shown_status(),
                "seconds": r.get("seconds") if self.result else round(time.time() - self.t0, 1),
                "exit_code": r.get("exit_code"), "files": r.get("files") or []}

    def detail(self) -> dict:
        out = self.summary()
        r = self.result or {}
        with self.lock:
            streamed = "".join(self.parts)
        out.update(output=r.get("output") if self.result is not None and "output" in r else streamed,
                   errors=r.get("errors", ""), error=r.get("error", ""), truncated=bool(r.get("truncated")),
                   output_dropped=bool(r.get("output_dropped")),
                   timed_out=bool(r.get("timed_out")), restricted=r.get("restricted"),
                   nomad_version=r.get("nomad_version", ""), host=r.get("host", ""), names=self.action["names"])
        return out


_RUNS: dict[str, _Run] = {}
_RUNS_LOCK = threading.Lock()
# (user, action, site, the request but its apply flag) -> when its dry run said it could be done
_PREVIEWS: dict[tuple, float] = {}


def _changes(action) -> str | None:
    """The apply flag's name of an action that changes something; None for one that only reads."""
    sch = action.schema()
    return None if sch.get("read_only", True) else sch.get("apply")


def _preview_key(user: str, action, site, values: dict, flag: str) -> tuple:
    return (user, action.name, site, tuple(sorted((k, str(v)) for k, v in values.items() if k != flag)))


def _answer(result: dict) -> dict:
    """What a changing action printed (JSON), or {}."""
    import json
    try:
        out = json.loads((result or {}).get("output") or "")
    except (ValueError, TypeError):
        return {}
    return out if isinstance(out, dict) else {}


def _keep(run: _Run) -> None:
    """Add a run; forget the oldest finished ones beyond MAX_RUNS_KEPT, and
    drop the output of finished runs beyond the latest KEEP_OUTPUT."""
    with _RUNS_LOCK:
        _RUNS[run.id] = run
        finished = [r for r in _RUNS.values() if r.status != "running"]
        while len(_RUNS) > MAX_RUNS_KEPT and finished:
            del _RUNS[finished.pop(0).id]
        for old in finished[:-KEEP_OUTPUT] if len(finished) > KEEP_OUTPUT else []:
            with old.lock:
                if old.result and not old.result.get("output_dropped"):
                    old.result = {**old.result, "output": "", "errors": "", "output_dropped": True}


def _running() -> list[_Run]:
    with _RUNS_LOCK:
        return [r for r in _RUNS.values() if r.status == "running"]


async def _audit(user: str, action: str, target: str, details: dict) -> bool:
    import json
    try:
        await log_action(user=user, action=action, target=target, details=json.dumps(details))
        return True
    except Exception:
        return False


class RunRequest(BaseModel):
    action: str = Field(..., max_length=64)
    params: dict = Field(default_factory=dict)
    site: str | None = Field(default=None, max_length=64)


@router.get("")
async def catalog(caller: dict = Depends(require_admin)):
    """The catalog, where each action can run, and this Console's nomad."""
    actions, _, why = _nomad_actions()
    if actions is None:
        return {"available": False, "reason": why}
    try:
        targets = await asyncio.to_thread(actions.targets)
        note = ""
    except Exception as exc:              # an unreadable hub configuration
        targets, note = {"hub": False, "sites": []}, f"The hub's site list could not be read ({type(exc).__name__})."
    from nomad import __version__
    return {"available": True, "catalog": actions.catalog(), "targets": targets, "nomad_version": __version__,
            "note": note}


@router.post("/run")
async def start(req: RunRequest, caller: dict = Depends(require_admin)):
    actions, spec, why = _nomad_actions()
    if actions is None:
        raise HTTPException(status_code=503, detail=why)
    if len(str(req.params)) > 4000:
        raise HTTPException(status_code=400, detail="Too many parameters.")
    user = caller.get("username") or "?"
    # Checked here first so a mistake is answered at once; nomad checks again
    # when it runs, and a site once more.
    try:
        action = spec.get(req.action)
        targets = await asyncio.to_thread(actions.targets)
        params = dict(req.params)
        for p in action.params:
            if getattr(p, "kind", None) == "caller":
                params[p.name] = user             # who asked: the administrator signed in, never the page
        values = spec.check(action, params, sites=targets["sites"])
        if req.site is None and spec.HUB not in action.where:
            raise spec.ActionError(f"{action.title} runs on a site: choose one.")
        if req.site is not None and spec.SITE not in action.where:
            raise spec.ActionError(f"{action.title} runs on the hub.")
        if req.site is not None and req.site not in targets["sites"]:
            raise spec.ActionError(f"{req.site!r} is not one of the hub's sites.")
    except spec.ActionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    running = _running()
    if len(running) >= MAX_RUNNING:
        raise HTTPException(status_code=429, detail=f"{len(running)} actions are running: wait for one to end.")
    if action.files and any(r.action["name"] == action.name for r in running):
        raise HTTPException(status_code=409, detail=f"A {action.title.lower()} is already running.")
    flag = _changes(action)
    applying = bool(flag and values.get(flag))
    if flag and values.get("node") and any(
            r.site == req.site and r.params.get("node") == values["node"] and r.action.get("apply")
            for r in running):
        raise HTTPException(status_code=409, detail=f"Something is already being done to {values['node']}: "
                                                    "wait for it to end.")
    if applying:
        key = _preview_key(user, action, req.site, values, flag)
        with _RUNS_LOCK:
            seen = _PREVIEWS.pop(key, None)
        if seen is None or time.time() - seen > PREVIEW_SECONDS:
            raise HTTPException(status_code=409, detail="Look first: run it without applying, read what it "
                                                        "says, then apply the same request.")
    run = _Run(action.schema(), req.site, values, user)
    where = req.site or "hub"
    # No run without its entry in the audit log.
    if not await _audit(user, "action_run", where, {"action": action.name, "params": values, "run": run.id}):
        raise HTTPException(status_code=503, detail="The audit log could not be written: nothing was run.")
    _keep(run)

    def work():
        try:
            res = actions.run(action.name, values, site=req.site, cancel=run.cancel, on_output=run.add_output)
            run.finish(res, "cancelled" if res.get("cancelled") else "done" if res.get("ok") else "failed")
        except actions.ActionError as exc:
            run.finish({"error": str(exc)}, "refused")
        except Exception as exc:
            run.finish({"error": f"the action could not run ({type(exc).__name__})"}, "failed")
        r = run.result or {}
        end = {"action": action.name, "run": run.id, "status": run.status, "exit_code": r.get("exit_code"),
               "seconds": r.get("seconds"), "files": r.get("files") or []}
        if flag:
            said = _answer(r)
            end.update(applied=bool(said.get("applied")),
                       said=str(said.get("said") or said.get("error") or "; ".join(said.get("problems") or []))[:300])
            if not applying and run.status == "done" and said.get("ok") is True:
                with _RUNS_LOCK:          # its apply may follow
                    _PREVIEWS[_preview_key(user, action, req.site, values, flag)] = time.time()
                    for k in [k for k, t in _PREVIEWS.items() if time.time() - t > PREVIEW_SECONDS]:
                        del _PREVIEWS[k]
        try:                              # this thread's own loop: the request's may be gone
            asyncio.run(_audit(user, "action_end", where, end))
        except Exception:
            pass

    threading.Thread(target=work, daemon=True, name=f"action-{run.id}").start()
    return {"run": run.summary()}


@router.get("/runs")
async def runs(caller: dict = Depends(require_admin)):
    with _RUNS_LOCK:
        items = list(_RUNS.values())
    return {"runs": [r.summary() for r in reversed(items)]}


def _get(run_id: str) -> _Run:
    with _RUNS_LOCK:
        run = _RUNS.get(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="No such run (runs are forgotten when the Console restarts).")
    return run


@router.get("/runs/{run_id}")
async def run_detail(run_id: str, caller: dict = Depends(require_admin)):
    return {"run": _get(run_id).detail()}


@router.post("/runs/{run_id}/cancel")
async def cancel(run_id: str, caller: dict = Depends(require_admin)):
    run = _get(run_id)
    if run.status == "running" and not run.cancel.is_set():
        run.cancel.set()                      # the run's thread records how it ended
        await _audit(caller.get("username") or "?", "action_cancel", run.site or "hub",
                     {"action": run.action["name"], "run": run.id})
    return {"run": run.summary()}


_TYPES = {".md": "text/markdown; charset=utf-8", ".json": "application/json", ".csv": "text/csv; charset=utf-8"}


@router.get("/files/{name}")
async def download(name: str, caller: dict = Depends(require_admin)):
    """A file an action wrote (the usage report), by its bare name."""
    actions, _, why = _nomad_actions()
    if actions is None:
        raise HTTPException(status_code=503, detail=why)
    def read():
        with actions.open_report_file(name) as f:
            data = f.read(MAX_FILE + 1)
        if len(data) > MAX_FILE:
            raise ValueError("too large to offer here")
        return data
    try:
        data = await asyncio.to_thread(read)
    except (ValueError, OSError):
        raise HTTPException(status_code=404, detail="No such report file.") from None
    await _audit(caller.get("username") or "?", "action_download", "hub", {"file": name[:200]})
    ext = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""
    safe = "".join(c for c in name if c.isascii() and (c.isalnum() or c in "._-")) or "report"
    return Response(content=data, media_type=_TYPES.get(ext, "application/octet-stream"),
                    headers={"Content-Disposition": f'attachment; filename="{safe}"',
                             "X-Content-Type-Options": "nosniff"})
