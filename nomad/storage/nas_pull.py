#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""nomad-backup.py: a lab's NAS copies the lab's folders from a cluster each night (NØMAÐ 1.80.0, 1.80.1).

It runs on the NAS, as root (TrueNAS: Tasks > Cron Jobs), and asks the
cluster's nomad-gate, with a key only this NAS holds, for each folder of
the lab: the gate lets rsync read it as the person it belongs to, and does
nothing else. The copy keeps the cluster's layout (/scratch/lab1/ann on the
cluster is /mnt/pool/lab1/ann here), and never deletes here: what is gone
from the cluster stays on the NAS (its snapshots keep the older versions).
Each night's report (counts) goes back to the cluster, where NØMAÐ shows
it: staff see each night, the PI the lab's lines, each person their own.

    python3 -I nomad-backup.py setup --cluster hpcadmin@hpc1.example.edu --host-key "ssh-ed25519 AAAA..." \\
        --name nas1 [--apply]
        how to reach the cluster (beside this file, in nomad-backup.d/), this NAS's own key (made
        once) and the cluster's host key; prints the key's public line, for the cluster
    python3 -I nomad-backup.py address     this NAS's address as the cluster sees it, and whether its ssh answers
    python3 -I nomad-backup.py fetch [--apply]
                                           the copy's settings from the cluster's nomad.toml ([nas_backups.nas1]:
                                           which folders, where each goes here, what is left out, when), taken
                                           only with --apply: nothing on the cluster changes where this NAS writes
    python3 -I nomad-backup.py check       each folder listed through the gate, and how much of it is here (counts)
    python3 -I nomad-backup.py run [--dry-run] [--top-only] [--background]
                                           the copy (--dry-run: what would be copied, nothing written;
                                           --top-only: only the files at each folder's top, a quick try)
    python3 -I nomad-backup.py cron [--at HH:MM] [--apply]
                                           TrueNAS: its Cron Job, made or changed (at the time the settings
                                           say, unless --at); elsewhere, root's crontab line
    python3 -I nomad-backup.py bring-back  (1.100.0) the folders the lab's PI asked to have brought back to
                                           the cluster: each sent, from the newest copy here or a snapshot,
                                           into a new folder beside where it was, written there as its owner;
                                           only when the cluster's settings say bring_back = true
    python3 -I nomad-backup.py cron --bring-back [--every MINUTES] [--apply]
                                           its Cron Job (every 10 minutes): a folder asked for comes back
                                           within about that
    python3 -I nomad-backup.py status      the last nights, in counts

Python 3.7 or later, its standard library alone; ssh, ssh-keygen and rsync.
"""
import argparse
import datetime
try:
    import fcntl
except ImportError:                 # Windows: no Unix file locks (1.86.1)
    fcntl = None
import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import time

VERSION = 1
HERE = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
STATE = os.path.join(HERE, "nomad-backup.d")
ROOT_RE = re.compile(r"/[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*")
PLAIN = re.compile(r"[A-Za-z0-9._/-]+")
NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,39}")
CLUSTER_RE = re.compile(r"[a-z_][a-z0-9_.-]{0,31}@[A-Za-z0-9][A-Za-z0-9.-]{0,252}")
KEY_TYPES = ("ssh-ed25519", "ecdsa-sha2-nistp256", "ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521", "ssh-rsa")
EXCLUDES = ["Rtmp*/", ".nfs*"]
TIMEOUT = 1800                       # rsync: seconds with nothing moving before it gives up
TOKEN_RE = re.compile(r"@[0-9a-f]{24}")
SNAP_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,79}")
SNAP_WHEN = re.compile(r"(\d{4})-?(\d\d)-?(\d\d)[_T-]?(\d\d)[-:]?(\d\d)")
MAX_SNAPSHOTS = 120
BRING_DESCRIPTION = "NOMAD bring back: folders the lab's PI asked for, back to the cluster (nomad-backup.py)"
KEEP = 60                            # nights of reports and logs kept here
DESCRIPTION = "NOMAD backup: the lab's folders copied from the cluster (nomad-backup.py)"
TOOLS = ("/usr/local/bin", "/usr/bin", "/bin", "/usr/local/sbin", "/usr/sbin", "/sbin")


def say(msg=""):
    sys.stdout.write(msg + "\n")
    sys.stdout.flush()


def stop(msg, code=1):
    sys.stderr.write("nomad-backup: " + msg + "\n")
    sys.exit(code)


def tool(name):
    for d in TOOLS:
        p = os.path.join(d, name)
        if os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    return shutil.which(name)


def now_iso():
    return datetime.datetime.now().isoformat(timespec="seconds")


def settings_path():
    return os.path.join(STATE, "settings.json")


def load():
    try:
        with open(settings_path()) as f:
            s = json.load(f)
    except FileNotFoundError:
        stop("no settings yet: run setup first")
    except ValueError:
        stop(settings_path() + " isn't JSON")
    return s


def key_path():
    return os.path.join(STATE, "key")


def ssh_words(s):
    ssh = tool("ssh")
    if not ssh:
        stop("no ssh here")
    host = s["cluster"].split("@", 1)[1]
    port = int(s.get("port") or 22)
    return [ssh, "-F", "/dev/null", "-i", key_path(), "-p", str(port), "-o", "BatchMode=yes",
            "-o", "IdentitiesOnly=yes", "-o", "StrictHostKeyChecking=yes",
            "-o", "UserKnownHostsFile=" + os.path.join(STATE, "known_hosts"),
            "-o", "ConnectTimeout=30", "-o", "ServerAliveInterval=60", "-o", "ServerAliveCountMax=10",
            "-o", "HostKeyAlias=" + host]


def gate(s, words, data=None, timeout=900):
    """One request to the gate: its JSON answer."""
    argv = ssh_words(s) + ["-T", s["cluster"], " ".join(shlex.quote(w) for w in words)]
    try:
        r = subprocess.run(argv, input=data, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"no answer from the cluster within {timeout} s"}
    out = r.stdout.decode("utf-8", "replace").strip().splitlines()
    for line in reversed(out):
        try:
            doc = json.loads(line)
        except ValueError:
            continue
        if isinstance(doc, dict):
            return doc
    err = r.stderr.decode("utf-8", "replace").strip().splitlines()
    return {"ok": False, "error": (err[-1] if err else f"no answer (exit {r.returncode})")[:300]}


# ── setup ───────────────────────────────────────────────────────────────────

def parse_copy(text):
    src, eq, dst = str(text).partition("=")
    if not eq or not ROOT_RE.fullmatch(src) or any(x in (".", "..") for x in src.split("/")[1:]):
        stop(f"--copy {text[:120]!r}: CLUSTER-FOLDER=NAS-FOLDER, full paths (/scratch/lab1=/mnt/pool/lab1)")
    if not dst.startswith("/") or not PLAIN.fullmatch(dst) or "/../" in dst + "/" or dst.rstrip("/") == "":
        stop(f"--copy {text[:120]!r}: the NAS folder, a full path in letters, digits and . _ - /")
    return {"from": src, "to": dst.rstrip("/")}


def cmd_setup(a):
    if os.geteuid() != 0:
        stop("setup runs as root (the copy keeps each file's owner)")
    if not CLUSTER_RE.fullmatch(a.cluster or ""):
        stop("--cluster ACCOUNT@HOST: the cluster's account with nomad-gate (hpcadmin@hpc1.example.edu)")
    if not NAME_RE.fullmatch(a.name or ""):
        stop("--name: this NAS's name as people know it (letters, digits . _ -)")
    hk = (a.host_key or "").split()
    if len(hk) < 2 or hk[0] not in KEY_TYPES or not re.fullmatch(r"[A-Za-z0-9+/=]{16,}", hk[1]):
        stop("--host-key: the cluster's ssh host key, its public line (TYPE KEY), from the cluster's "
             "/etc/ssh/ssh_host_ed25519_key.pub")
    old = None
    try:
        with open(settings_path()) as f:
            old = json.load(f)
    except (OSError, ValueError):
        pass
    # The folders: given here (1.80.0), else as they are (fetch --apply takes them from the cluster, 1.80.1).
    copies = [parse_copy(c) for c in a.copy or []] or list((old or {}).get("copies") or [])
    if len({c["from"] for c in copies}) != len(copies) or len({c["to"] for c in copies}) != len(copies):
        stop("each folder once")
    missing = [c["to"] for c in copies if not os.path.isdir(c["to"]) or os.path.islink(c["to"])]
    if missing:
        stop(f"{len(missing)} NAS folder(s) aren't there (or are links): make the datasets first")
    if not PLAIN.fullmatch(STATE):
        stop("this script's folder must be a plain path (letters, digits . _ - /): " + STATE)
    host = a.cluster.split("@", 1)[1]
    new = {"version": VERSION, "cluster": a.cluster, "name": a.name, "copies": copies,
           "excludes": list(a.exclude) if a.exclude else list((old or {}).get("excludes") or EXCLUDES),
           "port": a.port}
    if (old or {}).get("at"):
        new["at"] = old["at"]
    known = f"{host} {hk[0]} {hk[1]}\n"
    try:
        with open(os.path.join(STATE, "known_hosts")) as f:
            old_known = f.read()
    except OSError:
        old_known = None
    have_key = os.path.exists(key_path())
    say(f"NØMAÐ backup on this NAS: {len(copies)} folder(s) of {host} copied here each night, as {a.name}"
        + ("" if copies else " (none yet: fetch --apply takes them from the cluster)"))
    if old == new and old_known == known and have_key:
        say("Settings, key and the cluster's host key: unchanged.")
    elif not a.apply:
        say("Would write: settings{}{}. Nothing written (dry run): add --apply.".format(
            "" if old_known == known else ", the cluster's host key", "" if have_key else ", a new key for this NAS"))
        return 0
    else:
        os.makedirs(STATE, mode=0o700, exist_ok=True)
        os.chmod(STATE, 0o700)
        if old is not None and old != new:
            shutil.copy2(settings_path(), settings_path() + ".before-" + time.strftime("%Y%m%d-%H%M%S"))
        for path, text in ((settings_path(), json.dumps(new, indent=1, sort_keys=True) + "\n"),
                           (os.path.join(STATE, "known_hosts"), known)):
            tmp = path + ".tmp"
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(text)
            os.replace(tmp, path)
        if not have_key:
            keygen = tool("ssh-keygen")
            if not keygen:
                stop("no ssh-keygen here")
            r = subprocess.run([keygen, "-q", "-t", "ed25519", "-N", "", "-C", "nomad-backup@" + a.name,
                                "-f", key_path()], capture_output=True)
            if r.returncode != 0:
                stop("ssh-keygen: " + r.stderr.decode("utf-8", "replace").strip()[-200:])
            say("A key for this NAS made: " + key_path() + " (it never leaves this folder).")
        say("Written: " + settings_path())
    if os.path.exists(key_path() + ".pub"):
        with open(key_path() + ".pub") as f:
            say("This NAS's key (its public line, for the cluster): " + f.read().strip())
    return 0


# ── fetch: the settings from the cluster's nomad.toml (1.80.1) ──────────────

AT_RE = re.compile(r"([01]?[0-9]|2[0-3]):([0-5][0-9])")


def settings_from(got):
    """The gate's backup-settings answer, checked here: (copies, excludes, at), or stop."""
    if not got.get("ok"):
        stop("the cluster didn't give its settings: " + str(got.get("error"))[:300])
    raw = got.get("copies")
    if not isinstance(raw, dict) or not raw:
        stop("the cluster's settings name no folders")
    copies, bad = [], 0
    for src, dst in sorted(raw.items()):
        if not ROOT_RE.fullmatch(str(src)) or not isinstance(dst, str) or not PLAIN.fullmatch(dst) \
                or not dst.startswith("/") or "/../" in dst + "/" or dst.count("/") < 2:
            bad += 1
            continue
        real, state = os.path.realpath(dst), os.path.realpath(STATE)
        if real != dst.rstrip("/") or not os.path.isdir(dst) or real == state or real.startswith(state + "/") \
                or state.startswith(real + "/"):
            bad += 1
            continue
        copies.append({"from": src, "to": dst.rstrip("/")})
    if bad:
        stop(f"{bad} of the cluster's folders go where this NAS won't write (a NAS folder must already be "
             "there, a folder of its own, not a link, not this script's): make the datasets first, or change "
             "the cluster's settings")
    if len({c["to"] for c in copies}) != len(copies):
        stop("the cluster's settings send two folders to one NAS folder")
    excludes = got.get("excludes") if isinstance(got.get("excludes"), list) else []
    excludes = [x for x in excludes if isinstance(x, str) and x and len(x) <= 200 and "\n" not in x]
    at = str(got.get("at") or "")
    m = AT_RE.fullmatch(at)
    if not m:
        stop("the cluster's settings give no time (at = \"HH:MM\")")
    return copies, excludes, f"{int(m.group(1)):02d}:{m.group(2)}"


def cmd_fetch(a):
    if os.geteuid() != 0:
        stop("fetch runs as root")
    s = load()
    copies, excludes, at = settings_from(gate(s, ["backup-settings"]))
    have = {c["from"]: c["to"] for c in s.get("copies") or []}
    want = {c["from"]: c["to"] for c in copies}
    say(f"The cluster's settings for {s['name']}: {len(copies)} folder(s), every night at {at}, "
        f"{len(excludes)} pattern(s) left out")
    for src in sorted(set(have) | set(want)):
        if have.get(src) != want.get(src):
            if src in want:
                say(f"  {'changed' if src in have else 'new'}: {src} -> {want[src]}")
            else:
                say(f"  no longer copied: {src} (what is on the NAS stays)")
    if list(s.get("excludes") or []) != excludes:
        say(f"  left out: {', '.join(excludes) or 'nothing'} (was {', '.join(s.get('excludes') or []) or 'nothing'})")
    if s.get("at") != at:
        say(f"  every night at {at} (was {s.get('at') or 'not set here'})")
    same = have == want and list(s.get("excludes") or []) == excludes and s.get("at") == at
    if same:
        say("This NAS has them already.")
    elif not a.apply:
        say("Nothing taken (dry run): add --apply.")
        return 0
    else:
        new = dict(s, copies=copies, excludes=excludes, at=at)
        shutil.copy2(settings_path(), settings_path() + ".before-" + time.strftime("%Y%m%d-%H%M%S"))
        tmp = settings_path() + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps(new, indent=1, sort_keys=True) + "\n")
        os.replace(tmp, settings_path())
        say("Taken: " + settings_path())
    if a.apply and tool("midclt"):
        return cmd_cron(argparse.Namespace(at=None, apply=True))     # the Cron Job at that time
    return 0


