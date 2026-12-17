# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""Admin > Shell (nomad 1.69.0): a terminal on a machine, as its admin
account, for administrators only. app/services/shell.py says how it is kept
safe; [console.shell] in nomad.toml turns it on.

    GET  /api/admin/shell            the machines, my key, my shell, the settings
    GET  /api/admin/shell/status     whether each machine takes my key (no password needed)
    POST /api/admin/shell/key        set up my key (my Console password locks it)
    POST /api/admin/shell/key/relock my password changed elsewhere: the previous one, once
    POST /api/admin/shell/open       my password again: a one-time ticket for the terminal
    POST /api/admin/shell/end        end my shell
    WS   /api/admin/shell/ws         the terminal (the page's own origin; session and ticket in its first message)

Every HTTP route is for administrators (main.py: require_admin), never while
viewing as someone. The terminal's connection can't carry the sign-in header,
so it checks the same things itself.
"""

import asyncio
import json
import logging
import time
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket
from pydantic import BaseModel, Field

from nomad.console.app.api.routes import auth
from nomad.console.app.core.config import settings as console_settings
from nomad.console.app.services import shell as S
from nomad.console.app.services.access import require_admin

log = logging.getLogger(__name__)

router = APIRouter()
ws_router = APIRouter()


class PasswordRequest(BaseModel):
    password: str = Field(..., min_length=1, max_length=1024)


class KeyRequest(PasswordRequest):
    replace: bool = False


class RelockRequest(PasswordRequest):
    previous: str = Field(..., min_length=1, max_length=1024)


class OpenRequest(PasswordRequest):
    machine: str = Field(..., min_length=1, max_length=64)
    cols: int = Field(80, ge=10, le=500)
    rows: int = Field(24, ge=4, le=200)


def _config() -> dict:
    try:
        from nomad.config import load_config
        return load_config() or {}
    except Exception as exc:                     # noqa: BLE001 -- an unreadable nomad.toml: the shell is off
        log.warning("[console.shell] not read from nomad.toml: %s", type(exc).__name__)
        return {}


def _not_viewing(user: dict):
    if user.get("view_as_by"):
        raise HTTPException(status_code=403, detail="Viewing as someone is read only.")


async def _audit(user: str, action: str, target: str, details: dict, must: bool = False):
    from nomad.console.app.models.activity import log_action
    try:
        await log_action(user=user, action=action, target=target, details=json.dumps(details))
    except Exception as exc:                     # noqa: BLE001
        log.error("%s: the audit log could not be written: %s", action, exc)
        if must:
            raise HTTPException(status_code=503,
                                detail="The audit log can't be written just now, so no shell was opened.")


def _how_password(request: Request, name: str) -> str:
    return auth.confirm_how(request, auth._load_users().get(name))


async def _password_ok(request: Request, name: str, password: str) -> bool:
    """Their Console password: a local account's own, or the directory's
    (as fix 78's confirm). Raises when this Console can't ask for it."""
    record = auth._load_users().get(name)
    how = auth.confirm_how(request, record)
    if how != "password":
        raise HTTPException(status_code=409, detail=(
            "This Console can't ask for your password again (you sign in with the campus sign-in), "
            "so it can't lock or open a shell key for you."))
    if record.get("password_hash"):
        return await asyncio.to_thread(auth._verify_password, password, record["password_hash"], record["salt"])
    from nomad.console.app.services import auth_providers
    try:
        return await asyncio.to_thread(auth_providers.verify_password, name, password)
    except auth_providers.AuthUnavailable as exc:
        raise HTTPException(status_code=503, detail=f"Passwords can't be checked just now: {exc}")


_ONE_AT_A_TIME: dict[str, asyncio.Lock] = {}


def _turn(name: str) -> asyncio.Lock:
    """One password check at a time per administrator: a burst of guesses
    can't all pass the "three in a row" count before any of them is counted."""
    return _ONE_AT_A_TIME.setdefault(name, asyncio.Lock())


def _resting(name: str):
    left = S.rest_left(name)
    if left:
        minutes = left // 60 + 1
        raise HTTPException(status_code=429, detail=(
            f"Too many wrong passwords: the Shell page rests for {minutes} more "
            f"minute{'s' if minutes != 1 else ''}."))


async def _wrong(name: str, config: dict, cfg: S.ShellSettings, target: str, doing: str):
    """A wrong password: counted, written down, emailed to staff (no names).
    target: the machine, or "key"; doing: what it was for, in words."""
    count, resting = S.note_wrong(name)
    subject, text = S.alert_letter(doing, target if target != "key" else "shell key", count, resting, cfg.link)
    mailed = await asyncio.to_thread(S.send_alert, config, cfg, subject, text)
    await _audit(name, "shell_wrong_password", target, {"in_a_row": count, "rests": resting, "mail": mailed})
    if resting:
        raise HTTPException(status_code=429, detail=(
            f"That isn't your password. After {S.REST_AFTER} wrong ones in a row, the Shell page rests "
            f"for {S.REST_MINUTES} minutes; staff have been told."))
    raise HTTPException(status_code=403, detail="That isn't your password. Staff are told of each wrong one.")


@router.get("")
async def overview(request: Request, user: dict = Depends(require_admin)):
    _not_viewing(user)
    cfg = S.settings(_config())
    name = user["username"]
    session = S.SHELLS.current(name)
    return {
        "enabled": cfg.enabled,
        "available": S.available(),
        "problems": list(cfg.problems),
        "machines": [m.public() for m in cfg.machines.values()],
        "key": S.key_info(name),
        "can_have_key": _how_password(request, name) == "password",
        "session": session.public() if session else None,
        "rest_seconds": S.rest_left(name),
        "idle_minutes": cfg.idle_minutes,
        "max_hours": cfg.max_hours,
        "alerts_go_to_staff": bool(cfg.alert_to),
        "key_comment": f"{S.COMMENT} {name}",
    }


@router.get("/status")
async def status(fresh: bool = False, user: dict = Depends(require_admin)):
    """Whether each machine would take my key, asked without unlocking it
    (an answer is kept a minute; fresh: ask again now)."""
    _not_viewing(user)
    cfg = S.settings(_config())
    if not cfg.enabled:
        raise HTTPException(status_code=404, detail="The shell is off for this Console.")
    name = user["username"]
    limit = asyncio.Semaphore(8)

    async def one(m):
        async with limit:
            return m.name, await S.probe(m, name, fresh=fresh)

    pairs = await asyncio.gather(*(one(m) for m in cfg.machines.values()))
    return {"machines": dict(pairs)}


@router.post("/key")
async def set_up_key(req: KeyRequest, request: Request, user: dict = Depends(require_admin)):
    """My key for shells, made here and locked with my Console password."""
    _not_viewing(user)
    config = _config()
    cfg = S.settings(config)
    name = user["username"]
    if not S.available():
        raise HTTPException(status_code=503, detail="This Console lacks the cryptography package (pip install "
                                                    "'nomad-hpc[console]').")
    async with _turn(name):
        _resting(name)
        existing = S.key_info(name)
        if existing and not req.replace:
            raise HTTPException(status_code=409, detail=(
                "You have a key already. A new one replaces it: it then has to be installed again on every machine."))
        if not await _password_ok(request, name, req.password):
            await _wrong(name, config, cfg, "key", "set up a shell key")
        S.note_right(name)
        try:
            info = await asyncio.to_thread(S.make_key, name, req.password)
        except (OSError, S.ShellKeyError) as exc:
            raise HTTPException(status_code=503, detail=f"The key couldn't be made: {exc}")
        await _audit(name, "shell_key_made", "shell", {"fingerprint": info["fingerprint"], "replaced": bool(existing)})
    return {"key": info}


@router.post("/key/relock")
async def relock_key(req: RelockRequest, request: Request, user: dict = Depends(require_admin)):
    """My Console password changed somewhere else (the directory): the key,
    locked with the previous one, is locked with the current one."""
    _not_viewing(user)
    config = _config()
    cfg = S.settings(config)
    name = user["username"]
    async with _turn(name):
        _resting(name)
        if not S.key_info(name):
            raise HTTPException(status_code=404, detail="You have no key to relock: set one up.")
        if not await _password_ok(request, name, req.password):
            await _wrong(name, config, cfg, "key", "relock a shell key")
        try:
            info = await asyncio.to_thread(S.relock, name, req.previous, req.password)
        except S.WrongKeyPassword:
            await _wrong(name, config, cfg, "key", "relock a shell key (its previous password)")
        except (OSError, S.ShellKeyError) as exc:
            raise HTTPException(status_code=503, detail=f"The key couldn't be relocked: {exc}")
        S.note_right(name)
        await _audit(name, "shell_key_relocked", "shell", {"fingerprint": info["fingerprint"]})
    return {"key": info}


def _claims(request: Request) -> dict:
    header = request.headers.get("authorization") or ""
    payload = auth._verify_token(header[7:].strip()) if header[:7].lower() == "bearer " else None
    return payload or {}


@router.post("/open")
async def open_shell(req: OpenRequest, request: Request, user: dict = Depends(require_admin)):
    """My Console password: my key unlocked for one login. The answer's
    ticket opens the terminal (good once, for 30 seconds)."""
    _not_viewing(user)
    config = _config()
    cfg = S.settings(config)
    name = user["username"]
    if not cfg.enabled:
        raise HTTPException(status_code=404, detail="The shell is off for this Console.")
    machine = cfg.machines.get(req.machine)
    if machine is None:
        raise HTTPException(status_code=404, detail="No such machine in [console.shell] machines.")
    if not S.available():
        raise HTTPException(status_code=503, detail="This Console lacks the cryptography package.")
    async with _turn(name):
        _resting(name)
        current = S.SHELLS.current(name)
        if current:
            raise HTTPException(status_code=409, detail=(
                f"You have a shell open already, on {current.machine.name}. End it first."))
        if not S.key_info(name):
            raise HTTPException(status_code=409, detail="Set up your key first.")
        claims = _claims(request)
        if claims.get("act") is not None or not claims.get("sid"):
            raise HTTPException(status_code=403, detail="Viewing as someone is read only.")
        if not await _password_ok(request, name, req.password):
            await _wrong(name, config, cfg, machine.name, f"open a shell on {machine.name}")
        try:
            key = await asyncio.to_thread(S.unlock, name, req.password)
        except S.WrongKeyPassword:
            # The right Console password, but the key is locked with another:
            # the password was changed somewhere the Console couldn't relock it.
            raise HTTPException(status_code=409, detail={
                "code": "key_locked_with_previous",
                "text": ("Your key is still locked with your previous password (it was changed somewhere else). "
                         "Type the previous one once to move the key to your current password.")})
        except S.ShellKeyError as exc:
            raise HTTPException(status_code=503, detail=f"Your key can't be used: {exc}. Set up a new one.")
        S.note_right(name)
        await _audit(name, "shell_open", machine.name, {"as": machine.hop.text(),
                                                        "via": machine.via.text() if machine.via else None},
                     must=True)
        try:
            session = await S.SHELLS.open(name, machine, key, cfg, {
                "sid": claims["sid"], "gen": int(claims.get("gen") or 0), "end": auth._session_end(claims)},
                req.cols, req.rows)
        except S.ShellKeyError as exc:
            await _audit(name, "shell_end", machine.name, {"how": "not_started", "why": str(exc)})
            raise HTTPException(status_code=503, detail=f"The shell couldn't start: {exc}")
        finally:
            del key
    return {"ticket": session.ticket, "session": session.public()}


@router.post("/end")
async def end_shell(user: dict = Depends(require_admin)):
    session = S.SHELLS.current(user["username"])
    if session:
        await S.SHELLS.end(session, "ended")
    return {"ended": bool(session)}


# ── The terminal ──

def _same_origin(ws: WebSocket) -> bool:
    """Opened by the Console's own page: a browser always says which page
    opens a connection (Origin), and no other site's may."""
    origin = ws.headers.get("origin")
    if not origin:
        return False
    try:
        seen = urlsplit(origin).netloc.lower()
    except ValueError:
        return False
    allowed = {(ws.headers.get("host") or "").lower()}
    for extra in console_settings.CORS_ORIGINS or []:
        allowed.add(urlsplit(extra).netloc.lower())
    return bool(seen) and seen in allowed


def _who(token) -> tuple[dict | None, dict | None]:
    payload = auth._verify_token(token) if isinstance(token, str) else None
    if not payload or payload.get("act") is not None:
        return None, None
    who = auth.current_identity(payload)
    if not who or who.get("role") != "admin" or who.get("view_as_by"):
        return None, None
    return who, payload


async def _send_end(ws: WebSocket, session: S.ShellSession):
    how = session.how or "exited"
    text = S.ENDINGS.get(how, "The shell ended.")
    if how == "exited" and session.exit_code == 255:
        text = ("ssh couldn't log in, or the connection was lost. If it said \"Permission denied\", your key "
                "isn't set up on this machine yet; if it named a host key, the machine isn't known here.")
    try:
        await ws.send_text(json.dumps({"end": how, "text": text, "code": session.exit_code}))
    except Exception:                            # noqa: BLE001 -- the page has gone
        pass


@ws_router.websocket("/ws")
async def terminal(ws: WebSocket):
    from nomad.console.app.core.config import settings as _settings
    if not _same_origin(ws) or _settings.DEMO:   # a demo has no Shell, whatever it is set to (1.87.0)
        await ws.close(code=1008)                # before accepting: the handshake is refused (403)
        return
    await ws.accept()
    try:
        first = await asyncio.wait_for(ws.receive_text(), 10)
        hello = json.loads(first)
        if not isinstance(hello, dict):
            raise ValueError
    except Exception:                            # noqa: BLE001
        await ws.close(code=4400)
        return
    who, _payload = _who(hello.get("token"))
    session = S.SHELLS.take(hello.get("ticket"), who["username"]) if who else None
    if session is None:
        await ws.send_text(json.dumps({"end": "refused", "text": "This terminal's ticket isn't good (any more)."}))
        await ws.close(code=4403)
        return
    await ws.send_text(json.dumps({"ready": True, "session": session.public()}))

    async def output():
        while True:
            data = await session.read()
            if not data:
                return
            await ws.send_bytes(data)

    async def typing():
        while True:
            message = await ws.receive()
            if message.get("type") == "websocket.disconnect":
                return
            data = message.get("bytes")
            if data is not None:
                if len(data) <= 65536:
                    await session.write(data)
                continue
            text = message.get("text")
            if text:
                try:
                    control = json.loads(text)
                except ValueError:
                    continue
                size = control.get("resize") if isinstance(control, dict) else None
                if isinstance(size, list) and len(size) == 2 and all(isinstance(n, int) for n in size):
                    session.resize(size[0], size[1])

    tasks = {asyncio.create_task(output()): "exited", asyncio.create_task(typing()): "closed",
             asyncio.create_task(session.done.wait()): None}
    finished, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    how = next((tasks[t] for t in finished if tasks[t]), None)
    for t in pending:
        t.cancel()
    if how == "exited" and session.proc is not None:
        try:
            await asyncio.wait_for(session.proc.wait(), 3)
        except asyncio.TimeoutError:
            pass
    await S.SHELLS.end(session, how or session.how or "closed")
    await _send_end(ws, session)
    try:
        await ws.close()
    except Exception:                            # noqa: BLE001
        pass


# ── Ending: audit lines, and what ends a shell from outside ──

async def _ended(session: S.ShellSession):
    await _audit(session.user, "shell_end", session.machine.name, {
        "how": session.how, "minutes": round((time.time() - session.started) / 60, 1),
        "exit": session.exit_code})


def _must_end(session: S.ShellSession) -> str | None:
    claims = session.claims or {}
    sid = claims.get("sid")
    if sid and auth._session_ended(sid, session.user, int(claims.get("gen") or 0)):
        return "signed_out"
    if claims.get("end") and time.time() >= claims["end"]:
        return "signed_out"
    record = auth._load_users().get(session.user)
    from nomad.console.app.services import roles
    try:
        role = roles.effective(session.user, record)[0] if record is not None else None
    except Exception:                            # noqa: BLE001
        role = None
    if role != "admin":
        return "not_admin"
    return None


S.SHELLS.on_end = _ended
S.SHELLS.check = _must_end


async def shutdown():
    """The Console stopping: every shell ends (systemd would end them anyway)."""
    await S.SHELLS.end_all("console_stopped")


def password_changed(name: str, old: str, new: str) -> str | None:
    """Their Console password changed here: the key goes with it. Called by
    auth's change-password (which has both)."""
    try:
        if not S.key_info(name):
            return None
        S.relock(name, old, new)
        return "relocked"
    except S.WrongKeyPassword:
        return "locked with another password"
    except Exception as exc:                     # noqa: BLE001 -- the password change stands
        log.error("shell key not relocked after a password change: %s", type(exc).__name__)
        return "not relocked"


async def account_deleted(name: str):
    """Their Console record is gone: so are their key and shell."""
    session = S.SHELLS.current(name)
    if session:
        await S.SHELLS.end(session, "not_admin")
    try:
        if S.remove_key(name):
            await _audit(name, "shell_key_removed", "shell", {"why": "account deleted"})
    except (OSError, ValueError):
        pass
