"""Account requests (fix 102; nomad 1.42.0 where the Console runs): a lab's
PI asks Research Computing for accounts for their students, and the request
is kept, with what became of each account.

    GET  /api/v1/lab/accounts            a lab's requests and the clusters to ask
                                         on (?group=: the caller's lab; staff any)
    POST /api/v1/lab/accounts/check      the lab's PI: who each NetID, address or
                                         name is (the campus directory), from text
                                         or a table: {group, text?, file?: {name, data}}
    POST /api/v1/lab/accounts/request    the lab's PI asks: {group, sites, netids, note?}
    POST /api/v1/lab/accounts/withdraw   the lab's PI takes back one still asked
                                         for: {request, netid, site}
    GET  /api/v1/lab/accounts/all        staff: every lab's requests, open first
                                         (?q=: any age, by number, NetID, name, lab or PI)
    POST /api/v1/lab/accounts/close      staff: accounts of a request made, or not
                                         (and why): {request, items, state, note?}
    GET  /api/v1/lab/accounts/report     staff: a period's requests and what became of
                                         them (?since=&until=&site=)
    GET  /api/v1/lab/accounts/report.csv staff: the same, one row per account (audited)

People ask for their own account (nomad 1.76.0, where [console.labs.accounts]
people_ask is on); their PI approves it, and it becomes the PI's request:

    GET  /api/v1/lab/accounts/mine       anyone: their accounts on each cluster, what is
                                         asked for them, their own asks (?brief=true: whether
                                         to offer it at all, and how many are open)
    GET  /api/v1/lab/accounts/labs       anyone, where people ask: the labs to name as theirs
                                         (each lab's key, name and its PIs' names: never a
                                         group's name, which often holds a NetID)
    POST /api/v1/lab/accounts/ask        anyone: {lab (its key), sites, note?}: their own ask,
                                         to the PI
    POST /api/v1/lab/accounts/ask/withdraw  the person who asked: {ask}
    POST /api/v1/lab/accounts/ask/decide the lab's PI: {ask, approve, note?} (a note to say
                                         why not): approved, it goes to research computing

Each request has a number, as a ticket system's (fix 108; nomad 1.44.0):
REQ-0012, ``ref`` in each request ([console.tickets] prefix). With an older
nomad there is no ``ref`` (the page shows #12), no search and no report.

Only someone who leads the lab asks (its PI as My lab sees them, a staff
member for their own lab included, in the PI view or not), never an
administrator for someone else's lab and never in View as: what a lab asks
for is its PI's to ask. The NetIDs asked for are looked up again when sent,
so what is kept is what the directory says, not what the page said. Each
request and each close is in the audit log before it is kept, and emailed
(to staff, ``notify``; to the PI as the lab check's emails go). The requests
are nomad's own records (nomad.account_requests, lab_check.db beside
combined.db), the same `nomad lab accounts` reads and writes. nomad makes
no account.
"""
from __future__ import annotations

import base64
import binascii
import json
import logging
import re
import threading
import time
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from nomad.console.app.api.routes.branding import words
from nomad.console.app.services.access import require_user

router = APIRouter()
log = logging.getLogger(__name__)

STAFF = ("admin", "operator")
_GROUP = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.$-]{0,63}")
_NETID = re.compile(r"[a-z0-9][a-z0-9._-]{0,31}")
_SITE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
NEED = "Account requests come with nomad 1.42.0. Upgrade nomad in the Console's environment and restart the Console."
NEED_NUMBERS = ("Request numbers, the search and the report come with nomad 1.44.0. Upgrade nomad in the Console's "
                "environment and restart the Console.")
CHECKS_PER_HOUR = 40           # a PI's checks against the directory, per hour
_checks: dict = {}
_checks_lock = threading.Lock()
LABS_FOR = 600                 # seconds the labs people choose from are kept before read again
_labs_kept: dict = {}
_labs_lock = threading.Lock()


def _ar():
    try:
        from nomad import account_requests, directory
        return account_requests, directory
    except ImportError:
        raise HTTPException(status_code=503, detail=NEED) from None


def _context():
    """(A, D, config, the lab check's settings (its emails), the requests'
    settings, the combined database read-only (None without one), where the
    requests are kept)."""
    import os

    from nomad import lab_check as L
    from nomad.config import load_config

    from nomad.console.app.services import condos as condo_svc
    from nomad.console.app.services.database import get_combined_db_path
    A, D = _ar()
    config = load_config() or {}
    report, problem = None, None
    try:
        report, problem = condo_svc.load_settings()
        if problem:
            report = None
    except Exception as exc:           # noqa: BLE001 -- no report.toml: the check's own mail settings
        problem = str(exc)
    cs = L.settings(config, report, problem)
    conn = None
    path = get_combined_db_path()
    if os.path.exists(str(path)):
        from nomad.facts import open_readonly
        conn = open_readonly(path)
    return A, D, config, cs, A.settings(config), conn, L.db_path(cs, condo_svc.config_path())


def _numbered(A) -> bool:
    """nomad 1.44.0 or later: requests have numbers (REQ-0012), a search and a report."""
    return hasattr(A, "find") and hasattr(A, "report")


