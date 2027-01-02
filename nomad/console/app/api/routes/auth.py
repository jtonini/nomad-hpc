"""Authentication — JWT tokens, user management, login."""

import asyncio
import hashlib
import hmac
import json
import os
import re
import secrets
import time
from pathlib import Path
from datetime import datetime
from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Request, Depends
from fastapi.responses import RedirectResponse
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel, Field

from nomad.console.app.core.config import settings
from nomad.console.app.services import sso

router = APIRouter()

USERS_FILE = Path.home() / ".nomad" / "users.json"
SECRET_KEY = None  # Generated on first run
SECRET_FILE = Path.home() / ".nomad" / "secret.key"

security = HTTPBearer(auto_error=False)

# A login name reaches kinit as a principal, an LDAP bind DN, an LDAP filter
# and a key in users.json. In each of those, characters such as '@', '/', ',',
# '*' or a leading '-' mean something other than "this person". Names are
# checked before any of them is reached.
_LOGIN_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}$")
MIN_LOCAL_PASSWORD = 12


# ── Models ──

class LoginRequest(BaseModel):
    username: str
    password: str


class CreateUserRequest(BaseModel):
    username: str
    password: str
    role: str = "viewer"  # viewer, operator, admin


class UpdateUserRequest(BaseModel):
    role: str


VALID_ROLES = ("viewer", "operator", "admin")
_RANK = {"viewer": 0, "operator": 1, "admin": 2}
# The roles staff may see the Console as (fix 119): those below their own.
ROLE_VIEWS = ("operator", "viewer")


class ChangePasswordRequest(BaseModel):
    old_password: str
    new_password: str


class SsoExchangeRequest(BaseModel):
    code: str = Field(..., max_length=128)
    state: str = Field(..., max_length=128)


class NameRequest(BaseModel):
    username: str = Field(..., max_length=64)


class ViewAsRequest(NameRequest):
    # As the PI of the labs they lead (fix 67): for an administrator or
    # operator who also leads a lab, the view they would have as a viewer.
    as_pi: bool = False


# An administrator's View as session (fix 57): this long, then back to their own.
VIEW_AS_MINUTES = 30


# ── Files readable only by this account ──

def _write_private(path: Path, text: str):
    """Write so the file is never readable by anyone else, even briefly, and
    is replaced whole rather than left half-written if the process dies."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.replace(tmp, path)


# ── Secret Key ──

def _get_secret() -> str:
    global SECRET_KEY
    if SECRET_KEY:
        return SECRET_KEY
    if SECRET_FILE.exists():
        SECRET_KEY = SECRET_FILE.read_text().strip()
    else:
        SECRET_KEY = secrets.token_hex(32)
        _write_private(SECRET_FILE, SECRET_KEY)
    return SECRET_KEY


# ── Password hashing ──
# PBKDF2-SHA256 from the standard library, so no new dependency. The format
# records its own parameters, so the work factor can rise later without
# invalidating anything. Hashes from the old scheme (one round of salted
# SHA-256, fast enough to brute-force if users.json ever leaked) are still
# accepted, and replaced the next time their owner logs in.

_PBKDF2_ITERATIONS = 600_000


def _hash_password(password: str, salt: str = None) -> tuple[str, str]:
    if not salt:
        salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), _PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${_PBKDF2_ITERATIONS}${dk.hex()}", salt


def _verify_password(password: str, hashed: str, salt: str) -> bool:
    if not hashed or not salt:
        return False  # a directory account has no local password
    if hashed.startswith("pbkdf2_sha256$"):
        try:
            _, iterations, digest = hashed.split("$", 2)
            dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), int(iterations))
        except ValueError:
            return False
        return hmac.compare_digest(dk.hex(), digest)
    legacy = hashlib.sha256((salt + password).encode()).hexdigest()
    return hmac.compare_digest(legacy, hashed)


def _needs_rehash(hashed: str) -> bool:
    return not (hashed or "").startswith(f"pbkdf2_sha256${_PBKDF2_ITERATIONS}$")


# ── JWT (minimal, no PyJWT dependency) ──

def _base64url_encode(data: bytes) -> str:
    import base64
    return base64.urlsafe_b64encode(data).rstrip(b'=').decode()


def _base64url_decode(s: str) -> bytes:
    import base64
    s += '=' * (4 - len(s) % 4)
    return base64.urlsafe_b64decode(s)


def _create_token(payload: dict, expires_minutes: int = None, expires_at: int = None) -> str:
    minutes = expires_minutes or settings.JWT_EXPIRE_MINUTES
    header = '{"alg":"HS256","typ":"JWT"}'
    payload["exp"] = expires_at or int(time.time()) + minutes * 60
    payload["iat"] = int(time.time())

    h = _base64url_encode(header.encode())
    p = _base64url_encode(json.dumps(payload).encode())
    signature = hmac.new(_get_secret().encode(), f"{h}.{p}".encode(), hashlib.sha256).digest()
    s = _base64url_encode(signature)
    return f"{h}.{p}.{s}"


def _verify_token(token: str) -> dict:
    try:
        parts = token.split('.')
        if len(parts) != 3:
            return None

        h, p, s = parts
        expected_sig = hmac.new(_get_secret().encode(), f"{h}.{p}".encode(), hashlib.sha256).digest()
        actual_sig = _base64url_decode(s)

        if not hmac.compare_digest(expected_sig, actual_sig):
            return None

        payload = json.loads(_base64url_decode(p))

        if payload.get("exp", 0) < time.time():
            return None
        # A session (fix 77): it has a number and a start, and wasn't ended
        # (Sign out, Sign out everywhere, a new password). A token from
        # before fix 77 has neither: one sign-in more.
        sid = payload.get("sid")
        if not isinstance(sid, str) or not sid or not isinstance(payload.get("start"), int):
            return None
        # Whose session it is: a View as's is its administrator's (the person
        # viewed signing out everywhere ends nothing of theirs).
        act = payload.get("act")
        owner = act.get("sub") if isinstance(act, dict) else payload.get("sub")
        if _session_ended(sid, owner, int(payload.get("gen") or 0)):
            return None

        return payload
    except Exception:
        return None


# ── Sessions (fix 77) ──
# A token lasts IDLE_MINUTES. The page asks for a new one (POST /refresh)
# only while the person is using it, so a session left alone ends by
# itself; none goes past SESSION_HOURS from its sign-in, nor a View as past
# its own end ("until"). Sign out ends it on the server too (its number is
# noted with the View as sessions ended early, until its own end), and Sign
# out everywhere, or a new password, ends every session of that person begun
# before: each session carries its person's "gen" from their record when it
# began, and these raise it.

def _session_limits() -> tuple:
    """(idle seconds, longest seconds), within sane bounds."""
    idle = max(5, min(int(settings.IDLE_MINUTES or 30), 24 * 60))
    hours = max(1, min(int(settings.SESSION_HOURS or 12), 24 * 7))
    return idle * 60, hours * 3600


def _new_session(now: int | None = None, record: dict | None = None) -> dict:
    return {"sid": secrets.token_urlsafe(16), "start": int(now or time.time()), "gen": _gen(record)}


def _session_last(claims: dict) -> int:
    """When the session itself ends (its sign-in plus SESSION_HOURS): how long
    an ended one is remembered, a View as's whatever its own end."""
    _idle, longest = _session_limits()
    return int(claims.get("start") or time.time()) + longest


def _session_end(claims: dict) -> int:
    """When this token's session ends whatever happens (its sign-in plus
    SESSION_HOURS, or a View as's own end)."""
    end = _session_last(claims)
    if isinstance(claims.get("until"), int):
        end = min(end, claims["until"])
    return end


def _gen(record: dict | None) -> int:
    """A person's session generation: Sign out everywhere and a new password raise it."""
    try:
        return int((record or {}).get("sessions_gen") or 0)
    except (TypeError, ValueError):
        return 0


def _session_exp(claims: dict, now: int | None = None) -> int:
    idle, _longest = _session_limits()
    return min(int(now or time.time()) + idle, _session_end(claims))


def _session_token(claims: dict) -> str:
    return _create_token(claims, expires_at=_session_exp(claims))


_SESSIONS_READ: dict = {"at": 0.0, "mtime": None, "ended": {}}


