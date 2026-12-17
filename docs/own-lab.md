# Running NØMAÐ for your own lab

A lab's PI can run NØMAÐ for their own lab, with no help from the computing
center and no root anywhere. One of the lab's machines gathers the lab's
other machines and its storage every 5 minutes, keeps the readings, and
serves the Console for the lab. The PI sees the whole lab; each person in
it sees their own work.

This suits a lab with a few workstations, a storage server, and perhaps a
node of its own on a cluster (a condo), on its own university's cluster or
on another's.

## What you need

- **One of the lab's Linux machines that stays on.** It can be a machine
  people work on: a round of readings takes a few seconds every 5 minutes.
  If it is switched off at night, readings stop until it is back (NØMAÐ shows
  the gap). If a heavy job slows a round, the next one catches up.
- **An account on it.** Yours, or better, one made for NØMAÐ if you have
  sudo there, so that nobody working on the machine touches it. Its data
  folder holds the lab's usage and the keys to the other machines; anyone
  with sudo on this machine can read it, so keep sudo to people you trust.
- **ssh from it to the lab's other machines and storage server**, with a key
  (`ssh-copy-id USER@MACHINE` once for each). Nothing is installed on them.
- **Python 3.10 or later.**

## Install

As that account, on that machine:

```bash
python3 -m venv ~/nomad-env
~/nomad-env/bin/pip install "nomad-hpc[console]"
~/nomad-env/bin/nomad init
```

