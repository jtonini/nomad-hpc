# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""A shell in the Console, for administrators only (nomad 1.69.0).

[console.shell] in nomad.toml turns it on and names the machines, each with
the admin account a shell opens as there:

    [console.shell]
    enabled = true
    machines = { hub = "admin@hub", hpc3 = "root@hpc3 via admin@labhead1" }

How a shell opens, and what keeps it safe:

- Each administrator has a key of their own for shells, made once from the
  Shell page and kept here (~/.nomad/shell_keys/NAME.key), locked with their
  Console password (scrypt, then AES-256-GCM). The Console holds no key it can
  use by itself: neither a stolen session nor someone reading this machine's
  files can open a shell with it.
- Opening a shell takes that password again. The key is unlocked in this
  process's memory and offered to ssh by a one-key agent of the Console's own:
  a socket in a private folder that answers only the ssh it started (and the
  jump ssh that one starts), for as many signatures as the hops need, for 30
  seconds at most. The key never reaches a command line, the environment, a
  file or a log.
- ssh reads a settings file written for that one shell (-F), so nothing of
  this account's ~/.ssh is used: the machines' host keys come from
  ~/.nomad/shell_known_hosts alone (the install kit fills it), nothing is
  forwarded, and no password or other way in is tried.
- Each machine limits the key (its line in the admin account's
  authorized_keys, written by the install kit): only from this machine's
  address, no forwarding.

What is typed is never recorded; the audit log notes who opened a shell, on
which machine, when and how it ended, and each wrong password.
"""

from __future__ import annotations

import asyncio
import base64
try:
    import fcntl
except ImportError:                 # Windows: no Unix file locks (1.86.0)
    fcntl = None
import hashlib
import json
import logging
import os
import re
import secrets
import shutil
import signal
import socket
import struct
import tempfile
try:
    import termios
except ImportError:                 # Windows: no Unix terminals (1.86.0)
    termios = None
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

log = logging.getLogger(__name__)

KEY_DIR = Path.home() / ".nomad" / "shell_keys"
KNOWN_HOSTS = Path.home() / ".nomad" / "shell_known_hosts"
COMMENT = "nomad-console-shell"
REST_AFTER = 3                  # wrong passwords in a row, then the Shell page rests
REST_MINUTES = 15
TICKET_SECONDS = 30             # from the password to the terminal's connection
AGENT_SECONDS = 30              # the key is offered to ssh this long at most
PROBE_SECONDS = 15
PROBE_CACHE_SECONDS = 60
MAX_MACHINES = 50
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2 ** 16, 8, 1
_SCRYPT_MAXMEM = 2 ** 27
TARGET, JUMP = "nomad-shell-target", "nomad-shell-jump"

_USER = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}$")         # a Console username (auth._LOGIN_NAME)
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,62}$")          # a machine's name in the picker
_HOP = re.compile(r"^([A-Za-z_][A-Za-z0-9_.-]{0,31})@([A-Za-z0-9][A-Za-z0-9.-]{0,252})(?::(\d{1,5}))?$")
_ADDRESS = re.compile(r"^[^@\s,]+@[^@\s,]+\.[^@\s,]+$")
_LINK = re.compile(r"^https?://[^\s]+$")


# ── Settings ──

@dataclass(frozen=True)
class Hop:
    account: str
    host: str
    port: int = 22

    def text(self) -> str:
        return f"{self.account}@{self.host}" + (f":{self.port}" if self.port != 22 else "")


@dataclass(frozen=True)
class Machine:
    name: str
    hop: Hop
    via: Hop | None = None

    @property
    def hops(self) -> int:
        return 2 if self.via else 1

    def public(self) -> dict:
        return {"name": self.name, "account": self.hop.account, "host": self.hop.host,
                "at": self.hop.text(), "via": self.via.text() if self.via else None}


@dataclass(frozen=True)
class ShellSettings:
    enabled: bool = False
    machines: dict = field(default_factory=dict)      # name -> Machine, in the order written
    idle_minutes: int = 15
    max_hours: float = 4.0
    alert_to: tuple = ()
    link: str = ""
    problems: tuple = ()


def _section(parent, name) -> dict:
    value = parent.get(name) if isinstance(parent, dict) else None
    return value if isinstance(value, dict) else {}


def parse_hop(text) -> Hop | None:
    """ "account@host" or "account@host:port", else None."""
    if not isinstance(text, str):
        return None
    m = _HOP.match(text.strip())
    if not m or m.group(2).endswith((".", "-")) or ".." in m.group(2):
        return None
    port = int(m.group(3) or 22)
    if not 1 <= port <= 65535:
        return None
    return Hop(m.group(1), m.group(2).lower(), port)


def parse_machine(name, value) -> Machine | str:
    """One machine of [console.shell] machines, or what is wrong with it."""
    if not isinstance(name, str) or not _NAME.match(name):
        return f"[console.shell] machines: {str(name)[:40]!r} isn't a name (letters, digits, . _ -)"
    if not isinstance(value, str):
        return f"[console.shell] machines: {name} should be \"account@host\" or \"account@host via account@host\""
    parts = value.split()
    if len(parts) == 1:
        hop, via = parse_hop(parts[0]), None
        if hop:
            return Machine(name, hop)
    elif len(parts) == 3 and parts[1] == "via":
        hop, via = parse_hop(parts[0]), parse_hop(parts[2])
        if hop and via:
            return Machine(name, hop, via)
    return f"[console.shell] machines: {name} should be \"account@host\" or \"account@host via account@host\""


def _addresses(value) -> list | None:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return None
    out = [a.strip() for a in value if isinstance(a, str) and _ADDRESS.match(a.strip())]
    return out if len(out) == len(value) else None


def settings(config: dict | None) -> ShellSettings:
    """[console.shell] as this Console uses it, and what is wrong with it."""
    config = config if isinstance(config, dict) else {}
    raw = _section(_section(config, "console"), "shell")
    problems = []

    enabled = raw.get("enabled", False)
    if not isinstance(enabled, bool):
        problems.append("[console.shell] enabled should be true or false")
        enabled = False

    machines = {}
    given = raw.get("machines", {})
    if not isinstance(given, dict):
        problems.append("[console.shell] machines should be a table: { name = \"account@host\", ... }")
        given = {}
    for name, value in given.items():
        got = parse_machine(name, value)
        if isinstance(got, str):
            problems.append(got)
        elif len(machines) >= MAX_MACHINES:
            problems.append(f"[console.shell] machines: only the first {MAX_MACHINES} are used")
            break
        else:
            machines[name] = got

    def number(key, default, low, high, kind):
        value = raw.get(key, default)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high \
                or (kind is int and not isinstance(value, int)):
            problems.append(f"[console.shell] {key} should be a number from {low} to {high}")
            return default
        return kind(value)

    idle = number("idle_minutes", 15, 1, 240, int)
    hours = number("max_hours", 4.0, 0.25, 24, float)

    if "alert_to" in raw:
        alert_to = _addresses(raw["alert_to"])
        if alert_to is None:
            problems.append("[console.shell] alert_to should be an email address, or a list of them")
            alert_to = []
    else:
        alert_to = _addresses(_section(_section(config, "alerts"), "email").get("recipients")) or []
        if not alert_to:
            alert_to = _addresses(_section(config, "support").get("email")) or []

    link = ""
    for section in ("alerts", "notices"):
        candidate = _section(config, section).get("link")
        if isinstance(candidate, str) and _LINK.match(candidate.strip()):
            link = candidate.strip().rstrip("/")
            break

    return ShellSettings(enabled=enabled, machines=machines, idle_minutes=idle, max_hours=hours,
                         alert_to=tuple(alert_to), link=link, problems=tuple(problems))


# ── Each administrator's key, locked with their Console password ──

class ShellKeyError(Exception):
    pass


class NoKey(ShellKeyError):
    pass


class WrongKeyPassword(ShellKeyError):
    """The password doesn't unlock this key."""


