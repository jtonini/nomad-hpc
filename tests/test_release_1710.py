# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""nomad 1.71.0: what nomad finds by itself (nomad init --look), and the
wizards starting from it. Every machine, person and answer here is made up."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner

from nomad.setup import look as LK

# ── Machines' answers to the probe ───────────────────────────────────

WORKSTATION = """look=1
kernel=Linux
host=labws2.chem.example.edu
os=Rocky Linux 9.4 (Blue Onyx)
cores=32
mem_kb=131072000
gpus=2
people=3
volume=/ 104857600
"""
SYNOLOGY = """look=1
kernel=Linux
host=nas1
nas=synology
cores=4
mem_kb=8000000
people=0
volume=/volume1 15032385536
volume=/volume2 30064771072
"""
TRUENAS = """look=1
kernel=Linux
host=nas2
os=Debian GNU/Linux 12 (bookworm)
nas=truenas
cores=8
mem_kb=65000000
pool=boot-pool ONLINE
pool=tank ONLINE
pool=backup DEGRADED
"""
ZFS_SERVER = """look=1
kernel=Linux
host=store3
cores=16
mem_kb=65000000
pool=data ONLINE
"""
LOGIN = """look=1
kernel=Linux
host=login1
cores=64
mem_kb=500000000
slurm_ClusterName=orion
slurm_PrivateData=jobs,usage
slurm_AccountingStorageType=accounting_storage/slurmdbd
partition=general 120 (null)
partition=smith 2 gpu:a100:4
assoc=smithlab|smith
assoc=general|
account_size=smithlab 4
account_size=general 900
coord_of=smithlab
member=smithlab|jd123|Jane Doe
member=smithlab|psmith|Pat Smith
member=smithlab|ks55|Kim Song
member=smithlab|xy9|Lee Park
"""
MAC = """look=1
kernel=Darwin
host=macmini
os=macOS 15.1
cores=10
"""


def test_each_kind_of_machine_is_told_apart():
    def kind(text):
        return LK.machine_from("m", LK.parse_probe(text))
    w = kind(WORKSTATION)
    assert (w.kind, w.cores, w.gpus, w.people, w.memory_gb) == ("workstation", 32, 2, 3, 125.0)
    s = kind(SYNOLOGY)
    assert (s.kind, s.storage) == ("storage", "synology")
    assert s.volumes == [("/volume1", 14336.0), ("/volume2", 28672.0)]
    t = kind(TRUENAS)
    assert (t.kind, t.storage) == ("storage", "truenas") and ("backup", "DEGRADED") in t.pools
    assert (kind(ZFS_SERVER).kind, kind(ZFS_SERVER).storage) == ("storage", "zfs")
    login = kind(LOGIN)
    assert login.kind == "login" and login.slurm.cluster == "orion"
    assert login.slurm.private == ["jobs", "usage"] and login.slurm.accounting
    assert [p.name for p in login.slurm.partitions] == ["general", "smith"]
    assert [p.gpu for p in login.slurm.partitions] == [False, True]
    assert login.slurm.accounts == [("smithlab", "smith"), ("general", "")]
    assert login.slurm.coordinates == ["smithlab"] and login.slurm.sizes["general"] == 900
    assert login.slurm.members["smithlab"]["jd123"] == "Jane Doe"
    assert kind(MAC).kind == "mac"
    assert kind("look=1\nkernel=FreeBSD\n").kind == "other"
    # a Linux machine with GPUs and a pool of its own is still a workstation
    assert kind(WORKSTATION + "pool=scratch ONLINE\n").kind == "workstation"


def test_why_ssh_did_not_get_in():
    S = LK.ssh_state
    assert S(LK.Out(255, err="pat@x: Permission denied (publickey).")) == "needs_key"
    assert S(LK.Out(255, err="Host key verification failed.")) == "unknown_host"
    assert S(LK.Out(255, err="@@@ WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED! @@@")) == "host_changed"
    assert S(LK.Out(255, err="ssh: connect to host x port 22: Connection refused")) == "no_answer"
    assert S(LK.Out(124)) == "no_answer"
    assert S(LK.Out(1, err="'sh' is not recognized")) == "not_unix"


