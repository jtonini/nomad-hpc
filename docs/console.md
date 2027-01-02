# Console access

The Console, NØMAÐ's web interface, listens only on the machine that serves it
(`127.0.0.1:8000` by default). Nothing on the network reaches it directly,
and that is deliberate: the Console asks for passwords, which must never
cross the network where they could be read. There are two ways in:

- **A web address** (`https://nomad.example.edu`): a reverse proxy on the
  same machine, with a certificate, passes requests to the Console. People
  open the address in a browser and sign in; nothing needs installing. This
  is the way in once it is set up ([below](#a-web-address)).
- **An SSH tunnel**, which encrypts everything, passwords included: for a
  Console not yet behind HTTPS, for staff, and from where the address isn't
  open (off campus without the VPN, say). The rest of this page is about it.

## Opening it from your own computer

Run this on the computer you are sitting at, the one with the browser:

```
nomad console launch NETID@console-host.example.edu
```

It opens the tunnel, waits until the Console answers through it, and opens
your browser. Keep the window open while you use the Console; press Ctrl-C to
close the tunnel. ssh asks for your password itself; nomad never sees it.

When the Console's machine can only be reached through another one (a lab
workstation, a gateway), go through that one with `--via`:

```
nomad console launch NETID@console-host --via NETID@gateway
```

The machine names of the last launch that worked are remembered
(`~/.config/nomad/console_launch.json`), so next time `nomad console launch`
alone is enough.

| Option | |
|---|---|
| `--via [USER@]HOST` | Go through this machine first (ssh's `-J`). |
| `--port N` | Port on this computer. Default: the Console's own number (8000) if free here, else any free port. |
| `--remote-port N` | The Console's port on its machine (default 8000). |
| `--no-browser` | Don't open the browser; only print the address. |
| `--print` | Only print the ssh command, to run it by hand. |

### What it needs

- An ssh client. macOS and Linux have one; on Windows 10 and 11, add
  *OpenSSH Client* under Settings › System › Optional features.
- An account that can log in to the Console's machine. It can be a
  tunnel-only one (below).
- nomad itself: `pip install nomad-hpc` (Python 3.10 or later). That brings
  NumPy, pandas and SciPy along. A computer that only needs the launcher can
  use the single file `nomad/console/launch.py` instead, with Python 3.8 or
  later: `python3 launch.py NETID@console-host` (on Windows, `py launch.py ...`).

### By hand

`nomad console launch --print` shows the same tunnel as a command to type:

```
ssh -N -L 8000:localhost:8000 NETID@console-host
```

Then open <http://localhost:8000>. The launcher itself adds a few options:
it keeps a connection of its own even when `~/.ssh/config` shares
connections (`ControlMaster`), binds the port to 127.0.0.1 only, and has ssh
say when the tunnel is in place, so that it never mistakes another program on
the same port for the Console.

### When it doesn't work

- **ssh stopped (exit 255)**: ssh could not reach the machine or log in; its
  own message is printed above.
- **The tunnel is up, but nothing answers**: the Console isn't running on that
  machine, or the machine doesn't allow a tunnel to that port.
- **Port N is already in use**: leave out `--port`, or choose another.

Ctrl-C, closing the window, or ending the launcher with `kill` closes the
tunnel. On Windows, ending Python from Task Manager does not: end `ssh.exe`
there too, or use Ctrl-C.

## From a cluster

Typed in a shell on a cluster over SSH, `nomad console` (the same as
`nomad console launch`) knows a browser there would not be on your screen, and
prints the one line to run on your own computer, through the cluster:

```
$ nomad console
A browser started on hpc1 would not be on your screen. On your own computer, run:

    ssh -N nomad-console

It opens the Console in your browser; that window keeps it open, and Ctrl-C there closes it.

The first time on that computer (Mac or Linux), set it up once there with:

    bash -c "$(ssh NETID@hpc1.example.edu /usr/local/sw/bin/nomad console --key-setup)"

and send the line it prints to your research computing contact.

Until then, or on Windows, this works with your password:

    ssh -N -L 8000:localhost:8000 ... -J NETID@hpc1.example.edu NETID@console-host.example.edu
...
```

Your own computer then needs nothing but ssh.

### No password: a key for the Console

`nomad console --key-setup` prints a short bash script; the line above runs
it on the person's own computer, fetched over ssh from the cluster (with
`$( )`: in `bash <( )` ssh runs in the background and can't ask for the
password). It

- makes a key just for the Console, `~/.ssh/nomad_console`;
- tries the Console's machine directly: when it answers, the entry goes
  straight there, otherwise through the cluster (and copies the key to the
  person's own account there, asking their password once);
- puts a `nomad-console` entry first in `~/.ssh/config`, keeping a copy of the
  old file and everything that was in it, after a `Host *` line (ssh takes
  the first value it finds for each setting); run again, it replaces its own
  entry;
- prints the public key, for whoever adds Console keys on the server (below).

`ssh -N nomad-console` then opens the tunnel and, once it is up, the browser
(`open` on a Mac, which keeps the key's passphrase in the Keychain;
`xdg-open` on Linux). At a workstation's own screen, `nomad console` uses the
key when there is one and otherwise says how to set it up.
`NOMAD_CONSOLE_CONTACT` names who adds keys; `NOMAD_COMMAND` gives the
shared `nomad` by its full path, since a command over ssh gets a shorter
PATH than a login. Two names come from the
environment, which a cluster's shared `nomad` command sets for everyone:
`NOMAD_CONSOLE_HOST` (the machine that serves the Console) and
`NOMAD_LOGIN_HOST` (the cluster, as people's computers reach it). `--here`
opens the tunnel and browser on the cluster after all (a remote desktop, say).

A shared install is one virtual environment every user can read (for example
`/usr/local/sw/nomad`) and a small `nomad` script on everyone's PATH:

```
#!/bin/bash
export NOMAD_CONSOLE_HOST="${NOMAD_CONSOLE_HOST:-console-host.example.edu}"
export NOMAD_LOGIN_HOST="${NOMAD_LOGIN_HOST:-cluster.example.edu}"
exec env -u PYTHONHOME -u PYTHONPATH /usr/local/sw/nomad/bin/nomad "$@"
```

Clearing `PYTHONHOME` and `PYTHONPATH` keeps a site's own Python settings
(an Anaconda in the login scripts, say) from breaking nomad's environment.
Users can run every command, but nomad's databases stay readable only by the
account that collects them, so what anyone sees of other people goes through
the Console's own scoping.

## Console accounts: invitations

Where people don't sign in with a campus account (a lab whose PI runs
NØMAÐ, say), an administrator adds them with an invitation: a one-time link
that lets that person set their own password. Nobody else ever knows it.

- In the Console: **Settings > People > Invite someone**: a username and a
  role, then **Make a link**. The link is shown once: copy it, with a line
  to send.
- From the shell, as the account that runs the Console:
  `nomad console invite kim` (`--role admin` for another administrator;
  `--url` for the Console's address as people open it, by default
  `http://localhost:8000` through the tunnel).

A link works once, for a week. Only its hash is kept (`~/.nomad/invites.json`,
readable by the Console's account alone). A new link for the same person
replaces their earlier one; an open one can be withdrawn in Settings >
People. The person opens it, chooses a password of at least 12 characters,
and signs in with their username like anyone else.

## Finding anyone on the clusters (1.98.0)

**Settings > People** lists who has signed in and whom nomad.toml names.
Its search box, **Find anyone with an account on the clusters**, finds
anyone NØMAÐ knows from the clusters by a part of their username: the
groups it reads on each cluster (who has an account where each group
lives), and the jobs (by the start of the name). Each person found shows
the clusters they are on, the labs they lead, assist or are in, whether
they have signed in yet, and their role: the one they have, or the one
their first sign-in would give. From there:

- **View as** (and **View as PI** for someone who leads a lab), as for
  anyone listed;
- a **role** before they sign in: kept in nomad.toml (`[console.roles]`),
  so this needs a nomad.toml the Console can write; their first sign-in
  then gives them that role.

Someone whose only group is their own and who has never run a job isn't
found: nothing NØMAÐ reads names them.

**Admin > People** (People over time) lists those with finished jobs
lately. Its **Find** box, for staff, also finds anyone on the clusters
without one ("On the clusters, no finished jobs in the last 90 days"):
opened, they show View as and a link to all their jobs.

## On the server: accounts that may only open the tunnel

To let people open the Console without giving them a shell on its machine,
sshd can limit everyone outside a group to this one tunnel. Put this block at
the **end** of `/etc/ssh/sshd_config`; anything after it would belong to the
`Match`:

```
Match Group *,!console-shell User *,!root
    AllowTcpForwarding local
    PermitOpen localhost:8000 127.0.0.1:8000
    PermitTTY no
    X11Forwarding no
    AllowAgentForwarding no
    AllowStreamLocalForwarding no
    PermitTunnel no
    GatewayPorts no
    ForceCommand echo "This login is for the NOMAD Console tunnel only."
```

Members of `console-shell` and root keep everything. Everyone else who can log
in gets the tunnel to the Console and nothing more: no shell, no file copy, no
other forwarding (including jumps through the machine).

Before reloading sshd:

1. Create the group and add yourself and anyone who works on that machine or
   jumps through it: `groupadd console-shell`, `gpasswd -a NAME console-shell`.
2. Check the file: `sshd -t`.
3. Check what an account will get:
   `sshd -T -C user=NAME,host=x,addr=127.0.0.1 | grep -E 'forcecommand|permitopen|permittty'`.
   A group member shows `forcecommand none` and `permittty yes`.
4. Reload, and keep a root session open until a new login works.

On a machine joined to the campus directory (sssd), this lets anyone with a
campus account open the Console without an account being created for them;
the Console's own login then decides what each person sees.

### Keys for those accounts

They can't write anything on the machine, so their keys come from a folder
the admin keeps, in a second block after the first, with the same `Match`:

```
Match Group *,!console-shell User *,!root
    AuthorizedKeysFile /etc/ssh/nomad_keys/%u
```

`/etc/ssh/nomad_keys` is root's (mode 755), one file per account (644). Each
key line starts with options that hold it to the tunnel even without the
block above:

```
restrict,port-forwarding,permitopen="localhost:8000",permitopen="127.0.0.1:8000" ssh-ed25519 AAAA... nomad-console
```

A key in the account's own home is not read. Passwords keep working.

## A web address

Once the Console sits behind HTTPS on a name of its own, people open that
address and sign in; the tunnel is then for staff and for where the address
isn't open. The Console itself stays on `127.0.0.1:8000`; a reverse proxy on
the same machine holds the certificate and passes requests on. With Apache:

```apache
<VirtualHost *:443>
    ServerName nomad.example.edu
    SSLEngine on
    SSLCertificateFile    /etc/pki/tls/certs/nomad.example.edu.crt
    SSLCertificateKeyFile /etc/pki/tls/private/nomad.example.edu.key

    ProxyPreserveHost On
    # Admin > Shell's terminal, a WebSocket (only if [console.shell] is on)
    ProxyPass        /api/admin/shell/ws ws://127.0.0.1:8000/api/admin/shell/ws
    ProxyPass        / http://127.0.0.1:8000/
    ProxyPassReverse / http://127.0.0.1:8000/
    RequestHeader set X-Forwarded-Proto "https"

    # who may reach it at all: the campus network and its VPN, say
    <Location />
        Require ip 192.0.2.0/24 198.51.100.0/24
    </Location>
</VirtualHost>

<VirtualHost *:80>
    ServerName nomad.example.edu
    Redirect permanent / https://nomad.example.edu/
</VirtualHost>
```

With nginx, the same is a `server` block listening on 443 with
`proxy_pass http://127.0.0.1:8000;` and the same headers. Then:

- **Sign-in** is the Console's own: its local accounts, or people's campus
  accounts checked against Kerberos or LDAP, so access follows the campus
  account's life. The proxy needs no authentication of its own.
- **The links in nomad's emails** (weekly notices, the lab check, account and
  help requests, cold data) point at this address: set it as `link` in their
  settings (`https://nomad.example.edu/me`, `.../lab`, ...).
- **Who sees what** is the Console's, from nomad.toml
  ([Configuration: Console access](config.md#console-access)).

Keep the tunnel's sshd settings above for the machine's other users: the web
address doesn't need them, and they don't get in its way.

## A demo from the sign-in page (1.87.0)

A Console at a web address can let people on campus try NØMAÐ before they
have an account. The sign-in page then has one quiet line under its button,
*Curious? Try a demo with made-up people.*, shown only to visitors from
campus. It opens `/demo/` on the same address: each visitor gets a demo of
their own (made-up people, labs and machines), signs in as any of its people
with no password, and is told in a corner that it is a demo, with a link to
leave it. Nothing a visitor does reaches anyone else's demo or the real
Console: the demo keeps its own sign-in apart, in the same browser too.

Each visitor's demo is a fresh copy, started for them and removed when they
leave, after they have been away for a while, or after an hour at most. When
as many visitors are in as the settings allow, the next one is asked to try
again in a few minutes.

### Two walls

- **An account that holds nothing.** Each visitor's demo is a systemd unit
  of its own that runs it as an account of its own (`nomad-demo` here),
  with no keys, no sudo, no access to nomad's data, no network but the
  machine's own `127.0.0.1`, and a home folder that holds only the demos.
  One polkit rule lets the Console's account start those units, and
  nothing else. (Not sudo: the Console's service is set so that nothing it
  starts gains privileges, which sudo can't run under.)
- **A demo stays a demo.** Whatever its settings say, a demo refuses what
  would reach past its made-up world: running actions or commands on
  machines, Admin > Shell, My files and copying files, sending jobs, adding
  or changing clusters, applying condo changes, opening issues or writing to
  support, and the training jobs. What the demo's stories use (asking for an
  account, approving it, help requests) stays.

### Turning it on

`nomad console demo-files`, run as the Console's account, shows the two
files and the commands that put them in place; it changes nothing. As root,
on the machine the Console runs on (here the Console's account is `nomad`
and nomad is in `/opt/nomad/venv`, as in [a system install](installation.md)):

```bash
id nomad-demo || useradd --system --create-home --home-dir /var/lib/nomad-demo --shell /sbin/nologin nomad-demo
chmod 700 /var/lib/nomad-demo
cd / && sudo -u nomad -H /opt/nomad/venv/bin/nomad console demo-files --print unit > /etc/systemd/system/nomad-demo-visit@.service
cd / && sudo -u nomad -H /opt/nomad/venv/bin/nomad console demo-files --print polkit > /etc/polkit-1/rules.d/50-nomad-demo.rules
systemctl daemon-reload
```

The first is the unit each visit runs as, `nomad-demo-visit@PORT-MINUTES-IDLE.service`;
the second lets the Console's account start those, and only those. Then,
in the Console's nomad.toml:

```toml
[console.demo]
enabled = true
campus = ["192.0.2.0/24"]         # campus's own address ranges; private addresses (a VPN's, often) count too
visitors = 6                      # at once, at most
minutes = 60                      # each, at most
idle = 20                         # ended when its visitor has been away this long
# unit = "nomad-demo-visit"       # the template unit above; "" runs the demos as the Console's own
#                                 # account, for trying this on your own computer only
```

and restart the Console. The first visitor's demo takes about half a minute
to make; later ones copy it in a moment. It is made afresh when it is more
than 45 minutes old, so that its machines look busy now.

The Console decides who is on campus by the address the web server in front
of it passes on (`X-Forwarded-For`, which the Console trusts from
`127.0.0.1` only). A visitor's demo, with whatever they did in it, is
removed when the visit ends; what the demos say is in the journal
(`journalctl -u 'nomad-demo-visit@*'`). To turn the demo off, set
`enabled = false` and restart.