# ── address ─────────────────────────────────────────────────────────────────

def cmd_address(a):
    s = load()
    host = s["cluster"].split("@", 1)[1]
    port = int(s.get("port") or 22)
    try:
        ip = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)[0][4][0]
    except OSError as e:
        stop(f"{host}: not found ({e})")
    fam = socket.AF_INET6 if ":" in ip else socket.AF_INET
    u = socket.socket(fam, socket.SOCK_DGRAM)
    try:
        u.connect((ip, port))
        mine = u.getsockname()[0]
    finally:
        u.close()
    t = socket.socket(fam, socket.SOCK_STREAM)
    t.settimeout(10)
    try:
        t.connect((ip, port))
        answers = True
    except OSError:
        answers = False
    finally:
        t.close()
    say("address: " + mine)
    say("cluster ssh: " + ("answers" if answers else "doesn't answer"))
    return 0 if answers else 3


# ── the copy ────────────────────────────────────────────────────────────────

def _num(text):
    """The first number in rsync's words (C locale: 1,234,567)."""
    m = re.search(r"[0-9][0-9,]*", text)
    return int(m.group(0).replace(",", "")) if m else None


def parse_stats(out, err):
    """rsync --stats (client side) and its error lines, as counts."""
    got = {"files": None, "sent": None, "bytes": None, "total_bytes": None, "unreadable": 0, "vanished": 0,
           "other_errors": 0}
    for line in out.splitlines():
        s = line.strip()
        if s.startswith("Number of files:"):
            m = re.search(r"reg:\s*([0-9,]+)", s)
            got["files"] = int(m.group(1).replace(",", "")) if m else _num(s[len("Number of files:"):])
        elif s.startswith("Number of regular files transferred:") or s.startswith("Number of files transferred:"):
            got["sent"] = _num(s.split(":", 1)[1])
        elif s.startswith("Total file size:"):
            got["total_bytes"] = _num(s.split(":", 1)[1].replace(" bytes", ""))
        elif s.startswith("Total transferred file size:"):
            got["bytes"] = _num(s.split(":", 1)[1].replace(" bytes", ""))
    denied = set()
    for line in err.splitlines():
        if "Permission denied" in line:
            got["unreadable"] += 1
            m = re.search(r'"(.*)"', line)
            denied.add(m.group(1) if m else line)
        elif "vanished" in line:
            got["vanished"] += 1
        elif line.startswith("rsync") or line.startswith("nomad-gate:"):
            got["other_errors"] += 1
    got["_denied"] = denied
    return got