def _session_ended(sid: str, name, gen: int) -> bool:
    """Ended early: this session (signed out), or every session of its
    person (``name``) begun before their generation was raised."""
    if sid in _ENDED_HERE:
        return True
    now = time.time()
    if now - _SESSIONS_READ["at"] > 2:                  # the file, at most every 2 s per process
        try:
            st = _view_as_ended_file().stat()
            mark = (st.st_mtime_ns, st.st_ino, st.st_size)
        except OSError:
            mark = None
        if mark != _SESSIONS_READ["mtime"]:
            _SESSIONS_READ["ended"] = _view_as_ended()
            _SESSIONS_READ["mtime"] = mark
        _SESSIONS_READ["at"] = now
    if sid in _SESSIONS_READ["ended"]:
        return True
    if name:
        record = _load_users().get(name)
        if record is not None and _gen(record) > gen:
            return True
    return False


def _session_info(claims: dict) -> dict:
    # now: the server's clock, so the page times the session by it, not its own.
    idle, _ = _session_limits()
    return {"idle_minutes": idle // 60, "ends": _session_last(claims), "now": int(time.time())}


# ── Saying it is you again (fix 78) ──
# Writing a person's files on a cluster (saving a script) asks for it: their
# password, where the Console takes it (a local account's own, or the
# campus directory's), or, only where CONFIRM_BY_SIGNIN says the web server
# makes the identity provider ask for it again, a fresh campus sign-in.
# Signing in with a password counts too. Good for CONFIRM_MINUTES.
CONFIRM_MINUTES = 15


def recently_confirmed(payload: dict, now: float | None = None) -> bool:
    now = time.time() if now is None else now
    when = int(payload.get("confirmed") or 0)
    # Signing in is saying it is you, where it asked for a password: a campus
    # sign-in may not have (the identity provider's own session).
    if payload.get("via") != "sso" or settings.CONFIRM_BY_SIGNIN:
        when = max(when, int(payload.get("start") or 0))
    return now - when <= CONFIRM_MINUTES * 60


def confirm_how(request: Request, record: dict | None) -> str:
    """How this person says it is them again: "password" (a local account's
    own, or the directory's), "signin" (a campus sign-in that asks for it
    again: CONFIRM_BY_SIGNIN), or "none" (no way here: no saving)."""
    if record is None:
        return "none"
    allowed = sso.password_allowed(request)
    if record.get("password_hash"):
        return "password" if allowed != "off" else "none"
    if allowed == "on" and (settings.AUTH_VERIFY or "local") not in ("local", "none"):
        return "password"
    return "signin" if settings.SSO and settings.CONFIRM_BY_SIGNIN else "none"


class ConfirmRequest(BaseModel):
    password: str = Field(..., min_length=1, max_length=1024)


# ── User Storage ──

def _load_users() -> dict:
    if not USERS_FILE.exists():
        return {}
    try:
        return json.loads(USERS_FILE.read_text())
    except Exception:
        return {}


def _save_users(users: dict):
    _write_private(USERS_FILE, json.dumps(users, indent=2))


def current_identity(payload: dict) -> dict | None:
    """Who a valid token names, as they stand NOW — or None if they are gone.

    The role is read from users.json on every request rather than trusted
    from the token. Otherwise deleting an account, or demoting an admin,
    changes nothing until the token expires a day later.

    A View as token (fix 57) names the person viewed as, and in "act" the
    administrator viewing: it works only while that administrator still is
    one, never for an administrator's own account, until it is ended (Back
    to my view), and is read only. Since fix 60 it may name someone nomad
    knows who has never signed in ("unrecorded"): their role is nomad.toml's,
    else viewer.

    The demo's people (their records and the tokens the demo's sign-in gave)
    are someone only while this Console runs on that demo.

    The role (fix 58) is nomad.toml's for anyone [console.roles] names, else
    the record's (app.services.roles).
    """
    from nomad.console.app.services import roles
    users = _load_users()
    act = payload.get("act")
    as_pi = payload.get("as_pi") is True
    boss = None
    if act is not None:
        boss = act.get("sub") if isinstance(act, dict) else None
        boss_record = (users.get(boss) or {}) if boss else {}
        if not boss or not boss_record or roles.effective(boss, boss_record)[0] != "admin":
            return None
        if boss_record.get("source") == "demo" and not _is_demo_person(boss):
            return None                 # the demo's administrator, the demo gone
        jti = payload.get("jti")
        if not isinstance(jti, str) or not jti or jti in _ENDED_HERE or jti in _view_as_ended():
            return None
    if payload.get("pi_view") is True:
        # A staff member's PI view (fix 67): until they go back to their full
        # view (then for good, as a View as), or their session ends.
        jti = payload.get("jti")
        if not isinstance(jti, str) or not jti or jti in _ENDED_HERE or jti in _view_as_ended():
            return None
    seen_as = payload.get("role_view")
    if seen_as is not None:
        # A staff member seeing the Console as a lower role sees it (fix 119):
        # as a PI view, until they go back (then for good) or their session
        # ends.
        jti = payload.get("jti")
        if (seen_as not in ROLE_VIEWS or act is not None or not isinstance(jti, str) or not jti
                or jti in _ENDED_HERE or jti in _view_as_ended()):
            return None
    name = payload.get("sub")
    record = users.get(name) if name else None
    if not record:
        # A View as session for someone who has never signed in (fix 60):
        # the administrator's token says who; nobody else's token can.
        if not (act is not None and payload.get("unrecorded") and name):
            return None
    elif (record.get("source") == "demo" or payload.get("via") == "demo") and not _is_demo_person(name):
        return None
    if record is None:
        # Unrecorded (fix 60): nomad.toml's role now, else the one their first
        # sign-in would give, decided when the View as started.
        fr = roles.file_role(name)
        role, where = (fr, "nomad.toml") if fr else (
            payload.get("role") if payload.get("role") in VALID_ROLES else "viewer", "console")
    else:
        role, where = roles.effective(name, record)
    if as_pi or payload.get("pi_view") is True:
        # As the PI of the labs they lead (fix 67): the view a viewer who
        # leads them has, whatever higher role they hold. Never more than
        # their own role gives.
        if role in ("admin", "operator"):
            role, where = "viewer", "PI view"
    if seen_as is not None and _RANK.get(seen_as, 0) < _RANK.get(role, 0):
        # As the lower role (fix 119); never more than their own role gives,
        # so someone made a viewer meanwhile is a viewer.
        role, where = seen_as, "role view"
    who = {"username": name, "sub": name, "role": role, "role_from": where}
    if payload.get("via") in ("local", "directory", "sso", "demo"):
        who["via"] = payload["via"]     # how the session signed in (fix 75: who may act on a cluster)
    if payload.get("pi_view") is True and act is None:
        who["pi_view"] = True
    if seen_as is not None:
        who["role_view"] = role
    if act is not None:
        if (role == "admin" and not as_pi) or name == boss:
            return None
        who["view_as_by"] = boss
        who["read_only"] = True
        if as_pi:
            who["as_pi"] = True
    return who


def _ensure_default_admin():
    """Create the break-glass admin on first run, with a random password.

    A fixed default password is known to anyone who has read this code, on
    every install where it was never changed. The generated one is written
    next to users.json, readable only by this account, and never logged.
    """
    users = _load_users()
    if users:
        return
    password = secrets.token_urlsafe(18)
    hashed, salt = _hash_password(password)
    users["admin"] = {
        "password_hash": hashed,
        "salt": salt,
        "role": "admin",
        "created_at": datetime.now().isoformat(),
    }
    _save_users(users)
    _write_private(USERS_FILE.parent / "initial_admin_password", password + "\n")


# Initialize on import
_ensure_default_admin()


def _first_login_role(username: str) -> str:
    """The role of someone signing in for the first time with a university
    account (a directory password or campus sign-in): AUTH_DEFAULT_ROLE, or
    admin for members of AUTH_ADMIN_GROUP where a directory is configured.

    Raises AuthUnavailable when the directory cannot say: the account is
    then not created, rather than saved for good with the wrong role.
    """
    from nomad.console.app.services import auth_providers
    role = settings.AUTH_DEFAULT_ROLE or "viewer"
    if role not in VALID_ROLES:
        role = "viewer"
    if settings.AUTH_ADMIN_GROUP:
        try:
            groups = auth_providers.lookup_groups(username)
        except auth_providers.AuthUnavailable:
            raise
        except Exception as exc:
            raise auth_providers.AuthUnavailable(f"the directory lookup failed ({type(exc).__name__})") from exc
        if settings.AUTH_ADMIN_GROUP in groups:
            role = "admin"
    return role


# ── Failed logins ──
# Five failures for one name within fifteen minutes stops further attempts
# for that name until the window passes. Checked BEFORE the directory is
# asked, because with Kerberos every failure here is a failure at the KDC,
# where enough of them can lock the person's university account.
# Held in memory: a restart clears it, which errs toward letting people in.
#
# A local account's attempts that reach the Console's port directly (the ssh
# tunnel, for staff) are counted apart from those through the web server:
# anyone on campus can try the break-glass `admin` at the web address, and
# five wrong passwords there must not lock staff out of it over the tunnel.
# Directory names keep one count, so the KDC sees no more attempts.

_FAIL_WINDOW = 15 * 60
_FAIL_LIMIT = 5
_FAILED: dict[str, list[float]] = {}


def _recent_failures(key: str) -> list[float]:
    now = time.time()
    hits = [t for t in _FAILED.get(key, []) if now - t < _FAIL_WINDOW]
    if hits:
        _FAILED[key] = hits
    else:
        _FAILED.pop(key, None)
    return hits


def _fail_key(name: str, request: Request) -> str:
    """Whose failures a login attempt counts with (see above)."""
    key = name.lower()[:64]
    if _LOGIN_NAME.match(name) and not sso.looks_public(request):
        user = _load_users().get(name)
        if user and user.get("password_hash"):
            return key + "|direct"
    return key


async def _record_failure(name: str, request: Request, reason: str):
    key = _fail_key(name, request)
    _FAILED.setdefault(key, []).append(time.time())
    if len(_FAILED) > 10_000:  # bound memory under a spray of made-up names
        for k in list(_FAILED):
            _recent_failures(k)
    try:
        from nomad.console.app.models.activity import log_action
        shown = name if _LOGIN_NAME.match(name) else "(invalid name)"
        client = sso.client_label(request)
        await log_action(user=shown, action="login_failed", target="auth",
                         details=json.dumps({"reason": reason, "client": client}))
    except Exception:
        pass


# ── Auth Dependency ──

async def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security)) -> dict | None:
    """The caller named by a valid token, or None when no token was sent.

    Callers treat None as unauthenticated. There is no longer any case in
    which a request without a token is treated as an administrator.
    """
    if not credentials:
        return None
    payload = _verify_token(credentials.credentials)
    if not payload:
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    who = current_identity(payload)
    if not who:
        raise HTTPException(status_code=401, detail="This account no longer exists")
    who["exp"] = payload.get("exp")
    from nomad.console.app.services.viewing import viewing_as
    viewing_as.set(who.get("view_as_by"))
    return who


