# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""The setup's walk-through in the demo (1.74.0): `nomad init --web`'s
pages, in the demo's Console, on the demo's made-up machines. Nothing is
written, started or sent.

The demo's sign-in page offers it beside its people ("Set nomad up"): the
same pages, the same checks of the answers and the same nomad.toml
(nomad.setup.web, nomad.pi_lab) as a real setup, for the Grace Lab as its PI
would set it up from one of its workstations. What nomad "finds" is made up
here, and stands for what nomad.setup.look reads on a real machine:

    chem-ws03     this machine: grace's, in the lab's group with alice,
                  charlie and eve; a mail server it may send through
    chem-ws04     a workstation that signs in with grace's key (2 GPUs)
    grace-gpu01   a GPU machine her key doesn't open yet: "Try again" after
                  the line to fix it, and it signs in
    nas-02        the lab's storage server (TrueNAS)
    login.partner.example
                  another school's cluster, where the lab has a condo (the
                  account grace_lab, the partition grace-condo) and where
                  alice is as2918
    grace-mbp     a Mac: listed, not read
    old-ws1       switched off: no answer

Its Console adds it only on a demo (NOMAD_CONSOLE_DEMO), and the page sends
the walk-through's key, which only the demo's sign-in page gives.
"""
from __future__ import annotations

import time
from pathlib import Path

from nomad.setup import look as LK
from nomad.setup import web as W

ME, HERE = "grace", "chem-ws03"
FQDN = "chem-ws03.demo.example"
HOME = Path("/home/grace")
PORT = 8800
CONDO = "login.partner.example"
_session: W.Session | None = None


def found() -> LK.Found:
    """What nomad would find on the Grace Lab's workstation (made up)."""
    lab = ("grace$", ["grace", "alice", "charlie", "eve"])
    names = {"grace": "Grace Ames", "alice": "Alice Moreau", "charlie": "Charlie Okafor",
             "eve": "Eve Lindqvist"}
    here = LK.Here(user=ME, full_name=names[ME], host=HERE, fqdn=FQDN, os="Rocky Linux 9.6", cores=32,
                   memory_gb=128, gpus=1, admin_group=False, cron=True, linger=False, port=PORT,
                   mounts=[LK.Mount("/home", "nfs4", "nas-01:/export/home", "nas-01", 2000, True),
                           LK.Mount("/labdata", "nfs4", "nas-02:/mnt/tank/lab", "nas-02", 40000, True),
                           LK.Mount("/scratch", "xfs", "/dev/nvme1n1", "", 1800, False)],
                   groups=[lab], names=names,
                   mail={"host": "localhost", "port": 25, "starttls": "off", "relay": "smtp.demo.example"})
    condo = LK.Slurm(cluster="partner-hpc",
                     partitions=[LK.Partition("standard", 40), LK.Partition("gpu", 8, True),
                                 LK.Partition("grace-condo", 2)],
                     private=["jobs", "usage"], accounting=True,
                     accounts=[("grace_lab", "grace-condo")],
                     coordinates=["grace_lab"], sizes={"grace_lab": 3},
                     members={"grace_lab": {"grace": "Grace Ames", "as2918": "Alice Moreau",
                                            "charlie": "Charlie Okafor"}})
    machines = [
        LK.Machine("chem-ws04", ["ssh config", "known hosts"], state="signs_in", kind="workstation",
                   host="chem-ws04", os="Rocky Linux 9.6", cores=16, memory_gb=64, gpus=2, people=1),
        _needs_key(),
        LK.Machine("nas-02", ["network drive", "known hosts"], state="signs_in", kind="storage",
                   host="nas-02", os="TrueNAS SCALE 25.04", cores=8, memory_gb=64, storage="truenas",
                   pools=[("boot-pool", "ONLINE"), ("tank", "ONLINE")], volumes=[("/mnt/tank", 40000)]),
        LK.Machine(CONDO, ["ssh config"], user=ME, state="signs_in", kind="login", host="login01",
                   os="Rocky Linux 9.4", cores=64, memory_gb=256, people=23, slurm=condo),
        LK.Machine("grace-mbp", ["known hosts"], state="signs_in", kind="mac", host="grace-mbp",
                   os="macOS 15"),
        LK.Machine("old-ws1", ["known hosts"], state="no_answer"),
    ]
    out = LK.Found(here=here, machines=machines, lab_name="Grace Lab", seconds=6.4)
    out.matches = LK.matches(names, machines)
    return out


def _needs_key() -> LK.Machine:
    return LK.Machine("grace-gpu01", ["ssh config"], state="needs_key")