def _requests(A, rec, s, **kw) -> list:
    return A.requests(rec, s=s, **kw) if _numbered(A) else A.requests(rec, **kw)


def _close(c):
    try:
        if c is not None:
            c.close()
    except Exception:                  # noqa: BLE001
        pass


def _led(conn, config: dict, username: str) -> set:
    """The labs ``username`` leads, as My lab sees them ([console.labs]
    group_pattern and leads; a group the hub's groups reading has)."""
    if conn is None or not username:
        return set()
    from nomad.config.access import access_from, members_lookup, workstation_tags
    acc = access_from(config, log=False)
    exists, _ = members_lookup(conn)
    return set(acc.lab_groups(username, exists, workstation_tags(conn)))


def _sites(A, s, conn) -> list:
    return list(s.sites) or A.sites_with_nodes(conn)


def _me(caller: dict) -> str:
    return (caller.get("username") or "").strip().lower()


def _report():
    """report.toml's settings (the condos), as the lab check reads them; None when they can't be read."""
    from nomad.console.app.services import condos as condo_svc
    try:
        report, problem = condo_svc.load_settings()
        return None if problem else report
    except Exception:                  # noqa: BLE001 -- no report.toml: labs without their condos
        return None


def _lab_choices(D, config, cs, conn) -> tuple[list, dict]:
    """(the labs a person may name as theirs, as account_requests.lab_choices
    says them; {lab: its PIs' NetIDs}), kept LABS_FOR seconds: working
    them out reads the groups and the condos."""
    from nomad import account_requests as A
    from nomad import lab_check as L
    now = time.monotonic()
    with _labs_lock:
        got = _labs_kept.get("labs")
        if got and now - got[0] < LABS_FOR:
            return got[1], got[2]
    labs = L.labs(conn, config, _report(), cs, alone=True) if conn is not None else []
    leaders = sorted({n for lab in labs for n in lab.leaders})
    names: dict = {}
    try:
        names = D.Directory(D.settings(config)).by_netids(leaders) if leaders else {}
    except Exception:                  # noqa: BLE001 -- the directory down: their NetIDs instead
        names = {}
    for n in leaders:
        if not names.get(n):
            got_name, _ = L.name_of(n, cs)
            if got_name:
                names[n] = " ".join(got_name)
    choices = A.lab_choices(labs, names)
    pis = {lab.group: list(lab.leaders) for lab in labs}
    with _labs_lock:
        _labs_kept["labs"] = (now, choices, pis)
    return choices, pis


def _key(group: str) -> str:
    """A lab as a person's page names it: not its group's name, which often
    holds its PI's NetID."""
    import hashlib
    return hashlib.sha256(("nomad-lab:" + group).encode()).hexdigest()[:16]


def _shown(choices: list) -> list:
    """The labs a person picks from: each one's key, name and PIs' names;
    only those whose PIs all have a name (a NetID isn't shown)."""
    return [{"key": _key(c["lab"]), "label": c["label"], "pis": c["pis"]} for c in choices if c.get("named")]


def _people_ask(s) -> bool:
    return bool(s.enabled and getattr(s, "people_ask", False))


def _pi_only(caller: dict, group: str, led: set):
    if caller.get("view_as_by"):
        raise HTTPException(status_code=403, detail="Viewing as someone is read only.")
    if group not in led:
        raise HTTPException(status_code=403, detail=(
            "What a lab asks for is its PI's to ask: only the lab's PI sends a request."
            if caller.get("role") in STAFF else "That is not a lab you lead."))


async def _audit(who: str, action: str, target: str, details: dict):
    from nomad.console.app.models.activity import log_action
    try:
        await log_action(who, action, target, json.dumps(details))
    except Exception as e:
        log.error("%s not kept, the audit log could not be written: %s", action, e)
        raise HTTPException(status_code=503, detail="The audit log can't be written just now, so nothing was kept.")


def _directory_error(D, exc) -> HTTPException:
    return HTTPException(status_code=503, detail=f"The campus directory can't be asked just now: {exc}")


@router.get("")
async def lab_accounts(group: str | None = Query(None, max_length=64), caller: dict = Depends(require_user)):
    """A lab's requests, newest first, and where its PI may ask. Without
    ?group=, those of each lab the caller leads. Its PI and staff only."""
    if group is not None and not _GROUP.fullmatch(group):
        raise HTTPException(status_code=400, detail="Not a lab's group name.")
    staff = caller.get("role") in STAFF

    def work():
        A, D, config, cs, s, conn, rec_path = _context()
        try:
            led = _led(conn, config, _me(caller))
            if group is not None and not staff and group not in led:
                raise HTTPException(status_code=403, detail="That is not a lab you lead.")
            out = {"on": s.enabled, "sites": _sites(A, s, conn) if s.enabled else [], "most": s.most,
                   "labs": []}
            if not s.enabled:
                return out
            if _people_ask(s):
                out["people_ask"] = True
            rec = A.open_records(rec_path)
            try:
                for g in ([group] if group is not None else sorted(led)):
                    # leads: its PI's card, shown read only under View as (fix 107)
                    asks = A.asks(rec, lab=g, s=s) if hasattr(A, "asks") else []
                    if asks:
                        have = A.has_account(conn, sorted({a["netid"] for a in asks if a["state"] == "waiting"}),
                                             _sites(A, s, conn))
                        for a in asks:
                            a["has"] = have.get(a["netid"], []) if a["state"] == "waiting" else []
                    reqs = _requests(A, rec, s, lab=g)
                    # A request that was someone's own ask, approved (nomad 1.76.0): its note is theirs.
                    approved = {a["id"] for a in asks if a["state"] == "approved"}
                    for r in reqs:
                        if r["id"] in approved:
                            r["their_own"] = True
                    out["labs"].append({"lab": g, "may_ask": g in led and not caller.get("view_as_by"),
                                        "leads": g in led, "requests": reqs,
                                        **({"asks": asks} if asks or _people_ask(s) else {})})
            finally:
                _close(rec)
            return out
        finally:
            _close(conn)
    return await run_in_threadpool(work)