def _crypto():
    """cryptography's Ed25519 and AES-GCM, or None when it isn't installed."""
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError:
        return None
    return Ed25519PrivateKey, AESGCM


def available() -> bool:
    """cryptography is installed, and this is a Unix (Windows has no
    terminals of this kind: 1.86.0)."""
    return _crypto() is not None and fcntl is not None and termios is not None


def _s(data: bytes) -> bytes:
    """An ssh wire string."""
    return struct.pack(">I", len(data)) + data


def _take(data: bytes) -> tuple[bytes, bytes]:
    if len(data) < 4:
        raise ValueError("short")
    n = struct.unpack(">I", data[:4])[0]
    if len(data) < 4 + n:
        raise ValueError("short")
    return data[4:4 + n], data[4 + n:]


def _blob(public_raw: bytes) -> bytes:
    return _s(b"ssh-ed25519") + _s(public_raw)


def fingerprint(blob: bytes) -> str:
    return "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("=")


def _check_user(name: str):
    if not isinstance(name, str) or not _USER.match(name):
        raise ValueError("not a Console username")


def key_paths(name: str) -> tuple[Path, Path]:
    _check_user(name)
    return KEY_DIR / f"{name}.key", KEY_DIR / f"{name}.pub"


def _derive(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, maxmem=_SCRYPT_MAXMEM, dklen=32)


def _aad(name: str, blob: bytes) -> bytes:
    return b"nomad-console-shell\x00v1\x00" + name.encode() + b"\x00" + blob


