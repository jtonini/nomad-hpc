"""The institution running this Console, for the sign-in page.

From nomad.toml on this machine, read on every request (an edit needs no
restart):

    [console.branding]
    institution = "Example University"    # default: [support] institution
    unit = "Research Computing"           # a second line: who runs it
    # or several lines, in order (at most 3):
    # unit = ["Research Computing", "Office of Information Technology"]
    logo = "~/.config/nomad/branding/logo.png"
    logo_dark = "~/.config/nomad/branding/logo-dark.png"   # optional
    # What signing in leads to, under "Sign in to see" (fix 105): up to 4
    # lines of up to 120 characters; [] shows none; unset, ABOUT below.
    # about = ["Your jobs: ...", "Your lab, if you lead one: ...", "..."]
    # The site's own words (fix 152), in the Console's pages and messages:
    # username_word = "NetID"   # what a username is called (default "username")
    # staff = "the HPC team"    # who looks after it (default: [support] team + " staff",
    #                           #   "Research Computing staff" when no team is set)

A logo is a PNG, JPEG, WebP or SVG file of up to 1 MB. Without logo_dark the
page shows the logo on a white plate in the dark theme, which suits a logo
drawn for white paper.

Both routes answer without a token: what they say is on the sign-in page.
The logo route serves only the file nomad.toml names, and only when its
contents are an image of one of those kinds, so a mistyped path cannot hand
out some other file.
"""
from __future__ import annotations

import hashlib
import logging
import os
import stat
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response

from nomad.console.app.services.access import require_admin

router = APIRouter()
log = logging.getLogger("nomad.console.branding")

MAX_LOGO = 1_000_000
MAX_TEXT = 120
MAX_WORD = 40
DEFAULT_TEAM = "Research Computing"
MAX_UNITS = 3
MAX_ABOUT = 4
# What a person finds once signed in, said on the sign-in page (fix 105): someone
# who came from the corridor display's link knows what the NetID is for.
ABOUT = [
    "Your jobs: those running now, and how the finished ones used what they asked for",
    "Your lab, if you lead one: its people, its use, and account requests",
    "The clusters: how busy they are, and how long a job waits",
]
_EXTENSIONS = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
               ".webp": "image/webp", ".svg": "image/svg+xml"}


def _nomad_config() -> dict:
    try:
        from nomad.config import load_config
        return load_config() or {}
    except Exception as exc:                  # an unreadable nomad.toml: no branding
        log.warning("branding not read from nomad.toml: %s", type(exc).__name__)
        return {}


def _text(value) -> str:
    if not isinstance(value, str):
        return ""
    value = " ".join(value.split())           # one line, no control characters
    return "".join(c for c in value if c.isprintable())[:MAX_TEXT]


def _lines(value) -> list[str]:
    """unit as lines: one string, or a list of them (empty ones dropped)."""
    items = value if isinstance(value, list) else [value]
    return [t for t in (_text(v) for v in items) if t][:MAX_UNITS]


def settings() -> dict:
    """institution, unit (its lines), and the logo paths as nomad.toml gives
    them."""
    cfg = _nomad_config()
    console = cfg.get("console") if isinstance(cfg.get("console"), dict) else {}
    section = console.get("branding") if isinstance(console.get("branding"), dict) else {}
    support = cfg.get("support") if isinstance(cfg.get("support"), dict) else {}
    return {
        "institution": _text(section.get("institution")) or _text(support.get("institution")),
        "units": _lines(section.get("unit")),
        "logo": section.get("logo") if isinstance(section.get("logo"), str) else "",
        "logo_dark": section.get("logo_dark") if isinstance(section.get("logo_dark"), str) else "",
        "about": ([t for t in (_text(v) for v in section["about"]) if t][:MAX_ABOUT]
                  if isinstance(section.get("about"), list) else list(ABOUT)),
        # Sizes of disk space and files (fix 136): [console] size_units, "decimal" (TB, GB: 1000s, as
        # disks are sold; the default) or "binary" (TiB, GiB: 1024s, as du -h); a person may switch.
        "size_units": console.get("size_units") if console.get("size_units") in ("decimal", "binary") else "decimal",
        # Where staff start (nomad 1.68.4): [console] staff_start, "overview" (the clusters; the
        # default) or "home" (their own work, as everyone else). Everyone else starts on Home.
        "staff_start": "home" if console.get("staff_start") == "home" else "overview",
        # The site's words (fix 152): what a username is called, and who looks after the Console.
        "username_word": _text(section.get("username_word"))[:MAX_WORD] or "username",
        "staff": (_text(section.get("staff"))[:MAX_WORD]
                  or f"{_text(support.get('team'))[:MAX_WORD] or DEFAULT_TEAM} staff"),
    }