def test_the_machines_this_account_knows(tmp_path):
    ssh = tmp_path / ".ssh"
    ssh.mkdir()
    (ssh / "config").write_text(
        "Host labws2 labws2-alias\n  HostName 10.0.0.2\n  User pat\n"
        "Host *.example.edu\n  User pat\n"
        "Host !bad nas1\n"
        "Match host foo\n  User nobody\n"
        "Host github.com\n  User git\n"
        "Include config.d/*\n")
    (ssh / "config.d").mkdir()
    (ssh / "config.d" / "more").write_text("Host login1\n  User psmith\n")
    (ssh / "known_hosts").write_text(
        "|1|hashed= ssh-ed25519 AAAA\n"
        "labws3,10.0.0.3 ssh-ed25519 AAAA\n"
        "10.0.0.9 ssh-ed25519 AAAA\n"
        "[labws4]:2222 ssh-ed25519 AAAA\n"
        "labws1 ssh-ed25519 AAAA\n"
        "gitlab.com ssh-ed25519 AAAA\n"
        "@cert-authority *.example.edu ssh-ed25519 AAAA\n")
    here = LK.Here(user="pat", host="labws1", fqdn="labws1.chem.example.edu",
                   mounts=[LK.Mount("/shared", "nfs4", "nas1:/export", "nas1", network=True),
                           LK.Mount("/proj", "cifs", "//fs2/proj", "fs2", network=True)])
    got = LK.candidates(here, tmp_path, read=LK._file)
    by = {m.name: m for m in got}
    assert list(by) == ["labws2", "labws2-alias", "nas1", "login1", "fs2", "labws3"]
    assert by["labws2"].user == "pat" and by["login1"].user == "psmith"
    assert by["nas1"].sources == ["ssh config", "network drive"]


def test_this_machines_storage_and_settings():
    mounts = LK.parse_findmnt(
        "/ /dev/sda1 xfs\n/data /dev/sdb1 xfs\n/data/sub /dev/sdc1 ext4\n/small /dev/sdd1 ext4\n"
        "/boot /dev/sda2 xfs\n/my\\x20disk /dev/sde1 ext4\n/shared nas1:/export/shared nfs4\n"
        "/win //fs2/share cifs\n/lus 10.1.1.1@tcp:/lfs lustre\n/sshfs pat@box:/x fuse.sshfs\n")
    sizes = {"/data": 7000.0, "/data/sub": 900.0, "/small": 5.0, "/my disk": 100.0}
    for m in mounts:
        m.size_gb = sizes.get(m.path)
    assert [m.path for m in LK.attached(mounts)] == ["/data", "/my disk"]
    servers = {m.path: m.server for m in mounts if m.network}
    assert servers == {"/shared": "nas1", "/win": "fs2", "/lus": "", "/sshfs": "box"}
    assert LK.parse_ldap_conf("# x\nBASE dc=example,dc=edu\nURI ldaps://ldap.example.edu ldaps://b\n") == \
        ("ldaps://ldap.example.edu", "dc=example,dc=edu")
    krb = "[libdefaults]\n  dns_lookup_realm = false\n  default_realm = EXAMPLE.EDU\n[realms]\n"
    assert LK.parse_krb5_realm(krb) == "EXAMPLE.EDU"
    tcp = ("  sl  local_address rem_address   st\n"
           "   0: 0100007F:0019 00000000:0000 0A 00000000\n")
    assert LK.listens_on_25([tcp, ""]) and not LK.listens_on_25([tcp.replace(" 0A ", " 01 ")])


def test_a_lab_name_and_the_same_people_elsewhere():
    assert LK.lab_name("Pat Smith") == "Smith Lab"
    assert LK.lab_name("root") == "" and LK.lab_name("") == ""
    login = LK.machine_from("login1", LK.parse_probe(LOGIN))
    here = {"jdoe": "Jane Doe", "psmith": "Pat Smith", "kim": "Kim", "lp": "Lee Park",
            "xy9": "Someone Else"}
    got = LK.matches(here, [login])
    # psmith is psmith there too; "Kim" is one word; xy9 is someone's username here
    assert got == [("jdoe", "login1", "jd123", "Jane Doe")]


