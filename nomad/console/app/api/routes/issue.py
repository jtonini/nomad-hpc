"""Issue reporting endpoints — integrates with nomad.issue module.

Console-specific additions:
- GitHub token from nomad.toml [issue_reporting] (seamless API submission)
- Direct support email
- Auto-labeling with source:console and institution name

Who may do what:
- Anyone logged in can contact support. That goes to this site's own support
  address, is size-limited, and is rate-limited per person.
- Searching and filing GitHub issues spends the site's GitHub token and
  publishes to a public repository, so it is for administrators.
- System information (version, collectors, database statistics) describes the
  installation, so it is for operators and administrators.
"""

import json
import logging
import secrets
import smtplib
import ssl
import time
from email.mime.text import MIMEText
from pathlib import Path
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from nomad.console.app.services.access import require_admin, require_operator, require_user
from nomad.console.app.services.database import get_db_path

router = APIRouter()
log = logging.getLogger("nomad.console.issue")

REPO = "jtonini/nomad-hpc"

# ── This site's settings ──
# They differ from one institution to the next, so they live in nomad.toml,
# where the CLI reads them too:
#   [mail]             host, port, starttls, tls_name, ca_bundle, extra_ca, from
#   [support]          email, institution, user_email_domain
#   [issue_reporting]  github_token_file (or github_token), contact_email
# ~/.nomad/console.json, where the Console used to keep them, is still read for
# anything nomad.toml does not set, and the server log names what should move.
CONSOLE_CONFIG = Path.home() / ".nomad" / "console.json"

# console.json's name for each setting <- where nomad.toml keeps it, best first
_SITE_KEYS = {
    "smtp_host": [("mail", "host")],
    "smtp_port": [("mail", "port")],
    "smtp_starttls": [("mail", "starttls")],
    "smtp_tls_name": [("mail", "tls_name")],
    "smtp_ca_bundle": [("mail", "ca_bundle")],
    "smtp_extra_ca": [("mail", "extra_ca")],
    "from_email": [("mail", "from")],
    "user_email_domain": [("support", "user_email_domain")],
    "support_email": [("support", "email"), ("issue_reporting", "support_email")],
    "institution": [("support", "institution"), ("issue_reporting", "institution_name")],
    "contact_email": [("issue_reporting", "contact_email")],
}
_WARNED: set[str] = set()


def _load_console_config() -> dict:
    if CONSOLE_CONFIG.exists():
        try:
            return json.loads(CONSOLE_CONFIG.read_text())
        except Exception:
            pass
    return {}


def _nomad_config() -> dict:
    """nomad's own config, found and read the way nomad finds and reads it."""
    try:
        from nomad.config import load_config
        return load_config() or {}
    except Exception:
        return {}


def _site_settings() -> dict:
    """This site's mail, support and GitHub settings, under console.json's names.

    Read on every request, so an edit to nomad.toml needs no restart.
    """
    toml = _nomad_config()
    old = _load_console_config()

    def section(name):
        value = toml.get(name)
        return value if isinstance(value, dict) else {}

    out, from_old = {}, []
    for key, sources in _SITE_KEYS.items():
        value = next((section(s).get(k) for s, k in sources
                      if section(s).get(k) not in (None, "")), None)
        if value is None and old.get(key) not in (None, ""):
            value = old[key]
            from_old.append(key)
        out[key] = value

    issues = section("issue_reporting")
    token = ""
    if issues.get("github_token_file"):
        try:
            token = Path(issues["github_token_file"]).expanduser().read_text().strip()
        except OSError as exc:
            log.warning("cannot read [issue_reporting] github_token_file: %s", exc)
    token = token or issues.get("github_token") or ""
    if not token and old.get("github_token"):
        token = old["github_token"]
        from_old.append("github_token")
    out["github_token"] = token or None

    new = sorted(set(from_old) - _WARNED)
    if new:
        _WARNED.update(new)
        log.warning("still reading %s from %s; move to nomad.toml ([mail], [support], "
                    "[issue_reporting])", ", ".join(new), CONSOLE_CONFIG)
    return out