class Upload(BaseModel):
    name: str = Field(..., max_length=200)
    data: str = Field(..., max_length=2_800_000)       # base64 of at most 2 MB


class Check(BaseModel):
    group: str = Field(..., max_length=64)
    text: str = Field("", max_length=60_000)
    file: Upload | None = None


def _rate(who: str):
    """A PI's checks against the directory: CHECKS_PER_HOUR an hour."""
    now = time.monotonic()
    with _checks_lock:
        recent = [t for t in _checks.get(who, []) if now - t < 3600]
        if len(recent) >= CHECKS_PER_HOUR:
            raise HTTPException(status_code=429, detail="That is many checks in an hour: try again a little later.")
        recent.append(now)
        _checks[who] = recent


@router.post("/check")
async def lab_accounts_check(body: Check, caller: dict = Depends(require_user)):
    """Who each NetID, address or name is, before anything is sent: found
    (with their name), several of that name, not found; where nomad sees
    them with an account already; already asked for. Nothing is kept but a
    count in the audit log."""
    if not _GROUP.fullmatch(body.group):
        raise HTTPException(status_code=400, detail="Not a lab's group name.")
    who = _me(caller)

    def work():
        A, D, config, cs, s, conn, rec_path = _context()
        try:
            if not s.enabled:
                raise HTTPException(status_code=409, detail="Account requests are off.")
            _pi_only(caller, body.group, _led(conn, config, who))
            _rate(who)
            text = body.text or ""
            if body.file is not None:
                try:
                    data = base64.b64decode(body.file.data, validate=True)
                except (binascii.Error, ValueError):
                    raise HTTPException(status_code=400, detail="The file didn't arrive whole: try it again.") from None
                try:
                    text += "\n" + A.table_text(body.file.name, data)
                except A.RequestError as e:
                    raise HTTPException(status_code=400, detail=str(e)) from None
            entries = A.parse_text(text, cs.mail_domain)
            if not entries:
                raise HTTPException(status_code=400, detail=f"No {words()['username']}s or names in it.")
            if len(entries) > s.most * 2:
                raise HTTPException(status_code=400, detail=f"{len(entries)} lines: {s.most} people at most in one request.")
            try:
                d = D.Directory(D.settings(config))
                rec = A.open_records(rec_path)
                try:
                    rows = A.resolve(entries, d, conn, rec, _sites(A, s, conn))
                finally:
                    _close(rec)
            except D.DirectoryError as e:
                raise _directory_error(D, e) from None
            return rows
        finally:
            _close(conn)
    rows = await run_in_threadpool(work)
    counts: dict = {}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    await _audit(who, "lab_accounts_check", body.group, {"looked_up": len(rows), **counts,
                                                         **({"file": True} if body.file else {})})
    return {"rows": rows}


class Ask(BaseModel):
    group: str = Field(..., max_length=64)
    sites: list[str] = Field(..., min_length=1, max_length=20)
    netids: list[str] = Field(..., min_length=1, max_length=500)
    note: str | None = Field(None, max_length=600)


