# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""Inviting someone to set their own Console password (fix 151).

Where nobody signs in with a campus account (a lab whose PI runs NØMAÐ
themselves, say), an administrator adds people by inviting them: the Console
makes a one-time link, the administrator sends it however they like, and the
person sets their own password with it. Nobody else ever knows that password.

    POST   /api/auth/invites             admin: {username, role}: a new link (replaces an open one)
    GET    /api/auth/invites             admin: the open invitations (never their links)
    DELETE /api/auth/invites/{username}  admin: withdraw one
    POST   /api/auth/invite/check        anyone: {token}: whose link it is, until when
    POST   /api/auth/invite/accept       anyone: {token, password}: the account, made

Each link holds 192 random bits, kept here only as their SHA-256, works once,
and ends after INVITE_DAYS. The link carries it after a "#", which a browser
never sends to the server: it reaches the Console only in the body of check
and accept. The person's work is then what they ran under that same username,
as for anyone signing in.
"""
import asyncio
import hashlib
import hmac
import json
import secrets
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from nomad.console.app.api.routes import auth

router = APIRouter()

INVITE_DAYS = 7
KEEP_USED_DAYS = 30
_LOCK = asyncio.Lock()


def _file():
    return auth.USERS_FILE.parent / "invites.json"


def _load() -> dict:
    try:
        return json.loads(_file().read_text())
    except Exception:
        return {}


def _save(invites: dict):
    auth._write_private(_file(), json.dumps(invites, indent=2))


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _now() -> datetime:
    return datetime.now()


def _open(inv: dict, now: datetime) -> bool:
    return not inv.get("used") and inv.get("expires", "") > now.isoformat(timespec="seconds")


def _tidy(invites: dict, now: datetime) -> dict:
    """Drop links used or ended more than KEEP_USED_DAYS ago."""
    cut = (now - timedelta(days=KEEP_USED_DAYS)).isoformat(timespec="seconds")
    return {k: v for k, v in invites.items() if (v.get("used") or v.get("expires", "")) > cut}


def _find(invites: dict, token: str, now: datetime):
    d = _digest(token or "")
    for name, inv in invites.items():
        if hmac.compare_digest(inv.get("digest", ""), d):
            return (name, inv) if _open(inv, now) else (name, None)
    return None, None


GONE = "This link doesn't work any more: it was used, withdrawn or ended. Ask for a new one."


def _admin(user: dict = Depends(auth.get_current_user)) -> dict:
    if not user or user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    return user


class InviteRequest(BaseModel):
    username: str
    role: str = "viewer"


class TokenRequest(BaseModel):
    token: str


class AcceptRequest(BaseModel):
    token: str
    password: str


async def _audit(who, action, target, details=None):
    try:
        from nomad.console.app.models.activity import log_action
        await log_action(user=who, action=action, target=target, details=details or {})
    except Exception:
        pass


@router.post("/invites")
async def create_invite(req: InviteRequest, user: dict = Depends(_admin)):
    name = (req.username or "").strip()
    if not auth._LOGIN_NAME.match(name):
        raise HTTPException(status_code=400, detail="Usernames may contain letters, digits, '.', '_' and '-', "
                                                    "and may not begin with '.' or '-'")
    if req.role not in auth.VALID_ROLES:
        raise HTTPException(status_code=400, detail=f"Role must be one of {', '.join(auth.VALID_ROLES)}")
    if (auth._load_users().get(name) or {}).get("password_hash"):
        raise HTTPException(status_code=409, detail=f"{name} already has a Console password: they sign in "
                                                    "with it (Change password, once signed in).")
    token = secrets.token_urlsafe(24)
    now = _now()
    expires = (now + timedelta(days=INVITE_DAYS)).isoformat(timespec="seconds")
    async with _LOCK:
        invites = _tidy(_load(), now)
        replaced = name in invites and _open(invites[name], now)
        invites[name] = {"digest": _digest(token), "role": req.role, "by": user.get("sub"),
                         "created": now.isoformat(timespec="seconds"), "expires": expires}
        _save(invites)
    await _audit(user.get("sub"), "invite_create", name, {"role": req.role, "replaced": replaced})
    return {"username": name, "role": req.role, "token": token, "expires": expires, "replaced": replaced,
            "days": INVITE_DAYS}


@router.get("/invites")
async def list_invites(user: dict = Depends(_admin)):
    now = _now()
    invites = _load()
    rows = [{"username": k, "role": v.get("role"), "by": v.get("by"), "created": v.get("created"),
             "expires": v.get("expires"), "used": v.get("used"), "open": _open(v, now)}
            for k, v in sorted(invites.items(), key=lambda kv: kv[1].get("created", ""), reverse=True)]
    return {"invites": rows, "days": INVITE_DAYS}


@router.delete("/invites/{username}")
async def withdraw_invite(username: str, user: dict = Depends(_admin)):
    async with _LOCK:
        invites = _load()
        if username not in invites or not _open(invites[username], _now()):
            raise HTTPException(status_code=404, detail="No open invitation for that name")
        del invites[username]
        _save(invites)
    await _audit(user.get("sub"), "invite_withdraw", username)
    return {"status": "withdrawn", "username": username}


@router.post("/invite/check")
async def check_invite(req: TokenRequest):
    name, inv = _find(_load(), req.token, _now())
    if not inv:
        raise HTTPException(status_code=404, detail=GONE)
    return {"username": name, "expires": inv["expires"], "min_password": auth.MIN_LOCAL_PASSWORD}


@router.post("/invite/accept")
async def accept_invite(req: AcceptRequest):
    if len(req.password or "") < auth.MIN_LOCAL_PASSWORD:
        raise HTTPException(status_code=400,
                            detail=f"Passwords must be at least {auth.MIN_LOCAL_PASSWORD} characters")
    now = _now()
    async with _LOCK:
        invites = _load()
        name, inv = _find(invites, req.token, now)
        if not inv:
            raise HTTPException(status_code=404, detail=GONE)
        async with auth._ROLES_LOCK:
            users = auth._load_users()
            record = users.get(name) or {}
            if record.get("password_hash"):
                raise HTTPException(status_code=409, detail=f"{name} already has a Console password: "
                                                            "sign in with it.")
            hashed, salt = auth._hash_password(req.password)
            record.update({"password_hash": hashed, "salt": salt, "invited_by": inv.get("by"),
                           "password_set": now.isoformat(timespec="seconds")})
            record.setdefault("role", inv.get("role") or "viewer")
            record.setdefault("created_at", now.isoformat())
            users[name] = record
            auth._save_users(users)
        inv["used"] = now.isoformat(timespec="seconds")
        inv.pop("digest", None)                       # the link can never work again
        invites[name] = inv
        _save(invites)
    await _audit(name, "invite_accept", name, {"by": inv.get("by")})
    return {"status": "created", "username": name}