def _seal(seed: bytes, blob: bytes, password: str, name: str, created: str) -> dict:
    _ed, AESGCM = _crypto()
    salt, nonce = secrets.token_bytes(16), secrets.token_bytes(12)
    box = AESGCM(_derive(password, salt, SCRYPT_N, SCRYPT_R, SCRYPT_P)).encrypt(nonce, seed, _aad(name, blob))
    b64 = lambda b: base64.b64encode(b).decode()  # noqa: E731
    return {"v": 1, "type": "ssh-ed25519", "public": b64(blob), "created": created,
            "kdf": {"name": "scrypt", "n": SCRYPT_N, "r": SCRYPT_R, "p": SCRYPT_P, "salt": b64(salt)},
            "cipher": "aes-256-gcm", "nonce": b64(nonce), "box": b64(box)}


def _read(name: str) -> dict:
    path, _pub = key_paths(name)
    try:
        doc = json.loads(path.read_text())
    except FileNotFoundError:
        raise NoKey(name) from None
    except (OSError, ValueError) as exc:
        raise ShellKeyError(f"the key file can't be read ({type(exc).__name__})") from None
    if not isinstance(doc, dict) or doc.get("v") != 1 or doc.get("type") != "ssh-ed25519":
        raise ShellKeyError("the key file isn't one this Console made")
    return doc


def _unseal(doc: dict, password: str, name: str) -> tuple[bytes, bytes]:
    """(seed, public blob) from a key file's contents, or WrongKeyPassword."""
    _ed, AESGCM = _crypto()
    try:
        kdf = doc["kdf"]
        n, r, p = int(kdf["n"]), int(kdf["r"]), int(kdf["p"])
        if kdf.get("name") != "scrypt" or n not in (2 ** 14, 2 ** 15, 2 ** 16, 2 ** 17) or not 1 <= r <= 16 \
                or not 1 <= p <= 4:
            raise ValueError("kdf")
        salt, nonce = base64.b64decode(kdf["salt"]), base64.b64decode(doc["nonce"])
        box, blob = base64.b64decode(doc["box"]), base64.b64decode(doc["public"])
    except (KeyError, TypeError, ValueError):
        raise ShellKeyError("the key file isn't one this Console made") from None
    from cryptography.exceptions import InvalidTag
    try:
        seed = AESGCM(_derive(password, salt, n, r, p)).decrypt(nonce, box, _aad(name, blob))
    except InvalidTag:
        raise WrongKeyPassword(name) from None
    return seed, blob


def _write_private(path: Path, text: str, mode: int = 0o600):
    """Written whole or not at all, readable by this account only."""
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "w") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def public_line(blob: bytes, name: str) -> str:
    return f"ssh-ed25519 {base64.b64encode(blob).decode()} {COMMENT} {name}"


def key_info(name: str) -> dict | None:
    """An administrator's key as the page shows it (nothing secret), or None."""
    try:
        doc = _read(name)
        blob = base64.b64decode(doc["public"])
    except NoKey:
        return None
    except (ShellKeyError, KeyError, TypeError, ValueError):
        return {"broken": True}
    return {"fingerprint": fingerprint(blob), "created": doc.get("created"),
            "public": public_line(blob, name)}


def make_key(name: str, password: str) -> dict:
    """A new key for this administrator, locked with their password (any old one is replaced)."""
    crypto = _crypto()
    if crypto is None:
        raise ShellKeyError("this Console lacks the cryptography package")
    Ed25519PrivateKey, _aes = crypto
    from cryptography.hazmat.primitives import serialization as ser
    key = Ed25519PrivateKey.generate()
    seed = key.private_bytes(ser.Encoding.Raw, ser.PrivateFormat.Raw, ser.NoEncryption())
    blob = _blob(key.public_key().public_bytes(ser.Encoding.Raw, ser.PublicFormat.Raw))
    created = datetime.now().astimezone().isoformat(timespec="seconds")
    path, pub = key_paths(name)
    _write_private(path, json.dumps(_seal(seed, blob, password, name, created)) + "\n")
    # The public half, for the install kit (which reads it as this account).
    _write_private(pub, public_line(blob, name) + "\n", 0o644)
    return key_info(name)


def unlock(name: str, password: str):
    """The administrator's key, unlocked (an Ed25519PrivateKey), or NoKey / WrongKeyPassword."""
    crypto = _crypto()
    if crypto is None:
        raise ShellKeyError("this Console lacks the cryptography package")
    seed, blob = _unseal(_read(name), password, name)
    key = crypto[0].from_private_bytes(seed)
    from cryptography.hazmat.primitives import serialization as ser
    if _blob(key.public_key().public_bytes(ser.Encoding.Raw, ser.PublicFormat.Raw)) != blob:
        raise ShellKeyError("the key file doesn't hold the key it names")
    return key


