# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""The page off-campus visitors see instead of the Console.

Where the Console is reachable only on the campus network and its VPN, a
visitor from outside gets the browser's "can't be reached" error and no idea
what to do. The institution's IT group can give the Console's name a public
address that serves this page instead (split DNS: inside, the name keeps
pointing to the Console). The page says the Console is on the institution's
network and how to connect to the VPN, in the Console's own look, with the
institution's logo and name.

It is one self-contained HTML file: the picture, fonts and logo are inside
it, there is no script, and it loads nothing from anywhere, so a web server
only has to serve the file. Built from nomad.toml:

    [console.branding]             institution, unit (lines), logo, logo_dark
    [console.offcampus]
    network = "the Example University network"   # default: "the <institution> network"
    vpn = "the University VPN"                   # default: "the VPN"
    steps = [                                    # "Come back here and reload" is added
      { title = "Connect to the VPN", text = "Open the VPN app, connect to **vpn.example.edu** and sign in." },
      { title = "Approve the second factor", text = "Approve the prompt on your phone." },
    ]
    links = [                                    # the first is a button, the rest listed
      { text = "Connecting to the VPN", url = "https://help.example.edu/vpn" },
    ]
    note = "The VPN is for students, faculty and staff."

**text** in a step is set in bold. Everything else is text: nothing in
nomad.toml reaches the page as HTML.
"""
from __future__ import annotations

import base64
import html
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]          # the Console's checkout
ASSET_DIRS = [ROOT / "frontend" / "dist" / "assets", ROOT / "frontend" / "src" / "assets",
              ROOT / "frontend" / "src" / "assets" / "fonts"]
MAX_TEXT = 400
MAX_STEPS = 6
MAX_LINKS = 6


def _asset(pattern: str) -> bytes | None:
    """The Console's own picture or font: the built copy (hashed name) or the
    source one."""
    for d in ASSET_DIRS:
        for p in sorted(d.glob(pattern)) if d.is_dir() else ():
            try:
                return p.read_bytes()
            except OSError:
                continue
    return None


def _text(value, limit: int = MAX_TEXT) -> str:
    if not isinstance(value, str):
        return ""
    value = " ".join(value.split())
    return "".join(c for c in value if c.isprintable())[:limit]


def _rich(value: str) -> str:
    """Escaped text, with **bold**."""
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", html.escape(value))


def _url(value) -> str | None:
    v = _text(value, 2000)
    return v if re.match(r"^https?://[^\s\"'<>]+$", v) else None


def settings(cfg: dict, branding: dict) -> dict:
    """[console.offcampus] read and checked, with the defaults filled in."""
    console = cfg.get("console") if isinstance(cfg.get("console"), dict) else {}
    sec = console.get("offcampus") if isinstance(console.get("offcampus"), dict) else {}
    institution = branding.get("institution") or ""
    network = _text(sec.get("network")) or (f"the {institution} network" if institution
                                            else "the campus network")
    vpn = _text(sec.get("vpn")) or "the VPN"
    steps = []
    for s in sec.get("steps") or []:
        if isinstance(s, dict) and _text(s.get("title")):
            steps.append({"title": _text(s.get("title"), 120), "text": _text(s.get("text"))})
    if not steps:
        steps = [{"title": "Connect to the VPN",
                  "text": f"Connect to {vpn} and sign in with your usual account."}]
    links = []
    for item in sec.get("links") or []:
        if isinstance(item, dict) and _text(item.get("text"), 120) and _url(item.get("url")):
            links.append({"text": _text(item.get("text"), 120), "url": _url(item.get("url"))})
    return {"network": network, "vpn": vpn, "steps": steps[:MAX_STEPS],
            "links": links[:MAX_LINKS], "note": _text(sec.get("note")),
            "configured": bool(sec)}


def _data_uri(data: bytes, media: str) -> str:
    return f"data:{media};base64,{base64.b64encode(data).decode()}"


def build(cfg: dict, branding: dict, logo: tuple | None, logo_dark: tuple | None) -> str:
    """The page. ``branding``: institution and units (branding.settings());
    ``logo``/``logo_dark``: (bytes, media type) or None (branding.read_logo)."""
    s = settings(cfg, branding)
    e = html.escape
    fonts = []
    for family, weight, pattern in (("Jost", "300", "jost-latin-300-normal*.woff2"),
                                    ("Jost", "400", "jost-latin-400-normal*.woff2"),
                                    ("Inter", "100 900", "inter-latin-wght-normal*.woff2")):
        data = _asset(pattern)
        if data:
            fonts.append(f"@font-face {{ font-family: '{family}'; font-weight: {weight}; "
                         f"font-display: swap; src: url({_data_uri(data, 'font/woff2')}) "
                         "format('woff2'); }")
    hero = _asset("nomad-hero*.webp")
    if hero:
        top = (f'<div class="hero"><img src="{_data_uri(hero, "image/webp")}" alt="NØMAÐ" '
               'width="768" height="432"><div class="type tagline"><span aria-hidden="true">'
               '<b>N</b><b>Ø</b>de <b>M</b>onitoring <b>A</b>nd <b>Ð</b>iagnostics</span></div></div>')
    else:
        top = '<div class="type wordmark">N<b>Ø</b>MA<b>Ð</b></div>'

    # The institution, as on the sign-in page: logo beside its name and units.
    institution = branding.get("institution") or ""
    units = branding.get("units") or []
    light = logo or logo_dark
    org = ""
    if light or institution:
        pic = ""
        if light:
            dark_src = (f'<source media="(prefers-color-scheme: dark)" '
                        f'srcset="{_data_uri(*logo_dark)}">' if logo_dark and logo else "")
            # A logo drawn for white paper sits on a white plate in the dark
            # theme, unless there is a version for dark backgrounds.
            plate = "" if logo_dark else " plate"
            pic = (f'<picture class="logo{plate}">{dark_src}'
                   # Beside the name it is decoration; alone, it says what it is.
                   f'<img src="{_data_uri(*light)}" alt="{"" if institution else "Institution logo"}">'
                   "</picture>")
        names = ""
        if institution:
            names = (f'<div class="names"><div class="inst">{e(institution)}</div>'
                     + "".join(f'<div class="unit">{e(u)}</div>' for u in units) + "</div>")
        org = f'<div class="org">{pic}{names}</div>'

    steps = "".join(f"<li><strong>{e(st['title'])}</strong>"
                    + (f"<span>{_rich(st['text'])}</span>" if st["text"] else "") + "</li>"
                    for st in s["steps"])
    steps += ("<li><strong>Come back here and reload</strong>"
              "<span>The Console's sign-in page opens instead of this one.</span></li>")
    buttons = '<a class="button primary" href="/">Reload</a>'
    if s["links"]:
        first = s["links"][0]
        buttons += f'<a class="button" href="{e(first["url"])}">{e(first["text"])}</a>'
    more = ""
    if len(s["links"]) > 1:
        more = ("More help: " + ", ".join(f'<a href="{e(x["url"])}">{e(x["text"])}</a>'
                                          for x in s["links"][1:]) + ". ")
    note = (f'<p class="note">{more}{e(s["note"]) + " " if s["note"] else ""}Connected and still '
            "seeing this page? Wait a minute and reload: your computer can remember the old "
            "address for a few minutes.</p>")
    title = "NØMAÐ Console: connect to the VPN"

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>{e(title)}</title>
<style>
{chr(10).join(fonts)}
:root {{ --bg: #0a0a0c; --card: #111114; --fg: #fafafa; --muted: #a1a1aa; --border: #27272a;
  --brand: #818cf8; --button: #6366f1; --step: #1c1c22; }}
@media (prefers-color-scheme: light) {{
  :root {{ --bg: #f7f7f9; --card: #ffffff; --fg: #0a0a0c; --muted: #52525b; --border: #e4e4e7;
    --brand: #4f46e5; --button: #4f46e5; --step: #eef2ff; }}
}}
* {{ box-sizing: border-box; }}
html, body {{ margin: 0; }}
body {{ min-height: 100vh; display: flex; align-items: center; justify-content: center;
  padding: 32px 16px; background: var(--bg); color: var(--fg);
  font: 15px/1.55 'Inter', system-ui, -apple-system, 'Segoe UI', sans-serif;
  -webkit-font-smoothing: antialiased; }}
main {{ width: 100%; max-width: 440px; }}
.hero {{ position: relative; }}
.hero img {{ display: block; width: 100%; height: auto; border-radius: 10px; border: 1px solid var(--border); }}
.type {{ font-family: 'Jost', 'Inter', system-ui, sans-serif; font-weight: 300; text-transform: uppercase; }}
.type b {{ font-weight: 400; }}
.wordmark {{ text-align: center; font-size: 34px; letter-spacing: .35em; }}
.tagline {{ position: absolute; left: calc(6.5% - 7px); top: calc(67% - 3px);
  padding: 3px 4px 3px 7px; border-radius: 4px; font-size: clamp(7px, 2.1vw, 9px);
  line-height: 1.2; letter-spacing: .2em; white-space: nowrap; color: rgba(255,255,255,.82);
  text-shadow: 0 0 6px #000; background: rgba(255,255,255,.12); border: 1px solid rgba(255,255,255,.18);
  -webkit-backdrop-filter: blur(4px); backdrop-filter: blur(4px); }}
.tagline b {{ color: #fff; }}
.console {{ margin: 14px 0 6px; text-align: center; font-size: 12px; letter-spacing: .5em; }}
.org {{ display: flex; align-items: center; justify-content: center; gap: 22px; padding: 10px 0 20px; }}
.logo img {{ display: block; height: 64px; width: auto; }}
@media (prefers-color-scheme: dark) {{
  .logo.plate img {{ height: 76px; background: #fff; border-radius: 6px; padding: 6px; }}
}}
.names {{ text-align: left; line-height: 1.25; }}
.inst {{ font-size: 15px; font-weight: 600; }}
.unit {{ margin-top: 3px; font-size: 13px; color: var(--muted); }}
.card {{ background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 24px; }}
h1 {{ margin: 0 0 6px; font-size: 20px; line-height: 1.3; font-weight: 600; letter-spacing: -0.01em; }}
.lead {{ margin: 0 0 20px; color: var(--muted); }}
ol {{ list-style: none; margin: 0 0 22px; padding: 0; counter-reset: step; }}
ol li {{ counter-increment: step; position: relative; padding: 0 0 14px 40px; }}
ol li:last-child {{ padding-bottom: 0; }}
ol li::before {{ content: counter(step); position: absolute; left: 0; top: -1px; width: 26px; height: 26px;
  display: grid; place-items: center; border-radius: 50%; background: var(--step);
  color: var(--brand); font-weight: 600; font-size: 13px; }}
ol li strong {{ display: block; font-weight: 600; }}
ol li span {{ color: var(--muted); font-size: 14px; }}
ol li span b {{ color: var(--fg); font-weight: 500; }}
.actions {{ display: flex; flex-wrap: wrap; gap: 10px; }}
a.button {{ display: inline-flex; align-items: center; justify-content: center; flex: 1 1 180px;
  padding: 10px 14px; border-radius: 8px; font-weight: 500; font-size: 14px; text-decoration: none;
  border: 1px solid var(--border); color: var(--fg); }}
a.button.primary {{ background: var(--button); border-color: var(--button); color: #fff; }}
a.button:hover {{ filter: brightness(1.12); }}
a:focus-visible {{ outline: 2px solid var(--brand); outline-offset: 2px; }}
.note {{ margin: 20px 0 0; padding-top: 16px; border-top: 1px solid var(--border); color: var(--muted); font-size: 13px; }}
.note a {{ color: var(--brand); }}
</style>
</head>
<body>
<main>
  {top}
  <div class="type console">Console</div>
  {org}
  <div class="card">
    <h1>Connect to the VPN to open the Console</h1>
    <p class="lead">The NØMAÐ Console is on {e(s["network"])}. From off campus, it opens once
      you are connected to {e(s["vpn"])}.</p>
    <ol>{steps}</ol>
    <div class="actions">{buttons}</div>
    {note}
  </div>
</main>
</body>
</html>
"""
