# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""The hub's side of nomad-gate (1.25): ask a cluster's gate to act as a
person, over ssh with the gate's own key.

Like the actions' agent key (nomad actions key), and kept apart from it:
the gate key's authorized_keys line on the cluster forces `nomad-gate
serve`, from the hub's addresses only, so whoever holds it can ask the gate
and nothing else. A site is asked this way when its [[hub.sites]] entry
says so:

    [hub]
    # gate_key = "~/.config/nomad/gate/id_ed25519"   # the default (nomad gate key makes it)

    [[hub.sites]]
    name = "hpc1"
    host = "hpc1.example.edu"
    ssh_user = "installer"
    submit = "gate"            # else "copy": the Console gives the person the command to paste
    # gate_user = "installer"  # default: ssh_user
    # gate_host = "..."        # default: host
    # gate_jump = "monitor@labhead1"   # reached only through that host (1.40.0)

A request is checked here with the gate's own rules before it is sent, and
by the gate again (as the cluster's account, then as the person). Only
the gate's key is offered: no agent, no other key, no shared connection,
and none of this account's ssh settings (-F /dev/null: a key or a proxy
named there is never used), so the cluster is reached directly.

A cluster the hub reaches only through another host (hpc3, through
labhead1) says so with ``gate_jump`` (1.40.0): the gate's own key, with
the same settings, opens a forwarded connection to the cluster's ssh port
there (ssh -W), and nothing else -- its line in that account's
authorized_keys (`nomad gate jump-key`) allows only forwarding to the
cluster's address and port, from the hub's. The hub's own ssh settings
(its ProxyJump for nomad sync) are still never used.
"""
import json
import os
import re
import shlex
import subprocess
from pathlib import Path

from nomad.submit import gate

SSH_TIMEOUT = gate.LONGEST + 60


def SSH_ENV() -> dict:                                     # noqa: N802
    """ssh's environment: nothing of this process's but where home is."""
    return {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "HOME": os.path.expanduser("~"), "LANG": "C"}
DEFAULT_KEY = "~/.config/nomad/gate/id_ed25519"
_HOST = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]{0,252}")
_USER = re.compile(r"[a-z_][a-z0-9_.-]{0,31}")


class GateError(Exception):
    """A site that can't be asked: no gate set up, or its settings are wrong."""


def hub_sites(config_path: str | Path | None = None) -> tuple:
    """([[hub.sites]] as written, [hub]) from the nomad.toml in use (-c,
    else the first found); ([], {}) when there is none."""
    from nomad.actions.remote import _config
    cfg = _config(config_path)
    hub = cfg.get("hub") if isinstance(cfg.get("hub"), dict) else {}
    sites = [s for s in hub.get("sites") or [] if isinstance(s, dict) and s.get("name")]
    return sites, hub


def site_named(sites: list, name: str) -> dict | None:
    for s in sites or []:
        if isinstance(s, dict) and s.get("name") == name:
            return s
    return None


def mode(site: dict | None) -> str:
    """How the Console sends a person's job to this site: "gate" or "copy"."""
    return "gate" if str((site or {}).get("submit") or "").strip().lower() == "gate" else "copy"


def editing(site: dict | None) -> bool:
    """Whether the Console may save a person's scripts on this site (1.25.3):
    only where its [[hub.sites]] says edit = true (and it has a gate). The
    cluster has its say too: its gate saves only as `serve --edit`."""
    return mode(site) == "gate" and (site or {}).get("edit") is True


def key_path(hub: dict | None = None, site: dict | None = None) -> Path:
    return Path(os.path.expanduser(str((site or {}).get("gate_key") or (hub or {}).get("gate_key")
                                       or DEFAULT_KEY)))


def settings(site: dict, hub: dict | None = None) -> dict:
    """{name, host, user, port, key} of a site's gate; else GateError, saying why."""
    name = str(site.get("name") or "(a site with no name)")
    if mode(site) != "gate":
        raise GateError(f'{name}: no gate (submit = "gate" isn\'t set in its [[hub.sites]])')
    host = str(site.get("gate_host") or site.get("host") or "")
    user = str(site.get("gate_user") or site.get("ssh_user") or site.get("user") or "")
    port = site.get("port")
    if not _HOST.fullmatch(host):
        raise GateError(f"{name}: host {host!r} isn't a host name")
    if not _USER.fullmatch(user):
        raise GateError(f"{name}: ssh_user {user!r} isn't an account name")
    if port is not None and not str(port).isdigit():
        raise GateError(f"{name}: port {port!r} isn't a number")
    key = key_path(hub, site)
    if not key.is_file():
        raise GateError(f"{name}: the gate's key {key} isn't there (nomad gate key makes it)")
    out = {"name": name, "host": host, "user": user, "port": int(port) if port is not None else None,
           "key": str(key)}
    if site.get("gate_jump") not in (None, ""):
        out["jump"] = jump_of(site.get("gate_jump"), name)
    return out


_JUMP = re.compile(r"(?P<user>[a-z_][a-z0-9_.-]{0,31})@(?P<host>[A-Za-z0-9][A-Za-z0-9.-]{0,252})"
                   r"(?::(?P<port>\d{1,5}))?")


def jump_of(raw, name: str = "a site") -> dict:
    """``gate_jump`` ("user@host" or "user@host:port") as {user, host, port};
    else GateError, saying why."""
    m = _JUMP.fullmatch(str(raw).strip()) if isinstance(raw, str) else None
    if not m or (m.group("port") and not 0 < int(m.group("port")) < 65536):
        raise GateError(f'{name}: gate_jump {raw!r} isn\'t "account@host" (or "account@host:port")')
    return {"user": m.group("user"), "host": m.group("host"),
            "port": int(m.group("port")) if m.group("port") else None}


def ssh_argv(s: dict, words: list, body: bool = False) -> list:
    """The ssh command that asks the gate ``words`` (an op and its options);
    ``body``: the request carries text on standard input (save, 1.25.3)."""
    argv = ["ssh", "-F", "/dev/null", "-T"] + ([] if body else ["-n"]) + ["-x", "-a", "-i", s["key"],
            "-o", "IdentitiesOnly=yes", "-o", "IdentityAgent=none",
            "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
            "-o", "ControlMaster=no", "-o", "ControlPath=none",
            "-o", "ForwardAgent=no", "-o", "ForwardX11=no", "-o", "ClearAllForwardings=yes",
            "-o", "RequestTTY=no", "-o", "PasswordAuthentication=no",
            "-o", "KbdInteractiveAuthentication=no",
            "-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=30", "-o", "ServerAliveCountMax=4"]
    if s.get("port"):
        argv += ["-p", str(int(s["port"]))]
    if s.get("jump"):
        argv += ["-o", "ProxyCommand=" + proxy_command(s)]
    return argv + ["-l", s["user"], "--", s["host"], shlex.join([gate.GATE] + list(words))]


def proxy_command(s: dict) -> str:
    """ssh's ProxyCommand for a gate reached through ``s["jump"]``: the gate's
    key alone, the same strict settings, and only a forwarded connection to
    the cluster's ssh port (-W; ssh fills in %h and %p). Run by /bin/sh (the
    environment ssh is given has no SHELL)."""
    j = s["jump"]
    inner = ["ssh", "-F", "/dev/null", "-x", "-a", "-i", s["key"].replace("%", "%%"),
             "-o", "IdentitiesOnly=yes", "-o", "IdentityAgent=none",
             "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
             "-o", "ControlMaster=no", "-o", "ControlPath=none", "-o", "ForwardAgent=no",
             "-o", "PasswordAuthentication=no", "-o", "KbdInteractiveAuthentication=no",
             "-o", "ConnectTimeout=10"]
    if j.get("port"):
        inner += ["-p", str(int(j["port"]))]
    return shlex.join(inner + ["-l", j["user"], "-W", "%h:%p", "--", j["host"]])


def request(op: str, user: str | None = None, **options) -> list:
    """A request's words, checked by the gate's own rules (gate.Refused if
    not): options as keywords, e.g. script="/x/job.sh", cpus=8, keep=True,
    localscratch=True (or False: --no-localscratch)."""
    words = [op] + (["--user", user] if user is not None else [])
    for k, v in options.items():
        if v is None:
            continue
        flag = "--" + k.replace("_", "-")
        if k == "localscratch":
            words.append("--localscratch" if v else "--no-localscratch")
        elif v is True:
            words.append(flag)
        elif v is not False:
            words += [flag, str(v)]
    gate.parse(words)
    return words


def ask(site: dict, words: list, hub: dict | None = None, *, run_=None, timeout: int = SSH_TIMEOUT,
        body: str | None = None, data: bytes | None = None) -> dict:
    """The site's gate's answer to ``words`` (a dict with "ok", "error"
    when not ok, and "where": hub, ssh or site when it went wrong before the
    gate answered). Never raises for what ssh or the gate said. ``data``: a
    piece of a file put sends (1.55.0), as the bytes it is."""
    run_ = run_ or subprocess.run
    try:
        gate.parse(list(words))
        s = settings(site, hub)
    except (GateError, gate.Refused) as e:
        return {"ok": False, "error": str(e), "where": "hub"}
    sends = bool(words) and words[0] in ("submit", "again")
    maybe = {"maybe": True} if sends else {}
    later = " (it may have been submitted: check the jobs before sending it again)" if sends else ""
    if (body is not None) != (bool(words) and words[0] in gate.WITH_BODY):
        return {"ok": False, "error": f"{words[0] if words else '?'}: a body goes with save alone", "where": "hub"}
    if (data is not None) != (bool(words) and words[0] in getattr(gate, "WITH_BYTES", ())):
        return {"ok": False, "error": f"{words[0] if words else '?'}: a file's piece goes with put alone",
                "where": "hub"}
    sent = body if body is not None else data
    given = {"input": sent} if sent is not None else {"stdin": subprocess.DEVNULL}
    mode = {} if data is not None else {"text": True, "errors": "replace"}
    try:
        r = run_(ssh_argv(s, words, body=sent is not None), stdout=subprocess.PIPE,
                 stderr=subprocess.PIPE, timeout=timeout, env=SSH_ENV(), **mode, **given)
        r = gate._as_text(r)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"{s['name']}: no answer in {timeout} s{later}", "where": "ssh", **maybe}
    except OSError as e:
        return {"ok": False, "error": f"ssh could not run here: {e}", "where": "hub"}
    for line in reversed((r.stdout or "").strip().splitlines()):
        try:
            doc = json.loads(line)
        except ValueError:
            continue
        if isinstance(doc, dict) and "ok" in doc:
            return doc
    # No answer: ssh never got in (nothing was sent), or the connection went
    # while the gate was at it (then a job may have been sent).
    never = r.returncode == 255 and any(m in (r.stderr or "") for m in _NEVER_IN)
    if never:
        return {"ok": False, "error": _why(s, r), "where": "ssh"}
    return {"ok": False, "error": _why(s, r) + later, "where": "ssh" if r.returncode == 255 else "site", **maybe}


# What ssh says when it didn't get in at all.
_NEVER_IN = ("Could not resolve", "Connection refused", "Connection timed out", "No route to host",
             "Network is unreachable", "Host key verification failed", "Permission denied",
             "host key", "Connection closed by", "kex_exchange_identification", "Too many authentication",
             "Name or service not known", "Operation timed out", "Bad configuration")


def _why(s: dict, r) -> str:
    err = (r.stderr or "").strip()
    target = f"{s['user']}@{s['host']}"
    if r.returncode == 255:
        last = err.splitlines()[-1] if err else "ssh failed"
        if "host key" in err.lower():
            said = next((x for x in err.splitlines() if "host key" in x.lower()), last)
            if s.get("jump"):
                j = s["jump"]
                return (f"couldn't reach {target} through {j['user']}@{j['host']}: {said} (this account must "
                        f"know both host keys, {j['host']}'s and {s['host']}'s, under those very names: ssh to "
                        "each once by hand, or add them to ~/.ssh/known_hosts)")
            return (f"couldn't reach {target}: {said} (this account doesn't know {s['host']}'s host key: "
                    "ssh to it once by hand, or add it to ~/.ssh/known_hosts)")
        if "Permission denied" in err:
            return (f"couldn't reach {target}: {last} (the gate's key isn't in its authorized_keys, or not "
                    f"for this address: nomad gate install-key there)")
        return f"couldn't reach {target}: {last}"
    tail = (err or (r.stdout or "").strip())[-400:]
    if not tail:
        return (f"{target} said nothing (exit {r.returncode}): is its key line's command= "
                f"nomad-gate serve? (nomad gate install-key writes it)")
    if "nomad-gate" in tail and ("not found" in tail or "No such file" in tail):
        return f"{target}: nomad-gate isn't installed there ({tail}): install_nomad_for_users.sh 1.25 or later"
    return f"{target}: the gate didn't answer (exit {r.returncode}): {tail}"


def site_user(site: dict, user: str | None, config: dict | None = None) -> str | None:
    """The person's username at this site: [usernames] (1.70.0) when it
    gives them another one there, else the name as given."""
    if not user:
        return user
    if config is None:
        try:
            from nomad.actions.remote import _config
            config = _config(None)
        except Exception:                    # noqa: BLE001 -- no settings: the name as given
            return user
    from nomad import people
    return people.at_site(user, (site or {}).get("name"), config)


def call(site: dict, op: str, user: str | None = None, hub: dict | None = None, *, run_=None,
         timeout: int = SSH_TIMEOUT, body: str | None = None, data: bytes | None = None, **options) -> dict:
    """Ask the site's gate ``op`` as ``user`` (see request and ask); body:
    the text a save writes (its sha256 goes with it as --body-sha256);
    data: the piece of a file a put writes (1.55.0; as --piece-sha256).
    ``user`` is a person's name: where [usernames] gives them another
    username at this site, the gate acts as that one."""
    import hashlib
    user = site_user(site, user)
    if body is not None:
        options["body_sha256"] = hashlib.sha256(body.encode("utf-8")).hexdigest()
    if data is not None:
        options["piece_sha256"] = hashlib.sha256(data).hexdigest()
    try:
        words = request(op, user, **options)
    except gate.Refused as e:
        return {"ok": False, "error": str(e), "where": "hub"}
    return ask(site, words, hub, run_=run_, timeout=timeout, body=body, data=data)


# ── the gate's key, on the hub and on a site ────────────────────────────────

def ensure_key(path: Path | None = None) -> tuple[Path, str]:
    """The hub's gate key (made the first time) and its public line."""
    from nomad.actions.remote import ensure_key as ensure
    return ensure(path or key_path(hub_sites()[1]), comment="nomad-gate")


_PLAIN_PATH = re.compile(r"/[A-Za-z0-9/._-]{1,1000}")


def forced_command(gate_path: str, owners: set | None = None, edit: bool = False, runs: bool = False) -> str:
    """What sshd runs for the gate's key (through this account's login
    shell, so the path holds only letters, digits and / . _ -). ``owners``:
    the path must be safe to run from for them (gate.unsafe). ``edit``
    (1.25.3): the gate may save people's scripts (serve --edit). ``runs``
    (1.67.0): it may start jobs as people, on a lab machine (serve --runs)."""
    if not _PLAIN_PATH.fullmatch(gate_path) or os.path.basename(gate_path) != gate.GATE \
            or "/../" in gate_path + "/":
        raise ValueError(f"--gate: the full path of {gate.GATE} on this cluster, in letters, digits and / . _ - "
                         f"({gate_path!r} isn't)")
    if owners is not None:
        why = gate.unsafe(gate_path, owners)
        if why:
            raise ValueError(f"--gate {gate_path}: not safe to run from ({why}); install_nomad_for_users.sh "
                             "1.25.0 or later puts it there")
    return f"{gate_path} serve" + (" --edit" if edit else "") + (" --runs" if runs else "")


def jump_line(pubkey: str, to: list, origins: str | None) -> str:
    """The gate key's authorized_keys line on a host the hub jumps through
    (1.40.0): no terminal, no command (/bin/false, should a session be
    asked for), and forwarding only to ``to`` ("host:port" each), from
    ``origins``."""
    from nomad.actions.agent import _FROM, parse_public_key
    kind, blob, comment = parse_public_key(pubkey)
    if not to:
        raise ValueError("--to: the cluster's ssh address as this host reaches it (host:22)")
    opts = ["restrict", "port-forwarding"]
    for x in to:
        m = re.fullmatch(r"(?P<host>[A-Za-z0-9][A-Za-z0-9.-]{0,252}):(?P<port>\d{1,5})", str(x).strip())
        if not m or not 0 < int(m.group("port")) < 65536:
            raise ValueError(f"--to {x!r}: host:port (the cluster's ssh, e.g. hpc3:22)")
        opts.append(f'permitopen="{m.group("host")}:{int(m.group("port"))}"')
    opts.append('command="/bin/false"')
    if origins:
        if not _FROM.fullmatch(origins):
            raise ValueError("--from takes host or address patterns, comma-separated")
        opts.append(f'from="{origins}"')
    return f"{','.join(opts)} {kind} {blob} {comment}".rstrip()


def install_jump_key(pubkey: str, *, to: list, origins: str | None, apply: bool = False,
                     path: Path | None = None) -> tuple:
    """What adding the gate key's jump line to authorized_keys changes (and,
    with apply, changing it): forwarding only, to ``to``, from ``origins``."""
    from nomad.actions.agent import install_key as install
    return install(pubkey, apply=apply, path=path, line=jump_line(pubkey, to, origins),
                   what=f"forwarding to {', '.join(to)}", tag="nomad-gate-jump")


def install_key(pubkey: str, *, origins: str | None, gate_path: str, apply: bool = False,
                path: Path | None = None, edit: bool = False, runs: bool = False,
                backup: dict | None = None) -> tuple:
    """What adding the hub's gate key to authorized_keys changes (and, with
    apply, changing it): restricted to ``gate_path serve`` (``serve --edit``
    with edit, ``--runs`` with runs), from ``origins``. ``backup`` (1.80.0):
    a lab's NAS key instead, {roots, name, lead}: ``serve --backup``, to
    copy those folders as their owners and nothing else (nomad.submit.gate_backup)."""
    from nomad.actions.agent import install_key as install
    if backup is not None:
        from nomad.submit import gate_backup
        if not origins:
            raise ValueError("--from: the NAS's address as this machine sees it (a NAS key is let in from there alone)")
        forced_command(gate_path, {0, os.getuid()})               # the same checks of the gate's path
        if backup.get("config"):                                    # its settings in nomad.toml (1.80.1)
            command = gate_backup.nas_command(gate_path, backup["name"], backup["config"])
            what = f"`{gate.GATE} serve --nas {backup['name']}` (the copy [nas_backups.{backup['name']}] sets, nothing else)"
        else:
            command = gate_backup.forced_command(gate_path, backup["roots"], backup["name"], backup.get("lead"))
            what = f"`{gate.GATE} serve --backup` (copying {', '.join(backup['roots'])} for {backup['name']}, nothing else)"
        return install(pubkey, from_pattern=origins, apply=apply, path=path, command=command, what=what,
                       tag="nomad-gate-backup")
    said = "serve" + (" --edit" if edit else "") + (" --runs" if runs else "")
    return install(pubkey, from_pattern=origins, apply=apply, path=path,
                   command=forced_command(gate_path, {0, os.getuid()}, edit=edit, runs=runs),
                   what=f"`{gate.GATE} {said}`", tag="nomad-gate")


def remove_key(pubkey: str, *, apply: bool = False, path: Path | None = None, tag: str = "nomad-gate-backup") -> tuple:
    """Every line of authorized_keys holding this key, taken out (and, with
    apply, written; the file before kept): (status, lines to show)."""
    from datetime import datetime

    from nomad.actions.agent import parse_public_key
    _, blob, _ = parse_public_key(pubkey)
    path = path or Path.home() / ".ssh" / "authorized_keys"
    if path.is_symlink():
        raise ValueError(f"{path} is a link: take the line out by hand where it points")
    old = path.read_text().splitlines() if path.exists() else []
    keep = [ln for ln in old if blob not in ln.split()]
    if len(keep) == len(old):
        return "absent", [f"{path} has no line with this key."]
    msg = [f"{len(old) - len(keep)} line(s) of {path} hold this key: taken out"]
    if not apply:
        return "would-change", msg + ["Nothing written (dry run). Add --apply to write it."]
    backup = path.with_name(path.name + f".bak-{tag}-" + datetime.now().strftime("%Y%m%d-%H%M%S"))
    import shutil
    shutil.copy2(path, backup)
    tmp = path.with_name(path.name + ".nomad-tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write("\n".join(keep) + ("\n" if keep else ""))
    os.replace(tmp, path)
    return "changed", msg + [f"Backup: {backup}", "Written."]
