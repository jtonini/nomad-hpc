"""Campus sign-in (SSO) through a web server in front of the Console.

The Console never sees a campus password this way. A web server (Apache with
mod_auth_openidc or mod_shib, say) signs the person in with the university's
identity provider and then passes ONE request to the Console,
GET /api/auth/sso/start, with the signed-in name in a header. The Console
turns that into its own session.

Trust rests on two things, both set up on the web server:

  * It removes any copy of the name header a browser sends, and sets it only
    on /api/auth/sso/start, from the name the identity provider gave.
  * It adds a shared secret to every request it passes on
    (X-Nomad-Proxy-Auth). The Console honours the name header only alongside
    the right secret. Where the Console listens on 127.0.0.1, anyone who
    reaches that port another way (an ssh tunnel, a local account) could
    otherwise send any name they liked; the peer address cannot tell them
    apart, since both arrive from 127.0.0.1.

The same secret tells the Console a request came through the web server at
all, which is how password sign-in can be kept off the public address while
the ssh tunnel keeps the break-glass (PASSWORD_LOGIN in app/core/config.py).

The name never travels in a URL. /api/auth/sso/start answers with a redirect
to /sso-complete#code=..., a one-time code good for 60 seconds that the page
exchanges for a session (POST /api/auth/sso/exchange). A fragment never
reaches a server log; the code is spent on its first use, right or wrong; and
it is tied to a random value the page chose before it left, so a code from
someone else's sign-in cannot be slipped into another browser.

The name always comes in X-Remote-User. It is not a setting: the web
server's two lines for it (remove any copy a browser sends, set the real
one) and the Console's must name the same header, and a Console reading
another one while the web server cleans X-Remote-User would let a browser
send the name itself.

Settings: SSO, SSO_SECRET_FILE, SSO_DOMAIN, SSO_LABEL, SSO_LOGOUT_URL and
PASSWORD_LOGIN, as NOMAD_CONSOLE_ environment variables like the rest of the
Console's sign-in settings.
"""
from __future__ import annotations

import hmac
import logging
import os
import re
import secrets
import stat
import threading
import time
from pathlib import Path

from nomad.console.app.core.config import settings

log = logging.getLogger("nomad.console.sso")

PROXY_HEADER = "X-Nomad-Proxy-Auth"
NAME_HEADER = "X-Remote-User"
# Headers a reverse proxy adds (mod_proxy adds the X-Forwarded ones by
# default). A request carrying any of them, or a proxy secret of any value,
# is treated as coming from the public address when it is a question of
# taking a password: a secret that does not match, or a web server with none,
# must not turn the public address into the break-glass. Someone reaching the
# port directly can add these only to be refused more.
_PUBLIC_MARKS = (PROXY_HEADER, "X-Forwarded-For", "X-Forwarded-Host", "X-Forwarded-Server",
                 "X-Forwarded-Proto", "Forwarded", "X-Real-IP")
MIN_SECRET = 32
CODE_SECONDS = 60
MAX_PENDING = 1000
PER_NAME = 3                      # codes waiting for one name; older ones are dropped
STATE = re.compile(r"[A-Za-z0-9_-]{16,128}")


class SsoRefused(Exception):
    """A sign-in the Console will not honour. ``code`` is one of a fixed set
    the page turns into a message; nothing else from the request goes back."""

    def __init__(self, code: str, why: str = ""):
        super().__init__(why or code)
        self.code = code


# -- settings ----------------------------------------------------------------

_warned: set[str] = set()


def _warn_once(why: str) -> None:
    if why not in _warned:
        _warned.add(why)
        log.warning("campus sign-in is off: %s", why)


def _read_secret() -> tuple[str | None, str | None]:
    """(secret, None), or (None, why campus sign-in cannot work as set up).
    Read on every call, so a new secret needs no restart."""
    path = Path(settings.SSO_SECRET_FILE).expanduser()
    try:
        # Not through a link, and never waiting on a pipe.
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0))
    except OSError as exc:
        return None, f"the secret file {path} cannot be read ({exc.strerror or type(exc).__name__})"
    try:
        st = os.fstat(fd)
        # Not through a Python file object until it is known to be a plain
        # file: opening a directory that way raises.
        text = os.read(fd, 4096).decode("utf-8", "replace") if stat.S_ISREG(st.st_mode) else ""
    except OSError as exc:
        return None, f"the secret file {path} cannot be read ({exc.strerror or type(exc).__name__})"
    finally:
        os.close(fd)
    if not stat.S_ISREG(st.st_mode):
        return None, f"the secret file {path} is not a regular file"
    if st.st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        return None, f"the secret file {path} is open to other accounts (chmod 600 it)"
    secret = text.strip()
    if len(secret) < MIN_SECRET or not secret.isascii() or any(c.isspace() or not c.isprintable() for c in secret):
        return None, f"the secret in {path} must be one line of at least {MIN_SECRET} printable characters"
    return secret, None