# ── Endpoints ──

@router.post("/login")
async def login(req: LoginRequest, request: Request):
    """Authenticate and return JWT token.

    PASSWORD_LOGIN decides which passwords are taken here (sso.password_mode):
    all of them (on), local accounts' only (local; with campus sign-in, only
    from outside the web server, so the public address takes no password and
    the ssh tunnel keeps the break-glass), or none (off).
    """
    from nomad.console.app.services import auth_providers

    allowed = sso.password_allowed(request)
    if allowed == "off":
        raise HTTPException(
            status_code=403,
            detail=("Sign in with your university account." if sso.proxy_secret()
                    else "Password sign-in is turned off for this Console."))

    # One answer for every kind of failure, so the response does not say
    # which names exist or why a name was refused.
    if not _LOGIN_NAME.match(req.username) or not req.password:
        await _record_failure(req.username, request, "malformed")
        raise HTTPException(status_code=401, detail="Invalid credentials")

    key = _fail_key(req.username, request)
    recent = _recent_failures(key)
    if len(recent) >= _FAIL_LIMIT:
        wait = int((_FAIL_WINDOW - (time.time() - recent[0])) // 60) + 1
        raise HTTPException(
            status_code=429,
            detail=f"Too many failed attempts for this account. Try again in {wait} minute{'s' if wait != 1 else ''}.")

    users = _load_users()
    user = users.get(req.username)
    if user and user.get("source") == "demo" and not _is_demo_person(req.username):
        user = None   # left from a demo this Console no longer runs on: never someone's role

    # A local password hash is always honoured, whatever provider is
    # configured. This is the break-glass path: if the directory becomes
    # unreachable and it were the only way in, nobody could log in — including
    # to diagnose why.
    authenticated = False
    via = "local"                     # how this session signed in, in its token (fix 75)
    if user and user.get("password_hash"):
        # 600,000 rounds of PBKDF2: off the event loop, so a stream of
        # guesses does not stall every other request.
        authenticated = await asyncio.to_thread(
            _verify_password, req.password, user["password_hash"], user["salt"])
        if authenticated and _needs_rehash(user["password_hash"]):
            # Onto the records as they are now: a role changed while the
            # password was being checked stays changed.
            hashed, salt = _hash_password(req.password)
            fresh = _load_users()
            if req.username in fresh:
                fresh[req.username]["password_hash"], fresh[req.username]["salt"] = hashed, salt
                _save_users(fresh)
                user = fresh[req.username]

    # Otherwise defer to the configured provider, which may know users that
    # have no local record at all -- unless only local accounts may sign in
    # with a password here.
    if not authenticated and allowed == "on" and (settings.AUTH_VERIFY or "local") != "local":
        try:
            authenticated = auth_providers.verify_password(
                req.username, req.password)
            via = "directory"
        except auth_providers.AuthUnavailable as exc:
            # NOT a 401: the credentials were never judged. Saying "invalid
            # credentials" here sends people hunting for a typo during an
            # outage.
            raise HTTPException(
                status_code=503,
                detail=f"Authentication service unavailable: {exc}")

        if authenticated and not user:
            # First login for a directory user. Create a record so roles have
            # somewhere to live, with no password hash — they authenticate
            # against the directory, not against anything stored here.
            try:
                role = _first_login_role(req.username)
            except auth_providers.AuthUnavailable as exc:
                raise HTTPException(status_code=503, detail=f"Directory unavailable: {exc}")
            user = {"role": role, "password_hash": None, "salt": None,
                    "created_at": datetime.now().isoformat(), "source": "directory"}
            users[req.username] = user
            _save_users(users)

    if not authenticated or not user:
        await _record_failure(req.username, request, "rejected")
        raise HTTPException(status_code=401, detail="Invalid credentials")

    _FAILED.pop(key, None)
    from nomad.console.app.services import roles
    role = roles.effective(req.username, user)[0]
    claims = {"sub": req.username, "role": role, "via": via, **_new_session(record=_load_users().get(req.username))}
    token = _session_token(claims)

    # Log activity
    try:
        from nomad.console.app.models.activity import log_action
        await log_action(user=req.username, action="login", target="auth")
    except Exception:
        pass

    return {
        "token": token,
        "user": {
            "username": req.username,
            "role": role,
        },
        "session": _session_info(claims),
    }


@router.get("/me")
async def get_me(credentials: HTTPAuthorizationCredentials = Depends(security),
                 user: dict = Depends(get_current_user)):
    """Get current user info, and how long the session waits (fix 77)."""
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    payload = _verify_token(credentials.credentials) or {}
    return {"user": user, "session": _session_info(payload)}


@router.post("/refresh")
async def refresh(credentials: HTTPAuthorizationCredentials = Depends(security),
                  user: dict = Depends(get_current_user)):
    """A new token for this session, while it is being used (fix 77): the
    same claims, IDLE_MINUTES more, never past the session's end."""
    if not user or not credentials:
        raise HTTPException(status_code=401, detail="Not authenticated")
    payload = _verify_token(credentials.credentials) or {}
    end = _session_end(payload)
    now = int(time.time())
    if end - now < 30:
        raise HTTPException(status_code=401, detail="This session has reached its end: sign in again.")
    claims = {k: v for k, v in payload.items() if k not in ("exp", "iat")}
    return {"token": _session_token(claims), "session": _session_info(claims)}


@router.post("/confirm")
async def confirm(req: ConfirmRequest, request: Request,
                  credentials: HTTPAuthorizationCredentials = Depends(security),
                  user: dict = Depends(get_current_user)):
    """It is them (fix 78): their directory password again, for what writes
    their files on a cluster. The same session, marked confirmed now; a
    wrong password counts as a failed sign-in (and is 403, not 401: the
    session goes on)."""
    if not user or not credentials:
        raise HTTPException(status_code=401, detail="Not authenticated")
    if user.get("view_as_by"):
        raise HTTPException(status_code=403, detail="Viewing as someone is read only.")
    name = user["username"]
    record = _load_users().get(name)
    how = confirm_how(request, record)
    if how == "signin":
        raise HTTPException(status_code=409, detail="Sign in again with the campus sign-in to confirm it's you.")
    if how != "password":
        raise HTTPException(status_code=403, detail="This Console has no way to ask for your password again.")
    key = _fail_key(name, request)
    recent = _recent_failures(key)
    if len(recent) >= _FAIL_LIMIT:
        raise HTTPException(status_code=429, detail="Too many wrong passwords: try again in a few minutes.")
    if record.get("password_hash"):                      # a local account: its own password
        ok = await asyncio.to_thread(_verify_password, req.password, record["password_hash"], record["salt"])
    else:
        from nomad.console.app.services import auth_providers
        try:
            ok = await asyncio.to_thread(auth_providers.verify_password, name, req.password)
        except auth_providers.AuthUnavailable as exc:
            raise HTTPException(status_code=503, detail=f"Authentication service unavailable: {exc}")
    if not ok:
        await _record_failure(name, request, "confirm")
        raise HTTPException(status_code=403, detail="That isn't your password.")
    payload = _verify_token(credentials.credentials) or {}
    claims = {k: v for k, v in payload.items() if k not in ("exp", "iat")}
    claims["confirmed"] = int(time.time())
    await _sso_audit(name, "confirmed", {})
    return {"token": _session_token(claims), "session": _session_info(claims)}


class LogoutRequest(BaseModel):
    everywhere: bool = False


@router.post("/logout")
async def logout(req: LogoutRequest | None = None,
                 credentials: HTTPAuthorizationCredentials = Depends(security),
                 user: dict = Depends(get_current_user)):
    """Sign out (fix 77): this session's token answers nothing after this,
    in every Console process. everywhere: every session of this person,
    begun before now (their own included; a View as or PI view can't)."""
    if not user or not credentials:
        raise HTTPException(status_code=401, detail="Not authenticated")
    payload = _verify_token(credentials.credentials) or {}
    everywhere = bool(req and req.everywhere)
    if everywhere and (user.get("view_as_by") or payload.get("act") is not None):
        raise HTTPException(status_code=403, detail="Viewing as someone is read only.")
    try:
        _end_view_as(payload["sid"], _session_last(payload))
        if payload.get("jti"):
            _end_view_as(payload["jti"], _session_last(payload))
        if everywhere:
            name = payload.get("sub")
            users = _load_users()
            if name in users:
                users[name]["sessions_gen"] = _gen(users[name]) + 1
                _save_users(users)
    except OSError:
        raise HTTPException(status_code=503, detail="The sign-out couldn't be written down; the session ends "
                                                    "by itself after a while without use.")
    who = user.get("view_as_by") or user.get("username")
    await _sso_audit(who, "logout", {"everywhere": True} if everywhere else {})
    return {"status": "signed_out", "everywhere": everywhere}


@router.post("/users")
async def create_user(req: CreateUserRequest, user: dict = Depends(get_current_user)):
    """Create a new local user (admin only)."""
    if not user or user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    if not _LOGIN_NAME.match(req.username):
        raise HTTPException(status_code=400, detail="Usernames may contain letters, digits, '.', '_' and '-', and may not begin with '.' or '-'")
    if req.role not in VALID_ROLES:
        raise HTTPException(status_code=400,
                            detail=f"Role must be one of {', '.join(VALID_ROLES)}")
    if len(req.password) < MIN_LOCAL_PASSWORD:
        raise HTTPException(status_code=400,
                            detail=f"Passwords must be at least {MIN_LOCAL_PASSWORD} characters")

    users = _load_users()
    if req.username in users:
        raise HTTPException(status_code=409, detail="User already exists")

    hashed, salt = _hash_password(req.password)
    users[req.username] = {
        "password_hash": hashed,
        "salt": salt,
        "role": req.role,
        "created_at": datetime.now().isoformat(),
    }
    _save_users(users)

    from nomad.console.app.services import roles
    role, where = roles.effective(req.username, users[req.username])
    return {"status": "created", "username": req.username, "role": role, "role_from": where}


@router.get("/users")
async def list_users(user: dict = Depends(get_current_user)):
    """Everyone with a role here (admin only): who has signed in, and who
    nomad.toml names but hasn't yet. Each role says where it comes from:
    nomad.toml decides for the people it names (fix 58), the Console's own
    records for the rest and for accounts with a Console password."""
    if not user or user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    from nomad.console.app.services import roles

    users = _load_users()
    named = roles.named()
    # Which labs each person leads (nomad.toml's [console.labs] and the
    # groups): a viewer who leads one is a PI. Not a role in users.json, so
    # the list says it beside the role.
    from nomad.console.app.services.access import labs_led
    seen = {n.lower() for n in users}
    led = await labs_led(set(users) | (set(named) - seen))
    path, acc, err = roles.file_access()
    out = []
    for name, info in sorted(users.items()):
        role, where = roles.effective(name, info)
        out.append({"username": name, "role": role, "role_from": where, "signed_in": True,
                    "created_at": info.get("created_at") or info.get("created"),
                    # Where this account authenticates: a local password hash
                    # here, or the directory. An admin needs to know before
                    # changing it.
                    "source": info.get("source") or ("local" if info.get("password_hash") else "directory"),
                    "labs": (led.get(name) or {}).get("leads", []),
                    "assists": (led.get(name) or {}).get("assists", [])})
    for name in sorted(set(named) - seen):
        out.append({"username": name, "role": named[name], "role_from": "nomad.toml", "signed_in": False,
                    "created_at": None, "source": None, "labs": (led.get(name) or {}).get("leads", []),
                    "assists": (led.get(name) or {}).get("assists", [])})
    return {"users": out, "roles_file": str(path) if path else None, "roles_file_error": err,
            "roles_kept": bool(err and acc is not None), "roles_note": roles.note()}


# ── anyone with an account on the clusters (1.98.0) ─────────────────────────

_SEARCH = re.compile(r"[a-z0-9_.$-]{2,64}")
SEARCH_LIMIT = 40


def _like(s: str) -> str:
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _cluster_people(needle: str, limit: int = SEARCH_LIMIT) -> tuple[dict, bool]:
    """({name: {"clusters": set, "groups": set, "account": bool}}, more):
    the people the combined database knows whose username holds ``needle``
    (lower case): the groups data, any part of the name (who has an account
    where each group lives; "account" False when the groups list them
    without one anywhere); the jobs, by its start (the clusters each ran on)."""
    import sqlite3
    from nomad.console.app.services.database import get_combined_db_path
    path = get_combined_db_path()
    out: dict = {}
    if not path or not os.path.exists(str(path)):
        return out, False
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    except sqlite3.Error:
        return out, False
    more = False
    try:
        try:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(group_membership)")}
            acct = "has_account" if "has_account" in cols else "NULL"
            rows = conn.execute(
                f"SELECT username, group_name, cluster, {acct} FROM group_membership "
                "WHERE lower(username) LIKE ? ESCAPE '\\' ORDER BY username LIMIT 5000",
                (f"%{_like(needle)}%",)).fetchall()
        except sqlite3.Error:
            rows = []
        for name, group, cluster, has in rows:
            if not isinstance(name, str) or not _LOGIN_NAME.match(name):
                continue
            p = out.setdefault(name.lower(), {"clusters": set(), "groups": set(), "account": False, "seen": False})
            p["seen"] = True
            if has != 0:
                p["account"] = True
                if cluster:
                    p["clusters"].add(str(cluster))
            if group:
                p["groups"].add(str(group))
        try:
            jcols = {r[1] for r in conn.execute("PRAGMA table_info(jobs)")}
            site = "source_site" if "source_site" in jcols else ("cluster" if "cluster" in jcols else "NULL")
            # by the start of the name, as Slurm writes it (lower case): the index finds it
            jobs = conn.execute(f"SELECT DISTINCT user_name, {site} FROM jobs WHERE user_name >= ? AND user_name < ? "
                                "LIMIT 2000", (needle, needle + "\U0010ffff")).fetchall()
        except sqlite3.Error:
            jobs = []
        for name, cluster in jobs:
            if not isinstance(name, str) or not _LOGIN_NAME.match(name):
                continue
            p = out.setdefault(name.lower(), {"clusters": set(), "groups": set(), "account": True, "seen": False})
            p["account"] = p["account"] or not p["seen"]
            if cluster:
                p["clusters"].add(str(cluster))
        if len(out) > limit:
            more = True
    finally:
        conn.close()
    return out, more


def _lab_groups_of(groups_by_person: dict) -> dict:
    """{name: [the labs among their groups, as each lab is shown]} by nomad's rules."""
    from nomad.config.access import access_from, members_lookup
    from nomad.console.app.services.access import _nomad_config
    import sqlite3
    from nomad.console.app.services.database import get_combined_db_path
    try:
        acc = access_from(_nomad_config(), log=False)
    except Exception:                          # noqa: BLE001 -- an unreadable nomad.toml: no labs
        return {}
    members_of = None
    conn = None
    path = get_combined_db_path()
    try:
        if path and os.path.exists(str(path)):
            conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            _exists, members_of = members_lookup(conn)
        out = {}
        for name, groups in groups_by_person.items():
            labs = []
            for g in sorted(groups):
                try:
                    if acc.is_lab(g, members_of) and (members_of is None or name in
                                                      {str(u).lower() for u in members_of(g)}):
                        labs.append(acc.lab_names.get(g) or g)
                except Exception:              # noqa: BLE001
                    continue
            out[name] = labs
        return out
    finally:
        if conn is not None:
            conn.close()


@router.get("/users/search")
async def search_users(q: str = "", user: dict = Depends(get_current_user)):
    """Anyone nomad knows from the clusters, by their username (1.98.0,
    admin only): the groups data (who has an account where each group
    lives) and the jobs, with the people who have signed in here and those
    nomad.toml names. Each with the clusters they are on, the labs they are
    in, lead or assist, and their role: the one they have, or the one their
    first sign-in would give. For People: View as, and a role set before
    they sign in."""
    if not user or user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    needle = (q or "").strip().lower()
    if not _SEARCH.fullmatch(needle):
        return {"people": [], "q": needle[:64], "short": True}
    from starlette.concurrency import run_in_threadpool
    from nomad.console.app.services import roles
    from nomad.console.app.services.access import labs_led
    found, more = await run_in_threadpool(_cluster_people, needle)
    users = _load_users()
    named = roles.named()
    by_lower = {k.lower(): k for k in users}
    for k in list(by_lower) + list(named):
        if needle in k and k not in found:
            found[k] = {"clusters": set(), "groups": set(), "account": None, "seen": False}
    names = sorted(found, key=lambda n: (n != needle, not n.startswith(needle), n))
    more = more or len(names) > SEARCH_LIMIT
    names = names[:SEARCH_LIMIT]
    led = await labs_led(set(names))
    member = await run_in_threadpool(_lab_groups_of, {n: found[n]["groups"] for n in names})
    out = []
    for n in names:
        rec_name = by_lower.get(n)
        info = users.get(rec_name) if rec_name else None
        if info is not None:
            role, where = roles.effective(rec_name, info)
            source = info.get("source") or ("local" if info.get("password_hash") else "directory")
        else:
            role, where = (named[n], "nomad.toml") if n in named else ("viewer", "first sign-in")
            source = None
        out.append({"username": rec_name or n, "signed_in": info is not None, "role": role, "role_from": where,
                    "source": source, "clusters": sorted(found[n]["clusters"]),
                    "no_account": found[n]["account"] is False,
                    "labs": (led.get(n) or {}).get("leads", []), "assists": (led.get(n) or {}).get("assists", []),
                    "member_of": member.get(n, [])})
    return {"people": out, "q": needle, "more": more}


# One role change at a time (in this process): the last-admin check and both
# writes happen together, so two administrators demoting each other at once
# can't leave nobody.
_ROLES_LOCK = asyncio.Lock()


@router.patch("/users/{username}")
async def update_user(username: str, req: UpdateUserRequest,
                      user: dict = Depends(get_current_user)):
    """Change someone's role (admin only).

    Kept in nomad.toml (fix 58): admin and operator on their list in
    [console.roles], viewer on neither, and the person's record says viewer,
    so the file is the one place a higher role is held (taking the name off
    the list takes the role away). An account with a Console password keeps
    its role in its record, and so does everyone when there is no nomad.toml.
    The last admin who has signed in cannot be demoted: that would lock
    everyone out of user management, leaving only hand-editing the files on
    the server.
    """
    if not user or user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    if req.role not in VALID_ROLES:
        raise HTTPException(status_code=400,
                            detail=f"Role must be one of {', '.join(VALID_ROLES)}")
    if not _LOGIN_NAME.match(username):
        raise HTTPException(status_code=400, detail="Not a username.")
    from fastapi.concurrency import run_in_threadpool
    from nomad.console.app.services import roles

    async with _ROLES_LOCK:
        users = _load_users()
        record = users.get(username)
        named = roles.named()
        key = username.lower()
        unseen = False
        if record is None and key not in named:
            # Someone with an account on the clusters who hasn't signed in
            # yet (1.98.0, found with People's search): a role for their
            # first sign-in, kept in nomad.toml alone.
            if not await run_in_threadpool(_known_person, key):
                raise HTTPException(status_code=404, detail="User not found")
            unseen = True
            username = key
        if record is not None:
            old_role, _where = roles.effective(username, record)
        else:
            old_role = named.get(key, "viewer")
        path, _acc, err = roles.file_access()
        in_file = path is not None and not roles.is_local(record)
        if unseen and path is None:
            raise HTTPException(status_code=409, detail=(
                f"{username} hasn't signed in yet, and there is no nomad.toml to keep a role for them in: "
                "they get the Console's usual role at their first sign-in; change it then."))
        if err and in_file:
            raise HTTPException(status_code=409, detail=f"{err}. Fix it first (nomad config check); "
                                                        "nothing changed.")
        if req.role != "admin" and old_role == "admin" and not (roles.admins(users) - {username}):
            raise HTTPException(status_code=400, detail="Cannot demote the last admin")

        def save_record(role):
            fresh = _load_users()
            if username in fresh and fresh[username].get("role") != role:
                fresh[username]["role"] = role
                _save_users(fresh)

        written = None
        try:
            if not in_file:
                if record is not None:
                    save_record(req.role)
            else:
                # The record down to viewer first, when it says more (a role
                # from before fix 58): the file is then the one place a
                # higher role is held. If the file then refuses, the record
                # gets its old role back, so nothing has changed.
                was = roles.record_role(record) if record is not None else "viewer"
                if was != "viewer":
                    save_record("viewer")
                try:
                    written = await run_in_threadpool(roles.write_role, username, req.role)
                except Exception:
                    if was != "viewer":
                        try:
                            save_record(was)
                        except OSError:
                            pass
                    raise
        except roles.RoleChangeError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.detail)
        except OSError as exc:
            raise HTTPException(status_code=503, detail=f"The Console's records can't be saved "
                                                        f"({exc.strerror or exc}); nothing changed.")

        fresh = _load_users().get(username)
        new_role, new_where = roles.effective(username, fresh) if fresh is not None else \
            (roles.named().get(key, "viewer"), "nomad.toml")
    try:
        from nomad.console.app.models.activity import log_action
        await log_action(user=user.get("sub"), action="role_change",
                         target=f"{username}: {old_role} -> {new_role}",
                         details=json.dumps({"where": "nomad.toml" if in_file else "console",
                                             "file": written["path"] if written else None,
                                             "backup": written["backup"] if written else None}))
    except Exception:
        pass

    # The role is read on every request, so this applies to the person's
    # very next click, not their next login.
    return {"status": "updated", "username": username,
            "role": new_role, "role_from": new_where, "previous_role": old_role,
            "file": written["path"] if written else None,
            "backup": written["backup"] if written else None,
            "note": "takes effect immediately"}