def relock(name: str, old: str, new: str) -> dict:
    """The same key, locked with a new password (a password change)."""
    doc = _read(name)
    seed, blob = _unseal(doc, old, name)
    path, _pub = key_paths(name)
    _write_private(path, json.dumps(_seal(seed, blob, new, name, doc.get("created") or "")) + "\n")
    return key_info(name)


def remove_key(name: str) -> bool:
    gone = False
    for path in key_paths(name):
        try:
            path.unlink()
            gone = True
        except FileNotFoundError:
            pass
    return gone


# ── Wrong passwords: each one emailed; three in a row, the page rests ──

_TRIES: dict[str, dict] = {}


def rest_left(name: str, now: float | None = None) -> int:
    """Seconds this administrator's Shell page still rests (0: it doesn't)."""
    now = time.time() if now is None else now
    entry = _TRIES.get(name)
    if not entry or not entry.get("until"):
        return 0
    left = int(entry["until"] - now)
    if left <= 0:
        _TRIES.pop(name, None)          # rested: a new count begins
        return 0
    return left


def note_wrong(name: str, now: float | None = None) -> tuple[int, bool]:
    """(wrong passwords in a row, whether the page now rests)."""
    now = time.time() if now is None else now
    entry = _TRIES.setdefault(name, {"count": 0, "until": 0})
    entry["count"] += 1
    if entry["count"] >= REST_AFTER:
        entry["until"] = now + REST_MINUTES * 60
        return entry["count"], True
    return entry["count"], False


def note_right(name: str):
    _TRIES.pop(name, None)


def _ordinal(n: int) -> str:
    return {1: "first", 2: "second", 3: "third"}.get(n, f"{n}th")


def alert_letter(doing: str, label: str, count: int, resting: bool, link: str,
                 when: datetime | None = None) -> tuple[str, str]:
    """The staff email for a wrong password: what it was for ("open a shell on
    hpc1"), never whose (the audit log has that)."""
    when = (when or datetime.now().astimezone()).strftime("%Y-%m-%d %H:%M %Z").strip()
    subject = f"Console shell: a wrong password ({label})"
    lines = [
        f"Someone signed in to the Console as an administrator typed a wrong Console password "
        f"to {doing}, at {when}.",
        "",
        f"It is the {_ordinal(count)} wrong password in a row for that account.",
    ]
    if resting:
        lines.append(f"The Shell page now rests for {REST_MINUTES} minutes for that account.")
    lines += ["",
              "The audit log names the account" + (f": {link}/activity" if link else " (Activity, in the Console)."),
              "If it wasn't one of you, sign that account out everywhere and change its password."]
    return subject, "\n".join(lines) + "\n"


def send_alert(config: dict | None, cfg: ShellSettings, subject: str, text: str) -> str:
    """Email the staff address; what became of it, in words."""
    if not cfg.alert_to:
        return "not sent: no address ([console.shell] alert_to, [alerts.email] recipients or [support] email)"
    from email.message import EmailMessage

    from nomad import mail
    try:
        mcfg = mail.settings(config)
    except ValueError as exc:
        return f"not sent: {exc}"
    if not mcfg.get("from"):
        return "not sent: no sender ([mail] from)"
    msg = EmailMessage()
    msg["From"] = mcfg["from"]
    msg["To"] = ", ".join(cfg.alert_to)
    msg["Subject"] = subject
    msg.set_content(text)
    try:
        mail.send(msg, mcfg)
    except Exception as exc:                 # noqa: BLE001 -- told in the audit line
        return "not sent: " + mail.failure_label(exc)
    return "sent"


# ── ssh's settings for one shell ──

def _ssh_binary() -> str | None:
    return shutil.which("ssh")


def ssh_config(machine: Machine, pub: Path, agent: str | None, known_hosts: Path, probe: bool = False) -> str:
    """The settings file ssh reads (-F) for one shell: nothing else is read."""
    def host(alias, hop, jump=None):
        lines = [f"Host {alias}", f"  HostName {hop.host}", f"  Port {hop.port}", f"  User {hop.account}"]
        if jump:
            lines.append(f"  ProxyJump {jump}")
        return lines

    lines = ["# Written by the NØMAÐ Console for one shell; removed when it ends."]
    if machine.via and not probe:
        lines += host(TARGET, machine.hop, JUMP) + host(JUMP, machine.via)
    else:
        lines += host(TARGET, machine.via if (probe and machine.via) else machine.hop)
    lines += [
        "Host *",
        f"  IdentityFile {pub}",
        "  IdentitiesOnly yes",
        f"  IdentityAgent {agent or 'none'}",
        "  AddKeysToAgent no",
        "  PreferredAuthentications publickey",
        "  PubkeyAuthentication yes",
        "  PasswordAuthentication no",
        "  KbdInteractiveAuthentication no",
        "  GSSAPIAuthentication no",
        "  HostbasedAuthentication no",
        "  BatchMode yes",
        "  StrictHostKeyChecking yes",
        f"  UserKnownHostsFile {known_hosts}",
        "  GlobalKnownHostsFile /dev/null",
        "  CheckHostIP no",
        "  UpdateHostKeys no",
        "  VerifyHostKeyDNS no",
        "  ForwardAgent no",
        "  ForwardX11 no",
        "  ClearAllForwardings yes",
        "  PermitLocalCommand no",
        "  ControlMaster no",
        "  ControlPath none",
        "  EscapeChar none",
        "  ConnectTimeout 10",
        "  ServerAliveInterval 30",
        "  ServerAliveCountMax 4",
        "  LogLevel ERROR",
    ]
    for value in (str(pub), str(known_hosts), str(agent or "")):
        if any(c.isspace() for c in value) or '"' in value:
            raise ShellKeyError("a path with a space can't go into ssh's settings")
    return "\n".join(lines) + "\n"