def _fake_world(tmp_path, answers):
    """A run() for the commands look_here and probe_machine use."""
    (tmp_path / ".ssh").mkdir()
    (tmp_path / ".ssh" / "config").write_text("".join(f"Host {n}\n" for n in answers))

    def run(argv, input=None, timeout=15):
        if argv[0] == "ssh":
            name = argv[argv.index("--") + 1]
            got = answers[name]
            return got if isinstance(got, LK.Out) else LK.Out(0, got)
        if argv == ["sh", "-s"]:
            return LK.Out(0, "look=1\nkernel=Linux\ncores=8\nmem_kb=16000000\nos=Ubuntu 24.04\n")
        if argv[:2] == ["getent", "passwd"]:
            names = {"pat": "Pat Smith", "kim": "Kim Song", "jdoe": "Jane Doe"}
            u = argv[2]
            return LK.Out(0, f"{u}:x:1:1:{names.get(u, '')}:/home/{u}:/bin/bash\n")
        if argv[:2] == ["id", "-Gn"]:
            return LK.Out(0, "pat smithlab wheel\n")
        if argv[:2] == ["getent", "group"]:
            return LK.Out(0, {"smithlab": "smithlab:x:2001:pat,kim,jdoe\n", "pat": "pat:x:1001:\n",
                              "wheel": "wheel:x:10:pat\n"}.get(argv[2], ""))
        if argv == ["crontab", "-l"]:
            return LK.Out(1, err="no crontab for pat")
        if argv[0] == "loginctl":
            return LK.Out(0, "no\n")
        if argv[0] == "findmnt":
            return LK.Out(0, "/ /dev/sda1 xfs\n/shared nas1:/export nfs4\n")
        if argv[0] == "postconf":
            return LK.Out(0, "[relay.example.edu]:25\n")
        return LK.Out(127)

    files = {"/proc/net/tcp": "h\n   0: 0100007F:0019 00000000:0000 0A 0\n",
             "/etc/krb5.conf": "[libdefaults]\ndefault_realm = EXAMPLE.EDU\n",
             "/etc/openldap/ldap.conf": "URI ldaps://ldap.example.edu\nBASE dc=example,dc=edu\n"}

    def read(path):
        return files.get(path, "") if not path.startswith(str(tmp_path)) else LK._file(path)
    return run, read


def test_everything_found_and_said_without_names(tmp_path, monkeypatch):
    monkeypatch.setattr(LK.getpass if hasattr(LK, "getpass") else __import__("getpass"),
                        "getuser", lambda: "pat")
    run, read = _fake_world(tmp_path, {
        "labws2": WORKSTATION, "nas1": SYNOLOGY, "login1": LOGIN, "macmini": MAC,
        "labws3": LK.Out(255, err="Permission denied (publickey)."),
        "oldbox": LK.Out(255, err="Host key verification failed."),
        "labws2-again": WORKSTATION})
    f = LK.find(run=run, home=tmp_path, read=read, port=lambda: 8000)
    h = f.here
    assert (h.user, h.full_name, h.cores, h.admin_group, h.cron, h.linger, h.port) == \
        ("pat", "Pat Smith", 8, True, True, False, 8000)
    assert h.mail == {"host": "localhost", "port": 25, "starttls": "off", "relay": "relay.example.edu"}
    assert (h.krb5_realm, h.ldap_uri) == ("EXAMPLE.EDU", "ldaps://ldap.example.edu")
    assert h.groups == [("smithlab", ["pat", "kim", "jdoe"])]
    assert f.lab_name == "Smith Lab"
    states = {m.name: m.state for m in f.machines}
    assert states == {"labws2": "signs_in", "nas1": "signs_in", "login1": "signs_in",
                      "macmini": "signs_in", "labws3": "needs_key", "oldbox": "unknown_host"}
    assert next(m for m in f.machines if m.name == "labws2").also == ["labws2-again"]
    assert f.matches == [("jdoe", "login1", "jd123", "Jane Doe"), ("kim", "login1", "ks55", "Kim Song"),
                         ("pat", "login1", "psmith", "Pat Smith")]       # the PI too

    words = "\n".join(LK.report(f))
    for said in ("✓ labws2: a Linux workstation", "Synology", "its disks' health not yet",
                 'Slurm cluster "orion"', "smithlab (partition smith)", "a Mac: not read yet",
                 "ssh-copy-id labws3", "ssh oldbox once", "a mail server runs here",
                 "EXAMPLE.EDU", "smithlab (3 people)", "jdoe here is jd123 on login1",
                 "Smith Lab", "you may have sudo here", "network drives: /shared (nfs4 from nas1)"):
        assert said in words, said
    counted = "\n".join(LK.report(f, counts=True))
    for name in ("pat", "jdoe", "jd123", "smithlab", "Smith", "EXAMPLE.EDU", "ldaps://", "kim"):
        assert name not in counted, name
    assert "3 people with another username" in counted and "your Slurm accounts: 2" in counted
    assert "network drives: 1, from nas1" in counted and "/shared" not in counted
    assert "2 volumes, 42.0 TB" in counted and "/volume1" not in counted

    data = LK.counted(LK.to_dict(f))
    text = json.dumps(data)
    for name in ("jdoe", "jd123", "smithlab", "Pat Smith", "EXAMPLE.EDU", '"pat"'):
        assert name not in text, name
    assert data["matches"] == 3 and data["here"]["groups"] == [3]
    assert json.loads(json.dumps(LK.to_dict(f)))["here"]["user"] == "pat"     # it all goes to JSON