@router.delete("/users/{username}")
async def delete_user(username: str, user: dict = Depends(get_current_user)):
    """Delete someone's record here (admin only). Their open sessions end
    with it. A role nomad.toml gives them stays: they have it again at their
    next sign-in (the answer says so)."""
    if not user or user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    if username == "admin":
        raise HTTPException(status_code=400, detail="Cannot delete default admin")
    from nomad.console.app.services import roles

    async with _ROLES_LOCK:
        users = _load_users()
        if username not in users:
            raise HTTPException(status_code=404, detail="User not found")
        file_role = None if roles.is_local(users[username]) else roles.file_role(username)
        if roles.effective(username, users[username])[0] == "admin":
            if not (roles.admins(users) - {username}):
                raise HTTPException(status_code=400, detail="Cannot delete the last admin")
        del users[username]
        _save_users(users)

    try:
        from nomad.console.app.models.activity import log_action
        await log_action(user=user.get("sub"), action="user_delete", target=username)
    except Exception:
        pass
    # Their key for Admin > Shell, and their shell if one is open (nomad 1.69.0).
    from nomad.console.app.api.routes import shell as shell_routes
    await shell_routes.account_deleted(username)

    out = {"status": "deleted", "username": username}
    if file_role:
        out["note"] = (f"nomad.toml still makes {username} {'an' if file_role[0] in 'aeiou' else 'a'} "
                       f"{file_role}: they have it again if they sign in. Change it in the role list first "
                       "to take it away.")
    return out