def _ssh_env() -> dict:
    env = {"PATH": os.environ.get("PATH") or "/usr/bin:/bin", "HOME": str(Path.home()),
           "TERM": "xterm-256color", "LANG": os.environ.get("LANG") or "C.UTF-8"}
    return env


# ── The one-key agent ──

_AGENT_FAILURE, _AGENT_SUCCESS = 5, 6
_REQUEST_IDENTITIES, _IDENTITIES_ANSWER = 11, 12
_SIGN_REQUEST, _SIGN_RESPONSE = 13, 14


def _parent(pid: int) -> int | None:
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
        return int(stat[stat.rindex(")") + 2:].split()[1])
    except (OSError, ValueError, IndexError):
        return None


def _descends(pid: int, ancestor: int, depth: int = 4) -> bool:
    for _ in range(depth):
        if pid == ancestor:
            return True
        parent = _parent(pid)
        if parent is None or parent <= 1:
            return False
        pid = parent
    return pid == ancestor


class OneKeyAgent:
    """An ssh agent holding one key, for one ssh and the jump it starts:
    as many signatures as the hops need, then it closes; 30 seconds at most."""

    def __init__(self, key, folder: Path, signs: int, seconds: float = AGENT_SECONDS):
        from cryptography.hazmat.primitives import serialization as ser
        self._key = key
        self.blob = _blob(key.public_key().public_bytes(ser.Encoding.Raw, ser.PublicFormat.Raw))
        self.path = folder / "agent"
        self.left = signs
        self.signed = 0
        self.seconds = seconds
        self._server = None
        self._timer = None
        self._ssh = asyncio.Event()
        self.ssh_pid: int | None = None

    def for_ssh(self, pid: int):
        self.ssh_pid = pid
        self._ssh.set()

    async def start(self):
        self._server = await asyncio.start_unix_server(self._serve, path=str(self.path))
        os.chmod(self.path, 0o600)
        self._timer = asyncio.get_running_loop().call_later(self.seconds, self.close)

    @property
    def open(self) -> bool:
        return self._server is not None

    def close(self):
        self._key = None
        if self._timer:
            self._timer.cancel()
            self._timer = None
        if self._server is not None:
            self._server.close()
            self._server = None
        try:
            self.path.unlink()
        except OSError:
            pass

    async def _peer_ok(self, writer) -> bool:
        try:
            await asyncio.wait_for(self._ssh.wait(), 5)
        except asyncio.TimeoutError:
            return False
        sock = writer.get_extra_info("socket")
        try:
            pid, uid, _gid = struct.unpack("3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED,
                                                                 struct.calcsize("3i")))
        except (AttributeError, OSError):
            return sys_has_no_peercred()
        return uid == os.getuid() and _descends(pid, self.ssh_pid)

    async def _serve(self, reader, writer):
        try:
            if not await self._peer_ok(writer):
                return
            while self._key is not None:
                head = await asyncio.wait_for(reader.readexactly(4), self.seconds)
                n = struct.unpack(">I", head)[0]
                if not 1 <= n <= 256 * 1024:
                    return
                reply = self._answer(await reader.readexactly(n))
                writer.write(struct.pack(">I", len(reply)) + reply)
                await writer.drain()
                if self.left <= 0:
                    self.close()
        except (asyncio.IncompleteReadError, asyncio.TimeoutError, ConnectionError, OSError):
            pass
        finally:
            writer.close()

    def _answer(self, body: bytes) -> bytes:
        kind = body[0]
        if kind == _REQUEST_IDENTITIES:
            return bytes([_IDENTITIES_ANSWER]) + struct.pack(">I", 1) + _s(self.blob) + _s(COMMENT.encode())
        if kind == _SIGN_REQUEST and self._key is not None and self.left > 0:
            try:
                blob, rest = _take(body[1:])
                data, _rest = _take(rest)
            except ValueError:
                return bytes([_AGENT_FAILURE])
            if blob != self.blob:
                return bytes([_AGENT_FAILURE])
            self.left -= 1
            self.signed += 1
            return bytes([_SIGN_RESPONSE]) + _s(_s(b"ssh-ed25519") + _s(self._key.sign(data)))
        return bytes([_AGENT_FAILURE])


