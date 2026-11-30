# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""What a lab's PI sees on the cluster where the lab has a condo node (1.68.0).

    nomad lab condo-check pat@login.cluster.example.edu --account smithlab --partition smith
    nomad lab condo-check --here --account smithlab      on the cluster's login node itself

For a lab that runs NØMAÐ itself (`nomad init`, my own lab), on someone
else's cluster where nobody installs anything for it. Read only: it changes
nothing there, and says only counts, never anyone's name:

- signing in from here: does a key work with nothing typed (no password, no
  second factor)? Only then can the lab's machine copy the condo's data;
- Slurm: the jobs this account sees (its own, others'), now and in the last
  week, and what PrivateData hides;
- the lab's Slurm account: is the PI in it, do they coordinate it, how many of
  its people have jobs;
- the condo's partition: its nodes and their states;
- a regular job on the login node: is cron allowed, or Slurm's scrontab;
- Python, and whether nomad is there already.

Then, in words, which way the condo's data can reach the lab fits.
"""
from __future__ import annotations

import re
import shlex
import subprocess
import sys
from dataclasses import dataclass, field

import click

# The account and partition reach a shell: names only.
_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._-]{0,63}$")
_HOST = re.compile(r"^([A-Za-z0-9_][A-Za-z0-9._-]{0,63}@)?[A-Za-z0-9][A-Za-z0-9.-]{0,252}$")
SSH_TIMEOUT = 10
RUN_TIMEOUT = 600

# Run on the login node with bash. Read only, and it prints counts: names are
# counted there and never leave the cluster.
PROBE = r'''
ACC="${NOMAD_ACC:-}"; PART="${NOMAD_PART:-}"
me=$(id -un)
say() { printf '%s=%s\n' "$1" "$2"; }
count() { grep -c . ; }
people() { grep . | sort -u | wc -l | tr -d ' '; }
say host "$(hostname -s 2>/dev/null || hostname)"
if command -v squeue >/dev/null 2>&1; then
  say slurm yes
  q=$(timeout 60 squeue -h -o '%u' 2>/dev/null); say squeue_ok $([ $? -eq 0 ] && echo yes || echo no)
  say jobs_mine "$(printf '%s\n' "$q" | grep -cxF -- "$me")"
  say jobs_others "$(printf '%s\n' "$q" | grep -vxF -- "$me" | count)"
  say people_others "$(printf '%s\n' "$q" | grep -vxF -- "$me" | people)"
  h=$(timeout 120 sacct -a -X -n -P -S now-7days -o user 2>/dev/null); say sacct_ok $([ $? -eq 0 ] && echo yes || echo no)
  say past_mine "$(printf '%s\n' "$h" | grep -cxF -- "$me")"
  say past_people_others "$(printf '%s\n' "$h" | grep -vxF -- "$me" | people)"
  say private "$(timeout 30 scontrol show config 2>/dev/null | awk -F= '/^PrivateData/{gsub(/[ \t]/,"",$2); print $2}')"
  accts=$(timeout 30 sacctmgr -n -P show assoc user="$me" format=account 2>/dev/null | grep . | sort -u)
  say my_accounts "$(printf '%s\n' "$accts" | count)"
  if [ -n "$ACC" ]; then
    say in_acc "$(printf '%s\n' "$accts" | grep -cxF -- "$ACC")"
    say coordinator "$(timeout 30 sacctmgr -n -P show account "$ACC" withcoord format=coordinators 2>/dev/null | tr ',' '\n' | grep -cxF -- "$me")"
    a=$(timeout 60 squeue -h -A "$ACC" -o '%u' 2>/dev/null)
    say acc_jobs "$(printf '%s\n' "$a" | count)"
    say acc_people "$(printf '%s\n' "$a" | people)"
    ha=$(timeout 120 sacct -a -X -n -P -S now-30days -A "$ACC" -o user 2>/dev/null)
    say acc_past_jobs "$(printf '%s\n' "$ha" | count)"
    say acc_past_people "$(printf '%s\n' "$ha" | people)"
  fi
  if [ -n "$PART" ]; then
    n=$(timeout 30 sinfo -h -N -p "$PART" -o '%t' 2>/dev/null)
    say part_nodes "$(printf '%s\n' "$n" | count)"
    say part_states "$(printf '%s\n' "$n" | grep . | sort | uniq -c | awk '{printf "%s:%s ", $2, $1}')"
  fi
else
  say slurm no
fi
c=$(crontab -l 2>&1); rc=$?
case "$c" in
  *"not allowed"*|*"not permitted"*|*"denied"*) say cron no ;;
  *) if [ $rc -eq 0 ] || printf '%s' "$c" | grep -qi "no crontab"; then say cron yes; else say cron unknown; fi ;;
esac
if command -v scrontab >/dev/null 2>&1; then
  s=$(timeout 30 scrontab -l 2>&1); rc=$?
  case "$s" in
    *disabled*|*"not enabled"*|*"not allowed"*|*"not permitted"*) say scrontab no ;;
    *) if [ $rc -eq 0 ] || printf '%s' "$s" | grep -qi "no crontab"; then say scrontab yes; else say scrontab unknown; fi ;;
  esac
else
  say scrontab absent
fi
say python "$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null)"
if command -v nomad >/dev/null 2>&1; then say nomad yes; else say nomad no; fi
say done yes
'''


class CheckError(Exception):
    pass


@dataclass
class Result:
    where: str                      # "here", or the host as given
    key_login: bool | None          # None: not asked (--here)
    got: dict = field(default_factory=dict)
    account: str | None = None
    partition: str | None = None

    def n(self, key: str) -> int:
        try:
            return int(str(self.got.get(key, "")).strip() or 0)
        except ValueError:
            return 0

    def yes(self, key: str) -> bool:
        return self.got.get(key) == "yes"


def parse(text: str) -> dict:
    out = {}
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if sep and re.fullmatch(r"[a-z_]+", key):
            out[key] = value.strip()
    return out


def _env(account, partition) -> str:
    parts = []
    if account:
        parts.append(f"NOMAD_ACC={shlex.quote(account)}")
    if partition:
        parts.append(f"NOMAD_PART={shlex.quote(partition)}")
    return " ".join(parts)


def check_names(host, account, partition):
    if host is not None and not _HOST.match(host):
        raise CheckError(f"{host!r}: the login node as ssh reaches it (HOST or USER@HOST)")
    for what, value in (("account", account), ("partition", partition)):
        if value is not None and not _NAME.match(value):
            raise CheckError(f"{value!r}: not a Slurm {what} name")


def key_login(host: str, run=subprocess.run) -> bool:
    """Does a key sign in with nothing typed: no password, no second factor?"""
    try:
        r = run(["ssh", "-o", "BatchMode=yes", "-o", f"ConnectTimeout={SSH_TIMEOUT}",
                 "-o", "StrictHostKeyChecking=accept-new", host, "true"],
                capture_output=True, text=True, timeout=SSH_TIMEOUT + 20)
        return r.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def probe(host: str | None, account, partition, batch: bool = True, run=subprocess.run) -> dict:
    """The probe's answers, run on the login node (host) or here (None)."""
    env = _env(account, partition)
    if host is None:
        cmd = ["bash", "-c", f"{env} bash -s" if env else "bash -s"]
    else:
        opts = ["-o", f"ConnectTimeout={SSH_TIMEOUT}", "-o", "StrictHostKeyChecking=accept-new"]
        if batch:
            opts = ["-o", "BatchMode=yes"] + opts
        cmd = ["ssh", *opts, host, f"{env} bash -s" if env else "bash -s"]
    try:
        r = run(cmd, input=PROBE, capture_output=True, text=True, timeout=RUN_TIMEOUT)
    except subprocess.TimeoutExpired:
        raise CheckError("the check took more than 10 minutes there; nothing was changed") from None
    except OSError as e:
        raise CheckError(f"couldn't run the check ({e})") from None
    got = parse(r.stdout or "")
    if got.get("done") != "yes":
        raise CheckError("the check didn't finish there" + (f" (ssh said: {r.stderr.strip()[-200:]})"
                                                             if host and r.stderr.strip() else ""))
    return got


def run_check(host, account=None, partition=None, here=False, ask=None, run=subprocess.run) -> Result:
    """The check, from this machine over ssh (host) or on the login node
    (here). ``ask(question) -> bool``: when a key doesn't sign in alone,
    whether to sign in once, typing (None: don't)."""
    check_names(host, account, partition)
    if here:
        return Result("here", None, probe(None, account, partition, run=run), account, partition)
    if not host:
        raise CheckError("give the cluster's login node (USER@HOST), or run it there with --here")
    ok = key_login(host, run=run)
    if ok:
        return Result(host, True, probe(host, account, partition, batch=True, run=run), account, partition)
    if ask is not None and ask("A key doesn't sign in there with nothing typed. Sign in once now, "
                               "typing your password (and second factor), to finish the check?"):
        return Result(host, False, probe(host, account, partition, batch=False, run=run), account, partition)
    return Result(host, False, {}, account, partition)


def _yes_no(flag: str) -> str:
    return {"yes": "allowed", "no": "not allowed", "absent": "not on this cluster"}.get(flag, "can't tell")


def report(r: Result) -> list[str]:
    """What the check found, in lines of plain words."""
    g = r.got
    out = []
    where = g.get("host") or r.where
    out.append(f"The condo's cluster, {where}, as your account sees it (read only: nothing changed there).")
    out.append("")
    if r.key_login is not None:
        out.append("Signing in from here:  " + ("a key works, with nothing typed"
                                                 if r.key_login else
                                                 "a key alone doesn't (a password or a second factor is "
                                                 "asked, or no key is set up)"))
    if not g:
        return out
    if not r.yes("slurm"):
        out.append("Slurm:                 not found on this machine (is it the cluster's login node?)")
    else:
        others = r.n("jobs_others")
        out.append(f"Jobs now:              yours {r.n('jobs_mine')}; others' {others}"
                   + (f" (of {r.n('people_others')} people)" if others else ""))
        if others or r.n("past_people_others"):
            out.append("                       Slurm shows you everyone's jobs here.")
        else:
            out.append("                       Only yours show: the cluster hides other people's jobs.")
        if g.get("private"):
            out.append(f"Slurm hides:           {g['private']} (PrivateData)")
        out.append(f"Last 7 days (sacct):   yours {r.n('past_mine')}; "
                   + (f"{r.n('past_people_others')} other people's" if r.yes("sacct_ok")
                      else "sacct didn't answer"))
        if r.account:
            if r.n("in_acc"):
                acct = "you are in it" + ("; you coordinate it" if r.n("coordinator") else
                                          "; you don't coordinate it")
            else:
                acct = "you are not in it"
            out.append(f"The lab's account:     {r.account}: {acct}")
            out.append(f"                       now {r.n('acc_jobs')} jobs of {r.n('acc_people')} people; "
                       f"last 30 days {r.n('acc_past_jobs')} jobs of {r.n('acc_past_people')} people")
        if r.partition:
            states = g.get("part_states", "").strip().replace(":", " ").split()
            pairs = ", ".join(f"{states[i]} {states[i + 1]}" for i in range(0, len(states) - 1, 2))
            out.append(f"The condo's partition: {r.partition}: {r.n('part_nodes')} nodes"
                       + (f" ({pairs})" if pairs else " (none found by that name)"))
    out.append(f"A regular job here:    cron {_yes_no(g.get('cron'))}; "
               f"Slurm's scrontab {_yes_no(g.get('scrontab'))}")
    out.append(f"Python:                {g.get('python') or 'not found'}"
               + ("; nomad is installed" if r.yes("nomad") else ""))
    return out


def advice(r: Result) -> list[str]:
    """Which way the condo's data can reach the lab, in words."""
    g = r.got
    if not g:
        return ["Run the check on the login node itself, after signing in there as usual:",
                "  pip install --user nomad-hpc",
                "  nomad lab condo-check --here"
                + (f" --account {r.account}" if r.account else "")
                + (f" --partition {r.partition}" if r.partition else "")]
    out = []
    if not r.yes("slurm"):
        return ["Run it on the cluster's login node: Slurm wasn't found here."]
    lab_seen = r.n("acc_people") or r.n("acc_past_people") or r.n("jobs_others") or r.n("past_people_others")
    if r.account and not lab_seen and not r.n("coordinator"):
        out.append("Only your own jobs show. To see the lab's, ask the cluster's staff to make you "
                   f"coordinator of {r.account} (sacctmgr), or to show the account's jobs to you.")
    regular = g.get("cron") == "yes" or g.get("scrontab") == "yes"
    if regular:
        how = "cron" if g.get("cron") == "yes" else "Slurm's scrontab"
        out.append(f"NØMAÐ can run on the login node as you, every 5 minutes from {how}, and keep the "
                   "condo's readings there.")
        if r.key_login:
            out.append("The lab's machine can then copy them over ssh (nomad sync), so the lab's Console "
                       "shows the condo too.")
        else:
            out.append("A key doesn't sign in from the lab with nothing typed, so the lab's machine can't "
                       "copy them. The condo site stands alone and emails you the monthly condo report "
                       "(nomad usage-report condos).")
    else:
        out.append("Neither cron nor scrontab may run here, so nothing can read the condo regularly. "
                   "Slurm keeps the jobs' records: run `nomad import sacct` there now and then, or ask "
                   "the cluster's staff.")
    if r.n("jobs_others") or r.n("past_people_others"):
        out.append("Slurm shows everyone's jobs to you here: the Console shows the lab's people by name "
                   "and anyone else only in totals.")
    return out


@click.command("condo-check")
@click.argument("host", required=False)
@click.option("--here", is_flag=True, help="Run it on this machine: the cluster's login node.")
@click.option("--account", help="The lab's Slurm account on that cluster.")
@click.option("--partition", help="The condo's partition (its nodes).")
def condo_check_command(host, here, account, partition):
    """What your account sees on the cluster where your lab has a condo node.

    \b
    nomad lab condo-check USER@LOGIN-NODE --account LAB --partition CONDO
    nomad lab condo-check --here --account LAB      on the login node itself

    Read only, and it says counts, never names: whether a key signs in with
    nothing typed (from this machine), the jobs you can see (yours, others',
    the lab's account), whether you coordinate the lab's account, the condo's
    nodes, whether cron or Slurm's scrontab may run there. Then which way the
    condo's data can reach the lab's machine.
    """
    ask = None
    if sys.stdin.isatty():
        def ask(question):
            return click.confirm(question, default=False)
    try:
        result = run_check(host, account, partition, here=here, ask=ask)
    except CheckError as e:
        raise click.ClickException(str(e))
    click.echo()
    for line in report(result):
        click.echo("  " + line if line else "")
    click.echo()
    click.echo(click.style("  What fits:", bold=True))
    for line in advice(result):
        click.echo("  " + line)
    click.echo()
