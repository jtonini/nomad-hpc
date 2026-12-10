# Account requests

A lab's PI asks Research Computing for accounts for their students on
**My lab** in the Console, and the request is kept: who asked, for whom, on
which clusters, and what became of each account, with who closed it and
when. It is the record a team with no ticket system doesn't otherwise have:
each request has a number, as a ticket would (REQ-0012). nomad never makes
an account itself: Research Computing makes them as it does now, and closes
each one here.

## What a PI does

Only a lab's PI asks, and sees the lab's requests (Research Computing sees
every lab's). Not a research assistant, not an administrator for someone
else's lab, and not in View as: what a lab asks for is its PI's to ask. A
staff member who leads a lab asks for it like any PI. The card is on the
lab's card on My lab, so a PI whose lab group doesn't exist yet asks
Research Computing as before. On My lab, under **Request accounts**, the PI:

1. picks the clusters, one or several;
2. types or pastes the people, one per line: NetIDs (`jdoe`), addresses
   (`jdoe@example.edu`), or names (`Jane Doe`, `Doe, Jane`); or gives a
   table: CSV, tab-separated or Excel (.xlsx), with a header row naming its
   columns (NetID, Email, First name, Last name, or Name); a row pasted from
   a spreadsheet is read by its NetID, else its name;
3. checks them. nomad says who each one is, from the campus directory:

   | Shown | What it means |
   | --- | --- |
   | the person's name and NetID | found |
   | several people | that name is several people: the PI picks the one they mean |
   | too many of that name | give the NetID |
   | not found | no one in the directory by that NetID or name |
   | a surname alone | add the first name (a surname alone is hundreds of people) |
   | has an account on hpc1 | nomad has their jobs, logins or groups there already |
   | already asked for on hpc1 | an earlier request for them is still open |

4. sends the ones they mean, with a note if they like.

Research Computing is emailed (`notify`), with the PI's address to reply to,
and the PI sees the request's number on the card.
Someone who never logged in nor ran a job isn't seen by nomad, so "has an
account" is a hint, not a promise either way.

## People ask for their own account

*nomad 1.76.0.* Where `people_ask = true`, someone signed in to the Console
who has no account on a cluster asks for one themselves, on **Me, My
accounts** (Home offers it too):

1. they name their PI's lab, by its name or the PI's name (the list shows
   each lab's name and its PIs' names, never a group's name, which often
   holds a NetID; a lab whose PI the directory has no name for isn't
   listed);
2. they pick the clusters, and may add a note for the PI (what they will
   work on, until when);
3. the ask takes its number at once (REQ-0042), and the lab's PI is emailed.

Nothing goes to Research Computing yet. The PI sees it on the lab's card on
My lab, under **Asked for by people themselves**, and either:

- **approves it**: it becomes the PI's own request, with the same number,
  as if the PI had asked, and Research Computing is emailed as for any
  request ("asked for an account, and the PI approved it"); or
- **doesn't approve it**, with a note saying why (needed): the person is
  emailed with it.

The person sees each step on My accounts: waiting for their PI, approved
(Research Computing is making it), not approved and why, made. When
Research Computing closes the account, the person is emailed too, with
`welcome` (how to start) when it was made. They can withdraw an ask while
it waits for the PI. Staff see the asks still waiting, read only, at the top
of Account requests: the PI decides, not staff.

What is refused: a cluster the person has an account on already (nomad sees
it), one asked for already (by them or their PI), a lab they lead
themselves (a PI asks on My lab), someone the directory doesn't know, and
more than three asks in a day. Under View as, it is read only.

To turn it on, or off, on the hub:

```
sudo -u nomad nomad lab accounts people-ask on --welcome https://hpc.example.edu/start
sudo -u nomad nomad lab accounts people-ask on --welcome https://hpc.example.edu/start --apply
sudo -u nomad nomad lab accounts people-ask off --apply
```

The first shows what it would write; `--apply` writes it (with a copy of
the file before). The Console reads it at each request: no restart.
`nomad lab accounts list` lists the asks waiting for a PI under the
requests.

## What Research Computing does

Under **Admin, Labs, Account requests**, each request lists its people and
clusters. When an account is made, mark it **made**; when it won't be,
**not made**, with why (needed). The PI is emailed either way, several
accounts closed at once in one email. When nomad already sees an account
that is still open (its groups reading, a login or a job), the list says so.

From the hub's shell, as the account the Console runs as:

```
sudo -u nomad nomad lab accounts list --open
sudo -u nomad nomad lab accounts list --find jdoe
sudo -u nomad nomad lab accounts show REQ-0012
sudo -u nomad nomad lab accounts close REQ-0012 jdoe hpc1 made
sudo -u nomad nomad lab accounts close REQ-0012 asmith hpc1 not_made --note "not enrolled this term"
sudo -u nomad nomad lab accounts lookup "Jane Doe" jdoe --file students.csv
sudo -u nomad nomad lab accounts check
```

## Make it, from the Console

*nomad 1.77.0.* Where the hub's nomad.toml has a cluster's own command for
making an account, each account still to make on that cluster has a **Make
it…** button, for administrators. It shows the command it will run, on which
machine and as which account; asks your Console password; can first run the
command's own dry run (**Show what it would do**), when it has one; then runs
it and shows what it wrote. After it, a check (`id -nG NETID`, unless set
otherwise) says whether the person is now in the lab's group: then the
account is closed as made, and the PI (and the person, when they asked for
it themselves) are emailed. An error, or a check that doesn't show it,
closes nothing: the output says why. The lab check's to-do has the same for
taking someone out of a lab's group (**Take out…**), and for putting them in
(**Put in…**), when the cluster has those commands: done and checked, the
item is marked done ([Lab membership check](lab-check.md)).

**Several at once, one password.** A PI often asks for a few accounts in one
request: tick them, then **Make them (N)…**; or **Make every account still
to make…**, above the list. On the lab check's to-do, **Take them out: all N
here…** does a cluster's at once. You type your password once for the
batch; each one then runs in turn (the password unlocks your key again for
each, as for one), with its own output and check, and is closed when its
check shows it. One's error doesn't stop the others; a wrong password stops
the batch at once. **Stop after this one** ends it after the one running.

nomad knows nothing of how a site makes accounts: each cluster's commands
are the site's own scripts, written in nomad.toml as lists of words (the
program, then its arguments), never as a line for a shell to read. The
fields `{netid}`, `{pi}` (the lab's PI), `{group}` (the lab's group) and
`{site}` are filled in, each checked first and quoted on its own; nothing
else is.