@router.post("/request")
async def lab_accounts_request(body: Ask, caller: dict = Depends(require_user)):
    """The lab's PI asks for accounts: each NetID looked up again (one the
    directory doesn't have is refused), the request kept once the audit log
    has it, and staff emailed."""
    if not _GROUP.fullmatch(body.group):
        raise HTTPException(status_code=400, detail="Not a lab's group name.")
    netids = []
    for x in body.netids:
        n = (x or "").strip().lower()
        if not _NETID.fullmatch(n):
            raise HTTPException(status_code=400, detail=f"Not a {words()['username']}.")
        if n not in netids:
            netids.append(n)
    sites = sorted({x.strip() for x in body.sites})
    if not all(_SITE.fullmatch(x) for x in sites):
        raise HTTPException(status_code=400, detail="Not a cluster.")
    who = _me(caller)

    def looked_up():
        A, D, config, cs, s, conn, rec_path = _context()
        try:
            if not s.enabled:
                raise HTTPException(status_code=409, detail="Account requests are off.")
            _pi_only(caller, body.group, _led(conn, config, who))
            allowed = _sites(A, s, conn)
            bad = [x for x in sites if x not in allowed]
            if bad:
                raise HTTPException(status_code=400, detail=f"{', '.join(bad)}: not a cluster accounts are asked for here.")
            if len(netids) > s.most:
                raise HTTPException(status_code=400, detail=f"{len(netids)} people: {s.most} at most in one request.")
            try:
                names = D.Directory(D.settings(config)).by_netids(netids)
            except D.DirectoryError as e:
                raise _directory_error(D, e) from None
            missing = [n for n in netids if not names.get(n)]
            if missing:
                raise HTTPException(status_code=400, detail=f"Not in the campus directory: {', '.join(missing)}.")
            return A, config, cs, s, rec_path, allowed, [{"netid": n, "name": names[n]} for n in netids]
        finally:
            _close(conn)
    A, config, cs, s, rec_path, allowed, people = await run_in_threadpool(looked_up)
    await _audit(who, "lab_accounts_request", body.group, {"sites": sites, "netids": netids,
                                                           **({"pi_view": True} if caller.get("pi_view") else {})})

    def keep():
        rec = A.open_records(rec_path, write=True)
        try:
            req = A.ask(rec, body.group, people, sites, s, by=who, as_role="pi", note=body.note, allowed_sites=allowed)
        finally:
            rec.close()
        req["email"] = (A.tell_staff(config, cs, s, req) if hasattr(A, "tell_staff")    # fix 153: nomad 1.68.0
                        else "not sent: the Console needs nomad 1.68.0 or later")
        return req
    try:
        req = await run_in_threadpool(keep)
    except A.RequestError as e:
        raise HTTPException(status_code=400, detail=str(e)) from None
    ref = req.get("ref") or f"#{req['id']}"
    if req["email"] != "sent":
        log.warning("account request %s kept; the email to staff: %s", ref, req["email"])
    # Its number, now it has one (fix 108): the audit log found by it too. The
    # request is kept already, so a log that can't be written now loses only this line.
    try:
        from nomad.console.app.models.activity import log_action
        await log_action(who, "lab_accounts_requested", body.group,
                         json.dumps({"ref": ref, "request": req["id"], "accounts": len(req["rows"]),
                                     "email": req["email"]}))
    except Exception as e:             # noqa: BLE001
        log.error("account request %s: its number not in the audit log: %s", ref, e)
    return {"status": "sent", "request": req}


class Withdraw(BaseModel):
    request: int = Field(..., ge=1)
    netid: str = Field(..., max_length=32)
    site: str = Field(..., max_length=64)


@router.post("/withdraw")
async def lab_accounts_withdraw(body: Withdraw, caller: dict = Depends(require_user)):
    """The lab's PI takes back an account still asked for."""
    netid = body.netid.strip().lower()
    if not _NETID.fullmatch(netid) or not _SITE.fullmatch(body.site):
        raise HTTPException(status_code=400, detail="Not an account of a request.")
    who = _me(caller)

    def check():
        A, D, config, cs, s, conn, rec_path = _context()
        try:
            rec = A.open_records(rec_path)
            try:
                req = A.request_of(rec, body.request) if rec is not None else None
            finally:
                _close(rec)
            if req is None:
                raise HTTPException(status_code=404, detail="No such request.")
            _pi_only(caller, req["lab"], _led(conn, config, who))
            return A, s, rec_path, req
        finally:
            _close(conn)
    A, s, rec_path, req = await run_in_threadpool(check)
    await _audit(who, "lab_accounts_withdraw", req["lab"], {"request": body.request, "netid": netid, "site": body.site,
                                                            **_ref(A, s, body.request)})

    def keep():
        rec = A.open_records(rec_path, write=True)
        try:
            if _numbered(A):
                return A.close(rec, body.request, netid, body.site, "withdrawn", by=who, s=s)
            return A.close(rec, body.request, netid, body.site, "withdrawn", by=who)
        finally:
            rec.close()
    try:
        row = await run_in_threadpool(keep)
    except A.RequestError as e:
        raise HTTPException(status_code=400, detail=str(e)) from None
    return {"status": "withdrawn", "account": row}


def _ref(A, s, number: int) -> dict:
    """{"ref": "REQ-0012"} for an audit entry; nothing with an older nomad."""
    return {"ref": A.ref_of(number, s)} if _numbered(A) else {}


def _staff(caller: dict = Depends(require_user)) -> dict:
    """Staff only: as a dependency, so anyone else is refused before
    what they sent is read."""
    if caller.get("role") not in STAFF:
        raise HTTPException(status_code=403, detail=f"For {words()['staff']}.")
    return caller


