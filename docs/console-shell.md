# A shell in the Console (administrators)

**Admin > Shell** opens a terminal in the browser on a machine you look after,
as that machine's admin account: the hub, a lab's head node, a cluster's login
node. From there you go on as from any login (`ssh` to a workstation from the
lab's head node, to a compute node from the login node), with that account's
own keys; nothing is forwarded from your computer.

It is for the Console's administrators only, and off until nomad.toml turns it
on. Nothing is installed on the machines and no port is opened: each one gets
one more line in its admin account's `authorized_keys`, which lets in only
your key, only from the hub.

## How it stays safe

- **Your own key, locked with your Console password.** Each administrator sets
  up a key for shells once, on the Shell page. It is kept on the hub, locked
  with their Console password (scrypt, then AES-256-GCM). The Console holds no
  key it can use by itself: a stolen Console session, or someone reading the
  hub's files, can't open a shell.
- **Your password every time.** Opening a shell asks your Console password
  again (a local account's own, or your campus password where the Console
  checks it against the directory). The key is unlocked in the Console's
  memory for that one login, and handed to ssh by a small agent of the
  Console's own that answers only that ssh, for as many signatures as the
  login needs, for 30 seconds at most. The key never reaches a command line,
  the environment, a file or a log. Where people sign in with the campus
  sign-in only, the Console can't ask for a password again, so it keeps no key
  for them.
- **Each wrong password is emailed** to staff: which machine, when, how many in
  a row, and a link to the audit log; no names (the audit log has them). After
  three in a row, the Shell page rests for 15 minutes for that account.
- **Each machine limits the key**: only from the hub's address, no agent, X11
  or port forwarding, no user rc. A machine reached through another (a lab
  machine through its head node) is reached by the one hop allowed on the
  jump's line, and nothing else.
- **Strict host keys.** ssh reads settings written for each shell, and nothing
  of the Console account's own `~/.ssh`: the machines' host keys come from
  `~/.nomad/shell_known_hosts` alone, filled when the keys are installed. A
  machine whose host key changed is refused, and the Shell page says so.
- **Administrators only**, never while viewing the Console as someone else; the
  terminal's connection must come from the Console's own page, with a ticket
  good once, for 30 seconds, for the administrator who typed the password.
- **The audit log** notes each shell: who, which machine, when, and how it
  ended; and each wrong password. What is typed is never recorded.

A shell ends when you close it or the page, after `idle_minutes` with nothing
typed (15), after `max_hours` (4), when your Console session ends or you sign
out, if you are no longer an administrator, and when the Console restarts.
One shell each at a time.

## Turning it on

In nomad.toml, on the hub:

```toml
[console.shell]
enabled = true
# each machine, and the admin account a shell opens as there
machines = { hub = "admin@hub", labhead1 = "admin@labhead1", hpc1 = "hpcadmin@hpc1",
             interactive1 = "hpcadmin@interactive1",
             hpc3 = "root@hpc3 via admin@labhead1" }    # reached through labhead1
# alert_to = "hpc@example.edu"   # wrong passwords (default: [alerts.email] recipients, else [support] email)
# idle_minutes = 15              # ends when nothing is typed this long
# max_hours = 4                  # ends after this long, whatever happens
```

A machine is `account@host` (or `account@host:port`), and `account@host via
account@host` for one reached through another. The Console reads the settings
on every request: no restart. The links in the emails use `[alerts] link`, or
`[notices] link`.

The Console needs the `cryptography` package (it comes with
`nomad-hpc[console]`).

### The web server in front

A terminal is a WebSocket. Behind Apache, pass it on with one line before the
others (`mod_proxy_wstunnel`, which Rocky's and RHEL's Apache load by
default):

```apache
ProxyPass        "/api/admin/shell/ws" "ws://127.0.0.1:8000/api/admin/shell/ws"
ProxyPass        "/"  "http://127.0.0.1:8000/"  timeout=300
ProxyPassReverse "/"  "http://127.0.0.1:8000/"
```

Keep `ProxyPreserveHost On`: the Console checks that the terminal's connection
comes from its own page by the address the browser used. With nginx, the
location `/api/admin/shell/ws` needs `proxy_http_version 1.1` and the
`Upgrade` and `Connection` headers passed on.

## Your key

On **Admin > Shell**, **Set up my key** asks your Console password and makes
the key, locked with it. The page shows its fingerprint; its public half is
kept beside it on the hub (`~/.nomad/shell_keys/NAME.pub` in the Console
account's home), marked `nomad-console-shell NAME`.

- **Changing your Console password** on the Console moves the key to the new
  one at once.
- **A password changed somewhere else** (your campus password): the first
  shell after asks your previous password once, to move the key to the
  current one. Forgotten? **Make a new key**, and install it again.
- **A deleted Console account** takes its key with it.

### Putting it on the machines

Each machine's admin account gets one line, added by whoever holds an admin
login there (a kit, or by hand), after a backup of `authorized_keys`:

```text
from="HUB-ADDRESS",no-agent-forwarding,no-port-forwarding,no-X11-forwarding,no-user-rc ssh-ed25519 AAAA... nomad-console-shell NAME
```

For a machine reached through another, the jump's line allows that one hop
instead of no port forwarding, and the machine's own line names the jump's
address:

```text
# on labhead1, for admin
from="HUB-ADDRESS",permitopen="hpc3:22",no-agent-forwarding,no-X11-forwarding,no-user-rc ssh-ed25519 AAAA... nomad-console-shell NAME
# on hpc3, for root
from="LABHEAD1-ADDRESS",no-agent-forwarding,no-port-forwarding,no-X11-forwarding,no-user-rc ssh-ed25519 AAAA... nomad-console-shell NAME
```

`permitopen` names the machine as nomad.toml does (`hpc3:22`). The hub must
also know each machine's host key, in `~/.nomad/shell_known_hosts` of the
Console account (`host key-type key`, as in any `known_hosts`; `[host]:port`
for another port). Copy them from the machines' own `/etc/ssh/ssh_host_*.pub`,
over a login you trust, rather than from `ssh-keyscan`.

The Shell page then says, for each machine, whether it takes your key: ssh
offers the public half and the machine says yes or no before anything is
signed, so no password is needed. Through a jump, only the jump can be asked.

| The page says | What it means |
|---|---|
| Ready | The machine takes your key. |
| Not set up | Your key's line isn't in that account's `authorized_keys` (or its `from=` isn't the hub). |
| Not known here | The hub has no host key for the machine in `shell_known_hosts`. |
| Host key changed | The machine's host key isn't the one the hub knows: nothing is sent to it until you find out why. |
| No answer | The machine didn't answer the hub (down, or a firewall). |

### Taking an administrator out

Delete the lines marked `nomad-console-shell NAME` from each machine's admin
account (a kit, or by hand), and take them off the Console's administrators.

## On a phone

The terminal works on a phone. While a shell is open, the page is the
terminal: it fills the screen down to a row of the keys a phone's keyboard
lacks (Esc, Tab, Ctrl (then a letter: Ctrl, then c, is Ctrl-C), the arrows,
`|`, `~`, `/` and `-`), and shrinks when the keyboard comes up, so the prompt
stays in view.

Swipe in it to scroll back through what the shell printed, as a mouse wheel
does on a computer; a flick glides on. In a full-screen program (`less`,
`top`, an editor), which keeps no scrollback, a swipe sends the arrow keys
instead. Typing brings you back to the end. A tap brings up the keyboard.

To paste, press and hold the terminal: the phone offers **Paste**, as in
other apps. The **Paste** key in the row does the same; when the browser
doesn't let the page read what you copied, it opens a box to paste into, with
**Send to the shell**. On a computer, Ctrl-V (⌘-V on a Mac) pastes, and so
does the **Paste** button above the terminal. Pasted text goes to the shell
as if typed; a shell that asks for it (bash does) gets it marked as pasted,
so pasted lines wait for Enter.

## What it can't guard against

The risk every web terminal shares: whoever controlled the hub while you typed
could catch the password. Keep the hub up to date and locked down; the `from=`
limits keep a key taken off the hub useless anywhere else.