def test_what_the_lab_wizard_is_offered():
    machines = [LK.machine_from("labws2", LK.parse_probe(WORKSTATION)),
                LK.machine_from("nas1", LK.parse_probe(SYNOLOGY)),
                LK.machine_from("nas2", LK.parse_probe(TRUENAS)),
                LK.machine_from("login1", LK.parse_probe(LOGIN)),
                LK.Machine("labws3", state="needs_key")]
    machines[0].user = "pat"
    machines[3].user = "psmith"
    found = LK.Found(here=LK.Here(user="pat", port=8001, mail={"host": "localhost", "port": 25,
                                                                "starttls": "off"}),
                     machines=machines, lab_name="Smith Lab")
    d = LK.wizard_defaults(found)
    assert d["machines"] == ["labws2"] and d["nas"] == ["nas1", "nas2"] and d["ssh_user"] == "pat"
    assert d["nas_kinds"] == {"nas1": ("synology", ["/volume1", "/volume2"]), "nas2": ("zfs", [])}
    assert (d["condo_host"], d["condo_account"], d["condo_partition"]) == \
        ("psmith@login1", "smithlab", "smith")             # the one it coordinates
    assert d["port"] == 8001 and d["mail"]["host"] == "localhost"
    assert [m.name for m in d["other"]] == ["labws3"]
    assert LK.wizard_defaults(None) == {}


class _FoundLab:
    """A lab machine whose look around found its machines."""
    def __init__(self):
        login = LK.machine_from("login1", LK.parse_probe(LOGIN))
        login.user = "psmith"
        self._f = LK.Found(
            here=LK.Here(user="pat", host="labws1", port=8002, names={"pat": "Pat Smith",
                                                                     "jdoe": "Jane Doe"},
                         mail={"host": "localhost", "port": 25, "starttls": "off"}),
            machines=[LK.machine_from("labws2", LK.parse_probe(WORKSTATION)),
                      LK.machine_from("nas1", LK.parse_probe(SYNOLOGY)), login,
                      LK.Machine("labws3", state="needs_key")],
            lab_name="Smith Lab")
        self.asked_ssh = []

    def whoami(self): return "pat"
    def hostname(self): return "labws1"
    def groups_of(self, user): return [("smithlab", ["pat", "jdoe"])]
    def ssh_ok(self, user, host): self.asked_ssh.append(host); return False
    def mounts(self): return ["/data"]
    def has_gpu(self): return False
    def found(self, echo=None): return self._f


def test_the_lab_wizard_with_enter_everywhere(tmp_path):
    from nomad import pi_lab as P
    from nomad.config.edit import loads

    def prompt(text, default=None, type=None, show_default=True):
        if "email" in text:
            return "pat@example.edu"
        return type(default) if type and default is not None else default
    said = []
    look = _FoundLab()
    lab = P.ask(prompt, lambda t, default=None: default, said.append, look)
    assert (lab.name, lab.group, lab.people) == ("Smith Lab", "smithlab", ["jdoe"])
    assert lab.machines == ["labws2"] and lab.nas == ["nas1"] and look.asked_ssh == []
    assert lab.nas_kinds == {"nas1": ["synology", ["/volume1", "/volume2"]]}
    assert (lab.condo_host, lab.condo_account, lab.condo_partition) == ("psmith@login1", "smithlab", "smith")
    assert (lab.mail_host, lab.mail_port, lab.mail_starttls, lab.port) == ("localhost", 25, "off", 8002)
    assert lab.usernames == [("jdoe", "orion", "jd123"), ("pat", "orion", "psmith")]
    out = "\n".join(said)
    assert "✓ labws2: a Linux workstation" in out and "· labws3: no key sign-in yet" in out
    assert "jdoe here is jd123 there" in out and "a mail server runs on this machine" in out

    text, _ = P.config_text(lab, tmp_path, tmp_path / "nomad.toml", "labws1")
    data = loads(text)
    dev = data["collectors"]["storage"]["storage_devices"]
    assert dev == [{"hostname": "nas1", "type": "synology", "paths": ["/volume1", "/volume2"]}]
    assert data["mail"]["starttls"] == "off" and data["mail"]["host"] == "localhost"

    closing = []
    P.closing(lab, [], closing.append, "labws1", "pat")
    words = "\n".join(closing)
    assert "named orion in [[hub.sites]]" in words and 'jdoe = { orion = "jd123" }' in words