def problem() -> str | None:
    """Why campus sign-in cannot work as configured, or None when it can (or
    when it is simply turned off)."""
    return _read_secret()[1] if settings.SSO else None


def proxy_secret() -> str | None:
    """The shared secret, or None when campus sign-in is off or unusable (the
    reason goes in the server log, once)."""
    if not settings.SSO:
        return None
    secret, why = _read_secret()
    if why:
        _warn_once(why)
    return secret


def from_proxy(request) -> bool:
    """Whether this request came through the web server: it carries the
    shared secret, once, exactly."""
    secret = proxy_secret()
    if not secret:
        return False
    values = request.headers.getlist(PROXY_HEADER)
    if len(values) != 1:
        return False
    return hmac.compare_digest(values[0].encode("utf-8", "replace"), secret.encode())


def password_mode() -> str:
    """on, local or off (PASSWORD_LOGIN; empty means on without SSO, local
    with it). A value it does not know counts as local, the narrower."""
    mode = (settings.PASSWORD_LOGIN or "").strip().lower()
    if not mode:
        return "local" if settings.SSO else "on"
    if mode not in ("on", "local", "off"):
        _warn_once_mode(mode)
        return "local"
    return mode


def _warn_once_mode(mode: str) -> None:
    key = f"mode:{mode}"
    if key not in _warned:
        _warned.add(key)
        log.warning("PASSWORD_LOGIN=%r is not on, local or off: treated as local", mode)


def looks_public(request) -> bool:
    """Whether the request shows any sign of a web server in front: the
    secret (right or wrong) or a forwarding header."""
    return any(request.headers.get(h) is not None for h in _PUBLIC_MARKS)


def password_allowed(request) -> str:
    """What password sign-in this request may use: on, local or off.

    With campus sign-in and ``local``, the break-glass is for requests that
    reach the Console directly (an ssh tunnel); anything that came through a
    web server is refused, even when the secret is missing or wrong.
    """
    mode = password_mode()
    if mode == "local" and settings.SSO and (from_proxy(request) or looks_public(request)):
        return "off"
    return mode


def client_label(request) -> str:
    """Where a request came from, for the audit log. A request that reached
    the port directly is labelled so: its X-Forwarded-For, which uvicorn
    trusts from 127.0.0.1, is whatever the sender chose."""
    if settings.SSO and not from_proxy(request):
        return "direct to the Console's port"
    return request.client.host if request.client else "unknown"


def logout_url() -> str:
    """SSO_LOGOUT_URL if it is a path on this site, else empty."""
    url = (settings.SSO_LOGOUT_URL or "").strip()
    if url.startswith("/") and not url.startswith("//") and "\\" not in url \
            and url.isascii() and url.isprintable() and len(url) <= 1000:
        return url
    return ""


# -- the signed-in name -------------------------------------------------------

def signed_in_name(request, valid_name) -> str:
    """The name the web server signed in, as a Console username: lower case,
    the domain checked and removed, and a name ``valid_name`` accepts."""
    values = request.headers.getlist(NAME_HEADER)
    if len(values) != 1:
        raise SsoRefused("name", f"{len(values)} name headers")
    raw = values[0].strip()
    domain = (settings.SSO_DOMAIN or "").strip().lower().lstrip("@")
    if domain:
        user, at, dom = raw.rpartition("@")
        if not at or dom.lower() != domain:
            raise SsoRefused("domain", "a name from another domain")
        raw = user
    elif "@" in raw:
        raise SsoRefused("domain", "a name with a domain, and SSO_DOMAIN is not set")
    name = raw.lower()
    if not valid_name.fullmatch(name):
        raise SsoRefused("name", "a name the Console cannot use")
    return name


# -- one-time codes -----------------------------------------------------------

_PENDING: dict[str, tuple[str, str, float]] = {}      # code -> (name, state, expires)
_LOCK = threading.Lock()


def issue_code(name: str, state: str) -> str:
    """A new code for ``name``. At most PER_NAME wait for one name (the
    oldest go first), so one person signing in over and over cannot fill
    the list for everyone else."""
    now = time.time()
    with _LOCK:
        for c in [c for c, (_, _, t) in _PENDING.items() if t <= now]:
            del _PENDING[c]
        mine = [c for c, (n, _, _) in _PENDING.items() if n == name]       # oldest first
        for c in mine[:max(0, len(mine) - PER_NAME + 1)]:
            del _PENDING[c]
        if len(_PENDING) >= MAX_PENDING:
            raise SsoRefused("busy", "too many sign-ins waiting")
        code = secrets.token_urlsafe(32)
        _PENDING[code] = (name, state, now + CODE_SECONDS)
    return code


def redeem(code: str, state: str) -> str | None:
    """The name a code was issued for, or None. A code is spent on its first
    use, whether or not the rest is right."""
    with _LOCK:
        entry = _PENDING.pop(code, None)
    if not entry:
        return None
    name, want, expires = entry
    if expires <= time.time() or not hmac.compare_digest(want.encode(), state.encode("utf-8", "replace")):
        return None
    return name