@router.post("/change-password")
async def change_password(req: ChangePasswordRequest, user: dict = Depends(get_current_user)):
    """Change current user's password."""
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")

    username = user.get("sub") or user.get("username")
    users = _load_users()
    u = users.get(username)
    if not u:
        raise HTTPException(status_code=404, detail="User not found")

    if not u.get("password_hash"):
        raise HTTPException(
            status_code=400,
            detail="This account signs in with its university password, which is managed centrally, not here.")

    if not _verify_password(req.old_password, u["password_hash"], u["salt"]):
        raise HTTPException(status_code=401, detail="Current password is incorrect")

    if len(req.new_password) < MIN_LOCAL_PASSWORD:
        raise HTTPException(status_code=400,
                            detail=f"Passwords must be at least {MIN_LOCAL_PASSWORD} characters")

    hashed, salt = _hash_password(req.new_password)
    users[username]["password_hash"] = hashed
    users[username]["salt"] = salt
    # Every session begun before this one ends (fix 77): one opened with the
    # old password elsewhere answers nothing now; this page goes on with a
    # new session of its own.
    now = int(time.time())
    users[username]["sessions_gen"] = _gen(users[username]) + 1
    _save_users(users)
    # The key for Admin > Shell (nomad 1.69.0) is locked with this password:
    # it is locked with the new one now, while the Console has both.
    from nomad.console.app.api.routes import shell as shell_routes
    shell_key = await asyncio.to_thread(shell_routes.password_changed, username, req.old_password,
                                        req.new_password)
    from nomad.console.app.services import roles
    claims = {"sub": username, "role": roles.effective(username, users[username])[0],
              "via": "local", **_new_session(now, users[username])}
    await _sso_audit(username, "password_changed", {"other_sessions": "ended",
                                                    **({"shell_key": shell_key} if shell_key else {})})
    return {"status": "password_changed", "token": _session_token(claims), "session": _session_info(claims)}