@router.get("/all")
async def lab_accounts_all(days: int = Query(90, ge=1, le=730), q: str | None = Query(None, max_length=80),
                           caller: dict = Depends(_staff)):
    """Every lab's requests of the last ``days`` (open ones whatever their
    age), open first; each account still asked for says where nomad sees
    it already (its groups reading, a login, a job): likely made. ``q``:
    instead, the requests of any age found by their number (REQ-0012, #12,
    12), a NetID, a name, a lab or the PI who asked (fix 108; nomad 1.44.0)."""
    q = " ".join((q or "").split()) or None

    def work():
        A, D, config, cs, s, conn, rec_path = _context()
        try:
            if q is not None and not _numbered(A):
                raise HTTPException(status_code=503, detail=NEED_NUMBERS)
            rec = A.open_records(rec_path)
            try:
                if q is not None:
                    got, older = A.find(rec, q, s), []
                else:
                    got = _requests(A, rec, s, days=days)
                    older = [r for r in _requests(A, rec, s, open_only=True, days=3650)
                             if r["id"] not in {x["id"] for x in got}]
            finally:
                _close(rec)
            reqs = got + older
            waiting = sorted({p["netid"] for r in reqs for p in r["people"] if p["state"] == "asked"})
            seen = A.has_account(conn, waiting) if waiting else {}
            for r in reqs:
                for p in r["people"]:
                    if p["state"] == "asked":
                        p["seen"] = p["site"] in seen.get(p["netid"], [])
            if q is None:
                reqs.sort(key=lambda r: (r["open"] == 0, -r["id"]))
            ds = D.settings(config)
            rec = A.open_records(rec_path)
            try:
                waiting_asks = A.asks(rec, state="waiting", s=s) if hasattr(A, "asks") else []
            finally:
                _close(rec)
            return {"on": s.enabled, "sites": _sites(A, s, conn) if s.enabled else [], "notify": list(s.notify),
                    "people_ask": _people_ask(s), "asks_waiting": waiting_asks,
                    "reviewing": cs.reviewing, "problems": list(s.problems) + list(ds.problems),
                    "directory": bool(ds.on), "requests": reqs, "numbered": _numbered(A),
                    "example": A.ref_of(12, s) if _numbered(A) else "#12", "q": q,
                    "most": getattr(A, "FIND_MOST", None) if q is not None else None}
        finally:
            _close(conn)
    return await run_in_threadpool(work)


class Item(BaseModel):
    netid: str = Field(..., max_length=32)
    site: str = Field(..., max_length=64)


class Close(BaseModel):
    request: int = Field(..., ge=1)
    items: list[Item] = Field(..., min_length=1, max_length=500)
    state: str = Field(..., max_length=16)
    note: str | None = Field(None, max_length=600)


@router.post("/close")
async def lab_accounts_close(body: Close, caller: dict = Depends(_staff)):
    """Staff made accounts of a request, or won't (a note says why): all of
    them closed, or none; then one email to the PI."""
    if body.state not in ("made", "not_made"):
        raise HTTPException(status_code=400, detail="Made, or not made.")
    items = []
    for i in body.items:
        n = i.netid.strip().lower()
        if not _NETID.fullmatch(n) or not _SITE.fullmatch(i.site):
            raise HTTPException(status_code=400, detail="Not an account of a request.")
        if (n, i.site) not in items:
            items.append((n, i.site))
    A, _ = _ar()
    note = A.clean_note(body.note)
    if body.state == "not_made" and not note:
        raise HTTPException(status_code=400, detail="Say why, in a note.")
    who = _me(caller)

    def check():
        A, D, config, cs, s, conn, rec_path = _context()
        _close(conn)
        rec = A.open_records(rec_path)
        try:
            req = A.request_of(rec, body.request) if rec is not None else None
            if req is None:
                raise HTTPException(status_code=404, detail="No such request.")
            rows = rec.execute("SELECT netid, site, state FROM account_request_people WHERE request = ?",
                               (body.request,)).fetchall()
            have = {(r["netid"], r["site"]): r["state"] for r in rows}
        finally:
            _close(rec)
        for n, site in items:
            if (n, site) not in have:
                raise HTTPException(status_code=400, detail=f"{n} on {site} is not in request #{body.request}.")
            if have[(n, site)] != "asked":
                raise HTTPException(status_code=400, detail=f"{n} on {site}: already closed ({A.SAID[have[(n, site)]]}).")
        return A, config, cs, s, rec_path, req
    A, config, cs, s, rec_path, req = await run_in_threadpool(check)
    await _audit(who, "lab_accounts_close", req["lab"], {"request": body.request, "state": body.state, "note": note,
                                                         "accounts": [f"{n}@{site}" for n, site in items],
                                                         **_ref(A, s, body.request)})

    def keep():
        rec = A.open_records(rec_path, write=True)
        try:
            more = {"s": s} if _numbered(A) else {}
            done = [A.close(rec, body.request, n, site, body.state, by=who, note=note, **more) for n, site in items]
            person = A.person_of(rec, body.request, s) if hasattr(A, "person_of") else None
        finally:
            rec.close()
        email = A.tell_pi(config, cs, s, req, done)
        # A person's own ask, approved by the PI (nomad 1.76.0): they hear too.
        told = A.tell_person(config, cs, s, person, [d for d in done if d["netid"] == person["netid"]]) \
            if person is not None else None
        return done, email, told
    try:
        done, email, told = await run_in_threadpool(keep)
    except A.RequestError as e:
        raise HTTPException(status_code=400, detail=str(e)) from None
    return {"status": body.state, "accounts": done, "email": email,
            **({"email_person": told} if told is not None else {})}


# --- the report (fix 108; nomad 1.44.0) -------------------------------------------------