def test_a_synology_is_read_by_its_volumes(tmp_path, monkeypatch):
    import sqlite3

    from nomad.collectors import storage as st
    from nomad.collectors.workstation import OUTPUT_MARK
    mark = f"echo {OUTPUT_MARK}; "
    seen = []

    def fake_run(argv, shell=False, **k):
        cmd = argv if isinstance(argv, str) else argv[-1]
        cmd = cmd[len(mark):] if cmd.startswith(mark) else cmd
        seen.append(cmd)
        if cmd.startswith("df -kP '/volume1'"):
            return subprocess.CompletedProcess(argv, 0, f"{OUTPUT_MARK}\n/dev/md2 1000 250 750 25% /volume1", "")
        if cmd == "true":
            return subprocess.CompletedProcess(argv, 0, f"{OUTPUT_MARK}\n", "")
        return subprocess.CompletedProcess(argv, 1, "", "")
    monkeypatch.setattr(st.subprocess, "run", fake_run)
    db = tmp_path / "s.db"
    st.StorageCollector({"storage_devices": [
        {"hostname": "nas1", "type": "synology", "paths": ["/volume1"]}]}, db).run()
    conn = sqlite3.connect(db)
    row = conn.execute("SELECT storage_type, total_bytes, usage_pct FROM storage_state").fetchone()
    conn.close()
    assert row == ("synology", 1024000, 25.0) and not [c for c in seen if c.startswith("zpool")]


def test_the_cluster_wizard_starts_from_slurms_name(tmp_path, monkeypatch):
    from nomad.cli import cli
    monkeypatch.setenv("HOME", str(tmp_path))
    here = LK.Here(user="hpcadmin", host="hpc1", fqdn="hpc1.example.edu",
                   slurm=LK.Slurm(cluster="orion", private=["jobs"]), krb5_realm="EXAMPLE.EDU")
    monkeypatch.setattr(LK, "look_here", lambda *a, **k: here)
    r = CliRunner().invoke(cli, ["init", "--quick", "--dry-run"], input="n\n" * 10)
    assert r.exit_code == 0, r.output
    assert "Cluster:      orion" in r.output and "Also found here" in r.output
    hints = " ".join(LK.cluster_hints(here))
    assert '"orion" to [console] private_queues' in hints and "AUTH_KRB5_REALM=EXAMPLE.EDU" in hints
    assert "no accounting" in hints


def test_nomad_init_look(tmp_path, monkeypatch):
    from nomad.cli import cli
    f = LK.Found(here=LK.Here(user="pat", host="labws1", groups=[("smithlab", ["pat", "kim"])]),
                 machines=[LK.machine_from("labws2", LK.parse_probe(WORKSTATION))], lab_name="Smith Lab")
    asked = {}
    monkeypatch.setattr(LK, "find", lambda **kw: asked.update(kw) or f)
    r = CliRunner().invoke(cli, ["init", "--look", "--counts", "--no-machines"])
    assert r.exit_code == 0, r.output
    assert "✓ labws2: a Linux workstation" in r.output and "smithlab" not in r.output
    assert asked["machines"] is False
    r = CliRunner().invoke(cli, ["init", "--look", "--json"])
    assert json.loads(r.stdout)["here"]["groups"] == [["smithlab", ["pat", "kim"]]]
    assert not (tmp_path / ".config").exists()


@pytest.mark.skipif(not shutil.which("sh"), reason="no sh")
def test_the_probe_runs_in_plain_sh():
    sh = shutil.which("dash") or shutil.which("sh")
    assert subprocess.run([sh, "-n"], input=LK.PROBE, text=True).returncode == 0
    got = LK.parse_probe(subprocess.run([sh, "-s"], input=LK.PROBE, capture_output=True,
                                        text=True, timeout=60).stdout)
    assert got["look"] == "1" and got["kernel"] and LK._int(got.get("cores")) >= 1


def test_the_probe_only_reads():
    # No command in it writes, signs in elsewhere, or asks for a password.
    for word in ("rm ", "mv ", "> /", "tee ", "sudo", "ssh ", "chmod", "crontab -", "kill"):
        assert word not in LK.PROBE, word
    # sssd.conf and /etc/ldap.conf can hold a password: never opened
    src = Path(LK.__file__).read_text()
    assert '"/etc/sssd' not in src and '"/etc/ldap.conf"' not in src
    argv = LK.ssh_argv(LK.Machine("labws2", user="pat"))
    for opt in ("BatchMode=yes", "StrictHostKeyChecking=yes", "UpdateHostKeys=no",
                "PasswordAuthentication=no", "ControlPath=none", "ClearAllForwardings=yes",
                "RemoteCommand=none", "ForwardAgent=no"):
        assert opt in argv
    assert argv[-3:] == ["--", "labws2", "sh -s"] and argv[argv.index("-l") + 1] == "pat"
