# Quick Start

## Try it without a cluster

```bash
pip install "nomad-hpc[console]"
nomad demo
```

makes a demo in `~/nomad-demo` and starts the Console on it, on this machine
only (`http://127.0.0.1:8800`, or the first free port after it; it says
which). Its sign-in page offers each of the demo's people, one click and no
password:

| Who | Is | Sees |
|---|---|---|
| bob | a student in CS 101 | his own jobs, some running now, and his storage |
| eve | the Grace Lab's research assistant | its members one by one, as its PI does, but not Grace's own work |
| grace | the PI of the Grace Lab (`grace$`) | her lab: its members and their work, its own workstations and storage server, this term's lab check, its term report, what needs her attention (a job of charlie's that will never start, jobs out of memory), and Jack's ask for an account, waiting for her to approve it |
| henry | the instructor of CS 101 | his class, and his own jobs |
| ivy | a new student, with no account yet | My accounts: she asks for one, naming the Grace Lab; sign in as grace to approve it |
| olive | an operator | everything; changes no settings |
| adam | an admin | everything, settings included; on Admin, Labs and groups: Make it (or Make them) for Leo's and Mia's accounts, and Take out for Kim and Omar, who left the Grace Lab (the demo says what would run, and runs nothing) |

Beside them, **Set nomad up: try it on the demo's machines** walks through
the setup a PI goes through for a lab (`nomad init --web`'s pages): what
nomad finds by itself on the lab's machines, the machine whose key isn't let
in yet, the storage server, the condo on another school's cluster and its
check, the student with another username there, and the settings file it
would write. Nothing is written, started or sent.

**Without a terminal, or on Windows:** `nomad app` opens a start page that
starts the demo for you, and `nomad shortcut` gives it an icon in the Start
menu, Applications or the menu. See [The App, and Windows](app.md).

What is in it: a made-up cluster of ten nodes (GPUs among them, and two
nodes that are the Grace Lab's own condo, lent to everyone else when it
doesn't use them) with a month of jobs of every kind (well sized, oversized,
failed, out of memory, waiting long), run as a cluster would have run them:
each job waited until a node had room for it, and the nodes were read every
ten minutes, so when the cluster is busiest, what its nodes could have run
and who waited for room all agree with the jobs. Twelve people send work:
the Grace Lab, CS 101, a physics lab, a biochemistry lab and a data science
group. Department workstations, storage (everyone's $HOME, the lab's folder
on the cluster's scratch, and the lab's own NAS holding its data and a
nightly copy of that folder), JupyterHub and RStudio, a little cloud use,
and trouble put in on purpose (a scratch disk filling, login nodes short of
memory). `--days` and `--jobs` make it longer or busier. And what has happened in it: a
maintenance window declared for tomorrow, a node out of service, licences
(one ending soon, one ended, one that can't be read), what the policy watch
found, three requests for help, the center's policies, this term's lab
check, and the Console's activity log.

From another computer, open it through ssh; the command prints the line,
such as:

```bash
ssh -N -L 8800:localhost:8800 you@the-machine
```

Ctrl-C stops it. `nomad demo --as-is` starts the Console again on the same
demo; `nomad demo` alone makes a new one. The demo is "now" as it was made:
its running jobs and its nodes' readings are of that moment, and after a
couple of hours the Console says the cluster hasn't reported since, so make
it again just before a session.

The sign-in picker appears only on a database `nomad demo` made (it says so
in its `demo_info` table), so it can't open a real Console. Making the demo
again replaces its own demo, never another database or nomad.toml, and never
in your home folder (whose nomad.toml nomad reads); `--dir DIR` makes it
elsewhere. A hub never syncs a demo's marker, so a hub's database is never
taken for a demo. Every address in it ends in `.example`, where no mail is
ever delivered.

### Only the data, for nomad's commands

```bash
nomad demo --no-launch
```

writes `~/nomad_demo.db`, the same made-up cluster without its people. Then:

```bash
D=~/nomad_demo.db
nomad status --db $D                 # disks, queues, I/O now
nomad facts sites --db $D            # each site: freshness, nodes, jobs, waits
nomad insights brief --db $D         # what needs attention, in sentences
nomad dyn summary --db $D            # system dynamics: capacity, resilience
nomad alerts --db $D                 # the alerts the demo raised
```

`nomad demo --dashboard` opens the older standalone dashboard on it instead
(see [Dashboard](dashboard.md)). `nomad demo --console DIR` only makes the
Console's demo in DIR, for `nomad demo --dir DIR --as-is` later.

## On a real machine

[Installation](installation.md) has the details; in short:

1. **A site** (a cluster's head node, an interactive server): install nomad,
   run the wizard, check, and collect once by hand.

    ```bash
    pip install nomad-hpc
    nomad init                 # writes ~/.config/nomad/nomad.toml
    nomad syscheck             # what this machine has, and what is missing
    nomad collect --once       # one round; each collector says what it read
    nomad collectors           # which collectors run here, and why
    ```

    Then from cron, every 5 minutes:

    ```
    */5 * * * * /path/to/nomad collect --once
    ```

2. **The hub**: list the sites under `[hub]` in its nomad.toml and run
   `nomad sync`; `nomad sync status` says how each site's last syncs went
   ([Setup Wizard: multi-site](setup-wizard.md#multi-site-setup)).

3. **The Console**: run it on the hub, on `127.0.0.1:8000`, and reach it
   through an SSH tunnel or a reverse proxy with HTTPS
   ([Console access](console.md)). Who sees what is set in nomad.toml
   ([Configuration](config.md#console-access)).

## First commands on a real site

```bash
nomad status                       # disks, queues, I/O now
nomad collectors                   # what runs here, and how its runs went
nomad facts sites                  # each site, as the Console's front page has it
nomad edu me                       # your own jobs: scores, trend, what to change
nomad edu explain JOBID            # one job, in plain language
nomad size job.sh                  # what a job script should ask for
nomad insights brief               # what needs attention
nomad alerts                       # the alerts kept
```

## Next steps

- [Configuration](config.md): collectors, alerts, and who sees what in the Console
- [Collectors](collectors.md): what each one reads and where it belongs
- [Alerts](alerts.md): what is alerted on, and how it is sent
- [CLI Reference](cli.md): every command