def _period(since: str | None, until: str | None) -> tuple[date, date, datetime, datetime]:
    """(first day, last day, from, to before): ``until`` included; by default the last year."""
    try:
        last = date.fromisoformat(until) if until else date.today()
        first = date.fromisoformat(since) if since else last - timedelta(days=365)
    except ValueError:
        raise HTTPException(status_code=400, detail="A day, like 2026-07-01.") from None
    if first > last:
        raise HTTPException(status_code=400, detail="The period starts after it ends.")
    if (last - first).days > 3660:
        raise HTTPException(status_code=400, detail="Ten years at most.")
    return (first, last, datetime.combine(first, datetime.min.time()),
            datetime.combine(last + timedelta(days=1), datetime.min.time()))


def _site_arg(site: str | None) -> str | None:
    if site is not None and not _SITE.fullmatch(site):
        raise HTTPException(status_code=400, detail="Not a cluster.")
    return site or None


def _reported(since, until, site, rows: bool):
    A, D, config, cs, s, conn, rec_path = _context()
    _close(conn)
    if not _numbered(A):
        raise HTTPException(status_code=503, detail=NEED_NUMBERS)
    first, last, t0, t1 = _period(since, until)
    rec = A.open_records(rec_path)
    try:
        got = A.records(rec, t0, t1, site, s) if rows else A.report(rec, t0, t1, site, s)
    finally:
        _close(rec)
    return A, first, last, got


@router.get("/report")
async def lab_accounts_report(since: str | None = Query(None, max_length=10), until: str | None = Query(None, max_length=10),
                              site: str | None = Query(None, max_length=64), caller: dict = Depends(_staff)):
    """The requests asked in a period and what became of each account as of
    now: in all, by cluster, lab and month; days from asked to made; what is
    still to make now. ``until`` is included; by default the last year."""
    site = _site_arg(site)
    _, first, last, r = await run_in_threadpool(_reported, since, until, site, False)
    return {**r, "first_day": first.isoformat(), "last_day": last.isoformat()}


@router.get("/report.csv")
async def lab_accounts_report_csv(since: str | None = Query(None, max_length=10),
                                  until: str | None = Query(None, max_length=10),
                                  site: str | None = Query(None, max_length=64), caller: dict = Depends(_staff)):
    """The same period as one row per account, for a spreadsheet. It names
    people, so the download is in the audit log (how many rows, not who)."""
    site = _site_arg(site)
    A, first, last, rows = await run_in_threadpool(_reported, since, until, site, True)
    await _audit(_me(caller), "lab_accounts_export", site or "all clusters",
                 {"since": first.isoformat(), "until": last.isoformat(), "rows": len(rows)})
    name = f"account-requests-{first.isoformat()}-to-{last.isoformat()}" + (f"-{site}" if site else "") + ".csv"
    return Response(content="\ufeff" + A.csv_text(rows), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})


# --- people ask for their own account (nomad 1.76.0) ------------------------------------

DEMO_MAIL = "demo"             # what an email "did" in the demo, which sends none


def _demo() -> bool:
    """The Console runs `nomad demo`'s made-up world: no email goes anywhere."""
    try:
        from nomad.console.app.core.config import settings
        return bool(settings.DEMO)
    except Exception:                  # noqa: BLE001
        return False


def _directory_name(D, config, who: str) -> str | None:
    try:
        return (D.Directory(D.settings(config)).by_netids([who]) or {}).get(who)
    except Exception as exc:           # noqa: BLE001
        raise _directory_error(D, exc) from None


def brief_for(who: str) -> dict:
    """Whether ``who`` may ask for their own account here (``ask``), and how
    many of theirs are open: asks waiting for their PI, accounts asked for
    and not yet made. Cheap: only the requests' own small database."""
    A, D, config, cs, s, conn, rec_path = _context()
    _close(conn)
    if not s.enabled or not who:
        return {"on": False, "ask": False, "open": 0, "any": False}
    rec = A.open_records(rec_path)
    try:
        reqs = A.for_person(rec, who, s) if hasattr(A, "for_person") else []
        mine = A.asks(rec, netid=who, s=s) if hasattr(A, "asks") else []
    finally:
        _close(rec)
    open_ = sum(1 for a in mine if a["state"] == "waiting") + \
        sum(1 for r in reqs for x in r["accounts"] if x["state"] == "asked")
    return {"on": True, "ask": _people_ask(s), "open": open_, "any": bool(reqs or mine)}


def waiting_for_pi(who: str) -> int:
    """How many of their labs' members' own asks wait for ``who``, a PI
    (nomad 1.82.0, the menu's sign on Members). 0 for anyone who leads no lab."""
    A, D, config, cs, s, conn, rec_path = _context()
    try:
        if not s.enabled or not who or not hasattr(A, "asks"):
            return 0
        led = _led(conn, config, who)
        if not led:
            return 0
        rec = A.open_records(rec_path)
        try:
            return sum(1 for g in sorted(led) for a in A.asks(rec, lab=g, s=s) if a["state"] == "waiting")
        finally:
            _close(rec)
    finally:
        _close(conn)