# ── View as (fix 57) ──
# An administrator sees the Console as one person sees it: their Home, their
# jobs, their lab or course, by the same rules, from a token that names them
# and the administrator. It writes nothing (main.py's read-only middleware;
# no "advice shown" note for them), lasts VIEW_AS_MINUTES (never past the
# administrator's own session), ends for good at Back to my view, and its
# start and end are in the audit log: no audit line, no View as.

def _view_as_ended_file() -> Path:
    return USERS_FILE.with_name("view_as_ended.json")


# Ended in this process: refused here even if the file can't be written.
_ENDED_HERE: dict[str, int] = {}


def _view_as_ended() -> dict:
    """The View as sessions ended before their time: {jti: exp}. A file
    beside users.json, so every Console process and a restart see it."""
    try:
        ended = json.loads(_view_as_ended_file().read_text())
        return ended if isinstance(ended, dict) else {}
    except (OSError, ValueError):
        return {}


def _end_view_as(jti: str, exp: int):
    """Note the session as ended: here at once, and in the file for the
    Console's other processes, read and rewritten under a lock so two ends
    at once both stay."""
    now = time.time()
    until = int(exp or now + VIEW_AS_MINUTES * 60)
    for k in [k for k, v in _ENDED_HERE.items() if v <= now]:
        del _ENDED_HERE[k]
    _ENDED_HERE[jti] = until
    path = _view_as_ended_file()
    lock = os.fdopen(os.open(path.with_suffix(".lock"), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "a")
    try:
        try:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        except ImportError:
            pass
        ended = {k: v for k, v in _view_as_ended().items() if isinstance(v, (int, float)) and v > now}
        ended[jti] = until
        _write_private(path, json.dumps(ended))
    finally:
        lock.close()


def _known_person(name: str) -> bool:
    """Someone nomad knows who hasn't signed in here (fix 60): in the groups
    data or the jobs (the combined database the people pages read), or named
    in nomad.toml's roles. Only for View as: nobody signs in this way."""
    from nomad.console.app.services import roles
    if name in roles.named():
        return True
    import sqlite3
    from nomad.console.app.services.database import get_combined_db_path
    path = get_combined_db_path()
    if not path or not os.path.exists(str(path)):
        return False
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    except sqlite3.Error:
        return False
    try:
        # The groups data is small, so any spelling; the jobs are many, so
        # only the NetID as Slurm writes it (lower case), which an index finds.
        for sql in ("SELECT 1 FROM group_membership WHERE lower(username) = ? LIMIT 1",
                    "SELECT 1 FROM jobs WHERE user_name = ? LIMIT 1"):
            try:
                if conn.execute(sql, (name,)).fetchone():
                    return True
            except sqlite3.Error:
                continue
        return False
    finally:
        conn.close()


async def _leads(name: str) -> list:
    """The labs name leads, by nomad's rules (none when they can't be read)."""
    from nomad.console.app.services.access import labs_led
    led = await labs_led({name})
    return list((led.get(name) or {}).get("leads") or [])


@router.post("/view-as")
async def view_as(req: ViewAsRequest, credentials: HTTPAuthorizationCredentials = Depends(security),
                  user: dict = Depends(get_current_user)):
    if not user or user.get("role") != "admin" or user.get("view_as_by") or user.get("pi_view") or user.get("role_view"):
        raise HTTPException(status_code=403, detail="Administrator access required")
    name = req.username.strip()
    if not _LOGIN_NAME.match(name):
        raise HTTPException(status_code=400, detail="Not a username.")
    users = _load_users()
    record = users.get(name)
    unrecorded = False
    if not record:
        # A record under another spelling is theirs (an account made with
        # capitals): that one decides, as when they sign in.
        lower = name.lower()
        twin = next((k for k in sorted(users) if k.lower() == lower), None)
        if twin is not None:
            name, record = twin, users[twin]
        else:
            # Never signed in here (fix 60): anyone nomad knows, by their
            # NetID, as they would see the Console if they did.
            from starlette.concurrency import run_in_threadpool
            if not await run_in_threadpool(_known_person, lower):
                raise HTTPException(status_code=404, detail=(
                    f"nomad knows no one called {name}: not in the groups data, the jobs or "
                    "nomad.toml, and they haven't signed in to this Console."))
            name, unrecorded = lower, True
    if record and record.get("source") == "demo" and not _is_demo_person(name):
        # Left from a demo this Console no longer runs on: nobody to view as.
        raise HTTPException(status_code=404,
                            detail=f"{name} hasn't signed in to this Console yet, so there is nothing to view as.")
    from nomad.console.app.services import roles
    if unrecorded:
        # The role their first sign-in would give: nomad.toml's, else the
        # directory's rule (AUTH_DEFAULT_ROLE, AUTH_ADMIN_GROUP); as a lab's
        # PI it is a viewer's whatever it is, so the directory isn't asked.
        role = roles.file_role(name) or ("viewer" if req.as_pi else None)
        if not role:
            from starlette.concurrency import run_in_threadpool
            from nomad.console.app.services import auth_providers
            try:
                role = await run_in_threadpool(_first_login_role, name)
            except auth_providers.AuthUnavailable as exc:
                raise HTTPException(status_code=503, detail=(
                    f"The directory can't say which role {name} would have ({exc}), so View as "
                    "didn't start.")) from exc
    else:
        role = roles.effective(name, record)[0]
    if name == user.get("username"):
        raise HTTPException(status_code=400, detail=(
            "That's you: your own PI view is under your name, at the top right."
            if req.as_pi else "An administrator sees everything already."))
    if req.as_pi:
        # Anyone who leads a lab, as its PI sees it (fix 67): an administrator
        # or operator among them too, seen as a viewer who leads it.
        if not await _leads(name):
            raise HTTPException(status_code=400, detail=f"{name} leads no lab here, so there is no PI view of theirs.")
        role = "viewer"
    elif role == "admin":
        raise HTTPException(status_code=400, detail=(
            "An administrator sees everything already (one who leads a lab can be seen as its PI)."))
    now = int(time.time())
    own = _verify_token(credentials.credentials) if credentials else None
    if not own:
        raise HTTPException(status_code=401, detail="Not authenticated")
    # Within the administrator's own session (fix 77): its number (signing
    # out ends both), and never past its end.
    until = min(now + VIEW_AS_MINUTES * 60, _session_end(own))
    if until - now < 60:
        raise HTTPException(status_code=400,
                            detail="Your own session ends in under a minute: sign in again, then View as.")
    minutes = (until - now) // 60
    try:
        from nomad.console.app.models.activity import log_action
        await log_action(user=user["username"], action="view_as", target="auth",
                         details=json.dumps({"as": name, "minutes": minutes,
                                             **({"as_pi": True} if req.as_pi else {}),
                                             **({"signed_in": False} if unrecorded else {})}))
    except Exception:
        raise HTTPException(status_code=503,
                            detail="The audit log can't be written just now, so View as didn't start.")
    claims = {"sub": name, "role": role, "act": {"sub": user["username"]},
              "jti": secrets.token_urlsafe(12), "sid": own["sid"], "start": own["start"],
              "gen": int(own.get("gen") or 0), "until": until}
    if unrecorded:
        claims["unrecorded"] = True        # no record: the token alone says who (current_identity)
    if req.as_pi:
        claims["as_pi"] = True
    token = _session_token(claims)
    return {"token": token, "expires_minutes": minutes, "until": until,
            "user": {"username": name, "role": role, "view_as_by": user["username"], "read_only": True,
                     **({"as_pi": True} if req.as_pi else {})}}


@router.post("/pi-view")
async def pi_view(credentials: HTTPAuthorizationCredentials = Depends(security),
                  user: dict = Depends(get_current_user)):
    """An administrator or operator who leads a lab, switched to the view they
    would have as its PI (fix 67): their own session, as a viewer, until it
    ends or they go back (then for good; the page keeps their own session
    meanwhile). Not read only: what a PI may do (a lab's research
    assistants), they may do here, even an operator, whose own role changes
    no settings; nothing more. In the audit log, as are their changes there."""
    if (not user or user.get("role") not in ("admin", "operator") or user.get("view_as_by") or user.get("pi_view")
            or user.get("role_view")):
        raise HTTPException(status_code=403, detail="For an administrator or operator who leads a lab")
    name = user["username"]
    led = await _leads(name)
    if not led:
        raise HTTPException(status_code=400, detail="You lead no lab here, so there is no PI view to switch to.")
    payload = _verify_token(credentials.credentials) or {}
    until = _session_end(payload) if payload else 0
    now = int(time.time())
    if until - now < 60:
        raise HTTPException(status_code=400, detail="Your session ends in under a minute: sign in again first.")
    try:
        from nomad.console.app.models.activity import log_action
        await log_action(user=name, action="pi_view", target="auth",
                         details=json.dumps({"labs": led, "minutes": (until - now) // 60}))
    except Exception:
        raise HTTPException(status_code=503,
                            detail="The audit log can't be written just now, so the PI view didn't start.")
    claims = {k: v for k, v in payload.items() if k not in ("exp", "iat", "jti", "act", "as_pi", "until")}
    claims.update(sub=name, role="viewer", pi_view=True, jti=secrets.token_urlsafe(12))
    token = _session_token(claims)
    return {"token": token, "until": until, "labs": led,
            "user": {"username": name, "role": "viewer", "pi_view": True}}


class RoleViewRequest(BaseModel):
    role: str


@router.post("/role-view")
async def role_view(req: RoleViewRequest, credentials: HTTPAuthorizationCredentials = Depends(security),
                    user: dict = Depends(get_current_user)):
    """An administrator or operator, seeing the Console as a lower role sees
    it (fix 119): an administrator as an operator or a viewer, an operator as
    a viewer. Their own session, as that role, until they go back (then for
    good; the page keeps their own session meanwhile) or it ends. Not read
    only, and nobody else's: what that role may do, they may do here, as
    themselves, and nothing more; their own jobs, storage and sessions are
    what the pages show. In the audit log, as are their changes there."""
    if (not user or user.get("role") not in ("admin", "operator") or user.get("view_as_by") or user.get("pi_view")
            or user.get("role_view")):
        raise HTTPException(status_code=403, detail="For an administrator or operator in their own view")
    want = (req.role or "").strip().lower()
    below = [r for r in ROLE_VIEWS if _RANK[r] < _RANK[user["role"]]]
    if want not in below:
        raise HTTPException(status_code=400, detail=(
            f"Only a role below yours ({user['role']}): {' or '.join(below)}."))
    name = user["username"]
    payload = _verify_token(credentials.credentials) or {}
    until = _session_end(payload) if payload else 0
    now = int(time.time())
    if until - now < 60:
        raise HTTPException(status_code=400, detail="Your session ends in under a minute: sign in again first.")
    try:
        from nomad.console.app.models.activity import log_action
        await log_action(user=name, action="role_view", target="auth",
                         details=json.dumps({"as": want, "minutes": (until - now) // 60}))
    except Exception:
        raise HTTPException(status_code=503,
                            detail=f"The audit log can't be written just now, so the {want}'s view didn't start.")
    claims = {k: v for k, v in payload.items()
              if k not in ("exp", "iat", "jti", "act", "as_pi", "until", "pi_view", "role_view")}
    claims.update(sub=name, role=want, role_view=want, jti=secrets.token_urlsafe(12))
    token = _session_token(claims)
    return {"token": token, "until": until, "user": {"username": name, "role": want, "role_view": want}}


@router.post("/view-as/stop")
async def view_as_stop(credentials: HTTPAuthorizationCredentials = Depends(security),
                       user: dict = Depends(get_current_user)):
    """The end of a View as session: its token answers nothing after this,
    and the end is in the audit log (the page goes back to the
    administrator's own token)."""
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    if user.get("view_as_by"):
        payload = _verify_token(credentials.credentials) or {}
        try:
            _end_view_as(payload["jti"], _session_last(payload))
        except OSError:
            # Ended in this process; the others take it until its time.
            await _sso_audit(user["view_as_by"], "view_as_end",
                             {"as": user["username"], "noted": "this process only"})
            raise HTTPException(status_code=503,
                                detail="The end of this View as couldn't be written down; it ends at its time.")
        await _sso_audit(user["view_as_by"], "view_as_end", {"as": user["username"]})
    elif user.get("pi_view"):
        # Back from their PI view (fix 67): their own session again, and the
        # PI view's token answers nothing after this, as a View as's.
        payload = _verify_token(credentials.credentials) or {}
        try:
            _end_view_as(payload["jti"], _session_last(payload))
        except OSError:
            await _sso_audit(user["username"], "pi_view_end", {"noted": "this process only"})
            raise HTTPException(status_code=503,
                                detail="The end of this PI view couldn't be written down; it ends with your session.")
        await _sso_audit(user["username"], "pi_view_end", {})
    elif user.get("role_view"):
        # Back from seeing the Console as a lower role (fix 119), for good.
        payload = _verify_token(credentials.credentials) or {}
        try:
            _end_view_as(payload["jti"], _session_last(payload))
        except OSError:
            await _sso_audit(user["username"], "role_view_end", {"as": user["role_view"], "noted": "this process only"})
            raise HTTPException(status_code=503,
                                detail="The end of this view couldn't be written down; it ends with your session.")
        await _sso_audit(user["username"], "role_view_end", {"as": user["role_view"]})
    return {"status": "ok"}


# ── The demo's cast (fix 57; nomad demo --console) ──

def _demo_cast() -> list[dict]:
    """The demo's people, when this Console runs on a demo; else none.

    A demo is all of: demo mode on (NOMAD_CONSOLE_DEMO); no hub's
    combined.db, so the database read is HOME/nomad_demo.db, where `nomad
    demo --console DIR` puts it (with HOME=DIR); and in it the demo_info
    table that command writes, with only its key and value columns. A hub
    never takes demo_info from a site (nomad 1.17.4), and an older hub's
    copy would carry the columns a sync adds, so a hub's database is never
    a demo, whatever the setting says.
    """
    if not settings.DEMO:
        return []
    import sqlite3
    from nomad.console.app.services.database import get_combined_db_path
    try:
        db = Path(get_combined_db_path()).resolve()
        if db != (Path.home() / "nomad_demo.db").resolve() or not db.is_file():
            return []
        conn = sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)
        try:
            if [r[1] for r in conn.execute("PRAGMA table_info(demo_info)")] != ["key", "value"]:
                return []
            rows = dict(conn.execute("SELECT key, value FROM demo_info WHERE key IN ('made_by', 'cast')"))
        finally:
            conn.close()
    except Exception:
        return []
    if rows.get("made_by") != "nomad demo --console":
        return []
    try:
        cast = json.loads(rows.get("cast") or "[]")
    except ValueError:
        return []
    out = []
    for p in cast if isinstance(cast, list) else []:
        if (isinstance(p, dict) and _LOGIN_NAME.match(str(p.get("user") or ""))
                and p.get("role") in VALID_ROLES):
            out.append({"user": p["user"], "role": p["role"], "label": str(p.get("label") or "")[:40],
                        "about": str(p.get("about") or "")[:160]})
    return out


def _is_demo_person(name: str) -> bool:
    return any(p["user"] == name for p in _demo_cast())


@router.post("/demo")
async def demo_login(req: NameRequest):
    """Sign in as one of the demo's cast, with no password: only on a demo,
    and never as someone with an account of another kind here."""
    cast = {p["user"]: p for p in _demo_cast()}
    if not cast:
        raise HTTPException(status_code=404, detail="Not Found")
    person = cast.get(req.username)
    if not person:
        raise HTTPException(status_code=404, detail="Not one of the demo's people.")
    users = _load_users()
    record = users.get(person["user"])
    if record and (record.get("password_hash") or record.get("source") != "demo"):
        raise HTTPException(status_code=403,
                            detail=f"{person['user']} has an account of their own here: sign in as usual.")
    if not record or record.get("role") != person["role"]:
        users[person["user"]] = {"role": person["role"], "password_hash": None, "salt": None,
                                 "created_at": datetime.now().isoformat(), "source": "demo"}
        _save_users(users)
    from nomad.console.app.services import roles
    role = roles.effective(person["user"], _load_users().get(person["user"]))[0]
    claims = {"sub": person["user"], "role": role, "via": "demo",
              **_new_session(record=_load_users().get(person["user"]))}
    token = _session_token(claims)
    await _sso_audit(person["user"], "login", {"method": "demo"})
    return {"token": token, "user": {"username": person["user"], "role": role}, "session": _session_info(claims)}


@router.get("/status")
async def auth_status(request: Request):
    """Whether a login is required (it always is), and how to sign in from
    where this request came: campus sign-in (only through the web server,
    which it needs) and which passwords are taken (on, local or off).

    Answered without a token, so it says nothing else: how many accounts
    exist, or whether the default one does, only helps someone guessing.
    """
    via_proxy = sso.from_proxy(request)
    label = ""
    if via_proxy:
        label = (settings.SSO_LABEL or "").strip()
        if not label:
            from nomad.console.app.api.routes.branding import settings as branding
            institution = branding()["institution"]
            label = f"Sign in with {institution}" if institution \
                else "Sign in with your university account"
    out = {"auth_enabled": True,
           "sso": via_proxy,
           "sso_label": label[:160],
           "password": sso.password_allowed(request)}
    # The demo's people (fix 57), on a demo only: elsewhere the answer is as before.
    cast = _demo_cast()
    if cast:
        out["demo"] = [{k: p[k] for k in ("user", "label", "about")} for p in cast]
        # and the setup's walk-through on its machines (1.74.0)
        from nomad.setup import tryout
        out["demo_setup"] = tryout.link()
    return out


# ── Campus sign-in (app/services/sso.py) ──

async def _sso_audit(name: str, action: str, details: dict):
    try:
        from nomad.console.app.models.activity import log_action
        await log_action(user=name, action=action, target="auth", details=json.dumps(details))
    except Exception:
        pass


@router.get("/sso/start")
async def sso_start(request: Request, state: str = ""):
    """The end of campus sign-in at the web server: the name it signed in
    becomes a one-time code, handed to the page in a URL fragment.

    Reached by the browser itself, so every outcome is a redirect to the
    page, with a code or with one of a few fixed error words.
    """
    def back(**fragment):
        return RedirectResponse("/sso-complete#" + urlencode(fragment), status_code=303,
                                headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})

    if not sso.proxy_secret():
        return back(error="off")
    if not sso.from_proxy(request):
        # The name header without the web server's secret: someone reaching
        # the Console's port directly. Never honoured; worth a line in the log.
        await _sso_audit("(unknown)", "sso_refused", {"reason": "not through the web server",
                                                       "client": sso.client_label(request)})
        return back(error="proxy")
    if not sso.STATE.fullmatch(state or ""):
        return back(error="state")
    try:
        name = sso.signed_in_name(request, _LOGIN_NAME)
    except sso.SsoRefused as exc:
        await _sso_audit("(invalid name)", "sso_refused", {"reason": str(exc)})
        return back(error=exc.code)

    users = _load_users()
    record = users.get(name)
    if record and record.get("source") == "demo" and not _is_demo_person(name):
        record = None   # left from a demo (see login)
    if record and record.get("password_hash"):
        # A local account (the break-glass admin, say). Campus sign-in never
        # stands in for its password, whatever the identity provider calls
        # someone.
        await _sso_audit(name, "sso_refused", {"reason": "a local account's name"})
        return back(error="local")
    if not record:
        try:
            role = _first_login_role(name)
        except Exception:
            return back(error="unavailable")
        record = {"role": role, "password_hash": None, "salt": None,
                  "created_at": datetime.now().isoformat(), "source": "sso"}
        users[name] = record
        _save_users(users)
    try:
        code = sso.issue_code(name, state)
    except sso.SsoRefused as exc:
        return back(error=exc.code)
    return back(code=code, state=state)


@router.post("/sso/exchange")
async def sso_exchange(req: SsoExchangeRequest, request: Request):
    """A one-time code from /sso/start, for a session token."""
    if not sso.from_proxy(request):
        raise HTTPException(status_code=403,
                            detail="Campus sign-in works only through the Console's web address.")
    name = sso.redeem(req.code, req.state)
    record = _load_users().get(name) if name else None
    if not record or record.get("password_hash"):
        raise HTTPException(status_code=401,
                            detail="This sign-in has expired or was already used. Sign in again.")
    from nomad.console.app.services import roles
    role = roles.effective(name, record)[0]
    claims = {"sub": name, "role": role, "via": "sso", **_new_session(record=record)}
    token = _session_token(claims)
    await _sso_audit(name, "login", {"method": "campus sign-in"})
    return {"token": token, "user": {"username": name, "role": role}, "signout_url": sso.logout_url(),
            "session": _session_info(claims)}
