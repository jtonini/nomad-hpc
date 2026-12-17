# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""What nomad finds by itself, before anyone types anything (1.71.0).

    nomad init --look            what it finds, and what each finding would set
    nomad init --look --json     the same, as data (for the Console's setup)
    nomad init --look --counts   numbers instead of people's and groups' names

The setup wizards start from it, so that a person mostly confirms instead of
typing. It only reads, and it writes nothing anywhere:

- **This machine:** its names, Linux, cores, memory and GPUs; whether cron and
  user services may run; a free port for the Console; Slurm (the cluster's
  name, partitions, accounting, what PrivateData hides, this account's Slurm
  accounts); storage attached here, and the servers behind network drives;
  ZFS pools; groups that list people; a mail server running here; the campus
  directory and Kerberos realm named in /etc/openldap/ldap.conf and
  /etc/krb5.conf (files anyone may read, holding no password: sssd.conf and
  /etc/ldap.conf, which can, are never opened); Jupyter and RStudio servers.
- **Machines this account signs in to:** the hosts of ~/.ssh/config, the
  names in ~/.ssh/known_hosts and the servers behind network drives. Each is
  tried with a key alone (BatchMode, no password, no second factor), only if
  its host key is already known (StrictHostKeyChecking=yes: nothing is added
  to known_hosts), and asked one read-only question set (PROBE, in POSIX sh
  for storage boxes without bash): what kind of machine it is (a Linux
  workstation, a storage server: TrueNAS or plain ZFS, Synology, QNAP; a
  cluster's login node; a Mac), its cores, memory and GPUs, and on a login
  node this account's Slurm accounts and the people in the small ones. The
  network is never scanned.
- **People:** a lab name from the person's full name ("Smith Lab"), and
  people with the same full name and another username on a cluster, offered
  for [usernames].

People's names (usernames, full names), groups' and Slurm accounts' names
stay in what `find` returns; `report(..., counts=True)` says numbers instead,
for output that travels (kit logs).
"""
from __future__ import annotations

import os
import re
import socket
import subprocess
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path

SSH_TIMEOUT = 25           # seconds one machine has to answer the probe
MOST_MACHINES = 80         # tried, at most (the report says how many more)
AT_ONCE = 8
SMALL_ACCOUNT = 60         # a Slurm account's people are listed up to this many
BIG_GB = 20                # storage attached here: filesystems from this size

# Hosts people sign in to that are never the lab's machines.
NOT_MACHINES = ("github.com", "gitlab.com", "bitbucket.org", "codeberg.org",
                "ssh.dev.azure.com", "vs-ssh.visualstudio.com", "source.developers.google.com")
NETWORK_FS = {"nfs", "nfs4", "cifs", "smb3", "smbfs", "fuse.sshfs"}
OTHER_NETWORK_FS = {"lustre", "beegfs", "gpfs", "glusterfs", "fuse.glusterfs", "ceph",
                    "fuse.ceph", "panfs", "afs", "9p"}
LOCAL_FS = {"xfs", "ext4", "ext3", "ext2", "btrfs", "zfs", "f2fs", "jfs", "bcachefs"}
SYSTEM_PATHS = ("/", "/boot", "/boot/efi", "/home", "/tmp", "/var", "/usr", "/opt", "/srv",
                "/snap", "/efi")
SYSTEM_PREFIXES = ("/sys", "/proc", "/dev", "/run", "/snap/", "/var/", "/boot/", "/usr/")
BOOT_POOLS = ("boot-pool", "freenas-boot", "bpool", "rpool")
ADMIN_GROUPS = ("wheel", "sudo", "admin")

# Asked of each machine, over ssh (sh -s) or here. POSIX sh, read only,
# key=value lines. Usernames and full names come only from a cluster's
# small Slurm accounts that this account is in.
PROBE = r"""
LC_ALL=C; export LC_ALL
PATH="$PATH:/usr/sbin:/sbin:/usr/local/bin:/usr/local/sbin"; export PATH
say() { printf '%s=%s\n' "$1" "$2"; }
t() { if command -v timeout >/dev/null 2>&1; then timeout "$@"; else shift; "$@"; fi; }
say look 1
k=$(uname -s 2>/dev/null)
say kernel "$k"
say host "$(hostname 2>/dev/null)"
if [ -r /etc/os-release ]; then
  say os "$(. /etc/os-release 2>/dev/null; printf '%s' "${PRETTY_NAME:-$NAME}")"
fi
[ -r /etc.defaults/VERSION ] && say nas synology
[ -r /etc/synoinfo.conf ] && say nas synology
[ -r /etc/config/uLinux.conf ] && say nas qnap
if command -v midclt >/dev/null 2>&1 || grep -qi truenas /etc/version 2>/dev/null; then
  say nas truenas
fi
if [ "$k" = Darwin ]; then
  say os "macOS $(sw_vers -productVersion 2>/dev/null)"
  say cores "$(sysctl -n hw.ncpu 2>/dev/null)"
  b=$(sysctl -n hw.memsize 2>/dev/null); [ -n "$b" ] && say mem_kb "$((b / 1024))"
else
  say cores "$(getconf _NPROCESSORS_ONLN 2>/dev/null || nproc 2>/dev/null)"
  m=$(awk '/^MemTotal:/ {print $2}' /proc/meminfo 2>/dev/null)
  if [ -z "$m" ]; then b=$(sysctl -n hw.physmem 2>/dev/null); [ -n "$b" ] && m=$((b / 1024)); fi
  say mem_kb "$m"
fi
if command -v nvidia-smi >/dev/null 2>&1; then
  say gpus "$(nvidia-smi -L 2>/dev/null | grep -c '^GPU')"
fi
say people "$(who 2>/dev/null | awk '{print $1}' | sort -u | grep -c .)"
if command -v zpool >/dev/null 2>&1; then
  zpool list -H -o name,health 2>/dev/null | head -20 | while read -r n h; do say pool "$n $h"; done
fi
df -kP 2>/dev/null | awk 'NR > 1 && $2 + 0 >= 20971520 && $1 !~ /^(tmpfs|devtmpfs|overlay|none|udev|shm)$/ {print "volume=" $6 " " $2}' | head -20
for f in /etc/exports /etc/exports.d/*.exports; do
  [ -r "$f" ] && grep -v '^[[:space:]]*#' "$f" 2>/dev/null
done | awk 'NF && $1 ~ /^\// {print "export=" $1}' | head -20
if pgrep -f jupyterhub >/dev/null 2>&1; then say interactive jupyterhub; fi
if pgrep -f rserver >/dev/null 2>&1; then say interactive rstudio; fi
if command -v scontrol >/dev/null 2>&1; then
  t 30 scontrol show config 2>/dev/null | awk -F' *= *' '/^(ClusterName|PrivateData|AccountingStorageType) / {print "slurm_" $1 "=" $2}'
  t 30 sinfo -h -o '%R %D %G' 2>/dev/null | head -50 | while read -r p d g; do say partition "$p $d $g"; done
  if command -v sacctmgr >/dev/null 2>&1; then
    me=$(id -un)
    t 30 sacctmgr -nP show assoc user="$me" format=account,partition 2>/dev/null | head -20 | while read -r line; do say assoc "$line"; done
    for a in $(t 30 sacctmgr -nP show assoc user="$me" format=account 2>/dev/null | sort -u | head -5); do
      n=$(t 30 sacctmgr -nP show assoc account="$a" format=user 2>/dev/null | sort -u | grep -c .)
      say account_size "$a $n"
      c=$(t 30 sacctmgr -nP show account "$a" withcoord format=coordinators 2>/dev/null | tr ',' '\n' | grep -cxF -- "$me")
      [ "$c" -gt 0 ] 2>/dev/null && say coord_of "$a"
      if [ "$n" -le __SMALL__ ]; then
        t 30 sacctmgr -nP show assoc account="$a" format=user 2>/dev/null | sort -u | grep . | while read -r u; do
          say member "$a|$u|$(getent passwd "$u" 2>/dev/null | cut -d: -f5 | cut -d, -f1)"
        done
      fi
    done
  fi
fi
""".replace("__SMALL__", str(SMALL_ACCOUNT))


# ── What is found ────────────────────────────────────────────────────

@dataclass
class Partition:
    name: str
    nodes: int = 0
    gpu: bool = False


@dataclass
class Slurm:
    cluster: str = ""
    partitions: list = field(default_factory=list)   # [Partition]
    private: list = field(default_factory=list)      # PrivateData: what it hides ("jobs", "usage")
    accounting: bool = False
    accounts: list = field(default_factory=list)     # [(account, partition or "")], this account's
    coordinates: list = field(default_factory=list)  # the accounts it coordinates
    sizes: dict = field(default_factory=dict)        # {account: how many people}
    members: dict = field(default_factory=dict)      # {account: {username: full name}}, small ones


@dataclass
class Mount:
    path: str
    fstype: str
    source: str = ""
    server: str = ""          # a network drive's server
    size_gb: float | None = None
    network: bool = False


@dataclass
class Machine:
    name: str                 # as this account reaches it (an alias of ~/.ssh/config, a name)
    sources: list = field(default_factory=list)   # "ssh config", "known hosts", "network drive"
    user: str = ""            # ~/.ssh/config's User, when it names one
    state: str = "unknown"    # signs_in | needs_key | unknown_host | host_changed | no_answer | not_unix
    kind: str = ""            # workstation | storage | login | mac | other
    host: str = ""            # its own name
    os: str = ""
    cores: int = 0
    memory_gb: float = 0
    gpus: int = 0
    people: int = 0           # signed in now (counted)
    storage: str = ""         # truenas | zfs | synology | qnap | nfs | ""
    pools: list = field(default_factory=list)     # [(name, health)]
    volumes: list = field(default_factory=list)   # [(path, size GB)]
    exports: list = field(default_factory=list)   # what it serves over NFS (/etc/exports)
    interactive: list = field(default_factory=list)
    slurm: Slurm | None = None
    also: list = field(default_factory=list)      # other names found for the same machine


@dataclass
class Here:
    user: str = ""
    full_name: str = ""
    host: str = ""
    fqdn: str = ""
    os: str = ""
    cores: int = 0
    memory_gb: float = 0
    gpus: int = 0
    admin_group: bool = False      # in wheel, sudo or admin: may well have sudo
    cron: bool | None = None       # may use crontab
    linger: bool | None = None     # systemd keeps their services running when signed out
    port: int | None = None        # a free port for the Console
    mounts: list = field(default_factory=list)     # [Mount]: attached storage and network drives
    pools: list = field(default_factory=list)      # [(name, health)]
    groups: list = field(default_factory=list)     # [(group, [usernames])], those that list people
    names: dict = field(default_factory=dict)      # {username: full name}, the groups' people
    mail: dict = field(default_factory=dict)       # {host, port, starttls, relay}
    krb5_realm: str = ""
    ldap_uri: str = ""
    ldap_base: str = ""
    interactive: list = field(default_factory=list)
    slurm: Slurm | None = None


@dataclass
class Found:
    here: Here
    machines: list = field(default_factory=list)   # [Machine]
    lab_name: str = ""                              # "Smith Lab", from the full name
    matches: list = field(default_factory=list)     # [(username here, machine, username there, full name)]
    seconds: float = 0.0
    left_out: int = 0          # machines known, but past MOST_MACHINES: not tried


# ── Running things ───────────────────────────────────────────────────

@dataclass
class Out:
    rc: int
    out: str = ""
    err: str = ""


Run = Callable[..., Out]


def run_cmd(argv, input: str | None = None, timeout: float = 15) -> Out:
    """argv's exit status and output; 127 when it isn't there, 124 when it
    takes too long. Never raises."""
    env = dict(os.environ, LC_ALL="C")
    try:
        r = subprocess.run(argv, input=input, capture_output=True, text=True, timeout=timeout,
                           env=env, stdin=None if input is not None else subprocess.DEVNULL)
    except FileNotFoundError:
        return Out(127)
    except subprocess.TimeoutExpired:
        return Out(124)
    except OSError as e:
        return Out(126, err=str(e))
    return Out(r.returncode, r.stdout or "", r.stderr or "")


# ── Reading answers ──────────────────────────────────────────────────

def _int(text, default=0) -> int:
    try:
        return int(str(text).strip())
    except (TypeError, ValueError):
        return default


def parse_probe(text: str) -> dict:
    """PROBE's key=value lines: single keys as text, repeated ones as lists."""
    many = {"nas", "pool", "volume", "interactive", "partition", "assoc", "account_size", "member",
            "coord_of", "export"}
    got: dict = {k: [] for k in many}
    for line in (text or "").splitlines():
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if key in many:
            if value and value not in got[key]:
                got[key].append(value)
        elif key:
            got[key] = value
    return got


def slurm_from(p: dict) -> Slurm | None:
    """The Slurm part of a probe's answers, or None where there is none."""
    if not (p.get("slurm_ClusterName") or p["partition"] or p["assoc"]):
        return None
    s = Slurm(cluster=p.get("slurm_ClusterName", ""))
    private = (p.get("slurm_PrivateData") or "").strip()
    if private and private.lower() not in ("none", "(null)"):
        s.private = [w.strip() for w in private.split(",") if w.strip()]
    acct = (p.get("slurm_AccountingStorageType") or "").lower()
    s.accounting = bool(acct) and "none" not in acct
    seen = set()
    for line in p["partition"]:
        parts = line.split()
        if not parts:
            continue
        name = parts[0].rstrip("*")
        if name in seen:
            continue
        seen.add(name)
        gres = parts[2] if len(parts) > 2 else ""
        s.partitions.append(Partition(name, _int(parts[1]) if len(parts) > 1 else 0,
                                      "gpu" in gres.lower()))
    for line in p["assoc"]:
        account, _, partition = line.partition("|")
        if account and (account, partition) not in s.accounts:
            s.accounts.append((account, partition))
    s.coordinates = list(p["coord_of"])
    for line in p["account_size"]:
        account, _, n = line.rpartition(" ")
        if account:
            s.sizes[account] = _int(n)
    for line in p["member"]:
        bits = line.split("|", 2)
        if len(bits) == 3 and bits[0] and bits[1]:
            s.members.setdefault(bits[0], {})[bits[1]] = bits[2].strip()
    return s


def _gb(kb) -> float:
    return round(_int(kb) / 1024 / 1024, 1)


def machine_from(name: str, p: dict, sources: list | tuple = ()) -> Machine:
    """A machine that answered the probe: what kind it is. ``sources``: where
    its name was found (the server behind a network drive here is storage)."""
    m = Machine(name=name, state="signs_in", host=p.get("host", ""), os=p.get("os", ""),
                cores=_int(p.get("cores")), memory_gb=_gb(p.get("mem_kb")), gpus=_int(p.get("gpus")),
                people=_int(p.get("people")), interactive=list(p["interactive"]))
    for line in p["pool"]:
        n, _, h = line.partition(" ")
        m.pools.append((n, h or "?"))
    for line in p["volume"]:
        path, _, kb = line.rpartition(" ")
        if path:
            m.volumes.append((path, _gb(kb)))
    m.exports = list(p["export"])
    m.slurm = slurm_from(p)
    kernel = p.get("kernel", "")
    data_pools = [n for n, _h in m.pools if n not in BOOT_POOLS]
    if kernel == "Darwin":
        m.kind = "mac"
    elif "synology" in p["nas"] or "qnap" in p["nas"]:
        m.kind, m.storage = "storage", ("synology" if "synology" in p["nas"] else "qnap")
    elif "truenas" in p["nas"]:
        m.kind, m.storage = "storage", "truenas"
    elif m.slurm and m.slurm.cluster:
        m.kind = "login"
    elif data_pools and not m.gpus:
        m.kind, m.storage = "storage", "zfs"
    elif kernel == "Linux" and not m.gpus and (m.exports or "network drive" in sources):
        m.kind, m.storage = "storage", "nfs"      # a plain Linux file server
    elif kernel == "Linux":
        m.kind = "workstation"
    else:
        m.kind = "other"
    return m


def ssh_state(out: Out) -> str:
    """Why ssh didn't get in, from what it said."""
    err = out.err.lower()
    if out.rc == 124:
        return "no_answer"
    if "identification has changed" in err or ("host key for" in err and "changed" in err):
        return "host_changed"
    if "host key verification failed" in err or "no matching host key" in err:
        return "unknown_host"
    if "permission denied" in err or "too many authentication failures" in err:
        return "needs_key"
    if out.rc == 255:
        return "no_answer"
    return "not_unix"


# ── This machine ─────────────────────────────────────────────────────

def _file(path: str) -> str:
    try:
        return Path(path).read_text(errors="replace")
    except OSError:
        return ""


def parse_ldap_conf(text: str) -> tuple:
    """(URI, BASE) of an OpenLDAP client's ldap.conf: the first URI only."""
    uri = base = ""
    for line in text.splitlines():
        bits = line.strip().split(None, 1)
        if len(bits) != 2 or bits[0].startswith("#"):
            continue
        key, value = bits[0].upper(), bits[1].strip()
        if key == "URI" and not uri:
            uri = value.split()[0]
        elif key == "BASE" and not base:
            base = value
    return uri, base


def parse_krb5_realm(text: str) -> str:
    """[libdefaults] default_realm of a krb5.conf."""
    section = ""
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            section = s[1:-1].strip().lower()
        elif section == "libdefaults" and "=" in s and not s.startswith(("#", ";")):
            key, value = (x.strip() for x in s.split("=", 1))
            if key == "default_realm" and value:
                return value
    return ""


def parse_findmnt(text: str) -> list:
    """`findmnt -rn -o TARGET,SOURCE,FSTYPE`: [Mount] (sizes left to statvfs)."""
    out = []
    for line in text.splitlines():
        bits = line.split()
        if len(bits) < 3:
            continue
        target, source, fstype = (_unescape(b) for b in bits[:3])
        m = Mount(path=target, fstype=fstype, source=source)
        if fstype in NETWORK_FS:
            m.network = True
            m.server = network_server(source, fstype)
        elif fstype in OTHER_NETWORK_FS:
            m.network = True
        out.append(m)
    return out


def _unescape(text: str) -> str:
    """findmnt -r's \\xHH escapes (a space is \\x20)."""
    return re.sub(r"\\x([0-9a-fA-F]{2})", lambda m: chr(int(m.group(1), 16)), text)


def network_server(source: str, fstype: str) -> str:
    """The server of a network drive: nfs "srv:/x", cifs "//srv/share",
    sshfs "user@srv:x"."""
    if fstype in ("cifs", "smb3", "smbfs"):
        m = re.match(r"^//([^/]+)/", source)
        return m.group(1) if m else ""
    host = source.split(":", 1)[0] if ":" in source else ""
    host = host.rsplit("@", 1)[-1].strip("[]")
    return host if re.match(r"^[A-Za-z0-9][A-Za-z0-9.-]*$", host) else ""


def attached(mounts: list) -> list:
    """The storage attached here worth reading: local filesystems of BIG_GB
    or more, not the system's, not inside one already chosen."""
    chosen = []
    for m in sorted(mounts, key=lambda m: m.path):
        if m.network or m.fstype not in LOCAL_FS:
            continue
        if m.path in SYSTEM_PATHS or m.path.startswith(SYSTEM_PREFIXES):
            continue
        if m.size_gb is not None and m.size_gb < BIG_GB:
            continue
        if any(m.path.startswith(c.path.rstrip("/") + "/") for c in chosen):
            continue
        chosen.append(m)
    return chosen


def listens_on_25(texts: list) -> bool:
    """A mail server listening here: port 25 in /proc/net/tcp(6), LISTEN."""
    for text in texts:
        for line in text.splitlines()[1:]:
            bits = line.split()
            if len(bits) > 3 and bits[3] == "0A" and bits[1].endswith(":0019"):
                return True
    return False


def free_port(first: int = 8000, last: int = 8099) -> int | None:
    for port in range(first, last + 1):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            # As the server binds (uvicorn): a port whose last connections are
            # still closing (TIME_WAIT) is free; one something listens on isn't (1.85.0).
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    return None


def full_name(user: str, run: Run = run_cmd) -> str:
    out = run(["getent", "passwd", user], timeout=10)
    bits = out.out.strip().split(":") if out.rc == 0 else []
    return bits[4].split(",")[0].strip() if len(bits) > 4 else ""


def groups_with_people(user: str, run: Run = run_cmd) -> list:
    """[(group, [members])]: the groups ``user`` is in that list people, at
    GID 1000 or above, the largest first."""
    names = run(["id", "-Gn", user], timeout=10).out.split()
    found = []
    for g in names:
        parts = run(["getent", "group", g], timeout=10).out.strip().split(":")
        if len(parts) < 4:
            continue
        gid = _int(parts[2], -1)
        members = [m for m in parts[3].split(",") if m]
        if gid >= 1000 and members:
            found.append((g, members))
    return sorted(found, key=lambda x: (-len(x[1]), x[0]))


def look_here(run: Run = run_cmd, read: Callable[[str], str] = _file,
              port: Callable[[], int | None] = free_port) -> Here:
    import getpass
    user = getpass.getuser()
    h = Here(user=user, host=socket.gethostname(), fqdn=socket.getfqdn() or socket.gethostname())
    h.full_name = full_name(user, run)
    p = parse_probe(run(["sh", "-s"], input=PROBE, timeout=SSH_TIMEOUT).out)
    h.os, h.cores, h.memory_gb, h.gpus = (p.get("os", ""), _int(p.get("cores")),
                                          _gb(p.get("mem_kb")), _int(p.get("gpus")))
    h.pools = [(n, hh or "?") for n, _, hh in (x.partition(" ") for x in p["pool"])]
    h.interactive = list(p["interactive"])
    h.slurm = slurm_from(p)
    my_groups = run(["id", "-Gn", user], timeout=10).out.split()
    h.admin_group = any(g in ADMIN_GROUPS for g in my_groups)
    cron = run(["crontab", "-l"], timeout=10)
    if cron.rc == 0 or "no crontab" in cron.err.lower():
        h.cron = True
    elif "not allowed" in cron.err.lower():
        h.cron = False
    linger = run(["loginctl", "show-user", user, "-p", "Linger", "--value"], timeout=10)
    if linger.rc == 0 and linger.out.strip() in ("yes", "no"):
        h.linger = linger.out.strip() == "yes"
    h.port = port()
    mounts = parse_findmnt(run(["findmnt", "-rn", "-o", "TARGET,SOURCE,FSTYPE"], timeout=10).out)
    for m in mounts:
        if not m.network and m.fstype in LOCAL_FS:
            try:
                st = os.statvfs(m.path)        # local only: a dead network drive would hang
                m.size_gb = round(st.f_blocks * st.f_frsize / 1024 ** 3, 1)
            except OSError:
                pass
    h.mounts = attached(mounts) + [m for m in mounts if m.network]
    h.groups = groups_with_people(user, run)[:9]
    for _g, members in h.groups:
        for u in members:
            if u not in h.names and len(h.names) < 300:
                h.names[u] = full_name(u, run)
    if listens_on_25([read("/proc/net/tcp"), read("/proc/net/tcp6")]):
        h.mail = {"host": "localhost", "port": 25, "starttls": "off"}
        relay = run(["postconf", "-h", "relayhost"], timeout=10)
        if relay.rc == 0 and relay.out.strip():
            h.mail["relay"] = relay.out.strip().strip("[]").split("]")[0]
    for path in ("/etc/openldap/ldap.conf", "/etc/ldap/ldap.conf"):
        uri, base = parse_ldap_conf(read(path))
        if uri or base:
            h.ldap_uri, h.ldap_base = uri, base
            break
    h.krb5_realm = parse_krb5_realm(read("/etc/krb5.conf"))
    return h


# ── Machines this account reaches ────────────────────────────────────

_HOSTNAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._-]{0,252}$")
_IP = re.compile(r"^(\d{1,3}\.){3}\d{1,3}$|:")


def parse_ssh_config(text: str) -> list:
    """[(alias, user)] of an ssh config's Host lines: plain names only (no
    patterns), with the User given under them, if any."""
    out, current = [], []
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        bits = re.split(r"\s+|=", s, maxsplit=1)
        key = bits[0].lower()
        value = bits[1].strip() if len(bits) > 1 else ""
        if key == "host":
            current = [w for w in value.split() if not any(c in w for c in "*?!")
                       and _HOSTNAME.match(w)]
            out += [[w, ""] for w in current]
        elif key == "match":
            current = []
        elif key == "user" and current:
            for entry in out[-len(current):]:
                entry[1] = entry[1] or value
    return [tuple(e) for e in out]


def ssh_config_includes(text: str, home: Path) -> list:
    """The files an ssh config's Include lines name (one level)."""
    import glob
    files = []
    for line in text.splitlines():
        bits = line.strip().split(None, 1)
        if len(bits) == 2 and bits[0].lower() == "include":
            for pattern in bits[1].split():
                pattern = os.path.expanduser(pattern)
                if not os.path.isabs(pattern):
                    pattern = str(home / ".ssh" / pattern)
                files += sorted(glob.glob(pattern))[:20]
    return files


def parse_known_hosts(text: str) -> list:
    """The names in a known_hosts (hashed lines can't be read; addresses
    alone are left out): [(name, port)]."""
    out = []
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith(("#", "|", "@")):
            continue
        names = s.split()[0].split(",")
        for n in names:
            port = 22
            m = re.match(r"^\[([^\]]+)\]:(\d+)$", n)
            if m:
                n, port = m.group(1), int(m.group(2))
            if n and not _IP.search(n) and _HOSTNAME.match(n) and (n, port) not in out:
                out.append((n, port))
                break                          # one name per line: the others are its addresses
    return out


def candidates(here: Here, home: Path, read: Callable[[str], str] = _file) -> list:
    """[Machine] to try, not yet tried: the hosts of ~/.ssh/config, the
    servers of network drives, the names in known_hosts; never this machine,
    never a code host (find() tries the first MOST_MACHINES)."""
    me = {here.host.lower(), here.host.split(".")[0].lower(), here.fqdn.lower(), "localhost",
          "localhost.localdomain", "127.0.0.1", "::1"}
    found: dict = {}

    def add(name: str, source: str, user: str = ""):
        key = name.lower()
        short = key.split(".")[0]
        if key in me or short in me:
            return
        if any(key == n or key.endswith("." + n) for n in NOT_MACHINES):
            return
        if key in found:
            if source not in found[key].sources:
                found[key].sources.append(source)
            found[key].user = found[key].user or user
            return
        found[key] = Machine(name=name, sources=[source], user=user)

    config = read(str(home / ".ssh" / "config"))
    for text in [config] + [read(f) for f in ssh_config_includes(config, home)]:
        for alias, user in parse_ssh_config(text):
            add(alias, "ssh config", user)
    for m in here.mounts:
        if m.server:
            add(m.server, "network drive")
    for name, port in parse_known_hosts(read(str(home / ".ssh" / "known_hosts"))):
        if port == 22:
            add(name, "known hosts")
    return list(found.values())


def ssh_argv(m: Machine) -> list:
    argv = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
            "-o", "StrictHostKeyChecking=yes", "-o", "UpdateHostKeys=no",
            "-o", "PasswordAuthentication=no", "-o", "KbdInteractiveAuthentication=no",
            "-o", "ControlMaster=no", "-o", "ControlPath=none", "-o", "LogLevel=ERROR",
            # whatever ~/.ssh/config adds for a host: no forwarding, no command
            # of its own, no local command, no terminal
            "-o", "ClearAllForwardings=yes", "-o", "ForwardAgent=no", "-o", "ForwardX11=no",
            "-o", "RemoteCommand=none", "-o", "PermitLocalCommand=no", "-T"]
    if m.user:
        argv += ["-l", m.user]
    return argv + ["--", m.name, "sh -s"]


def probe_machine(m: Machine, run: Run = run_cmd) -> Machine:
    """Try ``m`` with a key, and if it lets us in, what kind of machine it is."""
    out = run(ssh_argv(m), input=PROBE, timeout=SSH_TIMEOUT)
    p = parse_probe(out.out) if out.rc == 0 else {}
    if out.rc != 0 or p.get("look") != "1":
        m.state = ssh_state(out) if out.rc != 0 else "not_unix"
        return m
    got = machine_from(m.name, p, m.sources)
    got.sources, got.user = m.sources, m.user
    return got


def merge_same(machines: list) -> list:
    """One entry per machine: names that reached the same host (its own
    name and kind) are kept as ``also`` of the first."""
    out, by_host = [], {}
    for m in machines:
        key = (m.host.split(".")[0].lower(), m.kind) if m.state == "signs_in" and m.host else None
        if key and key in by_host:
            first = by_host[key]
            first.also.append(m.name)
            first.sources += [s for s in m.sources if s not in first.sources]
            continue
        if key:
            by_host[key] = m
        out.append(m)
    return out


# ── People ───────────────────────────────────────────────────────────

def lab_name(full: str) -> str:
    """"Pat Smith" -> "Smith Lab" (the surname: the last word); nothing
    from a name of one word ("root", a service account's)."""
    words = [w for w in re.split(r"\s+", (full or "").strip())
             if re.match(r"^[^\W\d_][\w'.-]*$", w)]
    return f"{words[-1]} Lab" if len(words) >= 2 else ""


def _same(a: str, b: str) -> bool:
    norm = lambda s: " ".join(re.sub(r"[^\w\s]", " ", s or "").lower().split())  # noqa: E731
    return bool(norm(a)) and len(norm(a).split()) >= 2 and norm(a) == norm(b)


def matches(names_here: dict, machines: list) -> list:
    """People here who have another username on a cluster this account
    signs in to: the same full name (two words at least), another username
    there, which isn't anyone's username here. [(here, machine, there, name)]."""
    out = []
    for m in machines:
        if not (m.slurm and m.slurm.members):
            continue
        there = {}
        for people in m.slurm.members.values():
            there.update(people)
        for u, name in sorted(names_here.items()):
            if u in there:
                continue
            same = [t for t, n in there.items() if _same(name, n) and t not in names_here]
            if len(same) == 1:
                out.append((u, m.name, same[0], name))
    return out


# ── All of it ────────────────────────────────────────────────────────

def find(run: Run = run_cmd, home: Path | None = None, machines: bool = True,
         read: Callable[[str], str] = _file, port: Callable[[], int | None] = free_port,
         progress: Callable[[str], None] | None = None) -> Found:
    t0 = time.monotonic()
    home = home or Path.home()
    here = look_here(run, read, port)
    found = Found(here=here, lab_name=lab_name(here.full_name))
    if machines:
        todo = candidates(here, home, read)
        if here.slurm:                          # this is a cluster: its nodes are read through Slurm
            todo = [m for m in todo if "network drive" in m.sources or "ssh config" in m.sources]
        found.left_out = max(0, len(todo) - MOST_MACHINES)
        todo = todo[:MOST_MACHINES]
        if todo and progress:
            progress(f"trying {len(todo)} machine(s) this account knows, with its key only...")
        with ThreadPoolExecutor(max_workers=AT_ONCE) as pool:
            tried = list(pool.map(lambda m: probe_machine(m, run), todo))
        found.machines = merge_same(tried)
        found.matches = matches(here.names, found.machines)
    found.seconds = round(time.monotonic() - t0, 1)
    return found


def to_dict(found: Found) -> dict:
    return asdict(found)


def _counted_slurm(s: dict | None) -> dict | None:
    if not s:
        return s
    return {**s, "accounts": len({a for a, _p in s.get("accounts", [])}),
            "coordinates": len(s.get("coordinates", [])),
            "sizes": sorted(s.get("sizes", {}).values()),
            "members": sum(len(v) for v in s.get("members", {}).values())}


def counted(data: dict) -> dict:
    """to_dict's answer with numbers in place of people's, groups', Slurm
    accounts' names and the campus realm (for output that travels)."""
    here = dict(data["here"])
    here.update(user="", full_name="", names=len(here.get("names", {})),
                groups=[len(ms) for _g, ms in here.get("groups", [])],
                krb5_realm=bool(here.get("krb5_realm")), ldap_uri=bool(here.get("ldap_uri")),
                ldap_base=bool(here.get("ldap_base")), slurm=_counted_slurm(here.get("slurm")))
    machines = [{**m, "slurm": _counted_slurm(m.get("slurm"))} for m in data.get("machines", [])]
    return {**data, "here": here, "machines": machines, "lab_name": "",
            "matches": len(data.get("matches", []))}


# ── In words ─────────────────────────────────────────────────────────

KINDS = {"workstation": "a Linux workstation", "storage": "a storage server",
         "login": "a cluster's login node", "mac": "a Mac: not read yet",
         "other": "another kind of machine: not read yet"}
STORAGE = {"truenas": "TrueNAS (ZFS)", "zfs": "ZFS", "synology": "Synology", "qnap": "QNAP",
           "nfs": "a Linux file server (NFS)"}


def _n(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


def _size(gb: float) -> str:
    return f"{gb / 1024:.1f} TB" if gb >= 1024 else f"{gb:.0f} GB"


def describe(m: Machine, counts: bool = False, me: str = "") -> str:
    """One machine, in words (``me``: the account that signs in by default)."""
    if m.state != "signs_in":
        return {
            "needs_key": f"no key sign-in yet: ssh-copy-id {m.name}",
            "unknown_host": f"never signed in to from here: ssh {m.name} once",
            "host_changed": "its host key changed since: nothing sent to it (find out why first)",
            "no_answer": "didn't answer",
            "not_unix": ("signed in, but didn't answer (an account limited to one command, "
                         "or not Linux or Unix): not read"),
        }.get(m.state, m.state)
    bits = [KINDS.get(m.kind, m.kind)]
    if m.kind == "storage":
        bits[0] += f": {STORAGE.get(m.storage, m.storage)}"
        pools = [n for n, _h in m.pools if n not in BOOT_POOLS]
        if pools:
            bad = [n for n, h in m.pools if h not in ("ONLINE", "?") and n not in BOOT_POOLS]
            bits.append(_n(len(pools), "pool") + (f" ({_n(len(bad), 'not ONLINE', 'not ONLINE')})"
                                                  if bad else ""))
        elif m.storage == "nfs" and m.exports:
            bits.append(_n(len(m.exports), "export") if counts else
                        "serves " + ", ".join(m.exports[:4]) + (", ..." if len(m.exports) > 4 else ""))
        elif m.volumes and counts:                 # a volume's name can be a lab's
            bits.append(f"{_n(len(m.volumes), 'volume')}, {_size(sum(gb for _p, gb in m.volumes))}")
        elif m.volumes:
            bits.append(", ".join(f"{p} {_size(gb)}" for p, gb in m.volumes[:4]))
        if m.storage in ("synology", "qnap"):
            bits.append("its volumes' space is read; its disks' health not yet")
        if m.storage == "nfs":
            bits.append("the space of what it serves is read")
    if m.kind in ("workstation", "login", "storage") and m.cores:
        bits.append(f"{m.cores} cores, {m.memory_gb:.0f} GB" + (f", {_n(m.gpus, 'GPU')}" if m.gpus else ""))
    if m.kind == "login" and m.slurm:
        s = m.slurm
        bits.append(f'Slurm cluster "{s.cluster}"')
        if s.accounts:
            if counts:
                bits.append(f"your Slurm accounts: {len({a for a, _p in s.accounts})}")
            else:
                bits.append("your Slurm accounts: " + ", ".join(
                    a + (f" (partition {p})" if p else "") for a, p in s.accounts[:6]))
        if s.private:
            bits.append("PrivateData hides " + ", ".join(s.private))
    if m.also:
        bits.append("also " + ", ".join(m.also[:3]))
    return "; ".join(bits)


def report(found: Found, counts: bool = False) -> list:
    """What was found, in words: nothing of people (or groups, accounts and
    realms) by name when ``counts``."""
    h = found.here
    L = ["", "  What NØMAÐ found (it only looked: nothing was changed)", ""]
    L.append("  This machine")
    who = "" if counts else f", as {h.user}"
    L.append(f"    {h.host}" + (f" ({h.fqdn})" if "." in h.fqdn and h.fqdn != h.host else "")
             + (f", {h.os}" if h.os else "") + who)
    if h.cores:
        L.append(f"    {h.cores} cores, {h.memory_gb:.0f} GB" + (f", {_n(h.gpus, 'GPU')}" if h.gpus else ""))
    runs = []
    if h.cron is not None:
        runs.append("cron: " + ("allowed" if h.cron else "not allowed"))
    if h.linger is not None:
        runs.append("services kept running when you sign out: " + ("yes" if h.linger else "not yet"))
    if h.admin_group:
        runs.append("you may have sudo here")
    if runs:
        L.append("    " + "; ".join(runs))
    L.append(f"    the Console's port: {h.port} is free" if h.port else
             "    the Console's port: none free between 8000 and 8099")
    local = [m for m in h.mounts if not m.network]
    drives = [m for m in h.mounts if m.network]
    if local and counts:                           # folders' names can be people's or labs'
        L.append(f"    storage attached here: {_n(len(local), 'filesystem')}, "
                 f"{_size(sum(m.size_gb or 0 for m in local))}")
    elif local:
        L.append("    storage attached here: " + ", ".join(
            m.path + (f" ({_size(m.size_gb)})" if m.size_gb else "") for m in local[:6]))
    if drives and counts:
        servers = sorted({m.server for m in drives if m.server})
        L.append(f"    network drives: {len(drives)}" + (f", from {', '.join(servers[:8])}" if servers else ""))
    elif drives:
        L.append("    network drives: " + ", ".join(
            f"{m.path} ({m.fstype}" + (f" from {m.server})" if m.server else ")") for m in drives[:6])
            + (f", and {len(drives) - 6} more" if len(drives) > 6 else ""))
    pools = [n for n, _h in h.pools if n not in BOOT_POOLS]
    if pools:
        L.append(f"    ZFS here: {_n(len(pools), 'pool')}")
    if h.groups:
        if counts:
            L.append(f"    groups that list people: {len(h.groups)} (the largest: "
                     f"{_n(len(h.groups[0][1]), 'person', 'people')})")
        else:
            L.append("    groups that list people: " + ", ".join(
                f"{g} ({_n(len(ms), 'person', 'people')})" for g, ms in h.groups[:6]))
    if h.mail:
        L.append("    mail: a mail server runs here (port 25): alerts can go through it"
                 + (", and it passes mail on to another" if h.mail.get("relay") else ""))
    else:
        L.append("    mail: no mail server here: alerts show in the Console only, unless you name one")
    if h.krb5_realm:
        L.append("    campus sign-in: a Kerberos realm" + ("" if counts else f", {h.krb5_realm}")
                 + " (/etc/krb5.conf): the Console can check campus passwords")
    if h.ldap_uri:
        L.append("    campus directory: " + ("named" if counts else h.ldap_uri)
                 + " (ldap.conf)")
    if h.interactive:
        L.append("    interactive servers here: " + ", ".join(sorted(set(h.interactive))))
    if h.slurm:
        s = h.slurm
        L.append(f'    Slurm: cluster "{s.cluster or "?"}", {_n(len(s.partitions), "partition")}'
                 + (", accounting on" if s.accounting else ", no accounting")
                 + (f"; PrivateData hides {', '.join(s.private)}" if s.private else ""))
    else:
        L.append("    Slurm: none here")

    if found.machines:
        L += ["", "  Machines this account knows (~/.ssh/config, known_hosts, network drives),",
              "  tried with its key alone"]
        order = {"signs_in": 0, "needs_key": 1, "unknown_host": 2, "host_changed": 3,
                 "no_answer": 4, "not_unix": 5}
        for m in sorted(found.machines, key=lambda m: (order.get(m.state, 9), m.kind, m.name)):
            mark = "✓" if m.state == "signs_in" else ("·" if m.state in ("unknown_host", "no_answer") else "✗")
            L.append(f"    {mark} {m.name}: {describe(m, counts, h.user)}")
        if found.left_out:
            L.append(f"    ({found.left_out} more this account knows weren't tried: the first "
                     f"{MOST_MACHINES} were)")
    else:
        L += ["", "  Machines: none named in ~/.ssh/config, known_hosts or network drives"]

    if (found.lab_name and not counts) or found.matches:
        L += ["", "  People"]
        if found.lab_name and not counts:
            L.append(f"    a lab's name, from your full name: {found.lab_name}")
        if found.matches:
            if counts:
                L.append(f"    {_n(len(found.matches), 'person', 'people')} with another username on a "
                         "cluster (the same full name): offered for [usernames]")
            else:
                for u, where, there, _name in found.matches:
                    L.append(f"    {u} here is {there} on {where} (the same full name): offered for [usernames]")
    L += ["", "  `nomad init` starts from these; nothing is set until you say so.", ""]
    return L


def cluster_hints(here: Here | None) -> list:
    """For a cluster's setup: what was found here that nomad.toml (or the
    Console's own settings) may want, in words."""
    if not here:
        return []
    out = []
    s = here.slurm
    if s and any(w.lower() == "jobs" for w in s.private):
        out.append(f"Slurm hides other people's jobs here (PrivateData={','.join(s.private)}): "
                   f'on the hub, add "{s.cluster or "this cluster"}" to [console] private_queues, '
                   "so the Console keeps its running jobs unnamed too.")
    if s and not s.accounting:
        out.append("Slurm keeps no accounting here (AccountingStorageType): finished jobs "
                   "come only from what nomad sees while they run.")
    if here.krb5_realm:
        out.append(f"Campus passwords: Kerberos realm {here.krb5_realm} (/etc/krb5.conf). The "
                   "Console checks them with NOMAD_CONSOLE_AUTH_VERIFY=kerberos and "
                   f"NOMAD_CONSOLE_AUTH_KRB5_REALM={here.krb5_realm} in its environment.")
    if here.ldap_uri:
        out.append(f"Campus directory: {here.ldap_uri}"
                   + (f", {here.ldap_base}" if here.ldap_base else "")
                   + " (ldap.conf): [directory] in nomad.toml can ask it who a NetID is, "
                   "with a service account of its own.")
    if here.interactive:
        out.append("Interactive servers run here (" + ", ".join(sorted(set(here.interactive)))
                   + "): [interactive] reads their sessions.")
    return out


def wizard_defaults(found: Found | None) -> dict:
    """What the "my own lab" wizard offers first, from what was found."""
    if not found:
        return {}
    ok = [m for m in found.machines if m.state == "signs_in"]
    work = [m for m in ok if m.kind == "workstation"]
    store = [m for m in ok if m.kind == "storage"]
    login = [m for m in ok if m.kind == "login" and m.slurm and m.slurm.accounts]
    users = [m.user for m in work + store if m.user]
    d = {
        "lab_name": found.lab_name,
        "machines": [m.name for m in work],
        "ssh_user": max(set(users), key=users.count) if users else "",
        "nas": [m.name for m in store],
        "nas_kinds": {m.name: nas_kind(m) for m in store},
        "other": [m for m in found.machines if m not in ok or m.kind in ("mac", "other")],
        "port": found.here.port,
        "mail": dict(found.here.mail),
    }
    if len(login) >= 1:
        m = login[0]
        accounts = [(a, p) for a, p in m.slurm.accounts if a not in ("root", "default")] or m.slurm.accounts
        d["condo_host"] = f"{m.user}@{m.name}" if m.user else m.name
        mine = sorted({a for a, _p in accounts}, key=lambda a: (a not in m.slurm.coordinates, a))
        d["condo_account"] = mine[0] if len(mine) == 1 or (mine and mine[0] in m.slurm.coordinates) else ""
        parts = sorted({p for a, p in accounts if a == d["condo_account"] and p})
        d["condo_partition"] = parts[0] if len(parts) == 1 else ""
    return d


def nas_kind(m: Machine) -> tuple:
    """(type, paths) for [collectors.storage]: ZFS pools are read as such;
    another server by its volumes' space."""
    if m.storage in ("truenas", "zfs") or [n for n, _h in m.pools if n not in BOOT_POOLS]:
        return "zfs", []
    if m.storage == "nfs" and m.exports:
        return "nfs", m.exports[:6]
    paths = [p for p, _gb in m.volumes if p not in SYSTEM_PATHS and not p.startswith(SYSTEM_PREFIXES)]
    return (m.storage or "nas"), paths[:6]