@router.get("/mine")
async def lab_accounts_mine(brief: bool = Query(False), caller: dict = Depends(require_user)):
    """The caller's accounts: on each cluster accounts are asked for on,
    whether nomad sees theirs (``have``), what a PI asked for them
    (``requests``: only their own accounts in each), and their own asks.
    ``ask``: whether they may ask for one themselves. ``brief``: only
    whether to offer the page, and how many are open (for the menu)."""
    who = _me(caller)
    if brief:
        return await run_in_threadpool(brief_for, who)

    def work():
        A, D, config, cs, s, conn, rec_path = _context()
        try:
            ask = _people_ask(s)
            out = {"on": bool(s.enabled), "ask": ask, "welcome": getattr(s, "welcome", "") or None,
                   "sites": [], "have": [], "requests": [], "asks": []}
            if not s.enabled or not who:
                return out
            rec = A.open_records(rec_path)
            try:
                reqs = A.for_person(rec, who, s) if hasattr(A, "for_person") else []
                mine = A.asks(rec, netid=who, s=s) if hasattr(A, "asks") else []
            finally:
                _close(rec)
            open_ = sum(1 for a in mine if a["state"] == "waiting") + \
                sum(1 for r in reqs for x in r["accounts"] if x["state"] == "asked")
            sites = _sites(A, s, conn)
            choices, _ = _lab_choices(D, config, cs, conn) if (mine or reqs) else ([], {})
            label = {c["lab"]: c["label"] for c in choices if c.get("named")}
            # A lab by its name, not its group's (which often holds its PI's NetID);
            # who decided, not said: the lab's name says whose.
            for x in mine + reqs:
                x["lab_label"] = label.get(x.pop("lab"), "your PI's lab")
                x.pop("decided_by", None)
            out.update(sites=sites, have=A.has_account(conn, [who], sites).get(who, []), requests=reqs, asks=mine,
                       open=open_)
            return out
        finally:
            _close(conn)
    return await run_in_threadpool(work)


@router.get("/labs")
async def lab_accounts_labs(caller: dict = Depends(require_user)):
    """The labs a person may name as theirs when asking for an account: each
    lab's name and its PIs' names (not the labs they lead themselves)."""
    who = _me(caller)

    def work():
        A, D, config, cs, s, conn, rec_path = _context()
        try:
            if not _people_ask(s):
                raise HTTPException(status_code=409, detail="People don't ask for their own accounts here: "
                                                            "their PI asks for them.")
            choices, _ = _lab_choices(D, config, cs, conn)
            mine = _led(conn, config, who)
            shown = _shown([c for c in choices if c["lab"] not in mine])
            return {"labs": shown, "unnamed": sum(1 for c in choices if not c.get("named") and c["lab"] not in mine)}
        finally:
            _close(conn)
    return await run_in_threadpool(work)


class OwnAsk(BaseModel):
    lab: str = Field(..., max_length=16)          # its key, from GET /labs
    sites: list[str] = Field(..., min_length=1, max_length=20)
    note: str | None = Field(None, max_length=600)


@router.post("/ask")
async def lab_accounts_ask(body: OwnAsk, caller: dict = Depends(require_user)):
    """The caller asks for their own account, as a member of a lab: kept
    (with its number) once the audit log has it, and the lab's PI emailed.
    Nothing goes to research computing until the PI approves it."""
    if not re.fullmatch(r"[0-9a-f]{16}", body.lab):
        raise HTTPException(status_code=400, detail="Not a lab.")
    sites = sorted({x.strip() for x in body.sites})
    if not all(_SITE.fullmatch(x) for x in sites):
        raise HTTPException(status_code=400, detail="Not a cluster.")
    if caller.get("view_as_by"):
        raise HTTPException(status_code=403, detail="Viewing as someone is read only.")
    who = _me(caller)
    if not _NETID.fullmatch(who):
        raise HTTPException(status_code=400, detail=f"Your {words()['username']} isn't one an account can have.")

    def check():
        A, D, config, cs, s, conn, rec_path = _context()
        try:
            if not _people_ask(s):
                raise HTTPException(status_code=409, detail="People don't ask for their own accounts here: "
                                                            "their PI asks for them.")
            choices, pis = _lab_choices(D, config, cs, conn)
            group = next((c["lab"] for c in choices if c.get("named") and _key(c["lab"]) == body.lab), None)
            if group is None:
                raise HTTPException(status_code=400, detail="That isn't a lab you can name here.")
            if who in pis[group]:
                raise HTTPException(status_code=400, detail="You lead that lab: ask for accounts on its My lab page.")
            allowed = _sites(A, s, conn)
            bad = [x for x in sites if x not in allowed]
            if bad:
                raise HTTPException(status_code=400, detail=f"{', '.join(bad)}: not a cluster accounts are asked for here.")
            name = _directory_name(D, config, who)
            if not name:
                raise HTTPException(status_code=400, detail="You aren't in the campus directory, so an account "
                                                            "can't be asked for you here: ask research computing.")
            have = A.has_account(conn, [who], allowed).get(who, [])
            label = next(c["label"] for c in choices if c["lab"] == group)
            return A, config, cs, s, rec_path, allowed, name, have, label, pis[group], group
        finally:
            _close(conn)
    A, config, cs, s, rec_path, allowed, name, have, label, leaders, group = await run_in_threadpool(check)
    await _audit(who, "account_ask", group, {"sites": sites})

    def keep():
        rec = A.open_records(rec_path, write=True)
        try:
            a = A.ask_own(rec, who, name, group, sites, s, note=body.note, allowed_sites=allowed, have=have)
        finally:
            rec.close()
        return a, DEMO_MAIL if _demo() else A.tell_pi_of_ask(config, cs, s, a, label, leaders)
    try:
        a, email = await run_in_threadpool(keep)
    except A.RequestError as e:
        raise HTTPException(status_code=400, detail=str(e)[:1].upper() + str(e)[1:] + ".") from None
    if email != "sent":
        log.warning("account ask %s kept; the email to the PI: %s", a["ref"], email)
    try:
        from nomad.console.app.models.activity import log_action
        await log_action(who, "account_asked", group, json.dumps({"ref": a["ref"], "ask": a["id"], "email": email}))
    except Exception as e:             # noqa: BLE001 -- kept already: only its number is missing from the log
        log.error("account ask %s: its number not in the audit log: %s", a["ref"], e)
    a.pop("decided_by", None)
    a.pop("lab", None)
    return {"status": "waiting", "ask": {**a, "lab_label": label}, "email": email}