The wizard's first question is what you are setting up. Answer **2, My own
lab**. It looks around first (read only: [what it finds by
itself](setup-wizard.md#before-the-questions-what-it-finds-by-itself)),
so most questions come with an answer already, and Enter keeps it: the
lab's name from yours, the machines your key signs in to, the storage
servers among them, your account on a cluster, a mail server on this
machine, a free port. It then asks:

1. **The lab's name**, as people should see it ("Smith Lab"), and your
   username on the lab's machines.
2. **Who is in the lab:** a group on this machine that lists them, or their
   usernames typed in. Typed in, they are kept in nomad.toml
   (`[collectors.groups.lists]`) and can be changed there.
3. **The lab's other machines**, by the names this machine reaches them. It
   tries a key sign-in to each and says which still need `ssh-copy-id`.
4. **The lab's storage:** a storage server read over ssh (a ZFS one, TrueNAS
   or plain: its pools' health and space; a Synology or QNAP: its volumes'
   space), and storage attached to this machine (how full, and alerts when
   it fills).
5. **A condo node**, if the lab has one: the cluster's login node, the lab's
   Slurm account and the condo's partition. People in that account with the
   same full name as someone in the lab, under another username, are offered
   as one person (`[usernames]`, below).
6. **Alerts by email**, through a mail server this machine may send through
   (one running on it is found). Without one, alerts show in the Console
   only.
7. **The Console's port** (8000 unless it is taken).

Then it writes `~/.config/nomad/nomad.toml`, adds the collection to your
crontab (`nomad collect --once` every 5 minutes), starts the Console and
keeps it starting with the machine (`nomad console service`), and prints
an invitation link for you and for each person in the lab.

`nomad init --dry-run` shows the file and does nothing.

### Or in the browser

```bash
~/nomad-env/bin/nomad init --web
```

opens the setup in your browser, when you run it at the machine's own
desktop; over ssh, or with `--no-browser`, it prints the link to open
instead (it prints it either way). The same questions come one screen
each, starting from what was found, with a box to tick for each machine, a
**Try again** button after `ssh-copy-id`, the condo's check and a test
email at the press of a button, and the settings file shown before anything
is written. **Write it and start** writes it, adds the collection to your
crontab, starts the Console on the same address and makes the invitations:
the last screen has the button to set your own password, and each person's
link with their own ssh line.

The link works on this machine only (it answers to `localhost` alone), for
an hour, and only for whoever holds it: its key follows the `#`, which a
browser never sends to a server. From your own computer, open the ssh line it
prints first (`ssh -N -L PORT:localhost:PORT you@this-machine`), then the
link. `--web-port` picks the port, which the Console then keeps.

The browser opens through a small file only your account can read, which
leads to the link: the key is never on a command line, where others on the
machine could read it. Ubuntu's Firefox (a snap) reads that file from its
own folder; a browser in a Flatpak can't, and then the terminal's link is
the way in.

### Setting it up again

Run `nomad init --web` again to change the lab's setup. Its first screen
says what is there already and what happens to it:

- **The lab's settings** are replaced only when you press **Write it and
  start**, and the file before is kept beside the new one
  (`nomad.toml.bak-init-…`). The screens start from them: the lab's name,
  your email, and its machines and storage, as well as what nomad finds.
  The Console roles they gave others are given again; anything else added
  by hand (`[usernames]`, `[[hub.sites]]`) is named, to copy back from the
  file kept.
- **The readings so far** (the lab's database) are kept, and read on.
- **The Console** keeps its port. While it runs, the setup runs beside it
  (on the next free port) and the Console carries on; once written, it
  starts again with the new settings, on its own address, where the last
  screen leads. People who have a Console password sign in as before:
  invitations go only to those who don't.
- **The demo** (`~/nomad-demo`, from `nomad demo`) is apart: it is left as
  it is, and nothing from it reaches your lab.

Settings that set up more than a lab (a cluster's or a hub's, with
`[clusters]`, `[hub]` or Slurm's readings) stop the setup before it starts,
and nothing is changed: it says what they set up. `nomad init --web --force`
writes a lab's settings anyway, keeping that file beside them.

To see these screens before setting anything up, `nomad demo` (see
[Quick Start](quickstart.md#try-it-without-a-cluster)) offers them on its
sign-in page: **Set nomad up: try it on the demo's machines** walks through
them for the demo's lab, on its made-up machines, and writes nothing.

## Opening the Console

The Console listens on its own machine only. Each person opens it through
ssh from their own computer, with their own username on the lab's machine:

```bash
ssh -N -L 8000:localhost:8000 kim@labws1
```

and, while that runs, `http://localhost:8000` in the browser. With nomad on
their computer, `nomad console launch kim@labws1` does both.

You are the Console's administrator, so you see all of it: every page under
Admin is your lab's. The lab as its PI sees it (My lab: its people, how
their jobs went, its machines and storage) is **My PI view**, under your
name at the top right; the bar at the top brings you back. Everyone else
sees their own work.

## Invitations

Nobody types a password for anyone else. Each invitation link lets one
person set their own Console password, once, within a week; only the link's
hash is kept. The wizard makes yours (as the Console's administrator) and
one for each person in the lab. Send each to its person however you like.
Anyone holding a link can use it until then, so withdraw one that goes
astray (Settings > People).

Later, for someone new:

```bash
nomad console invite lee
```

or in the Console: Settings > People > Invite someone.

## The condo

On someone else's cluster, nobody installs anything for you: what NØMAÐ can
do there is what your own account may do. Find out first, from the lab's
machine:

```bash
nomad lab condo-check pat@login.cluster.example.edu --account smithlab --partition smith
```

It changes nothing, and it says counts, never anyone's name:

- whether a key signs in with nothing typed (no password, no second factor);
- the jobs you can see: yours, others', the lab's account's; whether the
  cluster hides other people's jobs;
- whether you are in the lab's Slurm account, and whether you coordinate it;
- the condo's nodes and their states;
- whether cron, or Slurm's own `scrontab`, may run on the login node.

When a key doesn't sign in alone, it offers to sign in once while you type,
or it says how to run it on the login node itself
(`nomad lab condo-check --here`). Then it says which way fits:

| What the cluster allows | How the condo's data reaches the lab |
|---|---|
| cron or scrontab, and a key signs in with nothing typed | NØMAÐ on the login node, as you; the lab's machine copies its readings (`nomad sync`), and the lab's Console shows the condo too |
| cron or scrontab, but a second factor is asked | NØMAÐ on the login node stands alone and emails you the monthly condo report ([Condo reports](condo-reports.md)) |
| neither | Slurm's own records, read now and then by hand (`nomad import sacct`), or ask the cluster's staff |

Where the cluster shows you everyone's jobs, the Console shows the lab's
people by name and anyone else only in totals.

A student with another username on that cluster than on the lab's machines
(`jd123` there, `jdoe` here) is one person once `[usernames]` says so, on the
lab's machine: `jdoe = { condo = "jd123" }`, where `condo` is the cluster's
name among the lab's sites ([One person, several usernames](config.md#one-person-several-usernames)).

## Your lab's words

The wizard writes the lab's name where people see it: the sign-in page,
"Ask Smith Lab" for help requests, and "the lab's administrators" where
the Console says who can fix something. All of these are settings in
nomad.toml, the same ones a computing center uses for its own names:
[Configuration: your institution's or lab's own names](config.md#your-institutions-or-labs-own-names).

## Changing the lab later

```bash
nomad lab show                       # the lab: machines, storage, who leads it
nomad lab add-machine smith-lab labws3
nomad lab add-nas smith-lab nas2
nomad lab assistant smith-lab kim    # kim sees the lab as you do
```

Each shows the change first; `--apply` writes it (with a backup).

## Copy the database now and then

The readings are in one file in NØMAÐ's data folder (`nomad db status` says
where: `~/.local/share/nomad/smith-lab.db`, say). If this machine dies, the
history goes with it. Copy it to the lab's storage now and then, with
SQLite's own copy, which is safe while NØMAÐ writes to it; once a week from
your crontab, for example:

```
0 3 * * 0 sqlite3 ~/.local/share/nomad/smith-lab.db ".backup /data/nomad-copy/smith-lab.db"
```