```toml
[console.labs.accounts.run.hpc1]
machine = "hpc1"                          # in [console.shell] machines (default: the cluster's name)
folder = "/usr/local/sw/addusers"         # where they run (default: the account's home)
login = true                              # through a login shell, so the account's profile is read (default)
make = ["python3", "addusers.py", "-f", "{pi}", "-i", "{netid}", "--do-it"]
make_preview = ["python3", "addusers.py", "-f", "{pi}", "-i", "{netid}"]
remove = ["sudo", "-n", "/usr/sbin/gpasswd", "-d", "{netid}", "{group}"]
remove_preview = ["sudo", "-n", "-l", "/usr/sbin/gpasswd", "-d", "{netid}", "{group}"]
add = ["sudo", "-n", "/usr/sbin/gpasswd", "-a", "{netid}", "{group}"]
check = ["id", "-nG", "{netid}"]          # [] for none
```

Or, as the account the Console runs as (a dry run first; `--apply` writes it,
with a copy of the file before; `""` takes a command out; `--off` takes the
cluster out):

```
sudo -u nomad nomad lab accounts run hpc1 --machine hpc1 --folder /usr/local/sw/addusers --make "python3 addusers.py -f {pi} -i {netid} --do-it" --remove "sudo -n /usr/sbin/gpasswd -d {netid} {group}"
sudo -u nomad nomad lab accounts run
```

**How it runs, and what keeps it safe.** The Console runs as an account that
can't make accounts or change groups, and stays so. Each command runs
through the [Shell](console-shell.md): as the machine's admin account, with
your own Shell key, which your Console password unlocks for that one command
(and the check after it). So the Shell must be on, with the machine in
`[console.shell] machines`, and you must have set up your key; a Console
signed in to with the campus sign-in can't ask your password again, so it
can't run them. Wrong passwords are counted and told to staff as the
Shell's are. Each run is in the audit log before it starts (who, which
command, where), and kept with its output in lab_check.db (table
`staff_runs`). A command that runs past three minutes is no longer waited
for: it may still finish on the machine, so look before running it again.

`{pi}` is the PI who asked, when they lead the lab, else the lab's one PI: a
lab with several PIs and a request by someone else has no `{pi}`, and a
command that needs one says so instead of running.

In the demo, nothing runs and no password is asked: the buttons say what
would run, and where.

## Request numbers