def words() -> dict:
    """The site's words for the Console's own messages (fix 152):
    {"username": "username", "staff": "Research Computing staff"}, or what
    [console.branding] username_word and staff (or [support] team) say."""
    s = settings()
    return {"username": s["username_word"], "staff": s["staff"]}


def _kind(data: bytes) -> str | None:
    """The image type the bytes themselves say, whatever the file is called."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    head = data[:2048].lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    if (head.startswith(b"<svg") or head.startswith(b"<?xml")) and b"<svg" in head:
        return "image/svg+xml"
    return None


def read_logo(path: str) -> tuple[bytes, str] | None:
    """(contents, media type) of the logo at ``path``, or None when there is
    no usable image there (the reason goes in the server log)."""
    if not path:
        return None
    p = Path(path).expanduser()
    if not p.is_absolute():
        log.warning("logo %r: give a full path", path)
        return None
    media = _EXTENSIONS.get(p.suffix.lower())
    if not media:
        log.warning("logo %s: not a .png, .jpg, .webp or .svg file", p)
        return None
    try:
        fd = os.open(p, os.O_RDONLY | os.O_NONBLOCK)
    except OSError as exc:
        log.warning("logo %s cannot be read (%s)", p, exc.strerror or type(exc).__name__)
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_LOGO:
            log.warning("logo %s: not a regular file of up to 1 MB", p)
            return None
        chunks, size = [], 0
        while size <= MAX_LOGO:
            chunk = os.read(fd, MAX_LOGO + 1 - size)
            if not chunk:
                break
            chunks.append(chunk)
            size += len(chunk)
        data = b"".join(chunks)
    except OSError as exc:
        log.warning("logo %s cannot be read (%s)", p, exc.strerror or type(exc).__name__)
        return None
    finally:
        os.close(fd)
    kind = _kind(data)
    if len(data) > MAX_LOGO or kind is None or kind != media:
        log.warning("logo %s: its contents are not the image its name says", p)
        return None
    return data, kind


@router.get("")
async def branding():
    """What the sign-in page shows about the institution."""
    s = settings()
    # unit: the first line, as before; units: every line.
    return {"institution": s["institution"],
            "unit": s["units"][0] if s["units"] else "", "units": s["units"],
            "logo": read_logo(s["logo"]) is not None,
            "logo_dark": read_logo(s["logo_dark"]) is not None,
            "about": s["about"], "size_units": s["size_units"], "staff_start": s["staff_start"],
            "words": {"username": s["username_word"], "staff": s["staff"]}}


@router.get("/logo")
async def logo(request: Request, variant: str = "light"):
    """The logo nomad.toml names (variant=dark: logo_dark)."""
    if variant not in ("light", "dark"):
        raise HTTPException(status_code=404, detail="No such logo.")
    found = read_logo(settings()["logo_dark" if variant == "dark" else "logo"])
    if found is None:
        raise HTTPException(status_code=404, detail="No logo is set.")
    data, media = found
    etag = '"' + hashlib.sha256(data).hexdigest()[:20] + '"'
    # Browsers ask every time (an unchanged logo is a 304 with no body), so
    # a new logo in nomad.toml shows at once instead of the old one lingering.
    headers = {"ETag": etag, "Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff",
               # An SVG is a document that can carry script; shown as an image
               # it never runs, and opened on its own it is kept from running.
               "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox"}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    return Response(content=data, media_type=media, headers=headers)


@router.get("/offcampus", dependencies=[Depends(require_admin)])
async def offcampus_page(download: bool = False):
    """The page for visitors off the campus network ([console.offcampus]), one
    self-contained HTML file to give to IT (app.services.offcampus). Admins
    only: it is for whoever arranges the Console's public address."""
    from nomad.console.app.services.offcampus import build
    s = settings()
    page = build(_nomad_config(), s, read_logo(s["logo"]), read_logo(s["logo_dark"]))
    headers = {"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store",
               # Nothing in it runs or loads from anywhere.
               "Content-Security-Policy": "default-src 'none'; img-src data:; font-src data:; "
                                          "style-src 'unsafe-inline'; sandbox"}
    if download:
        headers["Content-Disposition"] = 'attachment; filename="nomad-offcampus.html"'
    return Response(content=page, media_type="text/html; charset=utf-8", headers=headers)