def _reason(err):
    """The line that says why an entry wasn't copied: the gate's, else rsync's last."""
    lines = [x.strip() for x in err.splitlines() if x.strip()]
    for x in lines:
        if x.startswith("nomad-gate:"):
            return x[:300]
    for x in reversed(lines):
        if x.startswith("rsync error") or x.startswith("ssh:") or "Permission denied (publickey" in x:
            return x[:300]
    return (lines[-1] if lines else "")[:300]


def copy_one(s, rsync, root, dest, entry, as_, dry, log):
    token = entry["id"]
    src = "{}:{}/{}/".format(s["cluster"], root, token)
    if token == "@files":
        dst = os.fsencode(dest) + b"/"
        extra = ["--exclude=/*/"]
    else:
        dst = os.fsencode(dest) + b"/" + bytes.fromhex(entry["raw"]) + b"/"
        extra = []
    argv = [rsync, "-a", "--numeric-ids", "--partial", "--no-inc-recursive", "--stats",
            f"--timeout={TIMEOUT}", "-e", " ".join(shlex.quote(w) for w in ssh_words(s)),
            "--rsync-path", f"backup-send --as {as_} -- rsync"]
    argv += ["--exclude=" + x for x in s.get("excludes") or []] + extra
    if dry:
        argv.append("-n")
    argv += [src, dst]
    t0 = time.time()
    r = subprocess.run(argv, capture_output=True, env=dict(os.environ, LC_ALL="C", LANG="C"))
    out, err = r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")
    got = parse_stats(out, err)
    got.update(rc=r.returncode, seconds=int(time.time() - t0), gate="nomad-gate:" in err,
               error=None if r.returncode in (0, 23, 24) else _reason(err))
    what = entry.get("name") if token != "@files" else "(files at the top)"
    why = (": " + got["error"]) if got["error"] else ""
    log.write(f"{now_iso()} {root}/{what} as {as_}: exit {r.returncode}, {got['sent']} of {got['files']} files sent, "
              f"{got['bytes']} bytes, {got['unreadable']} unreadable{why}\n")
    for x in err.splitlines()[:20]:
        log.write("    " + x + "\n")
    log.flush()
    return got