def sys_has_no_peercred() -> bool:
    """Where the system can't say who is at the other end of a socket (not
    Linux), the private folder alone guards the agent."""
    return not hasattr(socket, "SO_PEERCRED")


# ── A shell ──

def _set_size(fd: int, cols: int, rows: int):
    cols, rows = max(10, min(int(cols), 500)), max(4, min(int(rows), 200))
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))


ENDINGS = {
    "closed": "The shell was closed.",
    "exited": "The shell ended.",
    "idle": "The shell ended: nothing was typed for a while.",
    "time": "The shell ended: it reached its time limit.",
    "signed_out": "The shell ended: the Console session it belonged to ended.",
    "not_admin": "The shell ended: this account is no longer an administrator.",
    "never_connected": "The shell ended: the page never connected to it.",
    "console_stopped": "The shell ended: the Console was restarted.",
    "ended": "The shell was ended from the Shell page.",
    "replaced": "The shell ended.",
}


class ShellSession:
    def __init__(self, user: str, machine: Machine, cfg: ShellSettings, claims: dict):
        self.user = user
        self.machine = machine
        self.idle_seconds = cfg.idle_minutes * 60
        self.started = time.time()
        self.ends_at = self.started + cfg.max_hours * 3600
        self.last_input = self.started
        self.claims = claims                     # sid, gen, end of the Console session it belongs to
        self.ticket = secrets.token_urlsafe(24)
        self.ticket_until = time.monotonic() + TICKET_SECONDS
        self.attached = False
        self.how: str | None = None
        self.exit_code: int | None = None
        self.done = asyncio.Event()
        self.folder: Path | None = None
        self.agent: OneKeyAgent | None = None
        self.proc = None
        self.master: int | None = None
        self._tasks: list = []

    def public(self) -> dict:
        return {"machine": self.machine.name, "at": self.machine.hop.text(),
                "started": int(self.started), "ends_at": int(self.ends_at),
                "idle_minutes": self.idle_seconds // 60, "connected": self.attached}

    async def start(self, key, cols: int, rows: int, known_hosts: Path = None):
        ssh = _ssh_binary()
        if not ssh:
            raise ShellKeyError("ssh isn't installed on this machine")
        known_hosts = known_hosts or KNOWN_HOSTS
        self.folder = Path(tempfile.mkdtemp(prefix="nomad-shell-"))
        os.chmod(self.folder, 0o700)
        pub = self.folder / "key.pub"
        agent = OneKeyAgent(key, self.folder, signs=self.machine.hops)
        pub.write_text(public_line(agent.blob, self.user) + "\n")
        conf = self.folder / "ssh_config"
        conf.write_text(ssh_config(self.machine, pub, str(agent.path), known_hosts))
        os.chmod(conf, 0o600)
        await agent.start()
        self.agent = agent
        master, slave = os.openpty()
        try:
            _set_size(slave, cols, rows)
            self.proc = await asyncio.create_subprocess_exec(
                ssh, "-F", str(conf), "-tt", "--", TARGET,
                stdin=slave, stdout=slave, stderr=slave, env=_ssh_env(),
                start_new_session=True, close_fds=True)
        except BaseException:
            os.close(master)
            agent.close()
            raise
        finally:
            os.close(slave)
        agent.for_ssh(self.proc.pid)
        os.set_blocking(master, False)
        self.master = master
        self._tasks.append(asyncio.create_task(self._wait_exit()))

    async def _wait_exit(self):
        try:
            self.exit_code = await self.proc.wait()
        except Exception:                        # noqa: BLE001
            pass
        if self.agent:
            self.agent.close()

    # The terminal's side.

    async def read(self) -> bytes:
        """The next output (b"" once ssh has gone and all it wrote was read)."""
        loop = asyncio.get_running_loop()
        while self.master is not None:
            try:
                data = os.read(self.master, 65536)
                return data
            except BlockingIOError:
                pass
            except OSError:                       # EIO: ssh and everything it ran are gone
                return b""
            ready = loop.create_future()
            fd = self.master
            loop.add_reader(fd, lambda r=ready: r.done() or r.set_result(None))
            try:
                await asyncio.wait_for(ready, 1.0)
            except asyncio.TimeoutError:
                pass
            finally:
                try:
                    loop.remove_reader(fd)
                except (ValueError, OSError):
                    pass
        return b""

    async def write(self, data: bytes):
        if not data or self.master is None:
            return
        self.last_input = time.time()
        loop = asyncio.get_running_loop()
        view = memoryview(data)
        while view and self.master is not None:
            try:
                n = os.write(self.master, view)
                view = view[n:]
                continue
            except BlockingIOError:
                pass
            except OSError:
                return
            ready = loop.create_future()
            fd = self.master
            loop.add_writer(fd, lambda r=ready: r.done() or r.set_result(None))
            try:
                await asyncio.wait_for(ready, 5.0)
            except asyncio.TimeoutError:
                return
            finally:
                try:
                    loop.remove_writer(fd)
                except (ValueError, OSError):
                    pass

    def resize(self, cols: int, rows: int):
        if self.master is None or self.proc is None:
            return
        try:
            _set_size(self.master, cols, rows)
            os.kill(self.proc.pid, signal.SIGWINCH)        # ssh reads the new size and tells the machine
        except (OSError, ValueError, TypeError):
            pass

    async def stop(self, how: str):
        """Ends it: ssh and what it ran here, the agent, the private folder."""
        if self.how is None:
            self.how = how
        if self.agent:
            self.agent.close()
        proc = self.proc
        if proc is not None and proc.returncode is None:
            for sig, wait in ((signal.SIGHUP, 2.0), (signal.SIGKILL, 2.0)):
                try:
                    os.killpg(proc.pid, sig)
                except (ProcessLookupError, PermissionError):
                    break
                try:
                    await asyncio.wait_for(proc.wait(), wait)
                    break
                except asyncio.TimeoutError:
                    continue
        if self.master is not None:
            fd, self.master = self.master, None
            try:
                os.close(fd)
            except OSError:
                pass
        if self.folder is not None:
            shutil.rmtree(self.folder, ignore_errors=True)
            self.folder = None
        for task in self._tasks:
            if task is not asyncio.current_task():
                task.cancel()
        self.done.set()


class Shells:
    """The open shells: one per administrator."""

    def __init__(self):
        self.by_user: dict[str, ShellSession] = {}
        self._watch = None
        self.on_end = None                    # async (session) -> None: the audit line
        self.check = None                     # (session) -> str | None: why it must end now
        self._lock = asyncio.Lock()

    def current(self, user: str) -> ShellSession | None:
        s = self.by_user.get(user)
        return s if s is not None and s.how is None else None

    async def open(self, user: str, machine: Machine, key, cfg: ShellSettings, claims: dict,
                   cols: int = 80, rows: int = 24, known_hosts: Path = None) -> ShellSession:
        async with self._lock:
            if self.current(user):
                raise ShellKeyError("a shell is open already")
            session = ShellSession(user, machine, cfg, claims)
            self.by_user[user] = session
        try:
            await session.start(key, cols, rows, known_hosts)
        except BaseException:
            self.by_user.pop(user, None)
            await session.stop("never_connected")
            raise
        self._ensure_watch()
        return session

    def take(self, ticket: str, user: str) -> ShellSession | None:
        """The shell a ticket opened, for its own administrator, once."""
        s = self.current(user)
        if s is None or s.attached or not isinstance(ticket, str) \
                or not secrets.compare_digest(s.ticket.encode(), ticket.encode()) \
                or time.monotonic() > s.ticket_until:
            return None
        s.attached = True
        s.ticket = secrets.token_urlsafe(24)         # good once
        s.last_input = time.time()
        return s

    async def end(self, session: ShellSession, how: str):
        if session.done.is_set():
            return
        first = session.how is None
        await session.stop(how)
        if self.by_user.get(session.user) is session:
            self.by_user.pop(session.user, None)
        if first and self.on_end:
            try:
                await self.on_end(session)
            except Exception as exc:              # noqa: BLE001
                log.error("shell end not written to the audit log: %s", exc)

    async def end_all(self, how: str = "console_stopped"):
        for session in list(self.by_user.values()):
            await self.end(session, how)
        if self._watch:
            self._watch.cancel()
            self._watch = None

    def _ensure_watch(self):
        if self._watch is None or self._watch.done():
            self._watch = asyncio.create_task(self._watcher())

    def why_end(self, s: ShellSession, now: float | None = None) -> str | None:
        now = time.time() if now is None else now
        if not s.attached and time.monotonic() > s.ticket_until:
            return "never_connected"
        if s.attached and now - s.last_input > s.idle_seconds:
            return "idle"
        if now >= s.ends_at:
            return "time"
        if self.check:
            try:
                return self.check(s)
            except Exception:                     # noqa: BLE001
                return None
        return None

    async def _watcher(self):
        while self.by_user:
            await asyncio.sleep(5)
            for s in list(self.by_user.values()):
                how = self.why_end(s)
                if how:
                    await self.end(s, how)


SHELLS = Shells()


# ── One command, no terminal (nomad 1.77.0) ──

async def run_once(user: str, machine: Machine, key, remote: str, seconds: float = 180,
                   most: int = 256 * 1024, known_hosts: Path = None) -> dict:
    """One command on the machine, as its admin account, with this
    administrator's key unlocked for it alone (the same settings file and
    one-key agent a shell uses, no terminal): what it wrote (stdout and
    stderr together, the first ``most`` bytes), its exit code (None when it
    ran out of time and was stopped), and whether it did. ``remote`` is the
    command line the machine's shell runs: the caller quotes every word."""
    ssh = _ssh_binary()
    if not ssh:
        raise ShellKeyError("ssh isn't installed on this machine")
    known_hosts = known_hosts or KNOWN_HOSTS
    folder = Path(tempfile.mkdtemp(prefix="nomad-run-"))
    agent = None
    try:
        os.chmod(folder, 0o700)
        agent = OneKeyAgent(key, folder, signs=machine.hops, seconds=max(AGENT_SECONDS, 15))
        pub = folder / "key.pub"
        pub.write_text(public_line(agent.blob, user) + "\n")
        conf = folder / "ssh_config"
        conf.write_text(ssh_config(machine, pub, str(agent.path), known_hosts))
        os.chmod(conf, 0o600)
        await agent.start()
        proc = await asyncio.create_subprocess_exec(
            ssh, "-F", str(conf), "-T", "--", TARGET, remote,
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
            env=_ssh_env(), start_new_session=True, close_fds=True)
        agent.for_ssh(proc.pid)
        chunks, size, timed_out = [], 0, False

        async def read_all():
            nonlocal size
            while True:
                data = await proc.stdout.read(65536)
                if not data:
                    return
                if size < most:
                    chunks.append(data[:most - size])
                size += len(data)

        try:
            await asyncio.wait_for(asyncio.gather(read_all(), proc.wait()), seconds)
        except asyncio.TimeoutError:
            timed_out = True
            for sig in (signal.SIGTERM, signal.SIGKILL):
                try:
                    os.killpg(proc.pid, sig)
                except (ProcessLookupError, PermissionError):
                    break
                try:
                    await asyncio.wait_for(proc.wait(), 3)
                    break
                except asyncio.TimeoutError:
                    continue
        text = b"".join(chunks).decode("utf-8", "replace")
        if size > most:
            text += f"\n… ({size - most} more bytes not kept) …\n"
        return {"rc": None if timed_out else proc.returncode, "output": text, "timed_out": timed_out,
                "signed": agent.signed}
    finally:
        if agent is not None:
            agent.close()
        shutil.rmtree(folder, ignore_errors=True)


# ── Is the key set up on each machine? (asked without the password) ──

_PROBED: dict = {}


def _probe_state(text: str) -> str:
    if "Server accepts key" in text:
        return "ready"
    if "REMOTE HOST IDENTIFICATION HAS CHANGED" in text or ("Host key for" in text and "has changed" in text):
        return "host_key_changed"
    if "Host key verification failed" in text or "host key is known for" in text:
        return "host_key_unknown"
    if "Permission denied" in text:
        return "not_set_up"
    return "unreachable"


async def probe(machine: Machine, user: str, known_hosts: Path = None, fresh: bool = False) -> dict:
    """Whether the machine would take this administrator's key: ssh offers
    the public half and the machine says yes or no before any signature
    (so nothing is unlocked). Through a jump, only the jump can be asked."""
    known_hosts = known_hosts or KNOWN_HOSTS
    _key, pub = key_paths(user)
    if not pub.exists():
        return {"state": "no_key"}
    ssh = _ssh_binary()
    if not ssh:
        return {"state": "no_ssh"}
    remembered = _PROBED.get((user, machine))
    stamp = pub.stat().st_mtime_ns
    if not fresh and remembered and remembered[0] == stamp \
            and time.monotonic() - remembered[1] < PROBE_CACHE_SECONDS:
        return remembered[2]
    folder = Path(tempfile.mkdtemp(prefix="nomad-shell-probe-"))
    try:
        mine = folder / "key.pub"
        shutil.copyfile(pub, mine)
        conf = folder / "ssh_config"
        conf.write_text(ssh_config(machine, mine, None, known_hosts, probe=True))
        os.chmod(conf, 0o600)
        proc = await asyncio.create_subprocess_exec(
            ssh, "-v", "-F", str(conf), "-T", "-o", "LogLevel=DEBUG1", "--", TARGET, "true",
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE, env=_ssh_env(), start_new_session=True)
        try:
            _out, err = await asyncio.wait_for(proc.communicate(), PROBE_SECONDS)
            state = _probe_state(err.decode("utf-8", "replace"))
        except asyncio.TimeoutError:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                pass
            await proc.wait()
            state = "unreachable"
    except (OSError, ShellKeyError):
        state = "unreachable"
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    answer = {"state": state}
    if machine.via:
        answer = {"state": "unknown", "jump": state, "jump_at": machine.via.text()}
    _PROBED[(user, machine)] = (stamp, time.monotonic(), answer)
    return answer