Each request has a number, shown as `REQ-0012`: on the PI's card, first in
the subject of both emails (`[REQ-0012] Account request: doelab, 3 people on
hpc1`, `[REQ-0012] The account for jdoe on hpc1 is ready`), on the Admin
page and in the log. A reply keeps the subject, so the number comes back
with it. Requests made before nomad 1.44.0 keep their number: #12 is
REQ-0012.

The numbers are one sequence, kept in lab_check.db, that other kinds of
request will share: a number is never given twice, whatever it numbers.

```toml
[console.tickets]
prefix = "REQ"          # letters and digits, at most 10 (the default)
digits = 4              # the width, with leading zeros (3 to 8); a larger number just grows
```

Before 1.66.0 the default prefix was another one. A site whose numbers
read otherwise keeps them by setting `prefix` to theirs: the numbers themselves
never change, only how they are shown, and a reply to an older email is
still found by its number.

To find a request, give its number (`REQ-0012`, `#12` or `12`), or a NetID,
a name, a lab or the PI who asked (any part of one): `nomad lab accounts
list --find TEXT`, or the search box on the Admin page.

## The report

```
sudo -u nomad nomad lab accounts report                                   # the last year
sudo -u nomad nomad lab accounts report --since 2026-07-01 --until 2027-06-30
sudo -u nomad nomad lab accounts report --cluster hpc1 --json
sudo -u nomad nomad lab accounts report --since 2026-07-01 --csv > account-requests.csv
```

The requests asked in the period (`--until` is included), and what became
of each account as of now: in all, by cluster, by lab (with its PIs) and by
month; how long making them took, from the PI's request to the account
marked made (the median, 9 in 10 within, the longest and which request);
and what is still to make now, whenever asked, with the oldest. `--csv` is
the same period as one row per account (number, lab, who asked and when,
NetID, name, cluster, what became of it, who closed it and when, days, the
notes), for a spreadsheet; it names people, so it is Research Computing's
own. The Admin page downloads the same file.

The [usage report](usage-report.md) counts the same requests in its section
15, for its cluster and period: labs, PIs and people counted, never named.

## The directory

nomad looks people up with `ldapsearch` (openldap-clients), as a service
account. A campus directory usually answers nothing to an anonymous search,
and a name can only be looked up as an account that may read people's
entries. The password is kept in a file only the nomad account can read; it
goes to `ldapsearch` in a file of its own (`-y`) that is deleted after, never
on a command line, and only over `ldaps://`. nomad reads a person's NetID
(`uid`) and name (`displayName`, else `cn`, else given name and surname),
nothing else, and only of the NetIDs and names a PI typed.

```toml
[directory]
uri = "ldaps://ldap.example.edu"
base = "ou=people,dc=example,dc=edu"
bind_dn = "uid=svc-nomad,ou=special,dc=example,dc=edu"
password_file = "/home/nomad/.config/nomad/directory_password"   # the nomad account's, 600
timeout = 15
```

A host that already reads the directory through sssd with a service account
has what nomad needs in sssd.conf (`ldap_default_bind_dn`,
`ldap_default_authtok`): the hub's install kit can copy them into the two
places above, printing nothing of the password.

### A list instead of a directory

*nomad 1.76.0.* Where there is no directory to ask (a lab running nomad for
itself, the demo), the people can be listed in nomad.toml instead, and nomad
answers from the list alone:

```toml
[directory]
people = { jdoe = "Jane Doe", bkim = "Bo Kim" }
```

`uri` or `people`, not both.

## Settings

```toml
[console.labs.accounts]
enabled = true                       # default: true once [directory] is set
sites = ["hpc1", "hpc2"]             # where a PI may ask (default: each site with Slurm nodes read this week)
notify = ["hpc@example.edu"]         # new requests are emailed here
most = 100                           # people in one request
link = "https://nomad.example.edu/diagnostics?tab=labs"   # the Admin page, in the email to research computing
people_ask = false                   # 1.76.0: people ask for their own account; their PI approves
welcome = "https://hpc.example.edu/start"   # 1.76.0: how to start, in the email saying it is ready
```

The PIs' emails go as the [lab membership check](lab-check.md)'s do: from
`send_from`, to `NETID@mail_domain`, greeting the PI by `salutation` and
signed with `signature`. While `review_to` is set in `[console.labs.check]`,
they go there instead, saying whom each was for. The emails to `notify` are
Research Computing's own and always go there.

The requests are kept in lab_check.db, beside combined.db (the nomad
account's, readable by it alone), with every request and every close in its
log.
