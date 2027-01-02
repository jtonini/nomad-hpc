# Storage use

Who holds each storage server's space, and on what (1.16): for each path a
server exports (`/home`, `/scratch`, a NAS's datasets),

- each owner's space now, and how it changed over the last 7, 30 or 90 days;
- their quota, where one is set (ZFS user, group and dataset quotas; XFS
  user, group and project limits);
- for each folder at the top of the path (`/home/USER`), the folders inside
  it (`/home/USER/FOLDER`): size, number of files, the newest change, and how
  much hasn't changed in 180 and in 365 days;
- when each owner last ran a job, on any cluster nomad collects.

It is meant to inform: what is filling a filesystem and how fast, what has
lain untouched for a year, and whose it is, including people who no longer
run anything. It changes nothing on the servers.

This is separate from the `storage` collector (`[collectors.storage]`, in
[Collectors](collectors.md)), which reads a server's pools and capacity, and
from `disk`, which reads `df` on each host.

## How it works

Seeing everyone's files takes root on the storage server (or sudo, or an
account given just those rights: see [Who runs it](#who-runs-it)), and nomad
itself never runs with them. So the part that reads runs there: a short POSIX
`sh` script, `nomad-storage.sh`, that only reads (`df`, `xfs_quota report`,
`zfs list`, `zfs get`, `zfs userspace` and `groupspace`, and for the scan
`find` and `stat`) and writes what it read to a folder that its owner and one
group can read (`/var/lib/nomad-storage` by default, mode 750, files 640).
The `storage_use` collector, on a site or on the hub, picks those files up
with an ordinary account in that group, over `ssh` or from the same machine,
and stores them.

The script runs on Linux (GNU find and stat) and on FreeBSD, as TrueNAS CORE
is (BSD find and stat); it needs nothing else installed. It writes:

- **`usage.txt`**, from the filesystem's own accounting: fast, so run it
  hourly. ZFS always keeps per-owner counts; XFS keeps them when user or group
  accounting is on (the `uquota`/`gquota` or `uqnoenforce`/`gqnoenforce` mount
  options; limits are not needed). Other filesystems (ext4, NFS) are listed
  with their size, and say that the scan counts them by folder instead. The
  counts are the whole dataset's or filesystem's: for a path inside one (not
  its mount point), the file says so, and so does `nomad storage use`.
- **`scan.txt`**, from walking the files: run it nightly. It works at the
  lowest priority (`nice 19`, and `ionice` idle on Linux), stays on one
  filesystem, and stops after its time budget (3 hours by default). The top
  folders tried longest ago go first, and each try, finished or stopped at
  the budget, goes to the back of the line: a large filesystem is covered
  over a few nights, and a folder too big for one night can't hold up the
  others (`nomad storage use` says how many never finish; give the scan more
  time with `-s`). A file with several hard links counts once in its top
  folder. A folder at the top of a path that is itself another of the paths
  given to the same run (`/mnt/pool/home` when the run has `/mnt/pool` and
  `/mnt/pool/home`, or a symbolic link to it) is left to that path, so its
  files are counted once, and a path given twice is scanned once; `nomad
  storage status` lists both. A top folder that holds another of the paths
  deeper down (`/mnt/pool/labs` when the run also has
  `/mnt/pool/labs/shared`) is still counted whole, so that path's files are
  counted in both: `nomad storage status` says so, and the fix is to leave
  one of the two out of the run.

Sizes are the space files take on disk (as `du` says, after ZFS
compression), in both files. Snapshots aren't counted.

**Fingerprints (1.91.0).** The scan also keeps, for each top folder and each
folder in it, a fingerprint: its files' names below it and their sizes,
sorted and hashed (`md5sum`, or `md5 -q` on FreeBSD). Two folders with the
same fingerprint hold files of the same names and sizes, wherever they are
and whatever they are called, so a copy is found even on a server that
compresses it into less disk space ([The same folders in more than one
place](#the-same-folders-in-more-than-one-place-1900)). Nothing new is read:
the scan already looks at every file. The file names go to a file in the
scan's folder that only the account running it can read, for as long as one
top folder takes, and are gone after; `scan.txt` has only the hashes. A top
folder that wasn't read whole, or holds a file whose name has a line break,
gets none. `-N` leaves fingerprints out; with `-S` there are none (`du`
gives no file's own size besides its blocks). Measuring as each owner with
the root-owned wrapper, the wrapper must be the one from 1.91.0 on (`nomad
storage script --find`, installed again as below) to give file sizes: an
older one still measures, without fingerprints.

The script makes its folder itself, with a `.nomad-storage` file in it, and
refuses an existing folder it didn't make, so that a mistyped `--dir` can't
change the permissions of a pool or a home. The script, its folder and every
folder above them must be changeable only by root (or the account running
it), or it refuses to run, naming the folder and what to do: anyone else
could swap them for something else. A folder its group may write is refused
(even a group of one: accounts sharing its number don't always show), as is
one with an access list (ACL) that may let others write it; a umask of 002
leaves new folders group-writable, so `chmod g-w` the folders you make for
it.
It sets its own PATH, whatever the caller's. One run of each kind goes at a
time: a scan still going when the next is due is left to finish. Folders at
the top of a path whose names hold a tab, a line break or a backslash, and
symbolic links, are left out (and counted); files inside a top folder whose
paths hold a line break are counted together, in a folder of their own. A
path the scan can't list says so, and its folders keep their last figures.

## Setting it up

On a machine with nomad, print the script and how to run it:

```bash
nomad storage script > nomad-storage.sh
nomad storage cron /home /scratch --group nomadread --server fs1
```

`cron` prints the lines for root's crontab, the same for TrueNAS's Tasks >
Cron Jobs, and the `nomad.toml` part for the collector. `--group` is a group
on the storage server that the collecting account is in (the files are not
readable by anyone else); `--seconds` is the scan's budget; `--dir` where the
files go; `--run-as` who runs it.

### Who runs it

| `--run-as` | How | For |
|---|---|---|
| `root` (default) | root's crontab; on TrueNAS, Cron Jobs with *Run As User* `root` | a server where you are root |
| `sudo --user NAME` | NAME's crontab runs it with `sudo -n`; the sudoers lines it prints allow exactly those two command lines and nothing else | a server where you work through sudo |
| `sudo-readers --user NAME --dir D` | NAME's crontab runs it as NAME (`-S`), and it asks `sudo -n` only for `xfs_quota` and `zfs` (usage) and GNU `du` (the scan) | a Linux server where sudo already lets NAME run those, and nothing else as root |
| `owners --user NAME --dir D` | NAME's crontab runs it as NAME, and the scan measures each top folder as its owner (`-O`: `sudo -n -u OWNER find`) | a Linux server where sudo lets NAME act as the other accounts but not as root (see [Measuring as each owner](#measuring-as-each-owner)) |
| `user --user NAME` | systemd runs it as NAME with only the right to read every file and folder (`CAP_DAC_READ_SEARCH`), writing only to its folder | a Linux server where nothing should run as root |

In every case the script is owned by root and writable only by root
(`install -o root -m 755`), in folders only root can change: whoever can
change it can make it do anything its runner can. For sudo, the sudoers lines
name the folder, the group and the paths, and `cron` takes only paths of
letters, digits and `. _ / + @ , : = -`, which sudoers, cron and systemd all
read as written; with sudo's usual `env_reset`, the caller's environment
doesn't reach the script either.

With `sudo-readers`, the script and its folder belong to NAME (in NAME's home,
say) and nothing of nomad's runs as root but `xfs_quota`, `zfs` and `du`
themselves. The scan's figures are the same as with `find`, except that an
empty folder counts as a file and the owners of the folders inside each top
folder aren't read (the top folder's owner is).

Run as an account without root, the scan reads what that account may read,
and each top folder says how many files or folders it couldn't
(`nomad storage use`: "couldn't read"). On XFS, each owner's counts need
root (`xfs_quota`'s report): run `usage` as root or through sudo there, with a
folder of its own (root's runs won't write into a folder another account
owns), and the scan as the account; give the source `usage_dir` for the
usage folder. On ZFS, `zfs allow -u NAME
userused,groupused,userquota,groupquota DATASET` lets the account read the
counts. Every file says which account wrote it (`nomad storage status`).

### Measuring as each owner

Some servers give an account the right to act as the other accounts through
sudo (to install software for them, say), but not as root. There, `-O` (`nomad
storage cron --run-as owners`) measures each top folder as the account that
owns it, which may read all of it even when no one else may.

- **What it runs:** for each owner, one `sudo -n -u '#UID' find` (by number,
  so it is exactly the folder's owner), for all of that owner's top folders
  on every path, from `/`, read only, at the lowest priority (`nice 19`,
  `ionice` idle) and within the scan's budget. It prints each folder's depth,
  owner and path and each file's size, time, links and inode, nothing else.
  Paths are passed as arguments, never through a shell, and an owner is acted
  as only when the system gives it a name made of letters, digits and `. _ -`.
  A folder of the account running the script is read without sudo.
- **The sudo rule it relies on:** either one sudo already has, letting the
  account run commands as people's accounts (`sudo -l` as the account shows a
  rule such as `(%GROUP) ALL`), or, where there is none, a rule for
  `nomad-storage-find` alone. Never give it `find` itself: find can run any
  program (`-exec`), delete and write files, so a rule for find is a rule for
  anything, as any account it names, slurm's and munge's included.
  `nomad-storage-find` is a few lines of `sh` that take absolute folder paths
  and run find over them with the fixed, printing-only expression above. As
  root (sudo 1.8.28 or later):

  ```
  nomad storage script --find > nomad-storage-find
  install -o root -g root -m 755 nomad-storage-find /usr/local/sbin/nomad-storage-find
  visudo -f /etc/sudoers.d/nomad-storage
      NAME ALL=(ALL,!root) NOPASSWD: /usr/local/sbin/nomad-storage-find
  ```

  and give the script `-F /usr/local/sbin/nomad-storage-find` (`nomad storage
  cron --run-as owners --find-wrapper /usr/local/sbin/nomad-storage-find`).
  It refuses a wrapper that isn't nomad-storage-find, or that anyone but
  root could change or swap: give its real path, with no link in it (sudoers
  names that path), and the file and every folder from `/` down to it must
  be root's and writable by root only.
  `(%GROUP)` in place of `(ALL,!root)` narrows it to one group's accounts.
  Where sudoers has `Defaults requiretty` (older RHEL), add
  `Defaults:NAME !requiretty`: cron has no terminal, and sudo would refuse
  every owner.
- **How often:** each top folder weekly, on a night of its own (spread over
  the seven by its path), and nightly when it is large (10 GB or more, `-L GB`,
  `--large`) or changed since it was last measured (a plain `stat` of it: an
  entry made, removed or renamed directly in it, or a new owner or mode; not
  its ctime, which backups that keep access times change every night). A folder whose last
  measurement didn't finish is measured again the next night, and one missed
  for more than a week is caught up. The others keep their last measurement,
  shown with when it was taken (`measured` in `nomad storage use`). Each
  night's file holds only that night's measurements, so the collector must
  read it before the next night's run (it reads every few minutes): a night
  it misses leaves those folders at their earlier figures until they are
  measured again.
- **What isn't measured:** top folders of root and of system accounts
  (numbered below 1000, `-U UID`, `--min-uid`), for which sudo isn't even
  asked; of owners sudo refuses (an account the rule leaves out), asked again
  only after a week, or sooner if the folder changes hands, since sudo logs
  every refusal; and of owners with no name. Their last figures stand, if
  there are any, and `nomad storage status` says how many owners and top
  folders weren't measured, and why. A folder inside
  a top folder that belongs to someone else is read only as far as the owner
  of the top folder may read it (`couldn't read`, counted from find's own
  output, in any locale). Such a measurement is short of what is there:
  `nomad storage status` and `nomad storage use` flag it. It is still at
  least what is there, so it stands when it is larger than the folder's last
  whole measurement (the folder grew); when it is smaller (an owner may make
  a folder unreadable to hide it), the last whole one stands, for four weeks
  at most (a lab folder holding a member's private folder is never read
  whole, and a real cleanup has to show), and never once the top folder has
  a new owner (the old owner's figure says nothing of the new one's). A
  folder with no earlier figure (new, or renamed: where people make their
  own top folders, as on a shared scratch) has nothing to hold, so its first
  short figure stands, flagged. When the
  scan's time runs out, the folders the owner's find had finished count as
  measured, the one it was in is short, and the rest wait for the next
  night.
- **Each owner's total** comes from the scan, as on a filesystem without
  per-owner accounting (`usage`, run as an ordinary account, reads only `df`).
  The collector reads the files on the server itself (a source without
  `host`) or over ssh, as for the other ways of running it.

It needs GNU find (Linux), and can't be combined with `-S`. The alternative is
one line in sudoers that lets the account run the script itself as root
(`--run-as sudo`): root owns the script, and the account can't change it.
That reads everything, every night, within the budget, in one pass.

### On a Linux file server

As root on the server:

```bash
install -o root -m 755 nomad-storage.sh /usr/local/sbin/nomad-storage.sh
sh /usr/local/sbin/nomad-storage.sh -g nomadread usage /home /scratch
head /var/lib/nomad-storage/usage.txt
crontab -e
```

and add the two lines `nomad storage cron` printed:

```
17 * * * * /bin/sh /usr/local/sbin/nomad-storage.sh -d /var/lib/nomad-storage -g nomadread usage /home /scratch
30 1 * * * /bin/sh /usr/local/sbin/nomad-storage.sh -d /var/lib/nomad-storage -g nomadread -s 10800 scan /home /scratch
```

cron's short PATH is fine: the script looks in `/usr/sbin` and `/sbin` for
`xfs_quota` and `zfs` itself.

### On TrueNAS

Changes on TrueNAS go through its web interface: the system disk is replaced
at upgrades, and anything put there by hand is lost. Put the script on a pool
(say `/mnt/POOL/nomad-storage/nomad-storage.sh`) and give it a folder there
that doesn't exist yet (`/mnt/POOL/nomad-storage/out`; the script makes it),
then in **Tasks > Cron Jobs > Add**, with **Run As User** `root`, add the
usage line (hourly) and the scan line (daily) that `nomad storage cron ...
--script /mnt/POOL/nomad-storage/nomad-storage.sh --dir
/mnt/POOL/nomad-storage/out` prints. The collecting account is a TrueNAS user
in the group given to `-g`, with SSH on; the folders above the output folder
must let it through (execute permission), and only root may change them
(`/mnt/POOL/nomad-storage` owned by root, not a share's dataset). On a dataset
with NFSv4 ACLs, its ACL mode must allow `chmod` (the script stops and says so
otherwise).

### The collector

In `nomad.toml` where the collector runs (a site, or the hub):

```toml
[collectors.storage_use]
enabled = true
# every_minutes = 60          # how often each server's files are read
# keep_days = 30              # every reading kept this long; one a day after
# timeout = 30                # seconds a server has to answer

[[collectors.storage_use.sources]]
server = "fs1"                # the name nomad shows
host = "fs1"                  # ssh to it; leave out when the files are on this machine
dir = "/var/lib/nomad-storage"
# ssh_user = "..."            # default: the account nomad collects as
# usage_dir = "..."           # usage.txt's own folder, when it isn't dir
# scan_dir = "..."            # (usage run as root, the scan as another account)
# copy_of = "fs0"             # it holds copies of fs0's files (see below)
# copies = {"/backup/home" = "fs0:/home"}   # or only some of its paths do
# same_accounts = true        # it and this machine share their accounts (see Names)
# account_floor = 1000        # ... from this number up (see Names); also above, for all
```

The account needs a key for `ssh` with no password prompt (`BatchMode`), as
for the other collectors that reach servers. It reads the two files and
nothing else. A file is stored once, by when its run started; a run that
didn't finish leaves no new file (the script writes to a temporary file and
moves it into place at the end); a file that can't be stored is noted
(`nomad storage status`) without holding up the others. `nomad sync` copies
the tables to the hub. Read each server from one site: when two read the
same one, the hub shows the one that read it last, and `status` says so.

```bash
nomad collect -C storage_use
nomad storage status
```

`nomad storage source` writes a server's entry (1.88.0), so nobody edits
the file by hand: a dry run first, `--apply` writes it (a copy of the file
kept), the same again changes nothing, other options change it, `--off`
takes it out. Its other settings (`copy_of`, `copies`, ...) are kept as
they are.

```bash
nomad storage source nas2 --host nas2 --ssh-user truenas_admin --dir /mnt/POOL/nomad-storage/out --apply
```

### A server that holds copies

A server that holds replicas or backups of another's files (a second copy of
the homes, a transition copy kept until it is checked) is listed with
`copy_of`: it is read and shown like any other — whose files, how big, how
old, which helps when deciding what to keep — and marked as copies, never
added to anyone's totals.

When only some of its paths hold copies (a backup of the homes beside a
scratch area of its own), name them with `copies`, each with the server and
path it copies (or just the server, when the path is the same there):

```toml
copies = {"/backup/home" = "fs0:/home"}
```

Those paths are shown as copies of `fs0:/home` and left out of totals; the
server's other paths count as usual.

## What it shows

```bash
nomad storage use                  # each path, its owners, largest first
nomad storage use --days 7         # the change over 7 days (30 by default; 90...)
nomad storage use --over 1T        # only owners holding more than 1 TiB
nomad storage use --over 500GB --list   # tab-separated lines to paste: folders, owner, used, last job, change
nomad storage use --binary         # sizes in KiB, MiB, GiB, TiB, as du -h and xfs_quota -h show them
nomad storage use --groups         # by group instead (--projects: XFS projects)
nomad storage use --server fs1 --top 30
nomad storage use --path /home     # one path, on every server that has it
nomad storage use --mask           # stand-ins for names and long paths, for sharing the output
nomad storage status               # what was read from each server, by whom, and when
```

```
fs1:/home  xfs  13.0 TB of 20.0 TB (65%)  read 2026-10-21 12:17
  scans: 780 of 800 top folders finished in the last 7 days, scanned 2026-10-12 to 2026-10-21
  owners as of 2026-10-21 12:17; the change is since 2026-09-21 12:17
  owner                used    30 days     quota   >365 days newest change   last job
  user 1            12.0 TB    +2.0 TB      none     40.2 GB    2026-10-20 2026-10-20
  user 2             1.0 TB        0 B      none    900.0 GB    2025-01-01       none
```

Every figure says when it is from: the reading, the reading the change is
from (the one nearest before 30 days ago, or `--days`), and the dates of the
scans behind the folders' figures. `last job` is
the latest job anyone with that username submitted on a cluster nomad
collects, so `none` can also mean someone who only uses the storage. A path
without per-owner counts lists its owners by what the scans found in their
top folders instead, each with when it was measured (the oldest scan behind
its figures). ZFS datasets with a quota are listed under their path;
an owner with space in several datasets shows `several` for quota.

### Sizes

nomad shows sizes in powers of 1000 (KB, MB, GB, TB), as `df -H` does;
`--binary` shows them in powers of 1024 (KiB, MiB, GiB, TiB), as `du -h` and
`xfs_quota -h` do, so 1.7 TB is 1.5 TiB, which `xfs_quota -h` writes `1.5T`.
`--over` takes either way of writing a size: a bare letter (`500M`, `20G`,
`1T`) or `MiB`, `GiB`, `TiB` count in powers of 1024, as those tools write
them; `500MB`, `20GB`, `1TB` count in powers of 1000. `--list` gives one line
per owner (all of them, or those over `--over`; `--top` cuts it), its folders
as the scans found them (`/home/USER`, or wherever its top folders are; the
server and path until the first scan), and a note when the server holds
copies or the counts cover more than the path.

### Names

The usage file names owners as the storage server knows them, and a number
for an account it can't name, shown as `uid N` (`gid N`, `project N`): often
an account since deleted. The scan records each folder's owner as a number.
Which numbers the collecting machine names, as it knows them:

- **The files of the machine itself** (a source without `host`, written by
  this machine): all of them. A source without `host` whose files another
  machine wrote (a folder shared over NFS, say: the file names the machine
  that ran the script) is named as a server sharing its accounts, below.
- **A server sharing its accounts** (one directory, LDAP or AD:
  `same_accounts = true` on the source): those from `account_floor` up (1000
  by default, where most Linux systems start their people's accounts; set it
  for every source under `[collectors.storage_use]`, or on one). Below it are
  each machine's own system accounts, which may be other accounts on the
  server than here, so they stay numbers.
- **Any other server** (a NAS with accounts of its own): none, or another
  person's name could be put on them. Its owners are shown as `uid N`, and are
  best read by folder name; `nomad storage status` says so, for a server that
  in fact shares this machine's accounts and only lacks `same_accounts =
  true`. (Before 1.17.1 a scan's owners were named whatever the server, so
  after the upgrade such a server's scan owners turn to numbers until it is
  set.)

Folder names one level inside each top folder are stored (`/home/USER/FOLDER`),
never anything deeper, and stay where nomad's other data does. A top folder
that is gone from its path (a departed account's home, removed) goes from the
tables at the next scan. A top folder whose owner the collecting machine
can't name is counted as `uid N`, never under the person its folder is named
after. Use `--mask` for output that leaves your site.

### Quotas

None need to be set for any of this. Where they are, they are read and
shown: ZFS `userquota` and `groupquota` beside each owner, and dataset
`quota` and `refquota` under their path; XFS user, group and project soft and
hard limits beside each owner (`--groups`, `--projects`). A filesystem with
no accounting has no per-owner figures at all, quotas or not, and is covered
by the scan.

## A lab's storage, for its PI (1.78.0)

In the Console, **My lab > Storage** comes in two parts (1.94.0).

**Data in shared places** is the lab's data on shared storage (a cluster's
scratch and home: every path that isn't a server of the lab's own, and
isn't a copy): one sentence, then one line per place. For instance:

```
11.2 TB of your lab's data in shared places hasn't changed in a year. NØMAÐ knows of a copy of 4.1 TB of it.
2 of the 5 people holding it have left the lab.

Place            Your lab's data   Unchanged a year   People   Copy
hpc1:/scratch    14.0 TB           11.2 TB            5        4.1 TB of it
hpc1:/home        0.8 TB            0.1 TB            5        no copy known
```

Open a place for one line per person: the folders at the top of the place
that are theirs, their size, what hasn't changed in a year, the last
change, their last job, and whether nomad knows of a copy. **Save to
NAS…** on a line (for the PI and the lab's research assistants; Move to…
before 1.98.0) puts that person's folders on a NAS copy to the lab's own
storage, every night or once: see [Save to NAS…](#save-to-nas-1940).

**Your lab's storage** is the servers its `[console.labs.resources]` lists
as a whole (`nomad lab add-nas`), one card each: its room ("2.0 TB free of
12.0 TB"), how much the lab's people hold there, and the copies that land
on it each night (a NAS copy, a nightly rsync copy named "NAS: what"), with
the last night. These are where the lab keeps its data for the long term:
they are never offered for cleaning. A place there that is a copy of
another (`copies` in its scan) still counts on its card, said apart from the
lab's own (1.97.0): "Your lab's people hold 51.6 TB of their own here (12
people), and 79.5 TB in the copies of nas0 kept here (backups of their files
there)". Those files are the same people's files held twice (a backup of a
shared home, say), not more of the lab's data.

The people are the lab's members now, and anyone the lab check says was in
the lab: still there, or has left (their data stays where they left it,
and is the PI's to decide about), with what the PI said of their data
(keep it for the lab, it can be removed). Those the PI said were never in
the lab are left out. A research assistant sees the members' lines only.

It is read only, from the scans above: "unchanged" is each file's last
change, not whether anyone read it, and a folder the scan hasn't finished
says "at least". The **Backed up** column shows a backup another tool makes
of the person's folders on that place (below: "S3: ~/backedup, ~/shared
only, Dec 14", or "copied nightly to nas2: home" for a nightly rsync copy
of the whole place, 1.92.0). Where nomad knows of none, it says where the
same files are found instead, from the scans' fingerprints ("same files
also on nas2:/mnt/pool/home"; "1 of 3 folders" when only some are), and
"no copy known" otherwise (folders under 1 GB aren't matched; see
[the same folders in more than one place](#the-same-folders-in-more-than-one-place-1900)).
Backups a PI turns on come next.

## Backups another tool makes (1.79.0)

Many centers already copy people's folders somewhere every night with a
script of their own: to S3, to tape, to another server. nomad doesn't run
it. The `backup_results` collector reads what each run leaves behind, one
small file per person and run, and the run's own log when there is one, on
the host where the tool runs (as an account that may read those files):

```toml
[collectors.backup_results]
enabled = true

[[collectors.backup_results.systems]]
name = "S3"                           # as people read it: "copied to S3"
results = "/tmp/.backup.*.{user}"     # one file per person and run; {user}: the person
format = "clusterbackup"              # how a result file reads
covers = ["~/backedup", "~/shared"]   # what it copies, in people's words
on = "fs1:/home"                      # where those folders are, as the storage scans name it
runs = "/home/backup/.clusterbackup.*"   # each run's own log, naming whom it started
# started = "u='{user}'"              # how that log names each one (this is the default)
# late_hours = 30                     # no result this long after the last: said, and an alert
# settle_hours = 20                   # a result with no summary is read once this old
```

Or let nomad write it (a dry run first; `--apply` writes it, keeping a
copy of the file before; the same again changes nothing; `--off` takes a
system out):

```bash
nomad -c ~/.config/nomad/nomad.toml storage backup-system S3 \
    --results '/tmp/.backup.*.{user}' --covers '~/backedup' --covers '~/shared' \
    --on fs1:/home --runs '/home/backup/.clusterbackup.*'
```

The `clusterbackup` format is a `Last run TIME` line, an
`uploadstats={...}` line (uploaded, size, nochange, failed, nomatch,
excluded, hardlink) and an `upload of FILE failed` line for each file that
didn't go. nomad keeps counts only, never a file's name.

What it shows:

- **Staff** (Diagnostics > Storage, **Backups**): each
  night, how many people the run started, how many have a result, what was
  copied, and, opened, who had a problem (files not copied, a run that
  stopped before its summary) and whom the run started that left no
  result. A result file the collecting account can't read (a person's own,
  kept private) is counted apart (1.80.0): "2 results NØMAÐ can't read",
  neither a result nor none, and no alert.
- **Each person** (Me > My storage): under "Backed up every night", a row
  for each: "S3 · ~/backedup and ~/shared · ran today 12:01 AM · 3 files
  (120 MB) copied" (1.82.0; a sentence before). A problem, or no copy for
  `late_hours`, keeps its whole sentence, in amber, and the menu's My
  storage says "backup late" or "backup problem".
- **A PI** (My lab > Storage, What could be cleaned up): the lines on the
  place `on` names are marked, with what the backup copies (often only some
  folders: "only").
- **An alert** (a warning, once a night): files not copied, a run that
  stopped before its summary, or no result for `late_hours`.

```bash
nomad storage backups              # each system's nights: started, results, copied, problems
nomad storage backups --days 30
nomad storage backups --person NETID   # one person's latest line on each system
```

## A lab's NAS copying its folders (1.80.0)

A lab with its own NAS can keep a copy of its folders on a cluster (its
shared folders on scratch, say) there, made every night, with the same
layout: `/scratch/lab1/ann` on the cluster is `/mnt/pool/lab1/ann` on the
NAS. The NAS pulls the copy; nothing on the cluster can write to the NAS,
and the copy never deletes there: a file deleted on the cluster stays on
the NAS (its snapshots keep the older versions, as long as they are set to).

How it reads, and what it can't do:

- The NAS holds a key of its own. Its line in the cluster account's
  `authorized_keys` runs `nomad-gate serve --backup FOLDERS --name NAS`,
  from the NAS's address only. With it the NAS can ask three things:
  the list of what each of those folders holds at its top (listed as the
  lab's lead: `--lead PI`, or the folder's owner), one folder sent by
  rsync, and the night's report kept on the cluster. Nothing else: not the
  Console's requests, not a shell.
- Each folder is read **as the person it belongs to** (`sudo -u PERSON
  nomad-gate run`, the gate's usual sudo rule), so a student's private
  files are copied too, and nothing anyone couldn't read themselves is. A
  folder whose owner can't reach the lab's folder (someone who has left the
  lab's group, an account that no longer exists), and the files at the
  top, are read as the lead. Files in a person's folder that they can't
  read (someone else's, kept private) are read again as the lead; those
  neither can read are counted, never copied.
- rsync's own request is checked against a short list of options that only
  read: no `-s` (which would let the NAS send more arguments), no
  `--remove-source-files`, `--log-file` or `--files-from`, nothing that
  follows links out of the folder. A folder is named by an id (the sha256
  of its name), never by its name, so no name passes through a shell.
- The NAS's script never passes `--delete`. Deleting on the NAS is the
  PI's or an administrator's, on the NAS itself.

### Its settings, in nomad.toml (1.80.1)

All of it is in the cluster's `nomad.toml` (1.80.1), one table per NAS, on
the host and account with nomad-gate (the one the NAS connects to):

```toml
[nas_backups.nas1]
nas_key = "ssh-ed25519 AAAA... nomad-backup@nas1"   # the NAS's key (nomad-backup.py setup prints it)
nas_address = "10.0.0.9"            # where the NAS connects from (nomad-backup.py address says)
copies = { "/scratch/lab1" = "/mnt/POOL/lab1", "/scratch/lab2" = "/mnt/POOL/lab2" }
lead = "pi1"                        # whom the folders are listed as, and read as when their
                                    #   owner can't (default: each folder's owner)
on = "fs1:/scratch"                 # where those folders are, as the storage scans name it
at = "23:40"                        # when the NAS starts its copy each night
excludes = ["Rtmp*/", ".nfs*"]      # what rsync leaves out (default: .nfs*)
# late_hours = 30                   # no report this long: said, and a warning
# gate = "/usr/local/sw/nomad/bin/nomad-gate"   # nomad-gate here
```

From it, the gate takes the folders and the lead at each request (the NAS
key's line runs `nomad-gate serve --nas nas1 --config` this file), the
`backup_results` collector reads the NAS's reports (it is on whenever
`[nas_backups]` has a table, unless `[collectors.backup_results] enabled =
false`), and the NAS takes where each folder goes, what is left out and
when, but only when root on the NAS says so: nothing on the cluster can
change where the NAS writes.

First, on the NAS (TrueNAS: the script on a pool, beside `nomad-storage.sh`,
since the system disk is replaced at upgrades), as root:

```bash
nomad storage script --nas-backup > nomad-backup.py      # where nomad is; copy it to the NAS
python3 -I /mnt/POOL/nomad-storage/nomad-backup.py setup --cluster hpcadmin@hpc1.example.edu \
    --host-key "$(ssh hpcadmin@hpc1.example.edu cat /etc/ssh/ssh_host_ed25519_key.pub)" --name nas1 --apply
python3 -I /mnt/POOL/nomad-storage/nomad-backup.py address   # the NAS's address as the cluster sees it
```

`setup` keeps how to reach the cluster in `nomad-backup.d/` beside the
script (root's only), makes the NAS's key there once, and prints the key's
public line. Then on the cluster, as the account with nomad-gate, write the
table and the key's line (a dry run first; `--apply` writes both, keeping
a copy of each file; the same again changes nothing; other options change
it; `--off` takes both out; without NAME it lists them):

```bash
nomad -c ~/.config/nomad/nomad.toml storage nas-backup nas1 --nas-key "PUBLIC LINE" --nas-address NAS-ADDRESS \
    --copy /scratch/lab1=/mnt/POOL/lab1 --copy /scratch/lab2=/mnt/POOL/lab2 --lead PI \
    --on fs1:/scratch --at 23:40 --exclude 'Rtmp*/' --exclude '.nfs*' --apply
```

Back on the NAS:

```bash
python3 -I /mnt/POOL/nomad-storage/nomad-backup.py fetch --apply   # the settings taken; TrueNAS: its Cron Job
python3 -I /mnt/POOL/nomad-storage/nomad-backup.py check           # each folder listed through the gate (counts)
python3 -I /mnt/POOL/nomad-storage/nomad-backup.py run --dry-run --top-only   # a quick try, nothing written
python3 -I /mnt/POOL/nomad-storage/nomad-backup.py run --background          # the first copy, now
python3 -I /mnt/POOL/nomad-storage/nomad-backup.py status
```

`fetch` without `--apply` shows what changed. A NAS folder must already be
there (TrueNAS: the dataset), a folder of its own, not a link. After the
table changes on the cluster, run `fetch --apply` on the NAS again; until
then each night's report says the NAS hasn't taken the newest settings,
and a warning goes out. On another NAS, `cron` prints root's crontab line.
Each night's log (with folder names) stays in `nomad-backup.d/logs`, root's
only, for 60 nights. The report (counts per folder) goes to the cluster,
where the gate keeps it in its account's
`~/.local/state/nomad-gate/backups/NAS/`.

What people see is as for any backup above, in the NAS's words: "nas1:
your folders in /scratch/lab1 are copied every night", the PI's line
holding those folders marked with how the whole night went, and staff's
nights. A warning goes out for a folder not copied, a folder of the cluster
the NAS couldn't list, settings the NAS hasn't taken, or no report for
`late_hours`; files someone's folder holds that they couldn't read are
shown, not alerted.

1.80.0's way still works (the folders on the key's line, `nomad-gate
install-key KEY --from NAS --backup FOLDERS --name NAS`, and the collector's
entry by `nomad storage backup-system NAS --format nomad ...`); `nomad
storage nas-backup` replaces the key's line, and the collector's entry of
the same name is then left aside: take it out (`backup-system NAS --off`).

### The PI picks what is copied (1.88.0)

With `chosen_by = "lead"` in the table (`nomad storage nas-backup NAS
--chosen-by lead`), the copy takes only the folders the lead (the PI) picks.
Nothing is copied until they do (`until_chosen = "nothing"`, the default),
or everything is, until they pick (`--until-chosen everything`: a copy that
was copying before its PI had the choice keeps going).

In the Console, **My lab > Storage**, **Copied to your NAS** shows the PI
each copy they lead: where it copies from and when, each copied folder's
folders with whose each is and when it was last copied, and the loose files
at its top. They tick, and Save. Tonight's copy takes exactly that.

- **The choice is the PI's own file** on the machine the copy reads from,
  `~/.config/nomad/nas-copies/NAS.json`, written as them through the gate
  (from the Console, through the hub's key: `serve --edit`) and read as them
  each night. A file that isn't theirs alone (a link, another's, writable by
  others) is refused, and that night copies nothing from that folder.
- **The gate lists the NAS only what was chosen**, and refuses to send
  anything else (`backup-send` asks the lead's list again first). Where each
  folder goes on the NAS stays the NAS's own say (`fetch --apply` by its
  root): nothing the Console does can make the NAS write elsewhere.
- **Who sees what**: the gate tells the hub of a copy only when the person
  asking is its lead, and lists a copied folder as them (what they could
  list themselves). Staff, and the lab's other members, are shown none; the
  members see, on My storage, whether their folders were copied last night.
  Viewing as someone asks nothing.

The machines the Console asks are the hub's clusters with editing on, and
the machines with the gate alone (`nomad files machine NAME --host HOST
--apply`, 1.88.0, writes `[[console.files.machines]]`).

### Research assistants pick too (1.94.0)

A lab's research assistants see **Copied to your NAS** as its PI does, and
pick for the PI: the choice is still the PI's file, written as the PI
through the gate. The PI's own folders aren't listed to them, and stay as
the PI chose; so do the loose files at a copied folder's top. Each save is
written down with who made it. Where the PI's choice can't be read whole
(a machine didn't answer, or a copied folder holds too many entries to
list), nothing is changed.

### Save to NAS… (1.94.0)

On **Data in shared places**, **Save to NAS…** (called Move to… before
1.98.0: nothing moves, the folders stay where they are) on a person's line
lists that person's folders there, each with where it is copied and a
**Goes to** choice (1.95.0): stays only here, or one of the lab's NAS that
a copy reads that place onto.

It is on the **Members** page too (1.98.0): open a member, then one of
their places under Storage, and **Save to NAS…** is at the top of it, for
the lab's PI and its research assistants, on a shared place (a cluster's
/scratch or /home, a shared home). The same panel, the same copies. And in
My lab > Storage's list of members, under each member's places.

**How often** (1.98.0), for each folder going to a NAS: **every night**
(the copy on the NAS kept up to date, as before), or **once**: that night's
copy takes it, and after a copy of it went well it is no longer updated.
The NAS keeps what it copied; nothing is removed on the cluster or the NAS.
For data nobody changes any more (someone who has left, a finished
project). The folder says so: "copied once: the next night's copy takes
it", then "copied once, 3 Jan; not updated since". To copy it again, set
it to every night, or take it off and pick it once again.

How the gate knows: the PI's choice file keeps, for each folder picked
once, when it was picked (`"once": {ID: WHEN}` beside `"folders"`; a gate
before 1.98.0 reads it as every night). Each night, before listing the
folders to the NAS, the gate reads the NAS's reports it keeps
(`~/.local/state/nomad-gate/backups/NAS/`): a folder picked once that a
report kept after that time shows copied (rsync's exit 0, 23 or 24) is no
longer listed, and `backup-send` refuses it. What it found is kept beside
the reports (`.once-done.json`; `once-done.json` before 1.99.0, renamed by the gate so
the collector doesn't take it for a report), so it outlasts them. A copy that fails, or
a night cut short, is tried again the next night (rsync picks up where it
stopped). The NAS's report names each folder by its id (1.98.0); an older
NAS script's report, by its name, counts too. A lab with more than one NAS splits the
folders between them; the room each NAS would have left shows as you
choose. **Copy tonight** saves it, and tonight's copies take them. They
stay on the cluster too; nothing is removed. Where no copy is set up from
that place to the lab's storage, it says so: staff set one up (`nomad
storage nas-backup`).

A folder already copied to one NAS that is sent to another switches: it
joins the new NAS's copy first, then leaves the old one's, which keeps the
copy it has, no longer updated. If the new NAS can't take it, it stays
where it was. Taking a folder off a copy that hasn't been picked yet
(`until_chosen = "everything"`) saves that copy's choice: from then on,
new folders don't go there by themselves.

A copy picks the folders at the top of each copied folder: a person's
folder under `/scratch/lab1` is picked whole. For a folder bigger than the
room on any of the lab's NAS, staff copy that folder itself (`copies = {
"/scratch/lab1/ann" = "/mnt/pool/ann" }`, `on` still the place the scans
name): Save to NAS… then offers the folders inside it, one by one, with their
sizes. A second copy to one NAS takes a name of its own and says which NAS
it lands on (1.96.0): `[nas_backups.nas1-ann]` with `nas = "nas1"` (`nomad
storage nas-backup nas1-ann --nas nas1 ...`), so the page counts it on
nas1's card and offers nas1 for it.

A PI's copies are asked of the clusters and of the machines open to the PI
(1.96.0), not of every lab's workstations; a machine where they have no
account says nothing, and one that doesn't answer is named in a line.

### Set aside (1.99.0)

Saving a copy to a NAS keeps the folder on the cluster too. To free the
space there, **Set aside…** sits under a folder in **Save to NAS…** once
its copy on the lab's NAS is whole. Nothing is removed at once:

- **Set aside** renames the folder, in the same place, to a hidden name
  (`.nomad-set-aside.20270102T083000.NAME`), as its owner (or, where the
  owner can't, as the PI). It isn't copied again while it is set aside,
  and the NAS keeps the copy it has.
- **Put back** renames it back, as it was, for 30 days (`set_aside_days`
  in the copy's settings, 1 to 365). If a new folder took its name, it
  isn't put back: staff can rename it by hand.
- After those days it is **emptied** on the cluster: removed, at the
  lowest priority, on that place's own disk only. **Empty now…** does it
  sooner, once the folder's name is typed back. Nothing on the NAS is
  ever removed by any of these.

Who: the lab's PI, or its research assistants (not on the PI's own
folders). The folder's owner is emailed when it is set aside, with the
day it is emptied. Each step is written down with who did it. Folders
set aside are listed on **My lab > Storage** under **Set aside**, with
Put back and Empty now… for each; one put back or emptied stays listed
for 90 days.

Before renaming, the gate checks, as you ask:

1. the folder is on the copy (picked for it, every night or once);
2. the newest report from the NAS with it says its copy went well (rsync's
   exit 0) with no file it couldn't read;
3. that report came after the folder's last copy began (the gate notes when
   it sends each folder, in `.sent.json` beside the reports, from 1.99.0:
   a folder copied by an older gate can be set aside after the next
   night's copy);
4. no copy of it is running now;
5. nothing in it changed since that copy began (it looks through the
   folder as its owner, for up to about 7 minutes; a folder too big to
   look through in that time is left to staff).

If one of these fails, it says which, and nothing is renamed.

What is due is emptied when the list is read and during the NAS's nightly
copy (no new cron job). Where it is kept: `~/.local/state/nomad-gate/set-aside/NAS.json`
in the gate account's home (0600). The gate asks for it through `serve
--edit` (the hub's edit key), with the ops `set-aside`, `put-back`,
`empty-now` and `set-asides`; each runs as a person through `sudo -n -u`.

The scans still count a folder set aside under its owner until it is
emptied: its space is freed then.

### When someone leaves (1.99.0)

In the lab check (**Who is in your lab this term**, on the Members page),
a person marked **Has left** gets **Their data: save it to your NAS, then
set it aside…**: everything of theirs in shared places, each with **Save
to NAS…** set to **Once** (copied that night, then kept as it is), and
once that copy is whole, Set aside… as above. Their folders set aside are
listed there too, with Put back.

### Bring it back (1.100.0)

A folder the lab's NAS holds a copy of can come back to the cluster: from
its newest copy, or from an older one the NAS keeps (its ZFS snapshots).
On **My lab > Storage**, **Bring it back** lists each folder the NAS holds
(from its nights' reports: the NAS keeps what it copied, even after the
folder is gone from the cluster), with **Bring it back…**; those asked are
listed above it, with how each went and **Call off** while it waits.

Nothing is written over:

- it comes into a **new folder**, beside where it was:
  `NAME.brought-back.20270102-1005` in the same place. Where that place
  takes no new folder (a cluster's `/home`: only root may make folders
  there), it comes inside the folder itself, when it is still there:
  `NAME/NAME.brought-back.20270102-1005`. Where neither can be made, it
  isn't brought back, and the page says so;
- it is written by rsync **as the folder's owner** (else as the lab's PI),
  so the files are theirs, with their times and modes, as they were;
- the folder itself, if it is still there, isn't touched; nothing on the
  NAS changes.

Who: the lab's PI, or its research assistants (not the PI's own folders).
The folder's owner is emailed when it is asked. The NAS looks every 10
minutes, so it starts within about that; a big folder takes as long to come
as it takes rsync to send it. One stopped half way (the NAS switched off)
is marked failed when the NAS next looks; what came stays in its new
folder, and asking again brings it into another.

It is off unless the copy's table says so: with it, the NAS's key writes on
the cluster, where without it it only reads. To turn it on, on the cluster
(as the account with nomad-gate):

```bash
nomad -c ~/.config/nomad/nomad.toml storage nas-backup nas1 --bring-back on --apply
```

and on the NAS, once (its script from this release or later):

```bash
python3 -I /mnt/POOL/nomad-storage/nomad-backup.py cron --bring-back --apply   # every 10 minutes
python3 -I /mnt/POOL/nomad-storage/nomad-backup.py bring-back                  # now, by hand
```

What the NAS's key may then do, and only that: ask for the folders asked
back (`bring-back-list`); send one with rsync into the new folder a request
names, once (`bring-back-receive`: the gate makes the folder, refusing one
that is there, and checks rsync's options against the same short list as
for reading); and say how it went (`bring-back-done`). A request comes only
from the PI's side (the hub's key, `serve --edit`: `nas-held`,
`bring-back`, `bring-backs`, `bring-back-cancel`). Kept in
`~/.local/state/nomad-gate/bring-back/NAS.json` in the gate account's home
(0600); each night's report now lists the NAS's snapshots of each copied
folder (names and when, never opened). The NAS's log of each one stays in
`nomad-backup.d/logs/bring-back/`, root's only.

### A cluster's /home and /scratch: only the lab's people's folders (1.89.0)

Where a lab's people each keep their own folder on a cluster (`/home/NAME`,
`/scratch/NAME`), the copied folder is the cluster's `/home` or `/scratch`
itself, which holds everyone's. `people = "GROUP"` (`nomad storage
nas-backup NAS --people 'pi1$'`, the lab's group) keeps the copy to the lab:

- the gate lists only the folders owned by the group's members (its own
  group or a member of it) and by the lead, and never the loose files at the
  top of `/home` or `/scratch`;
- the PI's picker in the Console shows only those, and says so;
- `backup-send` asks the lead's list again before each folder and refuses
  anyone else's, chosen or not.

Name each copy on one NAS on its own (`[nas_backups.nas1-hpc1]` for a
cluster, `[nas_backups.nas1]` for the lab's workstation, say): the name is
what the Console shows, and what tells the copies apart in its backups.
Where the name isn't the NAS's, `nas = "nas1"` says which NAS it is (1.96.0).

## Repeated files (1.96.0)

Research folders often hold several copies of the same files: a run's
outputs copied into a second folder, inputs kept with every run. NØMAÐ
counts them with `nomad-repeats.py`, on the storage server:

```
nomad storage script --repeats > nomad-repeats.py
python3 nomad-repeats.py scan --place /scratch --out /var/lib/nomad-storage \
    --people-file /etc/nomad/repeats-labs.txt --sharing --max-hours 20
```

- It only reads, at the lowest priority (nice 19, ionice idle), as each
  folder's owner (as root, or through `sudo -u` from an account that may
  act as them), and keeps every file's access time. At the disk's idle
  priority it reads only when nothing else does: on a busy cluster's
  /scratch, a folder of tens of TB can take days.
- One scan at a time writes to an `--out` (1.98.1): one started while
  another still writes there says so and stops; the other goes on. A
  weekly crontab line can also skip its week while one still reads:
  `! pgrep -u "$(id -u)" -f '^[^ ]*python[^ ]* .*nomad-repeats[.]py scan' >/dev/null && …`
  (the pattern reads the command line from its start, so that it doesn't
  find the shell cron starts for the line).
- Two files are repeats when every byte is the same: files are grouped by
  size, the first MiB of each same-sized file is read, and those still
  alike are read whole (SHA-256). A file with several names (hard links) is
  one file. Repeats are counted within one person's folder, never between
  two people's.
- What it has read is kept (a file's inode, size, times and SHA-256, never
  its name), in `--out/.repeats/` (mode 700): a later run reads only what
  changed. Beside it, each folder's groups of repeats by path, for a NAS
  copy that sends each repeated file once (1.97.0).
- `--people-file` lists the people whose folders it reads, one name or
  group a line: the labs with storage of their own (`pi1$`), say. Without
  it, every folder of each `--place`; an empty file, none.
- `--sharing` says the filesystem can share the blocks of identical files
  (XFS made with `reflink=1`, Btrfs): alone, of every `--place`;
  `--sharing PLACE`, once for each, of those places only (1.97.2: a
  cluster's /scratch and /home may be different filesystems).

It writes `repeats.json` in `--out`, beside `scan.txt` (or `repeats_dir`
in the source's `[[collectors.storage_use.sources]]`): counts for each top
folder, which the `storage_use` collector takes into `storage_repeats`.
My lab > Storage then says it on each person's line ("2.3 TB extra
copies"), in the place's sentence, and in Save to NAS…, with what sharing
their space would free where `--sharing` was given: research computing
staff can share it, when the folder's owner agrees. Nothing is changed by
the scan.

### Sharing their space (1.97.0)

Where the filesystem can share blocks, `share` frees the extra copies'
space without changing a file:

```
python3 nomad-repeats.py share --place /scratch --top ann --out /var/lib/nomad-storage
python3 nomad-repeats.py share --place /scratch --top ann --out /var/lib/nomad-storage --do
```

Without `--do` it only counts what it would share. With it, each extra
copy the scan found in the folder is handed to the kernel with the one kept
(`FIDEDUPERANGE`), which compares them byte for byte and shares only what
is the same: nothing is deleted, moved or renamed; names, owners,
permissions and dates stay; a copy changed later gets its own blocks again.
A copy changed or gone since the scan is skipped and counted. It runs as
the folder's owner (as root, or through `sudo -u`), at the lowest priority,
and reads each pair of files again, so it takes about as long as the scan.

### Copying from a lab's workstation, too (1.88.0)

A lab's data isn't always on a cluster: a lab's own workstation, with its
own `/home`, may hold most of it. The NAS copies from there the same way:

- **The workstation gets nomad-gate**, as a cluster does (an account of its
  own, allowed by sudo to run the gate as people, never as root;
  `scripts/install_nomad_for_users.sh` and the gate's line for the hub, as
  for a cluster with no shared account). The table and the key's line go
  in that account's `nomad.toml` with `nomad storage nas-backup`, as above,
  `--copy /home=/mnt/POOL/lab1/workstation-home` and `--on ws1:/home`.
- **A second copy on one NAS** goes in a folder of its own: nomad-backup.py
  and its `nomad-backup.d/` there, set up with `--cluster nomad@ws1`, and a
  Cron Job of its own. Each script finds its own job by the script it runs,
  and the job's description says where it copies from, so neither takes the
  other's job. (A NAS set up before 1.88.0 keeps its job; its description
  gains its source the next time `cron --apply` runs.)
- **The reports** stay on the workstation, where its gate keeps them, and
  nomad doesn't collect there. The `backup_results` collector reads them
  over ssh from where it runs (the hub, say), as `host` names:

```bash
nomad storage backup-system nas1-ws1 --format nomad --host ws1 --ssh-user root \
    --results /var/lib/nomad/.local/state/nomad-gate/backups/nas1/*.json \
    --covers /home --on ws1:/home --apply
```

  The reports' folder and file pattern there are letters, digits and
  `. _ - *` only; the collector reads the reports written in the last 21
  days, each under 4 MB, and a machine that doesn't answer is a note in
  `nomad collect`'s output, nothing more.

Whatever it copies from, the gate's rsync runs at the lowest priority
(nice 19, and on Linux the disk's idle time only, 1.88.0): a person at the
workstation, or on a cluster's head node, comes first, and the copy takes
longer when they are busy. Its first night may run long; a second night
doesn't start while the first one is still copying (it says so, and the
night has no report).

## A nightly rsync copy of whole places (1.92.0)

A script of your own may copy whole places every night with rsync: a
storage box's home and scratch to a second box, say, from a cron job on a
machine that reaches both. nomad doesn't run it either: `backup_results`
reads the log each run writes, where the script keeps it, as the account
that runs the script (or one that may read its logs). Each copy in the log
is a system of its own, all reading the same logs:

```bash
nomad storage backup-system "nas2: home" --format rsync \
    --results '/var/log/nightly-copy/backup-*.log' \
    --job '--- Job: /mnt/pool/home/ ---' --on nas1:/mnt/pool/home --apply
nomad storage backup-system "nas2: scratch" --format rsync \
    --results '/var/log/nightly-copy/backup-*.log' \
    --job '--- Job: /mnt/pool/scratch/ ---' --on nas1:/mnt/pool/scratch --apply
```

- **The log** holds one or more rsync runs with `--stats`, each after a
  line naming it (`--job`: a script that echoes `--- Job: PATH ---` before
  each copy, say). A copy's part ends with rsync's `total size is` line
  and the error lines just after it, an `rsync error` line, or another
  system's `--job` line: a copy that never started (its ssh couldn't log
  in) has no summary, and the next copy's isn't taken for its own.
- **Only the summary is kept**: the files it changed, how much, the files
  it couldn't copy (counted, never named), its exit code. `-v` may list
  every file it copies; none of those names is kept. A log is read once,
  when it hasn't changed for 10 minutes, and logs older than 21 days are
  left alone. Each run writes a log of its own (a date in its name): of a
  log every run appends to, only the first run would be read.
- **Each night** says, for staff (Diagnostics > Storage > Backups), what it
  copied, in its own words when something went wrong: "no room left where
  it copies to" (the copy's side is full: rsync said No space left on
  device), "3 files not copied" (exit 23), "the copy stopped: rsync exited
  255" (it never reached the other side), "the copy stopped before rsync's
  summary". Files that vanished while it ran (exit 24) are fine. A night
  that went wrong is a warning, once; so is no result for `late_hours`
  (30 hours).
- **`--on`** is the place it copies, as the storage scans name it: a PI's
  lines there say "copied nightly to nas2: home" with the night it last
  ran. The copy's own side, scanned too, is the place's copy
  (`copies = {...}` in its `[[collectors.storage_use.sources]]` entry,
  above): never added to anyone's totals, and the same folders matched
  there are its backups.

## The same folders in more than one place (1.90.0)

A lab's data can sit on several storage servers at once: the old NAS and
the new one, a copy someone made before a move, a folder copied into a
colleague's. NØMAÐ finds them from the nightly scans it already reads (each
person's folder at the top of a path, and the folders inside it), without
reading any file, and shows them in three places:

- **My storage**: your own folders found in more than one place (a copy of
  yours that someone else owns is not shown to you);
- **My lab > Storage**: the folders your lab's people own (yours too), with
  whose each is; places other people own are not shown;
- **Diagnostics > Storage** (staff): every one, with whose, and who has the
  most space in copies.

Two folders hold **the same files** when every file in one has the same
name (below the folder) and size in the other: the scans' fingerprints
(1.91.0), whatever the folders are called and however much disk each takes.
Their contents are not compared. Where a server was last scanned by a
nomad-storage.sh from before 1.91.0, or with `-S`, it has no fingerprints:
there two folders of the **same size** to the byte and the same number of
files stand in, not compared file by file. A person's folders of the same
name, within 10 % of each other in size and in number of files, are
**maybe an older copy**; never two people's (two environments each made, of
the same name), and never a hidden folder (a name starting with `.`).
Folders under 1 GB are not matched (small ones agree by chance), and a
folder whose top folder matches too is said once, as the top folder.

Each place gets a role, among **its owner's own places**: the same files in
two people's folders (a course's files in each student's home) are each
their own, never one the other's copy, and are counted apart, not as space
to free.

- **its backup**: a place on a server, or a path, that holds copies of
  another one's ([A server that holds copies](#a-server-that-holds-copies):
  `copy_of`, `copies`). It is meant to be there, and is not counted.
- **kept**: of the rest, one is enough; the one changed last is kept. On a
  server with **no backup of its own** (a cluster's scratch), the folder
  there is kept, and the copy elsewhere changed last is its backup.
- **another copy**: the others. The space they take is what could be freed.

Nothing is moved or deleted: which copy to keep is for the folders' owners
to decide. Each page says how many folders are in more than one place and
the space beyond one copy of each, and counts the places that are only a
folder and its backup without listing them.

```toml
[console.storage_copies]
min_gb = 1                  # folders smaller than this are not matched
close = 0.1                 # maybe the same: size and files within 10 % (0: only the same to the byte)
no_backup = ["cluster1"]    # servers with no backup: one copy elsewhere of a folder there is its backup
```

On the hub, `nomad storage copies` lists them (`--owner NAME` for one
person's places, `--counts` for the totals and each server's count without
any folder or name, `--json` for the Console's answer).

### Check it yourself (1.93.0)

Someone used to a shell may want to see for themselves. Each match on the
page has **Check it yourself**: for each of its places, the machines they
log in to that show it (with its path there), and a command to run there,
as themselves, that only reads:

```bash
cd /home/ann/proj && find . -xdev -type f -printf '%s %P\n' | LC_ALL=C tr '\001-\011\013-\037\177' '[?*]' \
  | LC_ALL=C awk '{s = $1; sub(/^[0-9]+ /, ""); print $0 "\t" s}' | LC_ALL=C sort | md5sum
```

It lists the folder's files and their sizes as the nightly scan does and
prints the list's fingerprint; the page shows nomad's next to it (its first
12 digits). The same number means the same names and sizes. If the command
says Permission denied, it left out what they can't read, and the number
differs; so does a file added, removed or resized since the last scan. Where one machine shows two places of a match, two more compare
them there: their names and sizes side by side (in bash), and every byte
(`diff -rq`, slow: it reads both folders whole).

Where a place is seen comes from the machines' own mounts (the workstation
collector's records): an export of a lab's NAS mounted at `/home` on the
lab's machines puts `nas1:/mnt/pool/home/ann` at `/home/ann` there. Storage
a cluster shows at the same paths is said in nomad.toml:

```toml
[console.storage_copies]
seen_on = { stor01 = ["cluster1"], cluster2 = ["cluster2"] }   # its paths, as they are, on these machines
addresses = { nas1 = "192.0.2.10" }                            # when the mounts name a server by address
```

A person is offered the machines of the labs they lead, assist or belong
to (the workstations tagged with the lab) and the `seen_on` machines; staff,
every one. A place no such machine shows (a backup only staff can reach,
say) shows nomad's fingerprint alone.

## Data unchanged for a year

One list, on the hub, of everyone holding at least `min_tb` of data that
hasn't changed in a year on a path (every scanned server; copies apart):
who, where, how much of how much, when anything of it last changed, their
last job, their labs and PIs, and what the [lab check](lab-check.md) said of
them ("has left the lab; their data can be removed"). It is there to talk
with them about a better place for it, so each one can become a case,
numbered like the [account requests](lab-accounts.md) (REQ-0013), that
moves through states with notes: to contact, contacted, moving it, then
moved (or removed) or kept, with why.

There is no alert for each person. A weekly email to Research Computing says
what is new on the list, the open cases and those not updated lately, and
the largest not yet a case; first of all, any path nearly full
(`full_share`) with data on the list.

"Unchanged" is the scan's: bytes whose last change (mtime) is older than
its ages (`nomad-storage.sh -a`, 180 and 365 days by default). `days` takes
the smallest of them at least that old; when the scan counts no age that
long, the list uses its oldest and says so. Reading a file doesn't change it.

```
sudo -u nomad nomad storage cold                                  # the list
sudo -u nomad nomad storage cold --csv > cold.csv                 # a row each (it names people)
sudo -u nomad nomad storage cold open jdoe fs1:/home --note "emailed her"
sudo -u nomad nomad storage cold case REQ-0013 contacted --note "she'll move it to the archive"
sudo -u nomad nomad storage cold case REQ-0013 keep --note "the lab's reference data"
sudo -u nomad nomad storage cold show REQ-0013
sudo -u nomad nomad storage cold digest                           # the weekly email, printed
sudo nomad storage cold timer --apply                             # sent Mondays (nomad-cold-data.timer)
```

In the Console it is under Diagnostics, Storage, for operators and
administrators: the same list, a case opened or moved on from each row, and
the spreadsheet.

### Writing to them (1.57.0)

**Write to them**, on a row of the list and on a lab member's storage line
(Labs, a member's details), opens the email that person would get, for
staff to read and change before it goes:

- **to** them (NETID@`mail_domain`, the [lab check](lab-check.md)'s);
- **a copy** to their faculty sponsor -- the PI of each lab they are in,
  unless they lead a lab themselves -- and to Research Computing
  (`notify`). Someone in no lab group has no sponsor nomad knows: the box
  says so, and one can be typed in;
- **what it says**: each place with how much of theirs hasn't changed in a
  year, a link to their own storage page (which folders, once they sign
  in), what they can do (remove what they no longer need, move it
  somewhere better suited to keeping it, such as their lab's storage), and
  that a reply is welcome. Greeted by their first name when the campus
  directory (`[directory]`) can say it;
- **replies** go to whoever sent it and to Research Computing; it comes
  from the lab check's `send_from` (else `[mail] from`).

Sending it keeps it whole (with who sent it, when, to whom) and moves the
person's cases on: each of their places on the list gets a case
"contacted" (opened where there was none), the email noted in it. Nothing is
kept unless the email went.

When they were written to `quiet_days` ago or more (30) and their data is
still there (90% of what was unchanged then, on places with an open case),
the list says to write again, and so does the weekly email. Every email is
sent by a person: nomad never writes to people about this on its own.

The email says "hasn't changed", not "hasn't been used": the scans know when
a file was last changed, not whether anyone read it.

```
sudo -u nomad nomad storage cold letter jdoe --as rc1             # the email, printed
sudo -u nomad nomad storage cold letter jdoe --as rc1 --send      # sent as printed
```

```toml
[console.cold_data]
min_tb = 1.0                 # listed from this much unchanged data on one path (decimal TB)
days = 365                   # unchanged this long
full_share = 0.85            # a path this full is said first
quiet_days = 30              # an open case not updated this long is called out
notify = ["hpc@example.edu"] # the weekly email (default: [console.labs.accounts] notify)
link = "https://nomad.example.edu/diagnostics?tab=storage"   # the list, in the email
storage_link = "https://nomad.example.edu/storage"           # a person's storage page, in a letter
                             # (default: link's address, else [alerts] link, + /storage)
```

The cases are kept in lab_check.db, beside combined.db (the nomad account's),
each change in its log.

## Comparing copies of one server (1.97.0)

A lab's NAS may hold two copies of the same server: one kept up to date,
and an older one nobody updates any more. To know whether the older one
can go, NØMAÐ compares them file by file with `nomad-copycheck.py`, run as
root on each NAS from its cron (weekly):

```
nomad storage script --copycheck > nomad-copycheck.py
python3 nomad-copycheck.py key > copycheck.key        # once; the same key on every NAS compared
python3 nomad-copycheck.py manifest --place /mnt/pool/home-copy --out /mnt/pool/nomad-storage/out \
    --key-file copycheck.key
```

- It reads only names, sizes and dates (no file is opened), at the lowest
  priority, and writes **no file names**: each file is a fingerprint of
  its path (BLAKE2b keyed with the shared key), one of its top folder, its
  size and its last change.
- It writes `copies.json` in `--out`, beside `scan.txt`, and each place's
  list in `copies/`. The `storage_use` collector reads `copies.json` with
  the other files, fetches a list only when it is new, and compares the
  places that hold copies of the same thing (`copies` or `copy_of` in
  their sources) when one of them changed: for each copy, how many of its
  files the others have too (the same path and size), have with another
  size, have older, or don't have at all. Counts only, in
  `storage_copy_checks`.
- `keep` works out again, on the NAS, what only one copy holds, and with
  `--do` copies just that into another folder (rsync: owners, permissions,
  dates and hard links kept), then checks every file. It never changes or
  removes anything in `--place`:

```
python3 nomad-copycheck.py keep --place /mnt/pool/home-copy --against from-other.list \
    --to /mnt/pool/kept-from-home-copy --key-file copycheck.key
```

## A plan for a lab's storage (1.97.0)

My lab > Storage opens with **A plan for your lab's storage**, for the
lab's PI and research assistants: what NØMAÐ's own checks found, and what
they can do about it by hand, step by step. Nothing in it runs by itself.
Each step is one line: what it is, what it frees, and the most it changes
("Changes no file", "Copies first; removes only at the end"). Opened, its
details show below it, as a job's do, with a sentence on what it does and
three tabs:

- **What to do**: numbered, each with where it runs and which login it
  needs, the exact commands (with that server's own paths, ready to copy),
  and a tag for what it changes: read only, changes no file, adds files,
  can be undone, can't be undone;
- **What NØMAÐ found**: the counts, sizes and dates behind it;
- **How NØMAÐ reached this**: which checks, when, and how they count.

Three kinds of step, from the checks above:

1. **Repeated files on a cluster's storage**, where its filesystem can
   share blocks: `nomad-repeats.py share`, first counting, then sharing.
2. **An older copy on the lab's own storage** (its newest change more than
   30 days before another copy of the same thing): keep what only it holds
   in a new dataset with compression on, check it, set the older copy
   aside read-only for a while (`set_aside_days`), then retire it. Only the
   last step can't be undone, and it comes after the copy says CHECK OK.
   Each part says where it runs: the machine whose collector reads both NAS
   and how it logs in to each ("from ws1, ssh root@nas1"; 1.97.3: the
   collector keeps that with each report, `reached_as`).
3. **Where the lab's big folders could go**: one step for each shared
   place where its people have folders of `big_folder_tb` or more (a
   cluster's /scratch or /home, a shared home server; 1.97.2), each folder
   placed on the device it would fit on, biggest first, from each device's
   room and how much the lab's data there shrinks (ZFS's data before
   compression over the space it takes: the storage scan reads
   `logicalreferenced` and `usedbysnapshots` too). The folders share the
   room: what one would take is gone for the next, across steps. Each step
   lists its suggestions in What to do (1.97.3): whose, how big, which
   device and into which of the lab's places there, with Save to NAS… by each,
   opening with the suggested NAS set for every folder not going anywhere
   yet (the reader can change any before saving). Save to NAS…'s room line
   counts the device's compression too ("it may fit"). The space there is
   freed only when someone removes it.

A check older than `stale_days` is said to be, and the step's first
by-hand command makes it fresh. Settings, all optional:

```
[storage.plan]
set_aside_days = 30        # an older copy stays read-only this long before it goes
stale_days = 14
repeats_min_gb = 50        # a place's repeats worth a step
big_folder_tb = 1.0        # a folder this big or bigger is placed in its place's step
big_folders = 8            # at most this many placed in each place's step
```

## Tables

| Table | Holds |
|---|---|
| `storage_reports` | each file read: server, usage or scan, when its run started and finished, who ran it, `copy_of`, `copies` (per path), how numbered owners were named (`naming`: local, same or none); for a scan, the folders left out as other paths (`nested`), those holding another path (`contains`), how many were measured short (`short_tops`), and with `-O` (`scan_as` owner) those kept from earlier nights (`carried`) and those not measured |
| `storage_paths` | each path's filesystem, size and use, what the counts cover, at each reading |
| `storage_owners` | each owner's space on each path (and ZFS dataset), quotas, at each reading |
| `storage_datasets` | ZFS filesystems under each path: use, quota, refquota; 1.97.0: data before compression (`logical_bytes`), what snapshots keep (`snapshot_bytes`) |
| `storage_repeats` | each top folder's repeated files (1.96.0): groups, extra copies and their bytes, whether its filesystem can share blocks; 1.97.0: where the scan ran from |
| `storage_copy_checks` | each copy compared file by file with the other copies of the same server (1.97.0): files the others have too, with another size, older, or not at all; counts only |
| `storage_tops` | each scan of a top folder: owner, size, files, older than the two ages, whether it finished (and if not, why: `why_short`, time or unreadable), what it couldn't read, when |
| `storage_folders` | the latest scan of each top folder's folders |
| `storage_reads` | each read, and what it found (working state, not copied to the hub) |

Every reading is kept for `keep_days` (30); after that, one whole reading a
day, and one scan of each top folder a week (the week's latest finished one,
else its latest). A short scan (stopped at its budget, or as an owner who
can't read everything) replaces a finished one of the same folder only when
it found more.