def find(progress=None, **_kw) -> LK.Found:
    """The look, with its progress lines, at about a real one's pace."""
    for line in ("This machine: chem-ws03, Rocky Linux 9.6, 32 cores, 1 GPU",
                 "Groups with people: grace$ (4)",
                 "Storage here: /home and /labdata from nas-01 and nas-02, /scratch",
                 "A mail server it may send through: localhost (relaying to smtp.demo.example)",
                 "Machines to try: 6 (from ~/.ssh/config, known_hosts and the network drives)",
                 "chem-ws04: signs in", "grace-gpu01: the key isn't let in", "nas-02: signs in",
                 f"{CONDO}: signs in", "grace-mbp: a Mac", "old-ws1: no answer"):
        if progress:
            progress(line)
        time.sleep(0.25)
    return found()


def probe(m: LK.Machine) -> LK.Machine:
    """Try again: grace-gpu01 signs in now (the key was let in); anything
    else typed isn't one of the demo's machines."""
    if m.name == "grace-gpu01":
        return LK.Machine("grace-gpu01", m.sources, user=m.user, state="signs_in", kind="workstation",
                          host="grace-gpu01", os="Ubuntu 24.04", cores=24, memory_gb=192, gpus=4, people=0)
    return LK.Machine(m.name, m.sources, user=m.user, state="no_answer")


def condo(host, account=None, partition=None, here=False, ask=None):
    """The condo check, as it would answer on the partner school's login node."""
    from nomad.condo import access_check as C
    C.check_names(host, account, partition)
    if not host:
        raise C.CheckError("give the cluster's login node (USER@HOST)")
    if host.split("@")[-1] != CONDO:
        raise C.CheckError(f"{host.split('@')[-1]} isn't one of the demo's machines: try {ME}@{CONDO}")
    known = account == "grace_lab"
    got = {"done": "yes", "host": "login01", "slurm": "yes", "jobs_mine": "2", "jobs_others": "0",
           "people_others": "0", "private": "jobs,usage", "past_mine": "31", "sacct_ok": "yes",
           "past_people_others": "0", "in_acc": "1" if known else "0", "coordinator": "1" if known else "0",
           "acc_jobs": "5" if known else "0", "acc_people": "2" if known else "0",
           "acc_past_jobs": "212" if known else "0", "acc_past_people": "3" if known else "0",
           "part_nodes": "2" if partition == "grace-condo" else "0",
           "part_states": "mixed:1:idle:1" if partition == "grace-condo" else "",
           "cron": "yes", "scrontab": "absent", "python": "3.11.7", "nomad": "no"}
    return C.Result(host, True, got, account, partition)


def pretend_write(lab, s: W.Session, here: str, me: str, run=None) -> dict:
    """What a real setup would write and do, written and done nowhere."""
    from nomad import pi_lab as P
    text, said = P.config_text(lab, s.data_dir, s.config_file, here)
    return {"demo": True, "config_file": str(s.config_file), "backup": "", "text": text, "said": said,
            "cron": {"ok": True, "said": "readings every 5 minutes, from the crontab",
                     "line": P.collect_line("nomad")},
            "links": [], "people": [lab.pi] + list(lab.people), "problems": [],
            "tunnel": P.tunnel_line(lab.pi, FQDN, lab.port), "port": lab.port,
            "condo_check": W.condo_line(lab),
            "usernames": [f'{h} = {{ {w} = "{t}" }}' for h, w, t in lab.usernames]}


class _Session(W.Session):
    """A walk-through: never ends, writes nothing (web.add_routes)."""

    def expired(self) -> bool:
        return False


def session() -> W.Session:
    global _session
    if _session is None:
        s = _Session(HOME / ".config" / "nomad" / "nomad.toml", HOME / ".local" / "share" / "nomad", PORT,
                     home=None)
        s.now = lambda: s.started                  # an hour left, always
        s.demo = True
        _session = s
    return _session


def link() -> str:
    """The walk-through's address, with its key (for the demo's sign-in page)."""
    return f"/setup#{session().key}"


def add_to(app) -> None:
    """The walk-through's /api/setup/* on the demo's Console."""
    from fastapi import Depends, Header, HTTPException
    s = session()

    def key(x_nomad_setup: str = Header(default="", alias=W.HEADER)):
        if W.refused(s, x_nomad_setup):
            raise HTTPException(status_code=403, detail="Open the walk-through from the demo's sign-in page.")

    W.add_routes(app, s, ME, HERE, FQDN, find=find, probe=probe, condo=condo, writer=pretend_write,
                 send=lambda *a, **k: None, dependencies=[Depends(key)])