def _collector_config(site: dict) -> dict:
    """The part of nomad's config its IssueCollector reads (institution, contact).

    Both spellings, so nomad releases before and after [support] agree.
    """
    return {
        "issue_reporting": {"institution_name": site.get("institution") or "",
                            "contact_email": site.get("contact_email") or ""},
        "support": {"institution": site.get("institution") or ""},
    }


def _one_line(text: str) -> str:
    """For anything that ends up in an email header."""
    return " ".join(text.split())


class IssueSubmission(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    category: Literal["bug", "feature", "question"] = "bug"
    component: str = Field("other", max_length=40)
    description: str = Field("", max_length=20_000)
    steps_to_reproduce: str = Field("", max_length=10_000)
    expected_behavior: str = Field("", max_length=5_000)
    actual_behavior: str = Field("", max_length=5_000)
    include_sys_info: bool = True


class SupportMessage(BaseModel):
    subject: str = Field(..., min_length=1, max_length=200)
    message: str = Field(..., min_length=1, max_length=20_000)
    priority: Literal["low", "normal", "high", "critical"] = "normal"
    include_sys_info: bool = True


# Five support messages per person per hour. Held in memory; a restart
# clears it, which errs toward letting people through.
_SUPPORT_WINDOW = 3600
_SUPPORT_LIMIT = 5
_SUPPORT_SENT: dict[str, list[float]] = {}


def _support_allowed(username: str) -> bool:
    now = time.time()
    recent = [t for t in _SUPPORT_SENT.get(username, []) if now - t < _SUPPORT_WINDOW]
    _SUPPORT_SENT[username] = recent
    return len(recent) < _SUPPORT_LIMIT


# ── Sending mail ──
# Settings, from _site_settings() (nomad.toml's [mail], under console.json's names):
#   smtp_host, smtp_port  the server mail is handed to (default localhost:25)
#   smtp_starttls         "required" | "if-offered" | "off". Default "required",
#                         except for a server on this machine, where the
#                         message never crosses the network.
#   smtp_tls_name         the name the server's certificate must carry when it
#                         differs from smtp_host -- a pool member presenting the
#                         pool's certificate. Default: smtp_host.
#   smtp_ca_bundle        trusted roots. Default: the operating system's bundle,
#                         not whichever one the Python build happens to ship.
#   smtp_extra_ca         an intermediate the server fails to send. It completes
#                         the chain; the chain must still end at a trusted root.
#   user_email_domain     when set, replies go to <username>@<domain>.

_SYSTEM_CA_BUNDLES = ("/etc/pki/tls/certs/ca-bundle.crt", "/etc/ssl/certs/ca-certificates.crt")
_LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")


class _SMTP(smtplib.SMTP):
    """smtplib, checking the server's certificate against a chosen name.

    smtplib checks it against the name it connected to. A server in a pool may
    present the pool's certificate instead (mail2.example.edu presents
    smtp.example.edu); verification then still demands a valid certificate
    for exactly that name.
    """

    def __init__(self, tls_name=None, **kwargs):
        self._tls_name = tls_name
        super().__init__(**kwargs)

    def connect(self, host="localhost", port=0, source_address=None):
        reply = super().connect(host, port, source_address)
        self._host = self._tls_name or host   # the name starttls() verifies
        return reply


def _tls_context(config: dict) -> ssl.SSLContext:
    bundle = config.get("smtp_ca_bundle")
    bundle = str(Path(bundle).expanduser()) if bundle else next(
        (p for p in _SYSTEM_CA_BUNDLES if Path(p).exists()), None)
    ctx = ssl.create_default_context(cafile=bundle)
    extra = config.get("smtp_extra_ca")
    if extra:
        ctx.load_verify_locations(str(Path(extra).expanduser()))
    return ctx


def _send_mail(config: dict, message) -> None:
    host = config.get("smtp_host") or "localhost"
    port = int(config.get("smtp_port") or 25)
    mode = config.get("smtp_starttls") or ("off" if host in _LOCAL_HOSTS else "required")
    with _SMTP(config.get("smtp_tls_name"), timeout=15) as server:
        server.connect(host, port)
        server.ehlo()
        if mode != "off":
            if server.has_extn("starttls"):
                server.starttls(context=_tls_context(config))
                server.ehlo()
            elif mode == "required":
                raise smtplib.SMTPNotSupportedError(
                    f"{host} does not offer STARTTLS and smtp_starttls is 'required'")
        server.send_message(message)


def _failure_label(exc: Exception) -> str:
    """A short, safe description of why a send failed, for the activity log."""
    if isinstance(exc, ssl.SSLCertVerificationError):
        return f"certificate not verified ({exc.verify_message})"
    if isinstance(exc, smtplib.SMTPNotSupportedError):
        return "mail server offers no encryption"
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        return "recipient refused by mail server"
    if isinstance(exc, smtplib.SMTPResponseException):
        return f"refused by mail server ({exc.smtp_code})"
    if isinstance(exc, ValueError):
        return str(exc)
    if isinstance(exc, (OSError, smtplib.SMTPException)):
        return f"could not reach mail server ({type(exc).__name__})"
    return type(exc).__name__


async def _log(user: str, action: str, target: str, details: dict):
    try:
        from nomad.console.app.models.activity import log_action
        await log_action(user=user, action=action, target=target, details=json.dumps(details))
    except Exception:
        pass


def _with_console(sys_info, db_path: str):
    """nomad's system information, plus what only the Console knows: its own
    version, and the sites this hub syncs (sync_sites). nomad's cluster count
    is the Slurm clusters that report nodes -- two, beside four sites."""
    from nomad.console.app.api.routes.health import CONSOLE_VERSION
    sys_info.console_version = CONSOLE_VERSION
    out = sys_info.to_dict()
    try:
        import sqlite3
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            names = [r[0] for r in conn.execute(
                "SELECT name FROM sync_sites WHERE name IS NOT NULL ORDER BY name")]
        finally:
            conn.close()
        if names:
            out["sites"] = names
            out["site_count"] = len(names)
    except Exception:
        pass                                  # not a hub, or no sync yet
    return sys_info, out


@router.get("/info", dependencies=[Depends(require_operator)])
async def get_system_info():
    """Collect system info for issue reporting."""
    from nomad.issue.collector import IssueCollector

    db_path = str(get_db_path())
    config = _collector_config(_site_settings())

    collector = IssueCollector(db_path=db_path, config=config, source="console")
    _, info = _with_console(collector.collect(), db_path)

    return {"sys_info": info}


@router.get("/search", dependencies=[Depends(require_admin)])
async def search_issues(query: str, state: str = "open"):
    """Search existing issues for duplicates."""
    from nomad.issue.github_api import GitHubClient

    token = _site_settings()["github_token"]

    if not token:
        return {"results": [], "message": "No GitHub token is configured for this Console."}

    client = GitHubClient(token=token, repo=REPO)
    results = client.search_duplicates(query=query[:200], state=state)

    return {"results": results}


@router.post("/submit")
async def submit_issue(submission: IssueSubmission, caller: dict = Depends(require_admin)):
    """Submit issue to GitHub via API."""
    from nomad.issue.collector import IssueCollector
    from nomad.issue.formatter import IssueFormatter
    from nomad.issue.github_api import GitHubClient

    site = _site_settings()
    config = _collector_config(site)
    token = site["github_token"]
    institution = site["institution"] or "unknown"

    if not token:
        raise HTTPException(
            status_code=400,
            detail="No GitHub token configured. Set github_token_file under [issue_reporting] in nomad.toml."
        )

    # Collect system info
    sys_info = None
    if submission.include_sys_info:
        db_path = str(get_db_path())
        collector = IssueCollector(db_path=db_path, config=config, source="console")
        sys_info, _ = _with_console(collector.collect(), db_path)

    # Format the issue body
    formatter = IssueFormatter()
    body = formatter.format(
        category=submission.category,
        component=submission.component,
        description=submission.description,
        steps_to_reproduce=submission.steps_to_reproduce,
        expected_behavior=submission.expected_behavior,
        actual_behavior=submission.actual_behavior,
        sys_info=sys_info,
    )

    # Labels: category + component + source + institution
    labels = [
        submission.category,
        f"component:{submission.component}",
        "source:console",
        f"inst:{institution}",
    ]

    # Submit to GitHub
    client = GitHubClient(token=token, repo=REPO)
    result = client.create_issue(
        title=submission.title,
        body=body,
        labels=labels,
    )

    await _log(caller["username"], "issue_submit", f"#{result.get('number', '?')}",
               {"title": submission.title, "category": submission.category})

    return {
        "status": "created",
        "issue_number": result.get("number"),
        "url": result.get("html_url"),
    }


@router.post("/support")
async def contact_support(msg: SupportMessage, caller: dict = Depends(require_user)):
    """Send a message to this site's support address."""
    from nomad.issue.collector import IssueCollector

    username = caller["username"]
    if not _support_allowed(username):
        raise HTTPException(
            status_code=429,
            detail="You have sent several support messages in the last hour. Please wait before sending another.")
    _SUPPORT_SENT.setdefault(username, []).append(time.time())

    site = _site_settings()
    config = _collector_config(site)
    # No built-in fallback address: a default would send every other site's
    # support requests to whoever wrote the default.
    support_email = site["support_email"]
    institution = site["institution"] or "unknown"

    # Collect system info
    sys_info_text = ""
    if msg.include_sys_info:
        db_path = str(get_db_path())
        collector = IssueCollector(db_path=db_path, config=config, source="console")
        sys_info = collector.collect()
        sys_info_text = "\n\nSystem Info:\n" + json.dumps(sys_info.to_dict(), indent=2)

    subject = _one_line(msg.subject)
    body = (
        f"NØMAÐ Console Support Request\n"
        f"{'=' * 40}\n"
        f"From Console user: {username}\n"
        f"Institution: {institution}\n"
        f"Priority: {msg.priority}\n"
        f"Subject: {subject}\n\n"
        f"{msg.message}"
        f"{sys_info_text}\n\n"
        f"---\nSent from NØMAÐ Console"
    )

    def _save_locally(reason: str):
        support_dir = Path.home() / ".nomad" / "support_requests"
        support_dir.mkdir(parents=True, exist_ok=True)
        from datetime import datetime
        # The random suffix keeps two messages sent within the same second
        # (a double-click) from overwriting one another.
        filename = f"support_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{username}_{secrets.token_hex(3)}.txt"
        with open(support_dir / filename, "x") as f:
            f.write(body)
        return filename

    reason = None
    if not support_email:
        _save_locally("no support address configured")
        status = "saved_locally"
        detail = ("This Console has no support address configured, so your message was "
                  "saved on the server for an administrator to read.")
    else:
        try:
            email = MIMEText(body)
            email["Subject"] = f"[NØMAÐ Support] [{msg.priority.upper()}] {subject}"
            if not site["from_email"]:
                # No guessed sender: some mail servers refuse addresses
                # that are not in the directory.
                raise ValueError("no sender address: set [mail] from in nomad.toml")
            email["From"] = site["from_email"]
            email["To"] = support_email
            domain = site["user_email_domain"]
            if domain:
                email["Reply-To"] = f"{username}@{domain}"
            _send_mail(site, email)
            status = "sent"
            detail = f"Sent to {support_email}"
        except Exception as exc:
            # In full to the server log, as a short label to the activity log,
            # and not at all to the page: the sender needs to know the message
            # is safe, not how the mail server is configured.
            reason = _failure_label(exc)
            log.warning("support mail to %s failed: %s: %s", support_email, type(exc).__name__, exc)
            _save_locally("delivery failed")
            status = "saved_locally"
            detail = ("The message could not be emailed, so it was saved on the server "
                      "for an administrator to read.")

    details = {"priority": msg.priority, "status": status}
    if reason:
        details["error"] = reason
    await _log(username, "support_request", subject[:120], details)

    return {"status": status, "detail": detail}


@router.get("/config")
async def get_issue_config():
    """Check issue reporting configuration status."""
    site = _site_settings()
    return {
        "github_token_configured": bool(site["github_token"]),
        "institution": site["institution"] or "not configured",
        "support_email": site["support_email"],
        "support_configured": bool(site["support_email"]),
        "repo": REPO,
    }