class AskNumber(BaseModel):
    ask: int = Field(..., ge=1)


@router.post("/ask/withdraw")
async def lab_accounts_ask_withdraw(body: AskNumber, caller: dict = Depends(require_user)):
    """The person takes back their own ask while it waits for the PI."""
    if caller.get("view_as_by"):
        raise HTTPException(status_code=403, detail="Viewing as someone is read only.")
    who = _me(caller)

    def check():
        A, D, config, cs, s, conn, rec_path = _context()
        _close(conn)
        rec = A.open_records(rec_path)
        try:
            a = A.ask_of(rec, body.ask, s) if rec is not None else None
        finally:
            _close(rec)
        if a is None or a["netid"] != who:
            raise HTTPException(status_code=404, detail="No such ask of yours.")
        return A, s, rec_path, a
    A, s, rec_path, a = await run_in_threadpool(check)
    await _audit(who, "account_ask_withdraw", a["lab"], {"ref": a["ref"]})

    def keep():
        rec = A.open_records(rec_path, write=True)
        try:
            return A.withdraw_ask(rec, body.ask, who, s)
        finally:
            rec.close()
    try:
        got = await run_in_threadpool(keep)
    except A.RequestError as e:
        raise HTTPException(status_code=400, detail=str(e)[:1].upper() + str(e)[1:] + ".") from None
    got.pop("decided_by", None)
    got.pop("lab", None)
    return {"status": "withdrawn", "ask": got}


class Decide(BaseModel):
    ask: int = Field(..., ge=1)
    approve: bool
    note: str | None = Field(None, max_length=600)


@router.post("/ask/decide")
async def lab_accounts_ask_decide(body: Decide, caller: dict = Depends(require_user)):
    """The lab's PI approves a person's ask (it goes to research computing
    as the PI's request, with its number, and research computing is
    emailed), or not (a note says why); the person is emailed either way."""
    who = _me(caller)
    if not body.approve:
        from nomad import account_requests as _A
        if not _A.clean_note(body.note):
            raise HTTPException(status_code=400, detail="Say why, in a note: the person reads it.")

    def check():
        A, D, config, cs, s, conn, rec_path = _context()
        try:
            rec = A.open_records(rec_path)
            try:
                a = A.ask_of(rec, body.ask, s) if rec is not None else None
            finally:
                _close(rec)
            if a is None:
                raise HTTPException(status_code=404, detail="No such ask.")
            _pi_only(caller, a["lab"], _led(conn, config, who))
            allowed = _sites(A, s, conn)
            have = A.has_account(conn, [a["netid"]], allowed).get(a["netid"], [])
            return A, config, cs, s, rec_path, a, allowed, have
        finally:
            _close(conn)
    A, config, cs, s, rec_path, a, allowed, have = await run_in_threadpool(check)
    await _audit(who, "account_ask_decide", a["lab"], {"ref": a["ref"], "approve": body.approve,
                                                       **({"pi_view": True} if caller.get("pi_view") else {})})

    def keep():
        rec = A.open_records(rec_path, write=True)
        try:
            got = A.decide(rec, body.ask, body.approve, who, s, note=body.note, allowed_sites=allowed, have=have)
        finally:
            rec.close()
        if _demo():
            return got, DEMO_MAIL if got["request"] else None, DEMO_MAIL
        staff = A.tell_staff(config, cs, s, got["request"]) if got["request"] else None
        return got, staff, A.tell_person(config, cs, s, got["ask"])
    try:
        got, staff, person = await run_in_threadpool(keep)
    except A.RequestError as e:
        raise HTTPException(status_code=400, detail=str(e)[:1].upper() + str(e)[1:] + ".") from None
    if got["request"]:
        try:
            from nomad.console.app.models.activity import log_action
            await log_action(who, "lab_accounts_requested", a["lab"],
                             json.dumps({"ref": a["ref"], "request": a["id"], "accounts": len(got["request"]["rows"]),
                                         "email": staff, "asked_by_them": True}))
        except Exception as e:         # noqa: BLE001
            log.error("account request %s: its number not in the audit log: %s", a["ref"], e)
    return {"status": "approved" if body.approve else "declined", "ask": got["ask"], "request": got["request"],
            "email": staff, "email_person": person}