def _logs():
    d = os.path.join(STATE, "logs")
    os.makedirs(d, mode=0o700, exist_ok=True)
    return d


def _prune(folder, suffix):
    try:
        names = sorted(x for x in os.listdir(folder) if x.endswith(suffix))
    except OSError:
        return
    for x in names[:-KEEP]:
        try:
            os.unlink(os.path.join(folder, x))
        except OSError:
            pass


def cmd_run(a):
    if os.geteuid() != 0:
        stop("run runs as root (the copy keeps each file's owner)")
    s = load()
    if a.background:
        return _background(a)
    rsync = tool("rsync")
    if not rsync:
        stop("no rsync here")
    lock = open(os.path.join(STATE, "run.lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        stop("a copy is running already", 4)
    started = now_iso()
    stamp = time.strftime("%Y%m%d-%H%M%S")
    logdir = _logs()
    report = {"nomad_backup": 1, "name": s["name"], "host": socket.gethostname().split(".")[0],
              "cluster": s["cluster"].split("@", 1)[1], "started": started, "dry_run": bool(a.dry_run),
              "top_only": bool(a.top_only),
              "roots": [], "copies": []}
    if not s.get("copies"):
        stop("no folders yet: nomad-backup.py fetch --apply takes them from the cluster")
    # The cluster's settings now: when they differ from those this NAS took, the report says so.
    now_set = gate(s, ["backup-settings"], timeout=120)
    if now_set.get("ok") and isinstance(now_set.get("copies"), dict):
        took = {c["from"]: c["to"] for c in s.get("copies") or []}
        if now_set["copies"] != took or list(now_set.get("excludes") or []) != list(s.get("excludes") or []) \
                or (now_set.get("at") and s.get("at") and now_set.get("at") != s.get("at")):
            report["settings"] = "differ"
    with open(os.path.join(logdir, stamp + (".dry" if a.dry_run else "") + ".log"), "w", encoding="utf-8",
              errors="backslashreplace") as log:
        if report.get("settings") == "differ":
            log.write(f"{now_iso()} the cluster's settings differ from those taken here: fetch --apply takes them\n")
        os.chmod(log.name, 0o600)
        for c in s["copies"]:
            root, dest = c["from"], c["to"]
            row = {"root": root, "dest": dest, "listed": False, "error": None, "entries": 0, "copied": 0}
            report["roots"].append(row)
            if os.path.isdir(dest) and not os.path.islink(dest):
                row["snapshots"] = snapshots(dest)          # older copies a folder can be brought back from (1.100.0)
            if not os.path.isdir(dest) or os.path.islink(dest):
                row["error"] = "the NAS folder isn't there"
                log.write("{} {}: {}\n".format(now_iso(), root, row["error"]))
                continue
            got = gate(s, ["backup-list", "--root", root])
            if not got.get("ok"):
                row["error"] = str(got.get("error") or "not listed")[:300]
                log.write("{} {}: not listed: {}\n".format(now_iso(), root, row["error"]))
                continue
            row["listed"] = True
            lead = got.get("lead")
            entries = got.get("entries") or []
            row["entries"] = len(entries)
            todo = [] if a.top_only else [e for e in entries if e.get("id") != "@files"]
            if a.top_only or any(e.get("id") == "@files" for e in entries):
                todo.insert(0, {"id": "@files", "owner": lead, "as": lead, "name": "", "raw": ""})
            for e in todo:
                as_ = e.get("as") or lead
                one = copy_one(s, rsync, root, dest, e, as_, a.dry_run, log)
                if one["rc"] not in (0, 23, 24) and one["gate"] and as_ != lead:
                    as_ = lead                           # its owner can't reach it: as the lead
                    one = copy_one(s, rsync, root, dest, e, as_, a.dry_run, log)
                elif one["unreadable"] and as_ != lead:
                    # Files in a person's folder they can't read (someone else's): the lead may.
                    two = copy_one(s, rsync, root, dest, e, lead, a.dry_run, log)
                    if two["rc"] in (0, 23, 24):
                        both = one["_denied"] & two["_denied"]
                        one.update(sent=(one["sent"] or 0) + (two["sent"] or 0),
                                   bytes=(one["bytes"] or 0) + (two["bytes"] or 0),
                                   unreadable=len(both), also_as=lead,
                                   rc=0 if not both and one["rc"] == 23 and two["rc"] in (0, 23, 24) else one["rc"])
                one.pop("_denied", None)
                kind = "files" if e["id"] == "@files" else "dir"
                one.update(root=root, entry=e.get("name") if kind == "dir" else None, kind=kind,
                           id=e.get("id") if kind == "dir" else None,
                           owner=e.get("owner"), owner_uid=e.get("uid"), **{"as": as_})
                report["copies"].append(one)
                if one["rc"] in (0, 23, 24):
                    row["copied"] += 1
        report["finished"] = now_iso()
        data = json.dumps(report, sort_keys=True).encode("utf-8")
        rdir = os.path.join(STATE, "reports")
        os.makedirs(rdir, mode=0o700, exist_ok=True)
        with open(os.path.join(rdir, stamp + (".dry" if a.dry_run else "") + ".json"), "wb") as f:
            f.write(data)
        if not a.dry_run and not a.top_only:              # a try is no night's report
            sent = gate(s, ["backup-report"], data=data, timeout=120)
            log.write("{} report to the cluster: {}\n".format(now_iso(), "kept" if sent.get("ok") else
                                                            "not kept: " + str(sent.get("error"))))
    _prune(logdir, ".log")
    _prune(rdir, ".json")
    _summary(report)
    bad = [x for x in report["copies"] if x["rc"] not in (0, 23, 24)] + [r for r in report["roots"] if r["error"]]
    return 1 if bad else 0


def _summary(report):
    copies = report["copies"]
    head = "Dry run" if report.get("dry_run") else "Copied"
    roots = report["roots"]
    unlisted = sum(1 for r in roots if r["error"])
    said = f", {unlisted} folder(s) not listed" if unlisted else ""
    done = sum(1 for x in copies if x["rc"] in (0, 23, 24))
    say(f"{head}: {len(roots)} folder(s) of the cluster, {sum(r['entries'] for r in roots)} entries, {done} copied"
        f"{said}; {sum(x['sent'] or 0 for x in copies)} files sent ({sum(x['bytes'] or 0 for x in copies)} bytes), "
        f"{sum(x['unreadable'] for x in copies)} files it couldn't read, {len(copies) - done} not copied")


def _background(a):
    """The copy, detached from this session (it may take hours); its output in nomad-backup.d/logs."""
    logdir = _logs()
    out = os.path.join(logdir, "background-{}.out".format(time.strftime("%Y%m%d-%H%M%S")))
    if os.fork():
        say("Started in the background; it writes " + out)
        return 0
    os.setsid()
    if os.fork():
        os._exit(0)
    fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    nul = os.open(os.devnull, os.O_RDONLY)
    os.dup2(nul, 0)
    os.dup2(fd, 1)
    os.dup2(fd, 2)
    a.background = False
    try:
        code = cmd_run(a)
    except SystemExit as e:
        code = e.code if isinstance(e.code, int) else 1
    os._exit(code or 0)


# ── bring it back (1.100.0) ─────────────────────────────────────────────────

def token_of(raw):
    """A folder's id, as the cluster's gate names it (the sha256 of its name)."""
    import hashlib
    return "@" + hashlib.sha256(raw if isinstance(raw, bytes) else os.fsencode(raw)).hexdigest()[:24]


def dataset_root(dest):
    """The folder holding DEST's ZFS snapshots (.zfs/snapshot beside its
    dataset's top) and DEST's path under it; (None, None) when it has none."""
    p = os.path.abspath(dest)
    while True:
        if os.path.isdir(os.path.join(p, ".zfs", "snapshot")):
            return p, os.path.relpath(os.path.abspath(dest), p)
        up = os.path.dirname(p)
        if up == p:
            return None, None
        p = up


def snapshots(dest):
    """The snapshots of DEST's dataset, newest first: each one's name and
    when it was taken (from its name, as TrueNAS names them: auto-2027-01-02_03-00).
    Only listed: none is opened."""
    top, _rel = dataset_root(dest)
    if not top:
        return []
    d = os.path.join(top, ".zfs", "snapshot")
    try:
        names = os.listdir(d)
    except OSError:
        return []
    out = []
    for n in names:
        if not SNAP_RE.fullmatch(n):
            continue
        m = SNAP_WHEN.search(n)
        out.append({"name": n, "at": "{}-{}-{}T{}:{}:00".format(*m.groups()) if m else None})
    out.sort(key=lambda x: (x["at"] or "", x["name"]), reverse=True)
    return out[:MAX_SNAPSHOTS]


def held_dir(dest, entry, snap=""):
    """(path as bytes, None) of the folder by id ENTRY in DEST, or in the
    snapshot SNAP of it; else (None, why)."""
    base = os.fsencode(dest)
    if snap:
        if not SNAP_RE.fullmatch(snap):
            return None, "not a snapshot's name"
        top, rel = dataset_root(dest)
        if not top:
            return None, "this NAS keeps no snapshots of that folder"
        where = os.path.normpath(os.path.join(top, ".zfs", "snapshot", snap, rel))
        if not os.path.isdir(where):
            return None, f"{snap}: no such snapshot here"
        base = os.fsencode(where)
    try:
        names = os.listdir(base)
    except OSError as e:
        return None, f"the copy here can't be listed: {e.strerror}"
    for n in names:
        if token_of(n) == entry:
            path = base + b"/" + n
            if os.path.isdir(path) and not os.path.islink(path):
                return path, None
            return None, "not a folder here"
    return None, "this NAS holds no copy of that folder" + (" in that snapshot" if snap else "")


def cmd_bring_back(a):
    if os.geteuid() != 0:
        stop("bring-back runs as root (it reads the copy's files as they are)")
    s = load()
    rsync = tool("rsync")
    if not rsync:
        stop("no rsync here")
    lock = open(os.path.join(STATE, "bring-back.lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        say("Bringing folders back already (the one before is still sending).")
        return 0
    got = gate(s, ["bring-back-list"], timeout=120)
    if not got.get("ok"):
        stop("the cluster's gate: {}".format(got.get("error")), 3)
    if got.get("off"):
        say("Bringing folders back isn't turned on on the cluster for this NAS (bring_back = true).")
        return 0
    asked = [r for r in got.get("asked") or [] if isinstance(r, dict)][:20]
    if not asked:
        say("Nothing asked for.")
        return 0
    copies = {c["from"]: c["to"] for c in s.get("copies") or []}
    bad = 0
    bdir = os.path.join(_logs(), "bring-back")          # apart: the nights' logs are pruned by count
    os.makedirs(bdir, mode=0o700, exist_ok=True)
    with open(os.path.join(bdir, "{}.log".format(time.strftime("%Y%m%d-%H%M%S"))), "w",
              encoding="utf-8", errors="backslashreplace") as log:
        os.chmod(log.name, 0o600)
        for r in asked:
            rid, root, entry, snap = r.get("id"), r.get("root"), r.get("entry"), r.get("snapshot") or ""
            if not (isinstance(rid, str) and TOKEN_RE.fullmatch(rid) and isinstance(entry, str)
                    and TOKEN_RE.fullmatch(entry) and isinstance(root, str) and ROOT_RE.fullmatch(root)):
                continue
            dest = copies.get(root)
            path, why = (None, f"this NAS doesn't copy {root} (fetch --apply takes the settings)") \
                if not dest else held_dir(dest, entry, snap)
            if path is None:
                log.write(f"{now_iso()} {rid} {root}: not sent: {why}\n")
                gate(s, ["bring-back-done", "--id", rid], data=json.dumps({"rc": -1, "error": why}).encode(),
                     timeout=120)
                bad += 1
                continue
            argv = [rsync, "-a", "--numeric-ids", "--stats", f"--timeout={TIMEOUT}",
                    "-e", " ".join(shlex.quote(w) for w in ssh_words(s)),
                    "--rsync-path", f"bring-back-receive --id {rid} -- rsync",
                    path + b"/", "{}:{}/{}/".format(s["cluster"], root, rid)]
            t0 = time.time()
            p = subprocess.run(argv, capture_output=True, env=dict(os.environ, LC_ALL="C", LANG="C"))
            out, err = p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")
            st = parse_stats(out, err)
            said = {"rc": p.returncode, "files": st["files"], "sent": st["sent"], "bytes": st["bytes"],
                    "unreadable": st["unreadable"], "seconds": int(time.time() - t0),
                    "error": None if p.returncode in (0, 23, 24) else _reason(err)}
            said = {k: v for k, v in said.items() if v is not None}
            log.write("{} {} {}{}: exit {}, {} files, {} bytes{}\n".format(
                now_iso(), rid, root, f" (snapshot {snap})" if snap else "", p.returncode, st["sent"],
                st["bytes"], (": " + said["error"]) if said.get("error") else ""))
            for x in err.splitlines()[:20]:
                log.write("    " + x + "\n")
            log.flush()
            told = gate(s, ["bring-back-done", "--id", rid], data=json.dumps(said).encode(), timeout=120)
            if not told.get("ok"):
                log.write("{} {}: the cluster wasn't told: {}\n".format(now_iso(), rid, told.get("error")))
            bad += p.returncode not in (0, 23, 24)
    _prune(bdir, ".log")
    say(f"Brought back: {len(asked) - bad} of {len(asked)} asked.")
    return 1 if bad else 0


# ── check ───────────────────────────────────────────────────────────────────

def cmd_check(a):
    s = load()
    say("Asking {}'s gate for each folder (counts only):".format(s["cluster"].split("@", 1)[1]))
    bad = 0
    for i, c in enumerate(s["copies"], 1):
        got = gate(s, ["backup-list", "--root", c["from"]])
        if not got.get("ok"):
            say(f"  folder {i}: not listed: {got.get('error')}")
            bad += 1
            continue
        entries = got.get("entries") or []
        dirs = [e for e in entries if e.get("kind") == "dir"]
        owners = {e.get("owner") for e in dirs}
        as_lead = sum(1 for e in dirs if e.get("as") == got.get("lead"))
        here = sum(1 for e in dirs if os.path.isdir(os.fsencode(c["to"]) + b"/" + bytes.fromhex(e["raw"])))
        loose = len(entries) - len(dirs)
        try:
            st = os.statvfs(c["to"])
            free = "%.2f TB free" % (st.f_bavail * st.f_frsize / 1e12)
        except OSError:
            free = "its free space unknown"
        say(f"  folder {i}: {len(dirs)} folders ({len(owners)} owners; {len(dirs) - as_lead} read as their owner, "
            f"{as_lead} as the lab's lead), {loose} files at the top; {here} of the {len(dirs)} folders already on "
            f"the NAS ({free})")
    return 1 if bad else 0


# ── cron ────────────────────────────────────────────────────────────────────

def _midclt(*words):
    m = tool("midclt")
    r = subprocess.run([m, "call"] + list(words), capture_output=True)
    if r.returncode != 0:
        stop("midclt {}: {}".format(words[0], r.stderr.decode("utf-8", "replace").strip()[-300:]))
    text = r.stdout.decode("utf-8", "replace").strip()
    return json.loads(text) if text else None


def _its_job(j, me, what):
    """Whether a Cron Job runs this script's WHAT (run: the nightly copy;
    bring-back, 1.100.0): found by the script and word it runs, never by its
    description."""
    words = str(j.get("command") or "").split()
    return me in words and what in words


def cmd_cron(a):
    s = load()
    py = tool("python3") or sys.executable
    me = os.path.abspath(__file__)
    if not PLAIN.fullmatch(py) or not PLAIN.fullmatch(me):
        stop("python3's path and this script's must be plain (letters, digits . _ - /)")
    source = s["cluster"].split("@", 1)[1]
    if a.bring_back:
        return _cron_bring_back(a, py, me, source)
    m = re.fullmatch(r"([01]?[0-9]|2[0-3]):([0-5][0-9])", a.at or s.get("at") or "23:40")
    if not m:
        stop("--at HH:MM (24 hours)")
    hour, minute = str(int(m.group(1))), str(int(m.group(2)))
    command = f"{py} -I {me} run"
    if not tool("midclt"):
        say("Not TrueNAS: in root's crontab (crontab -e as root), one line:")
        say(f"{minute} {hour} * * * {command} >/dev/null 2>&1")
        return 0
    # Its source in the description (1.87.4): one NAS may copy from several
    # places, each with this script in a folder of its own and a Cron Job of
    # its own, found by the script it runs (never by its description).
    want = {"user": "root", "command": command, "description": f"{DESCRIPTION}, from {source}", "enabled": True,
            "stdout": True, "stderr": True,
            "schedule": {"minute": minute, "hour": hour, "dom": "*", "month": "*", "dow": "*"}}
    jobs = _midclt("cronjob.query") or []
    mine = [j for j in jobs if _its_job(j, me, "run")]
    if len(mine) > 1:
        stop(f"{len(mine)} Cron Jobs are this script's: keep one (Tasks > Cron Jobs)")
    if mine:
        j = mine[0]
        have = {k: j.get(k) for k in want}
        have["schedule"] = {k: str((j.get("schedule") or {}).get(k)) for k in want["schedule"]}
        if have == want:
            say("TrueNAS Cron Job {}: unchanged (every night at {}:{}).".format(j.get("id"), hour.zfill(2), minute.zfill(2)))
            return 0
        if not a.apply:
            say("Would change TrueNAS Cron Job {} to run every night at {}:{}: {}. Nothing changed (dry run): "
                "add --apply.".format(j.get("id"), hour.zfill(2), minute.zfill(2), command))
            return 0
        _midclt("cronjob.update", str(j["id"]), json.dumps(want))
        say("TrueNAS Cron Job {} changed: every night at {}:{}.".format(j.get("id"), hour.zfill(2), minute.zfill(2)))
        return 0
    if not a.apply:
        say(f"Would add a TrueNAS Cron Job, as root, every night at {hour.zfill(2)}:{minute.zfill(2)}: {command}. Nothing changed (dry run): add "
            "--apply.")
        return 0
    got = _midclt("cronjob.create", json.dumps(want))
    say("TrueNAS Cron Job {} added: every night at {}:{} (Tasks > Cron Jobs).".format(
        (got or {}).get("id"), hour.zfill(2), minute.zfill(2)))
    return 0


def _cron_bring_back(a, py, me, source):
    """bring-back's own Cron Job (1.100.0): every few minutes, so a folder
    asked for comes back within about that. It asks the cluster's gate once
    each time, and does nothing more when nothing is asked."""
    every = a.every if a.every is not None else 10
    if not 5 <= every <= 60 or 60 % every:
        stop("--every: minutes that divide an hour, 5 to 60 (5, 10, 15, 20, 30, 60)")
    minute = "0" if every == 60 else f"*/{every}"
    command = f"{py} -I {me} bring-back"
    said = "every hour" if every == 60 else f"every {every} minutes"
    if not tool("midclt"):
        say("Not TrueNAS: in root's crontab (crontab -e as root), one line:")
        say(f"{minute} * * * * {command} >/dev/null 2>&1")
        return 0
    want = {"user": "root", "command": command, "description": f"{BRING_DESCRIPTION}, to {source}", "enabled": True,
            "stdout": True, "stderr": True,
            "schedule": {"minute": minute, "hour": "*", "dom": "*", "month": "*", "dow": "*"}}
    jobs = _midclt("cronjob.query") or []
    mine = [j for j in jobs if _its_job(j, me, "bring-back")]
    if len(mine) > 1:
        stop(f"{len(mine)} Cron Jobs bring folders back with this script: keep one (Tasks > Cron Jobs)")
    if mine:
        j = mine[0]
        have = {k: j.get(k) for k in want}
        have["schedule"] = {k: str((j.get("schedule") or {}).get(k)) for k in want["schedule"]}
        if have == want:
            say("TrueNAS Cron Job {}: unchanged ({}).".format(j.get("id"), said))
            return 0
        if not a.apply:
            say("Would change TrueNAS Cron Job {} to run {}: {}. Nothing changed (dry run): add --apply.".format(
                j.get("id"), said, command))
            return 0
        _midclt("cronjob.update", str(j["id"]), json.dumps(want))
        say("TrueNAS Cron Job {} changed: {}.".format(j.get("id"), said))
        return 0
    if not a.apply:
        say(f"Would add a TrueNAS Cron Job, as root, {said}: {command}. Nothing changed (dry run): add --apply.")
        return 0
    got = _midclt("cronjob.create", json.dumps(want))
    say("TrueNAS Cron Job {} added: {} (Tasks > Cron Jobs).".format((got or {}).get("id"), said))
    return 0


# ── status ──────────────────────────────────────────────────────────────────

def cmd_status(a):
    load()
    rdir = os.path.join(STATE, "reports")
    try:
        names = sorted(x for x in os.listdir(rdir) if x.endswith(".json"))[-a.nights:]
    except OSError:
        names = []
    if not names:
        say("No copy has run yet.")
        return 0
    for n in names:
        try:
            with open(os.path.join(rdir, n)) as f:
                rep = json.load(f)
        except (OSError, ValueError):
            continue
        say("{} to {}".format(rep.get("started", "?")[:16].replace("T", " "), str(rep.get("finished", "?"))[11:16]))
        _summary(rep)
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="nomad-backup.py", description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd")
    s = sub.add_parser("setup", help="the settings, this NAS's key and the cluster's host key")
    s.add_argument("--cluster", required=True, help="ACCOUNT@HOST: the cluster's account with nomad-gate")
    s.add_argument("--host-key", required=True, help="the cluster's ssh host key (TYPE KEY)")
    s.add_argument("--name", required=True, help="this NAS's name, as people know it")
    s.add_argument("--copy", action="append", help="CLUSTER-FOLDER=NAS-FOLDER (again for each)")
    s.add_argument("--exclude", action="append", help="a pattern rsync leaves out (default: Rtmp*/ and .nfs*)")
    s.add_argument("--port", type=int, default=22)
    s.add_argument("--apply", action="store_true", help="write it (otherwise say what would change)")
    sub.add_parser("address", help="this NAS's address as the cluster sees it")
    fe = sub.add_parser("fetch", help="the copy's settings from the cluster (taken with --apply)")
    fe.add_argument("--apply", action="store_true")
    sub.add_parser("check", help="each folder listed through the gate (counts)")
    r = sub.add_parser("run", help="the copy")
    r.add_argument("--dry-run", action="store_true", help="what would be copied; nothing written")
    r.add_argument("--background", action="store_true", help="detached: it may take hours")
    r.add_argument("--top-only", action="store_true",
                   help="only the files at each folder's top (with --dry-run: a quick try of the whole way)")
    c = sub.add_parser("cron", help="the nightly job (or, with --bring-back, the one that brings folders back)")
    c.add_argument("--at", default=None, help="HH:MM (default: the settings' time, else 23:40)")
    c.add_argument("--bring-back", action="store_true",
                   help="the Cron Job that brings back the folders the lab's PI asked for (1.100.0)")
    c.add_argument("--every", type=int, default=None, help="with --bring-back: how often, in minutes (default 10)")
    c.add_argument("--apply", action="store_true")
    sub.add_parser("bring-back", help="the folders the lab's PI asked for, back to the cluster (1.100.0)")
    st = sub.add_parser("status", help="the last nights, in counts")
    st.add_argument("--nights", type=int, default=7)
    a = p.parse_args(argv)
    fn = {"setup": cmd_setup, "address": cmd_address, "fetch": cmd_fetch, "check": cmd_check, "run": cmd_run,
          "cron": cmd_cron, "status": cmd_status, "bring-back": cmd_bring_back}.get(a.cmd)
    if fn is None:
        p.print_help()
        return 2
    return fn(a)


if __name__ == "__main__":
    sys.exit(main())
