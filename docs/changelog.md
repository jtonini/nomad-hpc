# Changelog

## v1.100.0 (January 2027)

- **Bring it back**: a folder the lab's NAS holds a copy of comes back to
  the cluster, from its newest copy or an older one (the NAS's snapshots),
  into a new folder beside where it was (`NAME.brought-back.WHEN`; inside
  the folder, where its place takes no new folder), written as its owner.
  Nothing is written over, and nothing on the NAS changes. For the PI and
  the lab's research assistants, on My lab > Storage; the folder's owner is
  emailed. The NAS looks every 10 minutes (`nomad-backup.py cron
  --bring-back --apply`).
- Off unless the copy's table says `bring_back = true` (`nomad storage
  nas-backup NAME --bring-back on`): the NAS's key then writes on the
  cluster, only into the new folder a request names, once.
- The NAS's nightly report lists its snapshots of each copied folder.
- Set aside's test no longer depends on who runs the tests (GitHub's runner
  is an ordinary account).

## v1.99.0 (January 2027)

- **Set aside, to free a cluster's space once a folder's NAS copy is
  whole**: under Save to NAS…, Set aside… renames the folder, in the same
  place, to a hidden name. Nothing is removed at once: Put back undoes it
  for 30 days (`set_aside_days`), and after that it is emptied on the
  cluster only; the copy on the NAS stays. Empty now… does it sooner, with
  the folder's name typed back. The gate checks first that the folder's
  last copy went well, came after the copy began, isn't running, and that
  nothing in it changed since; it says which check failed. For the PI and
  the lab's research assistants; the folder's owner is emailed. Folders set
  aside are listed on My lab > Storage.
- **When someone leaves**: in the lab check, a person marked Has left gets
  their data in shared places, each with Save to NAS… set to Once, then Set
  aside… once the copy is whole.
- The file the gate keeps of folders copied once is a dot-file now
  (`.once-done.json`), so the storage collector doesn't read it as a report.
- The plan's suggestions say "Could be copied to".

## v1.98.1 (January 2027)

- **The storage collector keeps how it logged in to each server** with each
  report, as 1.97.3 meant to (it kept none): the plan's older-copy steps
  then say where to run them and as whom.
- **One repeats scan at a time on a folder**: a scan started while another
  still writes to the same `--out` says so and stops; the other goes on.

## v1.98.0 (January 2027)

- **A PI saves a lab member's folders to the lab's NAS from the Members
  page**: open a member, then one of their shared places under Storage,
  and Save to NAS… is there (and under each member in My lab > Storage),
  for the PI and the lab's research assistants. **Move to… is now called
  Save to NAS…**: nothing moves; the folders stay where they are.
- **Every night, or once**: each folder going to a NAS has How often. Once:
  that night's copy takes it, then it is no longer updated (the NAS keeps
  it; nothing is removed anywhere). The gate knows from the NAS's reports it
  keeps, and remembers it beside them. A gate before 1.98.0 copies such a
  folder every night, as before.
- **Settings > People finds anyone with an account on the clusters**, by a
  part of their username (the groups NØMAÐ reads on each cluster, and the
  jobs): the clusters they are on, their labs, whether they have signed in,
  View as, and a role set before their first sign-in (kept in nomad.toml).
- **Admin > People's Find reaches anyone on the clusters**, not only those
  with finished jobs lately; opened, someone without one shows View as and
  their jobs.

## v1.97.3 (December 2026)

- **The plan's "where it could go" steps suggest, folder by folder,** which
  device and which of the lab's places there, with Move to… by each:
  it opens with the suggested NAS set for every folder not going anywhere
  yet, to change or save. Move to…'s room line counts the NAS's
  compression ("it may fit").
- **An older copy's steps say where to run them**: the machine whose
  collector reads both NAS, and how it logs in to each (the collector keeps
  it with each report).
- **A lab's card on Home counts its own storage devices**, each once ("2
  storage servers of its own"), not every name of every server its folders
  are on (a cluster's storage isn't the lab's).

## v1.97.2 (December 2026)

- **A lab's storage plan looks at every shared place** where its people
  have big folders: a cluster's /scratch and /home, a shared home server.
  One step a place, each big folder placed on the device it would fit on
  (biggest first, the room shared between them), or said to have no room
  now; before, only the three biggest folders anywhere.
- **The repeats scan says, place by place, whether its filesystem can share
  blocks** (`--sharing PLACE`, once for each; `--sharing` alone still means
  every place), so a cluster's /home and /scratch can be read in one run.

## v1.97.1 (December 2026)

- **A lab's storage plan is a short list.** Each step is one line: what it
  is, what it frees, and the most it changes ("Changes no file", "Copies
  first; removes only at the end"). A step opens below its line, as a job
  does, into one sentence on what it does and three tabs: What to do, What
  NØMAÐ found, How NØMAÐ reached this.

## v1.97.0 (December 2026)

- **A plan for a lab's storage.** My lab > Storage opens with what
  NØMAÐ's own checks found and what the lab's PI or research assistant can
  do about it by hand: each step with its findings, numbered instructions
  (where each runs, which login, the exact commands), what each changes
  (read only, changes no file, adds files, can be undone, can't be undone)
  and how NØMAÐ reached it. Three kinds: repeated files on a cluster's
  storage to share, an older backup copy to retire after keeping what only
  it holds, and where the lab's biggest folders could go. Nothing runs by
  itself.
- **Comparing copies of one server.** `nomad-copycheck.py` (`nomad storage
  script --copycheck`) lists each backup copy on a NAS file by file with no
  names (a keyed fingerprint of each path, its size and date); the
  `storage_use` collector compares copies of the same server and says, for
  each, what would be lost with it (`storage_copy_checks`). Its `keep`
  copies just what only one copy holds, then checks every file.
- **Sharing repeated files' space.** `nomad-repeats.py share` (a dry run
  without `--do`) has the kernel compare each extra copy with the one kept
  and share their blocks, changing no file.
- **ZFS figures**: the storage scan reads each dataset's data before
  compression and what its snapshots keep (a ZFS without them gives the old
  figures).
- **A lab's storage card says its own data apart** from its people's files
  inside copies of another server kept there.

## v1.96.0 (December 2026)

- **Repeated files.** `nomad-repeats.py` (`nomad storage script
  --repeats`) counts the files in each person's folder that are byte for
  byte another's, on the storage server: read-only, at the lowest priority,
  as each folder's owner, keeping access times, and reading only what
  changed on later runs. `--people-file` takes the labs to read (their
  members' folders). The `storage_use` collector takes its `repeats.json`;
  My lab > Storage says the extra copies on each person's line, in the
  place's sentence and in Move to…, with what sharing their space would
  free.
- **A NAS copy names the NAS it lands on** (`nas = "nas1"`, `nomad storage
  nas-backup NAME --nas nas1`): a second copy to one NAS, from another
  place or of one person's folder, counts on that NAS's card and is offered
  as that NAS in Move to….
- **A PI's NAS copies are asked of their own machines only**: the clusters
  and the machines open to them, not every lab's workstations; a machine
  where they have no account says nothing, and one that doesn't answer is
  said in a line.
- **The demo shows a lab's harder cases**: the PI's own folder on the
  cluster's whole scratch, bigger than either NAS's room, with a copy of
  it set up to each NAS so Move to… splits its insides; a person's folder
  with no copy set up; repeated files; and one of the lab's machines not
  answering.

## v1.95.0 (December 2026)

- **Move to… with more than one NAS.** Each of a person's folders gets its
  own *Goes to*: stays only on the cluster, or one of the lab's NAS. A lab
  with several NAS splits its data between them, and sees the room each
  would have left. A folder sent to a new NAS switches: the new one takes
  it first, and the one it leaves keeps the copy it has, no longer updated.
- **The demo's lab has a second NAS**, an archive, whose nightly copy
  takes nothing until the PI picks.

## v1.94.0 (December 2026)

- **My lab > Storage in two parts.** *Data in shared places*: one sentence
  on the lab's data on clusters and other shared storage, then a short
  table by place; open a place for whose it is. *Your lab's storage*: one
  card per server of the lab's own, with its room, what the lab's people
  hold there, and the copies landing on it each night. The lab's own
  storage is never offered for cleaning.
- **Move to….** The PI, or a research assistant, puts a person's folders
  on a cluster onto the lab's nightly NAS copy from that line: it shows how
  much will go and the room left after, and tonight's copy takes them.
  Nothing leaves the cluster.
- **Research assistants pick what the NAS copies**, as the lab's PI: the
  PI's own folders aren't listed to them, and stay as the PI chose.

## v1.93.0 (December 2026)

- **Check it yourself.** Each folder found in more than one place has, on
  its page, the machines you log in to that show each of its places (from
  the machines' own mounts, or `seen_on` for a cluster's storage), and a
  command to run there as yourself: it lists the folder's files and sizes
  as the nightly scan does and prints the same fingerprint nomad shows
  beside it. Where one machine shows two places, their names and sizes, or
  every byte, compared there. Read only; a person is offered their labs'
  machines, staff every one.
- **A nightly rsync copy's own words.** rsync's messages without its name
  in front ("could not make way for new symlink", "cannot delete non-empty
  directory") count, and a night says "a folder on the copy's side where
  the source now has a link (rsync won't delete it)"; errors rsync reports
  after its summary count too.

## v1.92.0 (December 2026)

- **A nightly rsync copy, watched.** A script of your own that copies whole
  places with `rsync --stats` (one storage box to another, say) is a backup
  `backup_results` reads, from the log each run writes: `--format rsync`,
  `--results` the logs, `--job` the line that starts each copy's part
  (`nomad storage backup-system`). Only rsync's summary is kept: the files
  it changed, how much, the files it couldn't copy, its exit code; the file
  names `rsync -v` lists are never kept, and a log is read once. Staff see
  each night in its own words ("no room left where it copies to", "rsync
  exited 12") and get a warning when one goes wrong or none came; a PI's
  lines on the place it copies say "copied nightly to …", with the night.
- **Also on, or no copy known.** On My lab's storage list, a line with no
  backup NØMAÐ knows of says where the same files are found instead (from
  the scans' fingerprints), or "no copy known". Folders under 1 GB aren't
  matched.

## v1.91.0 (December 2026)

- **Each folder's fingerprint.** The nightly storage scan keeps, for each
  person's folder and each folder in it, a hash of its files' names and
  sizes. Two folders with the same one hold the same files, whatever they
  are called and however much disk each takes (a compressed copy takes
  less); nothing more is read, and the file names never leave the server
  (they wait in a file only the scan's account can read, and are gone once
  the folder is done). `-N` leaves them out; `-S` (du) has none. The
  root-owned wrapper for measuring as each owner gives file sizes from this
  release on: install it again for fingerprints there.
- **In more than one place, on fingerprints.** The same files are matched by
  them; two folders whose fingerprints differ are not a copy, whatever their
  totals. Where a server has no fingerprints yet, the same size and number
  of files stands in, said as not compared file by file. Maybe an older copy
  is only one person's folders of one name, never two people's and never a
  hidden folder. Roles are worked out among each person's own places: the
  same files in two people's folders are counted apart, not as space to
  free.

## v1.90.0 (December 2026)

- **The same folders in more than one place.** From the nightly storage
  scans, NØMAÐ finds folders on two or more servers or paths: the same to
  the byte (size and number of files, whatever their names), or maybe the
  same (the same name, within 10 % in size and files). A place on a server
  set up as another's backup is its backup; on a server with no backup of
  its own (`[console.storage_copies] no_backup`), the folder there is kept
  and one copy elsewhere is its backup. Of the rest one place is kept, and
  the space the others take is said. My storage shows a person their own
  places, My lab > Storage the PI their lab's people's, Diagnostics >
  Storage staff every one; `nomad storage copies` on the hub. Read only.
- A test of the job-record import no longer fails when a busy test machine
  holds one write back for a moment.

## v1.89.0 (December 2026)

- **A lab's NAS copy from a cluster's /home and /scratch, its people's
  folders alone.** Where each person keeps their own folder on a cluster,
  `people = "GROUP"` in the copy's table (`nomad storage nas-backup NAS
  --people GROUP`) offers the PI, and copies, only the folders owned by the
  lab's group and its lead: the gate lists nothing else, never the loose
  files at the top, and refuses to send anyone else's folder, chosen or not.
- A request to a gate (a job started on a lab machine, a script saved) has
  its end written in the audit log before its answer is shown. A busy
  machine could show the answer first, and a test read the log in between.

## v1.88.0 (December 2026)

- **The PI picks what the lab's NAS copies.** In My lab > Storage, Copied to
  your NAS lists each copy the PI leads, the folders of each copied folder
  (whose each is, when it was last copied) and the loose files at its top.
  They tick, and Save; tonight's copy takes exactly that. Nothing is copied
  until they pick (or, for a copy that was copying already, everything until
  they do: `nomad storage nas-backup NAS --chosen-by lead --until-chosen
  everything`). The choice is a file of the PI's own on the machine the copy
  reads from, written and read as them through the gate; the gate lists the
  NAS nothing else and sends nothing else. Staff and the lab's members are
  shown none of it; the demo has it, with made-up folders.
- **`nomad files machine NAME`** writes a lab machine's gate in the hub's
  `[[console.files.machines]]`, with a dry run first.
- **A lab's NAS copies from the lab's workstation, too.** Some labs keep
  their data on their own workstation, not on a cluster. With nomad-gate
  on the workstation, the NAS copies its `/home` every night as each
  folder's owner, as it copies a cluster's folders, and the Console says
  so to each person and to the PI. Two copies can share one NAS: each
  nomad-backup.py, in a folder of its own, finds its own Cron Job by the
  script it runs, and the job's description names where it copies from.
- **The reports of such a copy are read over ssh**: a backup system with
  `host` (and `ssh_user`) reads the reports the workstation's gate keeps,
  from where the collector runs. `nomad storage backup-system --host`
  writes it.
- **`nomad storage source NAME`** writes the server whose scans the
  storage_use collector reads (`--host`, `--ssh-user`, `--dir`), with a
  dry run first, as the other settings commands do.
- **The copy gives way**: the gate's rsync runs at nice 19, and on Linux
  at the disk's idle priority, so whoever uses the machine comes first.

## v1.87.3 (December 2026)

- **A job in a node's panel opens below its row**, as on My jobs (the
  Nodes page; Diagnostics, Nodes). One's own job, a PI's lab's, and any
  job for staff opens whole: what it used of what it asked, its scores,
  and a link to its own page. Someone else's running job opens to what
  Slurm's queue shows anyone on the cluster (its partition, when it was
  sent and started, its time limit, what it asked for), and nothing of
  what it uses. Someone else's ended job doesn't open. Click the row again
  to close it.
- A node's ended jobs carry the time each was sent, which tells a job
  from an older one with the same number.
- A test of 1.87.2's hidden `/home` now hides it on Python 3.10 too
  (there `Path.exists()` doesn't go through `os.stat`). Tests only.

## v1.87.2 (December 2026)

- **The demo from the sign-in page: the setup's walk-through works in it.**
  A visitor's demo can't see `/home` (its unit hides it), and there,
  looking for a file stops with an error rather than answering "not
  there". The walk-through's made-up nomad.toml is in `/home/grace`: its
  first screen and its review answered HTTP 500. They no longer look for
  that file at all (the text is made whole anyway), and its links back to
  the demo's people stay in the demo (`/demo/login`), as do a node
  timeline's copied link and an invite's.
- **"Try a demo" looks like a link**: the Console's link colour, underlined,
  in the same quiet line under the Sign In button.

## v1.87.1 (December 2026)

- **`nomad console demo-files` with a system Python.** Where pip puts the
  `nomad` command away from its Python (a system Python: the command in
  `/usr/local/bin`), 1.87.0 stopped and wrote no files. The unit now runs
  that Python with `-m nomad.cli` instead, and the commands it shows do
  the same. GitHub's Rocky Linux check is such a place, and failed on it.

## v1.87.0 (December 2026)

- **A demo from the sign-in page.** A Console at a web address can offer
  people on campus a demo of their own: one quiet line under the sign-in
  button (*Curious? Try a demo with made-up people.*), shown only to
  visitors from the campus's addresses. It opens `/demo/` on the same
  address, where each visitor gets a fresh copy of the demo, signs in as any
  of its people, and sees in a corner that it is a demo, with a link to
  leave it. A visit ends when its visitor leaves, has been away for a while,
  or after an hour at most, and its copy is removed. The demo keeps its own
  sign-in apart from the real Console's, in the same browser too. Off unless
  `[console.demo]` turns it on; see
  [Console access: a demo from the sign-in page](console.md#a-demo-from-the-sign-in-page-1870).
- **The visitors' demos run as an account that holds nothing** (`nomad-demo`):
  each is a systemd unit of its own, with no network but the machine's own
  127.0.0.1, which one polkit rule lets the Console start and nothing else.
  `nomad console demo-files` shows both files and how to put them in place.
  The demos never read the hub's own nomad.toml.
- **A demo stays a demo.** Whatever its settings say, a demo now refuses
  what would reach past its made-up world: actions and commands on
  machines, Admin > Shell, My files, sending jobs, adding or changing
  clusters, applying condo changes, opening issues or writing to support,
  and the training jobs. The demo's stories are unchanged.
- **The demo's jobs never start at the same second.** Built at some times
  of day, two of the demo's jobs started at the same second and hit their
  time limits together (a test caught it now and then). A job that waited
  for room now starts a few seconds after the room comes, as with Slurm,
  and no two start together.

## v1.86.1 (December 2026)

- **The demo on Windows, for real.** On GitHub's Windows machine (1.86.0's
  new check), the demo's Console didn't start: the part of the demo that
  writes what has happened in it runs as a program of its own, and it
  still reached Unix-only pieces (a file lock, and asking whether it runs
  as root). Maintenance's file lock uses Windows' own lock there; the
  question of root is asked only where it has an answer; and the last
  modules that loaded Unix's account, group and file-lock modules as they
  started (the gate, the staging helper, the NAS copy, the timers and a
  few more) load them only where they are used. A demo started from the
  app now finds its own processes on any system.
- **The checks.** The Windows-like test now takes Unix's pieces away from
  every program the demo starts, and serves the demo with `nomad demo` as a
  person does. The Windows check prints what the demo said when its
  Console doesn't answer. The icons' test no longer needs an image library
  (GitHub's test machines have none).

## v1.86.0 (December 2026)

- **The demo and its Console run on Windows.** The demo stopped while
  making its database, and the Console didn't start, because parts of nomad
  loaded Unix's account, group, file-lock and terminal modules as they
  started. They load them now only where they are used, and the demo keeps
  its own home folder on Windows too. Admin > Shell, which needs a Unix,
  says it isn't available there. A check on Windows in GitHub makes the
  demo, opens its pages, and runs the app and the icon on each release.
- **NØMAÐ's app: `nomad app`.** A start page in the browser: **Try the
  demo** (made and started for you), **Set up my lab** (`nomad init --web`,
  opened in its own tab; on Windows, how to do it on one of the lab's Linux
  machines), and **My Console** when the account has one. It stops by
  itself ten minutes after its page is closed, and the demo with it. Its
  page answers only to the computer's own address and to its key, which
  reaches the browser through a file only the account can read.
- **Its icon: `nomad shortcut`.** In the Start menu and on the desktop
  (Windows), in `~/Applications` (macOS), in the menu (Linux); it opens the
  app with no terminal window (`nomad-app`). `--remove` takes it away.
- **`python -m nomad`** runs nomad where its command isn't on the PATH
  (`py -m nomad shortcut` on Windows).
- New page: [The App, and Windows](app.md), with two ways to install on
  Windows from PowerShell.
- **The demo's nodes never hold more than they have.** Built at some hours
  of the day, a demo node held a few cores more than it has (36 of 32), for
  two reasons: a job the generator let end after now was moved back in
  time without looking at its node, and a job started a few seconds after
  its room was found (as Slurm does) could run into the next one. A job is
  moved back only to a moment its node had room for it, and a delayed start
  looks for room again. The test that caught it failed now and then; it is
  now run at the hours that showed each.

## v1.85.0 (December 2026)

- **`nomad init --web` opens the browser by itself**, at the machine's own
  desktop, through a small file only your account can read (the key is on
  no command line); Ubuntu's Firefox reads it from its own folder. Over
  ssh, on a machine with no desktop, or with `--no-browser`, it prints the
  link as before (and prints it in every case).
- **Setting a lab up again in the browser** says first what is there
  already, and what happens to it. The lab's settings are replaced only by
  **Write it and start** (the file before kept beside them), and the
  screens start from them: its name, your email, its machines and storage.
  Others' Console roles are given again; anything else added by hand is
  named, to copy back. The readings so far are kept and read on. People
  with a Console password sign in as before: invitations go to the rest.
- **The Console keeps its port** when the lab is set up again. While it
  runs, the setup runs beside it, and once written the Console starts again
  with the new settings, at its own address, where the last screen leads.
  Before, it moved to the setup's port, and a Console started from the
  crontab kept running on the old one. `nomad console service --apply`
  restarts a running Console too, so it reads its settings and port as
  they are now.
- **Settings for more than a lab** (a cluster's or a hub's) stop
  `nomad init --web` before it starts, saying what they set up; nothing is
  changed. `--force` writes a lab's settings anyway, keeping that file.
- **The demo** (`~/nomad-demo`) is named on the setup's first screen as
  apart: it is left as it is, and nothing from it reaches the lab.

## v1.84.2 (December 2026)

- **Busy times' legend names the colour you see.** The busiest hour's
  square is the brightest on the dark theme and the darkest on the light
  one; the caption said "Darkest" on both.
- **A workstation's "use the cluster" card for long, CPU-heavy runs** no
  longer says "0 GB host" or "x headroom". It shows the peak against the
  workstation's memory only when that is known, how many of its cores
  were busy, and the room for your peak only when there is a figure for
  it.
- **A node drained for its memory** ("bad memory module", "bad DIMM",
  "ECC errors", "Low RealMemory") is no longer called an out-of-memory
  job. Its likely cause is the node's memory, and the steps say to check
  the memory's error counts and the BMC's log, and to compare the memory
  the node sees with what Slurm expects. "Out of memory" and "OOM" are
  still a job's.

## v1.84.1 (December 2026)

- **The corridor's parts fit a big site, and their pictures are their
  figures.** A node: a row of servers for each kind of node (the biggest
  five, the rest added up in one row), lit where they run jobs now, its
  cores and memory beside it, and how many are in service. A GPU: a row of
  cards for each model, a card for each GPU (or for several, on a site with
  many), and how many are given to jobs now. The queue says how many jobs a
  block stands for. With many kinds of nodes and GPU models, the lists ran
  under the screen's footer.
- **Start here's QR card** is a little smaller: it ran under the footer.

## v1.84.0 (December 2026)

- **The corridor display starts with "What is a research computing
  cluster?"** A first scene for someone who has never used one: the
  answer in a sentence, what people here use it for (`examples` in
  `[console.display]`), and the clusters' cores drawn as dots, those at
  work now lit, beside a laptop's eight ("about 40 laptops' worth"), with
  this minute's figures in one line. Touched, **What is it made of?** shows
  the parts, and each part opens its own view: a node (a sketch of a rack,
  and the kinds of nodes here), a core (a chip, and a ring of the cores at
  work), a GPU (a card, the models here and which are in use), a job (the
  week's typical job as a script, and the jobs finished each day) and the
  queue (jobs running and waiting their turn, and the usual wait).
  Aggregates only, as everything on the screen.
- **Getting better leaves the corridor's tour by default**: it is the
  staff's more than a hallway's. A site that wants it lists it
  (`scenes = ["intro", "now", "week", "better", "start"]`); a site whose
  nomad.toml lists its scenes adds `"intro"` to see the new first scene.
- **This week on the corridor** was empty on one cluster's own database
  (no hub): its jobs name the cluster while the screen read the site as
  none. Fixed, as Now was in fix 146.
- A test of 1.83.0's read its settings with a module of Python 3.11 only;
  GitHub tests on 3.10 too.

## v1.83.0 (December 2026)

- **The demo, ready for a tutorial.** `nomad demo` makes a month of jobs
  (`--days`, default 30), run as a cluster would have run them: each job
  waits until a node of its partition has its cores, memory and GPUs free,
  and the nodes are read every ten minutes from what the jobs hold, so
  "when it's busiest", what the nodes could have run and who waited for
  room agree with the jobs (before, a node could hold ten times its cores:
  "held on average 383 of the 173 cores"). Jobs are numbered in the order
  they were sent and named as people name them (`align_S03`, not
  `simulation_1693`); twelve people in five groups send work, more on
  weekday afternoons. The Grace Lab has a condo (two nodes of its own, lent
  to everyone else), so Cluster use shows its own nodes apart from the
  shared ones; its storage tells one story: its folder on the cluster's
  scratch, and its own NAS holding its data and a nightly copy of that
  folder, with the same free space on every page.
- **Cluster use names a single cluster** as nomad.toml does (`[general]
  cluster_name`), not "this-cluster", where report.toml doesn't name it.
- **Job tables say how a job ended in words**: "Finished", "Time limit",
  "Out of memory", "Waiting", not Slurm's COMPLETED or OUT_OF_MEMORY
  (Slurm's name is in the cell's tip). Queue waits says "under a minute",
  not "0h".
- **Copies:** a server where only one path holds copies (`copies` in its
  settings) no longer has its other paths counted as copies on My storage
  and My lab. A NAS backup that copies a whole path (a lab's scratch
  folder) covers every folder on it in My lab's "What could be cleaned
  up".
- **Workstations:** each machine in the list has a line under its name: who
  is logged in, its cores busy, its memory in use.
- **Dates:** a day given alone (a lab check's last day) is no longer shown
  as the day before west of Greenwich ("open until Jan 4" for Jan 5). The
  Overview's list of nodes out of service shows Slurm's reason only to
  staff, and no empty column to others.

## v1.82.0 (December 2026)

- **The menu says what waits for you.** Beside a menu item, a few words
  when something there waits for the person or is going on, and nothing
  otherwise: "2 running" on Home; "backup late" on My storage; "1 answer"
  on Ask; for a PI, "1 to approve" on Members (their members' own asks);
  for staff, "2 critical" on Alerts and trends, "4 now" on Policy watch,
  "1 ending" on Licenses and "3 waiting" on Ask. Amber when it waits for
  them, grey when it is news. Only the person's own counts
  (`GET /api/home/signs`, in the access check: a viewer gets none of
  staff's). See [Console page rules](console-pages.md#the-menu).
- **A colour for each part of the menu.** Me, My lab, My courses, The
  clusters, Admin, Cloud and Help each have their own colour for their
  icons and the mark beside the page you are on, so whose a page is reads
  at a glance. Never amber or red, which mean "worth a look" and "wrong".
- **My storage, calmer.** When the figures were read is said once under
  the table, and on a line only where it differs; each line's size has a
  bar, its part not changed in a year striped (the ">365 days" column
  before); the backups are a row each ("ran yesterday 11:41 PM · nothing
  new to copy"); a line with nothing on it is named once; the quota column
  shows only where someone has a quota; "33.5 TB in all · 30.4 TiB as du
  -h counts" instead of a sentence about the two rulers. On a phone the
  bar sits under the path. The same lines open under a member on My lab.

## v1.81.1 (December 2026)

- **Type a folder's path, in My files and Copy to...** Beside the
  folder's path, **Type a path** takes one typed: from `/` (`/scratch`, a
  folder on a lab machine), from `~` (one's home there) or from the folder
  shown; **Tab** finishes a folder's name as in a shell; Enter goes there.
  The folder is read first: one that isn't there, or isn't theirs to open,
  is said under the box, and the folder shown stays. The machine's gate
  checks a typed path as it checks a clicked one. See
  [My files](files.md#going-to-a-folder-1811).
- **Tab finishes names and paths across the Console.** The same Tab as a
  shell's, wherever a box takes a path or a name the Console knows:
  Submit's folder and partition; the header search (the highlighted
  result's name); Ask for an account (the lab, or its PI); the Find boxes
  of People, the audit log, the unused data and the account requests; a
  condo's owners; the admin actions' node, person, lab and site. One that
  fits is finished; several go as far as they share and are shown to pick
  from; none says so. With nothing typed, Tab moves on as usual. See
  [Console page rules](console-pages.md#boxes-people-type-in).

## v1.81.0 (December 2026)

- **Calmer Console pages.** Every page, in every view (a student's, a
  PI's, staff's), follows one set of rules, written down in
  [Console page rules](console-pages.md): a page opens with one summary,
  and the figures behind a piece of advice open on a click; a long list
  (jobs, a lab's members, folders, nodes, workstations) scrolls in a box
  about a dozen rows tall, its column names kept at the top; runs of a job
  that ended the same way one after another are one line ("3 runs");
  pages stop widening at 1280 px; text is 12 px at the least, second
  lines 13 px, headings in sentence case; red and amber only for what
  needs doing, a card that needs a look plain with its colour on its left
  edge; the usual state quiet ("online" a dot and the word); job states
  in plain words in charts' legends ("Out of memory"). How I'm doing puts
  what to change before the scores; Trends shows the critical and warning
  findings first, the rest on a click; the audit log is one line an
  entry; Data readiness is one summary with the four scores it is made
  of; Dynamics gives each section's figures as one line, its overlap
  table in one colour; a chart with nothing to draw is left out; the
  Overview fits a phone's width.
- **The gate takes a NAS's settings from a nomad.toml writable by its
  account's own group.** A group with no one else in it (the account's
  user private group, which a umask of 002 gives new files) can't let
  anyone else change the file, so it is taken as the account's own, as
  the gate already does for people's files.

## v1.80.1 (December 2026)

- **A lab NAS's copy: all its settings in nomad.toml.** One table on the
  cluster, `[nas_backups.NAS]`, holds them: the folders and where each goes
  on the NAS, whom they are listed as, when the copy starts, what rsync
  leaves out, the NAS's key and address, and where the storage scans name
  the folders. `nomad storage nas-backup NAS ...` writes the table and the
  NAS key's line (a dry run first); the gate reads the folders from the
  table at each request (`nomad-gate serve --nas NAS --config ...`), the
  `backup_results` collector reads the NAS's reports from it with no entry
  of its own, and the NAS takes the rest with `nomad-backup.py fetch
  --apply`, only when its root says so: nothing on the cluster can change
  where the NAS writes. A night's report says when the NAS hasn't taken the
  newest settings, and a warning goes out
  ([Its settings, in nomad.toml](storage.md#its-settings-in-nomadtoml-1801)).

## v1.80.0 (December 2026)

- **A lab's NAS copies the lab's folders from a cluster, every night.** A
  new script for the NAS, `nomad-backup.py` (`nomad storage script
  --nas-backup`), keeps a copy of a lab's folders on a cluster (its shared
  folders on scratch, say) on the lab's own NAS, with the same layout, and
  never deletes there. The NAS pulls it with a key only it holds; on the
  cluster, nomad-gate gets a backup mode for that key alone (`nomad-gate
  install-key KEY --from NAS --backup FOLDERS --name NAS`): it lists those
  folders and lets rsync read each one as the person it belongs to (so
  students' private files are copied too), through a short list of rsync
  options that only read, and keeps the night's report. Nothing on the
  cluster can write to the NAS. The reports go to the `backup_results`
  collector (format `nomad`): each person sees "your folders in
  /scratch/lab1 are copied every night" on My storage, the PI's line
  holding those folders is marked with how the night went, staff see each
  night, and a warning goes out for a folder not copied or listed, or no
  report ([A lab's NAS copying its folders](storage.md#a-labs-nas-copying-its-folders-1800)).
- **A result file nomad can't read is said as that.** A backup tool's
  result file the collecting account can't read (a person's own, private)
  was left out, so that person looked as if they had no result. It is now
  counted apart ("2 results NØMAÐ can't read"), with no alert. The staff
  section is now called **Backups**.

## v1.79.0 (December 2026)

- **Backups another tool makes, in the Console.** A new collector,
  `backup_results`, reads what a center's own backup script leaves each
  night (one result file per person, and the run's log of whom it started):
  files copied, size, files not copied, runs that stopped early, people
  started who left no result. Staff see each night under Diagnostics >
  Storage (**Backups other tools make**); each person sees their own line on
  My storage ("S3: ~/backedup and ~/shared are copied every night. Last run:
  3 files copied"); a PI's What could be cleaned up marks the lines a backup
  covers, and says when it covers only some folders. A warning goes out once
  a night when files weren't copied, a run stopped early, or no result came
  for a day and a half. `nomad storage backups` says the same in the
  terminal; `nomad storage backup-system NAME ...` writes a system into
  nomad.toml ([Backups another tool makes](storage.md#backups-another-tool-makes-1790)).
- Two loop names the newest ruff (0.17.7) flags as shadowing an import were
  renamed; nothing else changes.

## v1.78.0 (December 2026)

- **What could be cleaned up, for a PI.** My lab > Storage now begins with
  the lab's data on shared storage (scratch, home) that hasn't changed in a
  year: how much, where, whose, those the lab check says have left the lab
  (with what the PI said of their data), whether NØMAÐ knows of a backup of
  it (none yet: backups the PI turns on come next), and the room on the
  lab's own storage. Read only, from the nightly storage scans; a file's
  age is its last change ([A lab's storage, for its PI](storage.md#a-labs-storage-for-its-pi-1780)).
- **The users' install waits for PyPI.** Minutes after a release, PyPI's
  index can still lack it at some of its mirrors: uv was told there was "no
  version" of one that pip had just found, and stopped two deploys. The
  install (scripts/install_nomad_for_users.sh, and the gates' installs
  through it) now asks again every 30 seconds, for up to 10 minutes, with
  uv's copy of the index refreshed; any other error still stops at once.

## v1.77.0 (December 2026)

- **Make it, Take out: buttons that run your own commands.** Where the hub's
  nomad.toml has a cluster's commands (`[console.labs.accounts.run.SITE]`:
  your own scripts, as lists of words, with `{netid}`, `{pi}`, `{group}`
  filled in and quoted), each account still to make has a **Make it…**
  button, and the lab check's to-do a **Take out…** (and **Put in…**) for
  each person to take out of (or put in) a lab's group. For administrators:
  the button shows the command, where it runs and as which account; asks
  your Console password, which unlocks your own Shell key for that one
  command; can first run the command's own dry run; then runs it, shows
  what it wrote, and checks that it took (`id -nG`): then the account is
  closed as made (the PI emailed) or the item marked done. An error closes
  nothing. Each run is in the audit log first and kept with its output
  ([Make it, from the Console](lab-accounts.md#make-it-from-the-console)).
- **Several at once, one password:** **Make them (N)** for the accounts
  ticked in a request (a PI often asks for a few), **Make every account
  still to make**, and on the to-do **Take them out: all N here** for a
  cluster. The password is typed once for the batch; each one runs in
  turn, with its own output and check, and one's error doesn't stop the
  others (a wrong password does). **Stop after this one** stops a batch.
- `nomad lab accounts run SITE --make ... --remove ...` writes a cluster's
  commands (a dry run first; `--apply` writes it).
- **The demo:** Leo's and Mia's accounts to make, and Kim and Omar, who
  left the Grace Lab, to take out of its group: as Adam, the buttons say
  what would run, and where (the demo runs nothing).

## v1.76.0 (December 2026)

- **People ask for their own account; their PI approves it.** Where
  `[console.labs.accounts] people_ask` is on, someone signed in to the
  Console with no account on a cluster asks for one on **Me, My accounts**
  (Home offers it too): they name their PI's lab, pick the clusters and may
  add a note. The PI is emailed and sees it on My lab, under **Asked for by
  people themselves**: approved, it becomes the PI's own request, with the
  same number, and Research Computing is emailed as for any request; not
  approved, the person reads the PI's note. The person sees each step, and
  is emailed when the PI decides and when the account is made (with
  `welcome`, how to start). Staff see the asks still waiting for a PI. Off
  by default: `nomad lab accounts people-ask on --apply` turns it on
  ([Account requests](lab-accounts.md#people-ask-for-their-own-account)).
- **My accounts**, under Me: your account on each cluster (you have one,
  being made, waiting for your PI, none yet), and what was asked for you,
  by you or your PI, with what became of it.
- **A list instead of a directory:** `[directory] people = { jdoe = "Jane
  Doe" }` answers who each person is where there is no campus directory to
  ask (a lab of its own; the demo).
- **The demo:** a new student, Ivy, with no account, to try asking; and
  Jack's ask waiting for Grace, the PI, to approve.
- **Tests with dates that ran out:** seven tests used fixed days that fell
  out of the windows nomad looks at (the latest, a test of lab machines'
  runs, failed GitHub's checks from 8 December). They now use days counted
  from today, or hand the command the day their data is of. Nothing in
  nomad itself changed.

## v1.75.0 (December 2026)

- **Admin > Shell: paste on a phone.** Pressing and holding the terminal now
  offers the phone's own **Paste**, as in other apps (the terminal's
  invisible input field covers it on a phone, so the phone treats it as a
  text field; a tap, typing and swiping work as before). The row of keys has
  a **Paste** key too, and a computer a **Paste** button above the terminal:
  they read what was copied, or, when the browser doesn't let the page read
  it, open a box to paste into. Pasted text goes to the shell as if typed;
  bash gets it marked as pasted, so pasted lines wait for Enter
  ([Shell](console-shell.md#on-a-phone)).

## v1.74.0 (December 2026)

- **The setup, tried in the demo:** the demo's sign-in page offers **Set
  nomad up: try it on the demo's machines**, beside its people. It walks
  through the same screens as `nomad init --web`, for the demo's lab as its
  PI would set it up from one of its workstations: what nomad finds by
  itself (two workstations, one of them waiting for its key, with the line
  that fixes it and **Try again**; the lab's storage server; a Mac it can't
  read; a machine that doesn't answer), the lab's people, the condo on
  another school's cluster with its check, the student with another
  username there, a test email, and the settings file it would write. The
  screens, their checks and the file are a real setup's; nothing is
  written, started or sent ([Quick Start](quickstart.md#try-it-without-a-cluster)).
- **The sign-in page, shorter:** on a computer, the Console's picture and the
  institution on the left and signing in on the right, so it fits a screen;
  the demo's people in rows of two, with no password boxes (no one in the
  demo has a password). A phone keeps one column.
- **The demo's Console starts on port 8800** (the first free from it), not
  8000: a browser keeps one sign-in per address, and `localhost:8000` is
  often a real Console through an ssh tunnel, so the two signed each other
  out ("The Console was updated: please sign in again").

## v1.73.0 (December 2026)

- **The demo, in one command:** `nomad demo` makes a demo in `~/nomad-demo`
  and starts the Console on it, on this machine (it prints the address, and
  the ssh line for opening it from another computer); its sign-in page
  offers each of the demo's people, with no password. `nomad demo --as-is`
  starts it again on the same demo. The data alone, for nomad's commands, is
  `nomad demo --no-launch`; the older dashboard, `nomad demo --dashboard`
  ([Quick Start](quickstart.md#try-it-without-a-cluster)).
- **Every page of the Console shows something in the demo:** the demo now
  has nomad's own tables, as nomad makes them, so the pages added since the
  demo was first made answer on it; and what has happened in it is written
  by each feature's own code: a maintenance window declared for tomorrow, a
  node out of service (drained, and why), licences (one ending soon, one not
  renewed, one ended, one that can't be read) and whether Q-Chem runs on the
  lab's workstations, what the policy watch found, three requests for help
  (answered, with a note, waiting), two policy documents, this term's lab
  check half answered, the Console's activity log, and two weeks of the
  database's own readings. The Grace Lab has its own workstations too; the
  PI and the instructor have jobs of their own; jobs record their group, so
  Dynamics weighs the groups; storage has a reading five weeks back, so My
  storage compares with a month ago; and every address in the demo ends in
  `.example`, where no mail is delivered.
- **Audit log:** each entry's time is read as the UTC it is kept in; the
  page read it as the browser's own time, so behind UTC (the Americas) a new
  entry said "just now" for hours, then hours too recent. Holding the mouse
  on a time shows it in full.
- Courses, for staff: "Pick a course to see its class this term" until one
  is picked.

## v1.72.0 (December 2026)

- **My own lab's setup in the browser** (`nomad init --web`): it prints a
  link to open, and the same questions as the terminal's "my own lab" come
  one screen each, starting from what nomad found by itself: the machines
  to tick, the line to fix one that doesn't let the key in and **Try
  again**, the storage servers and their kind, the condo with its check at
  the press of a button and the people with another username there, a test
  email, and the settings file shown before anything is written. **Write it
  and start** writes nomad.toml (the one before kept beside it), adds the
  collection to the crontab, makes the invitations, and starts the Console on
  the same address in the setup's place; the last screen leads to setting
  your own password, with each person's link and ssh line. The setup answers
  on this machine only (`localhost`), for an hour, to whoever holds the
  link's key (after its `#`, which a browser never sends)
  ([Or in the browser](own-lab.md#or-in-the-browser)).
- **What nomad finds by itself,** after its first runs on real machines: a
  plain Linux file server is a storage server (its NFS exports, or the
  server behind this machine's network drives), read by the space of what it
  serves; up to 80 machines are tried, and the report says how many more
  were left; an account that lets the key in but answers nothing (limited to
  one command) is said to be so.

## v1.71.1 (December 2026)

- **The Console on a new install:** opentelemetry-api 1.46.0, a new
  release, changed a function that FastAPI 0.165 calls on every request, so
  a Console installed with both answered every page with an error. The
  `console` extra now keeps opentelemetry-api below 1.46 until FastAPI
  follows. A Console already running is unaffected, as long as it still has
  an earlier opentelemetry-api.
- The link to "what it finds by itself" in the setup wizard's page works.

## v1.71.0 (December 2026)

- **What NØMAÐ finds by itself** (`nomad init --look`, and the wizards):
  before asking anything, `nomad init` looks around, read only. Here: its
  names, cores, memory, GPUs, Slurm (the cluster's name, accounting,
  `PrivateData`, your accounts), storage attached here and the servers
  behind network drives, groups that list people, a mail server running
  here, cron and user services, a free port, the Kerberos realm and
  directory that `krb5.conf` and `ldap.conf` name. The machines your account
  knows (`~/.ssh/config`, `known_hosts`, network drives' servers), tried with
  your key alone and only where their host key is known already: a Linux
  workstation, a storage server (TrueNAS or ZFS, Synology, QNAP), a cluster's
  login node with your Slurm accounts, a Mac (not read yet). People: a lab's
  name from your full name, and people with the same full name under another
  username on that cluster, offered for `[usernames]`. `--counts` says
  numbers instead of names; `--json` gives it as data. "My own lab" now
  starts every question from it (Enter keeps what was found); a cluster's
  setup takes Slurm's own name for it, a mail server running here, and ends
  with what else was found (Slurm hiding jobs, the campus sign-in)
  ([Setup Wizard](setup-wizard.md#before-the-questions-what-it-finds-by-itself)).
- **A storage server without ZFS** (a Synology, a QNAP) is read by its
  volumes' space, with POSIX `df -kP` so BusyBox's df answers too.

## v1.70.0 (December 2026)

- **One person, several usernames** (`[usernames]` in nomad.toml): someone
  with another username at a site (a student `jd123` on another school's
  cluster, `jdoe` on the lab's machines) is one person. The hub files that
  site's rows under their name as it merges them, in the columns that hold
  usernames only, and only for that site; so their own pages in the Console
  show their work there, their PI sees them once among the lab's members, and
  reports count them once. When the Console acts at that site as them (a
  job, their files), it asks as their username there. A change to
  `[usernames]` copies each site it touches whole once at the next sync.
  Without it, the hub merges as before. `nomad sync` names an entry it can't
  use; `nomad config check` counts them
  ([One person, several usernames](config.md#one-person-several-usernames)).

## v1.69.1 (December 2026)

- **Admin > Shell on a phone:** swiping in the terminal scrolls back through
  what the shell printed (the terminal library scrolls only with a mouse
  wheel), with a glide after a flick; in a full-screen program (`less`,
  `top`, an editor) a swipe sends the arrow keys, as a wheel does. While a
  shell is open the page is the terminal: it fills the screen down to the row
  of keys a phone lacks (now one row, sliding sideways), and shrinks when the
  keyboard comes up, so the prompt stays in view. Computers are unchanged.

## v1.69.0 (December 2026)

- **A shell in the Console, for administrators** (Admin > Shell): a terminal
  in the browser on the machines `[console.shell] machines` names, as each
  one's admin account, directly or through another machine (`root@hpc3 via
  admin@labhead1`). Off unless `enabled = true`. Each administrator sets up a
  key of their own for it once, kept on the hub locked with their Console
  password; every shell asks the password again, and the key, unlocked in
  memory for that one login, is offered to ssh by a one-key agent of the
  Console's own (never on a command line, in the environment, on disk or in a
  log). Each machine's admin account takes the key only from the hub, with no
  forwarding; host keys are checked strictly against a file of the hub's own.
  Each wrong password is emailed to staff (no names); three in a row rest the
  page for 15 minutes. Administrators only, never while viewing as someone;
  one shell each; it ends when closed, after 15 minutes with nothing typed,
  after 4 hours, at sign-out and when the Console restarts. The audit log
  notes who opened each shell, where, when and how it ended; what is typed is
  never recorded. On a phone, a row of the keys its keyboard lacks. The page
  says, for each machine, whether it takes your key, without your password.
  Behind Apache, the terminal needs one `ProxyPass` line
  ([A shell in the Console](console-shell.md)). The Console's packages now
  include `cryptography`.

## v1.68.4 (December 2026)

- **Where staff start in the Console** is the site's choice:
  `[console] staff_start = "home"` opens on Home, their own work, as everyone
  else does; `"overview"`, the clusters, stays the default. Overview stays in
  the menu. The Console reads it on every page (no restart).
- **GitHub's checks and the release** run on the versions of GitHub's own
  steps made for Node 24 (Node 20 is gone from GitHub's machines), and build
  the Console's pages with Node 22.

## v1.68.3 (December 2026)

- **The weekly incremental vacuum gives back all the free room.** On Python
  3.11 it gave back one page of a database's free pages a week, not all of
  them (the way it was run stopped after its first step there). It now runs
  to its end on every Python.
- **nomad finds itself without the `which` command**, which some systems
  (Rocky's containers among them) don't have.
- **The tests pass on GitHub's checks.** Some had taken for granted that they
  ran as root, at a time of day well past midnight, with the Console's
  activity log already made in the home folder, or one copy at a time; each
  now holds as root or not, at any hour, in a fresh account.

## v1.68.2 (December 2026)

- **The Console on a phone.** An address the Console has no page for (an old
  link, or one a browser reloads after a sign-in elsewhere) opens one's start
  page instead of an empty one. Text boxes are 16 px on phones, so an iPhone
  no longer zooms in when one is tapped and stays zoomed. The lists of jobs
  running and waiting (My jobs, a lab's jobs, Jobs, and the two lists on
  Submit a job) show the job, its state and its button on a phone, with how
  long and where on a line under its number; a job opened under its row is
  as wide as the screen, and anything wide in it scrolls in its own box.
  Words for screen readers in a table no longer make a page wider than the
  screen. Computers see every column, as before.
- **The tests.** `pip install -e ".[dev]"` now brings what the whole test
  suite needs: the Console's packages and scikit-learn (for the tests of
  `nomad train` and TESSERA's bridge), so GitHub's checks run them too.
- **`nomad-hpc[all]`** names this package (it named "nomad", another project
  on PyPI), and brings the PDF reports and the Console as well.

## v1.68.1 (December 2026)

- **`zpool status` read right.** A finished scrub's date was cut from the
  wrong words on current ZFS ("21 with 0 errors on Fri Nov 27 …"): it is the
  date now, and the scrub's error count is recorded too (it never was). A
  pool's read, write and checksum errors come from its own row, not from any
  degraded disk's (a missing pair of brackets), and shortened counts (1.2K)
  are read. `nomad diag storage` shows them.

## v1.68.0 (December 2026)

- **The Console comes with nomad**: `pip install "nomad-hpc[console]"`, then
  `nomad console serve` (127.0.0.1:8000 by default), and `nomad console
  service --apply` to keep it running and starting with the machine (a
  systemd unit for the account itself, or a crontab line), with no root. It
  reads the nomad.toml nomad reads (`NOMAD_CONFIG` names another) and the
  hub's combined database, or this machine's own where there is no hub.
- **My own lab.** `nomad init` first asks what is being set up. "My own lab"
  is for a lab's PI who runs NØMAÐ for their lab from one of its machines,
  as a normal account: the lab's name, who is in it, its other machines and
  storage (each tried over ssh), a condo node, alerts. It writes nomad.toml,
  adds the collection to the crontab, starts the Console, and makes an
  invitation link for the PI (administrator) and each person in the lab
  (docs/own-lab.md).
- **Invitations**: a one-time link with which someone sets their own Console
  password, within a week (Settings > People, or `nomad console invite
  USERNAME`). Only the link's hash is kept.
- **`nomad lab condo-check`**: what the PI's own account sees on the cluster
  where the lab has a condo, read only and in counts: whether a key signs in
  with nothing typed, the jobs it can see (its own, others', the lab's
  account's), whether the PI coordinates the lab's account, the condo's
  nodes, whether cron or `scrontab` may run there; then which way the
  condo's data can reach the lab.
- **A lab's people listed in nomad.toml** (`[collectors.groups.lists]`) for
  machines with no group of their own: members like a group's.
- **The site's own words**: `[console.branding] username_word` ("username"
  by default; "NetID" where a university says that) and `staff` (who looks
  after the Console; default: `[support] team` + " staff"). The settings that
  carry an institution's or a lab's names are listed together in the
  configuration docs.
- **Staff's side of a help request is "staff"**, in nomad and the Console
  (`tell_staff`, `letter_to_staff`). Older names and older records still
  work.
- **The wizard no longer offers a Slurm cluster over SSH** from a separate
  machine, which wrote a host that Slurm's collectors never used: it says
  that a cluster is read on the cluster itself, and that the machine can
  gather it as a hub.
- Two condo tests read the clock and went stale with the calendar; they now
  run as on the morning after their month.
- Eight places the current ruff flags, tidied (no change in what they do).

## v1.67.1 (November 2026)

- **A job that asks for more than twice the memory it uses is no longer
  "Good".** Under half its request, the memory score is the peak's share
  × 1.3 (a peak at 35% of the request scores 46, Developing; under 31%,
  Needs Work); from 30% it scored 65-85 before. 50-90% stays the best band.
- **nomad's memory advice lands in that band**: the peak × 1.5 (it was × 2
  for a job that asked too much), rounded up to a value people type by the
  Submit page's steps (up to 4G by 512M, 16G by 1G, 64G by 2G...) instead of
  a ladder that doubled from 4G to 32G. Advice could put a peak at a quarter
  of the new request; now it is at 50-75%. The advice across several runs
  takes their 95th percentile × 1.5 (it was × 2).
- The proficiency docs' memory formula and rubric say what the code does.

## v1.67.0 (November 2026)

- **Jobs on lab machines.** A job script can be sent from the Console's
  Submit page to a lab's workstation with no scheduler, as the person, and
  started there at once by the machine's `nomad-gate` (`[console.machine_runs]`,
  off by default; docs/lab-machine-jobs.md). No queue: a job starts now or the
  page says why. nomad's jobs on a machine together hold at most a share of its
  cores and memory (half by default); each runs on cores of its own at the
  lowest priority, is stopped past its time or its memory, and writes its
  output beside its script. A job may ask for GPUs: each is given whole, to one
  job at a time, never one something else computes on now, and the job sees
  only its own. The page lists the person's jobs there, with the end of each
  one's output, and stops one.
- **A machine has its say**: its gate starts jobs only with `nomad-gate serve
  --runs` (`nomad-gate install-key --runs`), and never where Slurm is.
  `nomad gate test --run` starts nomad's own small test job on a machine,
  sees it running from another connection, and stops it.

## v1.66.0 (November 2026)

- **No site's names in nomad.** Help texts, examples, defaults, code
  comments, tests and the example settings name made-up clusters (hpc1,
  hpc2, interactive1, the hub...), people and labs instead of the site
  nomad was first run on. The folder of a validation run's results, which
  listed people's usernames, is removed.
- **Request numbers are `REQ-0012` by default** (`[console.tickets] prefix`;
  it was the name of one site's center). A site whose numbers read
  otherwise keeps them by setting `prefix` to theirs. Emails and help say
  "research computing" where they named that center.
- The old dashboard finds GPU nodes by their GPU readings, not by one site's
  node names; the bundled demo kits' recorded runs are said without the site
  they ran on.
- **`nomad analyze` reads the disk collector's readings** (it read the NAS
  collector's table, which has no path, and failed), and fits a curve to
  every reading of the window: it took the rate and the acceleration from
  the last three readings, which a few gigabytes of noise turned into a disk
  "full in 1.6 days". It says which paths it has readings of when the one
  asked for has none.
- **The demo has lab machines' sessions and disk readings**, so `nomad edu
  me`, My activity's lab machines and `nomad analyze` have something to
  read; `nomad notices mail --db DB` says what the weekly emails would say
  from such a database (never with `--send`).
- The setup wizard says where people see nomad: the Console, on the hub;
  `nomad dashboard` is this machine's own page. A hub named `hub` is "the
  hub" in a sentence, not "the hub hub".

## v1.65.0 (November 2026)

- **Advice never asks for fewer cores than the most any of the jobs used.**
  Over several jobs the advice took the value most of them needed, so jobs
  asking for different numbers of cores, most using one and one using ten,
  were told to ask for one core: the email said "most used about 1.5, at
  most 10" and then "ask for 1". Now the value is at least the most any of
  those jobs used (GPUs the same), and when that is what they asked for or
  more there is nothing to ask less of: My activity shows the finding, and
  the weekly email says nothing about it. The email says the most in cores
  ("at most 3 cores") and, where it differs much from the usual, that the
  value is as many as the most any of these jobs used.
- **A GPU that doesn't report its power is stored as not read**, never 0 W:
  nvidia-smi says "[N/A]" for cards without a power sensor, and nomad stored
  0.0 for the draw and the limit. Energy leaves 0 W readings out (those
  stored before too), so such cards are estimated instead of counted as
  drawing nothing; `nomad status` says "n/a".

## v1.64.1 (November 2026)

- **People's sessions on lab machines keep where each one ends and begins**
  when they are thinned past 13 months. 1.64.0 kept each session's last
  reading every 15 minutes, which could hide one session ending and the next
  beginning in the same 15 minutes: a check on a copy of a hub's database
  found the impact report's sessions merged and their processor time lower.
  Now every reading around such a place is kept too, and around a gap longer
  than 15 minutes or a reading missing a counter, so the sessions
  (`nomad.workstation_sessions`), their length, processor time and most
  memory stay exactly as they were.

## v1.64.0 (November 2026)

- **Keep rules, part 2**: the tables reports read over terms and years keep
  every reading for 13 months (`report_detail_days`, 395), so a term report,
  a condo report or a year's figures read every reading of any period that
  began in the last 13 months. After that they keep one reading every 15
  minutes (`sample_minutes`), as it was taken: cluster nodes' state (by
  whole checks of the cluster, so an outage still shows), GPUs, a machine's
  processor and memory, lab machines. People's sessions on lab machines
  keep what makes their length and processor time exact. Sessions on
  interactive servers are then removed where the server's daily totals are
  kept, and programs run on lab machines (read by nothing in nomad) are
  removed. Every report and page reads the same tables as before.
- A rule new to a database waits until `nomad db keep --apply` has gone
  through it there once; `nomad db keep` names those tables, and for each
  with nothing due yet, the day its first readings become due.
- The term report weighs each day's node, GPU and teaching-machine readings
  by the time they cover, so a period with older days thinned and newer ones
  in full gives the same shares and hours.
- The keep rules find a day's rows by their time where an index starts with
  it, rows out of order included.

## v1.63.2 (November 2026)

- **A whole vacuum puts SQLite's temporary copy beside the database.** Left
  to itself SQLite writes it in `/var/tmp` or `/tmp`, often a small
  partition, and a database of a few gigabytes stopped with "database or
  disk is full" though its own disk had room. `nomad db vacuum --full` and
  `nomad db keep` now check for about twice the database's size free beside
  it, and say in plain words why a vacuum wasn't done (nothing changed by it;
  the keep rules' roll-up is kept).
- A job that ran out of memory is never told to ask for less: its advice
  starts from what it asked for (or its peak, when higher), half as much
  again, rounded up (52G gives 96G).

## v1.63.1 (November 2026)

- **Keep rules with a collector writing meanwhile**: 1.63.0 read a day's
  rows, then wrote, and SQLite refuses such a write at once when another
  connection (a collector) is writing ("database is locked", on a site that
  collects every five minutes). Each day now takes the write lock first,
  waiting for the collector, and a day still refused is tried again. A run
  stopped part way goes on from the day it got to.

## v1.63.0 (November 2026)

- **Keep rules, part 1** (`nomad.keep_rules`): full detail for 90 days
  (`detail_days`), then less detail kept for good, in the same tables. CPU
  busy per core and disk activity per device: an hour's averages per core
  (device) for a year (`hourly_days`), then a day's. Lab machines' mounts:
  what each day was (its last run, each mount's last reading and last
  trouble). Collector runs: a count a day in `collection_log_daily`, and each
  collector's first run. Jobs, groups, alerts and usage are never trimmed.
- `nomad db keep [--apply] [--no-vacuum]`: the first time by hand (a table
  with more than `keep_max_rows` rows due is taken out of the change log,
  so the hub copies it whole; then the database is vacuumed); after that
  the databases collector goes through it once a day.
- `nomad db status --sites` lists what each site found at its latest
  reading (a database removed since was still listed from before).

## v1.62.0 (November 2026)

- **The weekly email, laid out**: formatted (HTML) with a plain copy;
  numbered notes, each with what NØMAÐ saw, the jobs, what to ask for
  instead (the `#SBATCH` line in a box, the value in words), what to do and
  why; jobs that stopped within a minute or ran short first, asking for too
  much last; a job array named once with its tasks counted ("array 13212
  (15 tasks)"); what jobs used said as most jobs' use and the longest, so
  the value to ask for makes sense. `nomad notices mail --html FOLDER`
  writes each one's formatted copy to look at.
- **Asking for far more time is told only when it made the person wait**:
  their jobs' waits against other people's jobs of the same size on the
  same partition, in the same days, that asked for about the time they ran
  (`[notices.jobs] time_if_waited`, `waited_minutes` 30, `waited_times` 2,
  `compare_min_jobs` 10). On a quiet cluster it isn't told.
- **nomad's own databases are read without reading them whole**: 1.61.0
  asked each table for its lowest and highest row number in one query,
  which SQLite answers by reading the table (14 GB on the hub, four times a
  day); now two lookups. Sizes over 1,000 GB say TB. `nomad db status`
  says when there are readings but no growth yet.

## v1.61.0 (November 2026)

- **nomad watches its own databases**: the `databases` collector (on by
  default) reads each one every 6 hours: its size, the free space inside it
  and on its disk, and the rows each table writes a day; the readings go to
  the hub, and the Console's Infrastructure page shows every site's (Console
  fix 143). A database that grows more in a day than 1 GB and 4 times its
  usual day raises an alert (`database_growth`).
- `nomad db status [--tables] [--sites]`; `nomad db tidy [--apply]` removes
  old copies (only when the live database holds everything nomad keeps that
  they hold) and empty databases; `nomad db vacuum` gives the free space back
  (`--full` once sets a database for incremental vacuuming, which the
  collector then does weekly; the hub copies that site's database whole once).

## v1.60.0 (November 2026)

- **My files open to some labs first**: `[console.files] open = "labs"` with
  `labs = ["kim$"]` opens it, besides staff, to those labs' people: their
  members now and anyone their PI said is in the lab on My lab's check, less
  those their PI said have left or aren't in it; with `active_days` (365 by
  default) only those nomad saw at work that lately (a job on a cluster, a
  session on a lab machine, a login node or a notebook server).
  `active_days = 0` once the PIs have said and the groups follow it.
- `nomad files status [--names]`: who My files is open to, and with labs how
  many of each lab's people and why the others aren't. `nomad files open
  labs 'kim$' [--active-days N] [--apply]` (or staff, everyone, submit, off)
  sets it, with a copy of the file before.
- Needs the Console's fix 142 to let them in; an older Console keeps it to
  staff.

## v1.59.2 (November 2026)

- License tries on a cluster's nodes: `[collectors.license_tries] machines =
  "slurm"` tries every node Slurm knows (asked again at each round, so a
  condo node added later is tried too), less `skip = [...]`, over ssh as
  the account nomad runs as (`ssh_user`). `nomad licenses tries setup NAME
  RECIPE --nodes --apply` sets it.
- A folder holding Q-Chem's versions (qcaux and a license, no `bin/qchem`)
  isn't tried as an install.
- The license email says "machines", not "lab machines": a cluster's nodes
  are tried too.
- `nomad licenses add --apply` and `renew --apply` read and keep the license
  at once, so the hub (and the Console's Licenses page) has it after its
  next sync rather than at the collector's next reading.

## v1.59.1 (November 2026)

- `[[collectors.license_tries.programs]]` `min_version` is the whole version:
  `"6.4"` leaves out Q-Chem 6.1, 6.1.1 and 6.3 (1.59.0 read only the first
  number, so 6.4 meant 6.0). Once left out, an install's rows go at the next
  try, and the license email doesn't name it again. `nomad licenses tries
  setup NAME RECIPE --min-version 6.4 --replace --apply` changes it.
- `nomad licenses remind`: each program line names the install too (a
  machine with three installs of one version was named three times alike).

## v1.59.0 (November 2026)

- **Whether licensed programs run on the lab machines** (`nomad.license_tries`,
  the `license_tries` collector, docs/licenses.md). Twice a day, on each
  workstation a site collects from (over the ssh its workstation collector
  uses), a tiny job with each install of each program listed, as an
  unprivileged account in a folder under /tmp removed after. Q-Chem first
  (`recipe = "qchem"`, `min_version`): a node-locked license refuses a
  machine added after it was made, and its file can't say which machines it
  covers. Kept per machine and install: runs, license refused (expired on a
  date; this machine isn't in the license), doesn't start (its setup points
  at a folder not on this machine), still running, failed: in nomad's
  words, never the program's keys or ids. `nomad licenses tries` (the hub:
  every site's), `tries now`, `tries setup NAME RECIPE --min-version
  [--apply]`. The daily license email says each change once: a program that
  stops running on a machine, one that runs again.

## v1.58.1 (November 2026)

- nomad-gate `jobs`: each job's partition, and the cores and GPUs it asked
  for (squeue `%P %C %b`, after the fields there were), so the Console's My
  jobs now shows where a job runs and what it asked for before nomad's next
  reading (Console fix 140). Not its memory: squeue's `%m` is per core for a
  job sent with `--mem-per-cpu`, without saying so. A line of the first eight
  fields is still read.

## v1.58.0 (November 2026)

- **Copying between machines** (`nomad.submit.copies`, docs/files.md; the
  Console's fix 139: Copy to...). A file or a whole folder of theirs copied
  from one machine to another by the hub, as the person on both, through
  each machine's gate: read in pieces, each checked, written in pieces, each
  whole file's sha256 checked before it is put in place. It goes on with the
  browser closed and after a Console restart; a file there already is
  skipped, replaced or kept beside ("name (2).ext"); too big
  (`copy_max_gb`) or too many files (`copy_files_max`): rsync instead; a
  busy machine waited for, one that doesn't answer asked again, then
  stopped, to start again from where it stopped; Cancel between pieces.
  `[console.files] copy, copy_max_gb, copy_files_max, copies_at_once`.
- **Lab workstations as My files' machines, with the gate alone**:
  `[[console.files.machines]]` (name, host, gate_user, gate_jump, folders,
  groups, workstation). Who may use one: staff, and the members of its lab
  as nomad's workstation collector knows it (or `groups`).
  `install_nomad_for_users.sh` with `NOMAD_GATE_ONLY=1`: nomad's own files
  without its libraries, no bin/nomad; `nomad-gate install-key` lets the
  hub's key in where there is no bin/nomad. The gate checks itself without a
  bin/nomad beside it there.
- nomad-gate: `tree` (what is under a folder, for copying it); `mkdir` says
  when a folder is there already (`exists`, `folder`).
- `nomad gate test --machines` (or `--site` one of them): each lab machine's
  gate, as the person (no jobs asked there); a folder listed too, from 1.58.0.

## v1.57.1 (November 2026)

- `nomad licenses add` without `--no-renew` lists a license as being
  renewed again. Click 8.3 reads a flag whose value is False as False when
  it isn't given, so with it every license was added with `renew = false`:
  listed as not being renewed, and never reminded. `--no-renew` and
  `--no-sudo` are plain flags now. An entry added that way is put right by
  adding it again with `--replace` (the kit's licenses_site.sh does).

## v1.57.0 (November 2026)

- **Writing to someone about their data unchanged for a year**
  (`nomad.storage.cold`, docs/storage.md; the Console's fix 138: Write to
  them). The email a person gets, for staff to read and change before it
  goes: to them, a copy to their faculty sponsor (the PI of each lab they
  are in, unless they lead one) and to Research Computing; each place with
  how much of theirs hasn't changed in a year, their storage page, what
  they can do; replies to whoever sent it and to Research Computing. Sent,
  it is kept whole and their cases move to "contacted" (opened where there
  was none). Thirty days on (`quiet_days`), if the data is still there, the
  list and the weekly email say to write again. `nomad storage cold letter
  NETID [--as NETID] [--send]`; `[console.cold_data] storage_link`.
- `nomad.directory`: a person's first name, for a greeting.

## v1.56.0 (November 2026)

- **Licenses: when each ends, and the center reminded before**
  (`nomad.licenses`, docs/licenses.md; the Console's fix 137). Each machine
  reads its own licenses where the software keeps the date -- Posit's
  `license-manager status` (through one sudo line), FlexLM license files
  (the first feature still in force; a renewal's new file read with the
  old), a Gurobi license file, a web certificate, a command's output, or a
  date typed in (`never` for perpetual ones) -- a few times a day (the
  `licenses` collector, `[[collectors.licenses.items]]`), keeping only the
  date and a few words. The hub lists every site's (`nomad licenses`) and
  emails the center once for each reminder (`[licenses] remind_days`, 60,
  30, 14, 7 and 1 days by default), for a license that ended lately, one
  that can't be read for two days, and a machine whose readings are three
  days old; `renew = false` keeps a license listed without reminders.
  `nomad licenses find | add | renew | read | remind | timer`. Nothing
  changes a license.
- The old example's `[[collectors.licenses.servers]]`, read by nothing, is
  gone; `nomad config check` says so where it is still written.
- `[console] size_units` ("decimal", the default, or "binary") is in
  nomad.toml.example.

## v1.55.0 (November 2026)

- **My files: moving files from the browser** (`nomad.submit.files`,
  docs/files.md; the Console's fix 135). A person puts files of theirs on a
  cluster (dropped on the page, or chosen) and takes them back, as
  themselves, through the cluster's nomad-gate: in pieces of 8 MB, each
  checked, the whole file's sha256 checked before it is put in place, never
  over a file unless they say Replace, never a hidden file or folder. A
  break costs nothing: it goes on from where it stopped. Up to 2 GB a file
  by default; past that, the page gives the rsync (and scp) command with the
  cluster's login host. `[console.files]`: open, max_mb, piece_mb, folders,
  only_in_folders, and per cluster its folders and login host.
- `nomad-gate`: `put`, `put-status`, `put-cancel` and `get` (only with
  `serve --edit`, as saving scripts); a piece goes on as the bytes it is
  (`remote.call(..., data=)`); two files move at once on a cluster's
  account, the rest of the gate's requests never kept waiting by them; a
  file's pieces in the middle aren't logged one by one.
- `nomad gate test` tries moving files as the person where editing is on,
  leaving nothing behind.

## v1.54.0 (November 2026)

- **Ask: help requests from the Console** (`nomad.help_requests`,
  docs/help-requests.md; the Console's fix 134). A request gets a number from
  the account requests' sequence (`REQ-0042`), what it is about, the person's
  message and the context they chose after reading it in full (their job as
  nomad read it, the end of its output from its cluster as them, their
  storage, the page they came from). The center is emailed with the number in
  the subject, the person gets a copy, and the conversation is kept: their
  messages, the center's answers (emailed), the center's notes (staff only).
  Kept in lab_check.db; `[console.help]` for the addresses, a person's mail
  domain, review_to and the rate.
- **The computing center's name is the site's**: `[support] team` ("Ask
  RC"; default "Research Computing"), used in the Ask page, its emails and
  the Console's hints; nothing of one institution in nomad.
- `nomad.tickets`: the kind "help".

## v1.53.3 (November 2026)

- **A job array's later tasks no longer count its age as their wait.**
  Every task of an array carries the array's submission and eligible time,
  so an array sent five weeks ago whose tasks run a few at a time has tasks
  that start today "eligible" for five weeks. On two clusters, nearly all
  the hours the lab figures counted as waiting for room in a month were
  such tasks. Now a wait counts an array once, by its first task: in the
  condo reports and My lab, the job facts (labs, sites, courses, a person's
  own), the Submit page's typical waits and the long-wait insight
  (`nomad.db.jobkeys.later_task_sql`, the rule in one place). A later task
  waited for room only from when nomad saw its array wait for room, and is
  otherwise not a job an idle condo could have taken (left out as "array
  pace").
- **The Slurm collector keeps an array's waiting reason on its tasks.** A
  task's own row has no reason (squeue lists an array's pending tasks as one
  range, 123_[5-9%2]); when a task first appears it takes the reason the
  range had at the last reading, and since when nomad saw it wait for room:
  an array held by its own limit (JobArrayTaskLimit, as many at a time as
  it allows) is told apart from one that waited for the cluster, from now
  on.
- The Submit page's typical waits count from when each job could start, as
  the other figures have since 1.13.

## v1.53.2 (November 2026)

- **A job array counts once in the median wait**, by its first task: the
  wait until the array began. Its later tasks start at the array's own pace
  (as many at a time as it allows, or as its own tasks free the nodes), and
  each carries the array's eligible time, so a five-week-old array's task
  that starts today counted five weeks of waiting: one such array had made
  a partition's median look like five weeks. The jobs started still count
  every task.

## v1.53.1 (November 2026)

From the dashboard's first morning on real data:

- **The median wait counts from when a job could start** (its eligible
  time, as the condo figures count it): time spent waiting for another job
  to end, or for a start time it asked for, is not waiting in the queue.
  One such job had made a partition's median look like weeks.
- **The dashboard**: the tiles show the value now (from Prometheus's first
  read) and say "no data", not "none", when there is none; a single number
  shows alone, not under its query; the collectors tables are wider, site
  first; charts with a line per node don't list every node under them
  (hovering does, the slowest clock first); its link goes to the metrics
  page of the docs.

## v1.53.0 (November 2026)

- **A Grafana dashboard for `nomad metrics`**: `nomad metrics dashboard`
  prints it (`--out FILE`), for Grafana's Dashboards > Import or a
  provisioning folder. It asks which Prometheus and which sites; rows for
  sites and collectors, nodes, CPU clock and power, GPUs, queues and
  filesystems; lines are not drawn across missing readings.
- **`nomad_node_power_watched`**: 1 when a node's board was read, 0 when it
  can't be read from the system (no `/dev/ipmi0`, or ipmitool failing
  there). Such a node was counted in `nomad_readings_too_old`, which it
  isn't: it is read in time, and its supplies aren't seen.
- **A power reading counts 20 minutes longer** (the power collector's
  `max_age_minutes`): the root helper writes its file on its own cron, so a
  reading can be that old when the collector stores it.

## v1.52.0 (November 2026)

What nomad knows, for Prometheus and Grafana: `nomad metrics`.

- **`nomad metrics`** prints, in Prometheus's text format, each site's last
  pull and each collector's last run and last success; each node's
  condition (up, draining, drained, down), cores and cores allocated, CPU
  clock against what it should give, and the problems its board reports
  (power supplies, voltages, fans); each GPU's use (DCGM's measure only),
  memory, temperature and power; each partition's pending and running jobs
  and the median wait of the jobs that started in it lately; each
  filesystem's size, use and free space. Nothing about one person: no
  user, job or lab label.
- **Gaps instead of old figures:** a reading counts until its next one was
  due, plus `grace_minutes`; then it is left out, so a collector that
  stopped shows as a gap in Grafana, and `nomad_readings_too_old` says how
  many were left out where.
- **`nomad metrics --summary`** counts only (no node, partition or path
  names); `--catalog` lists each name and what it is; `--out FILE.prom`
  writes the page for node_exporter's textfile collector.
- **`nomad metrics serve`** answers Prometheus at `/metrics`, only with
  `[metrics] enabled = true`; on an address other hosts can reach, only
  with `token_file` (a bearer token: `nomad metrics token --apply` writes
  one, never printing it). `nomad metrics service --apply` runs it from
  systemd. See [Prometheus metrics](metrics.md).

## v1.51.0 (November 2026)

What a year of jobs said about why they fail: most failures stop within
a minute, the costly ones run out of time or memory after hours, and
whether a person's last job failed says more than what a job asks for.

- **The weekly note tells three more things.** Jobs that ran out of time or
  memory, or came close (at least `short_min_jobs`), with the value to ask
  for instead from the person's own jobs. Jobs that stopped with an error
  within a minute of starting (at least `quick_min_jobs` on a cluster in a
  week), by job ID, with what usually causes that and where the job's
  output says which. And, for someone new to a cluster (`new_days`) most
  of whose jobs there haven't completed, that this is common at the start
  and that Research Computing will look at a script with them. Settings in
  `[notices.jobs]`.
- **A job's first minutes are kept** (`[collectors.job_live]`
  `early_minutes`, 30; `early_keep_days`, 90): each reading of a job while
  it has run that long or less, in `job_early`, no names, to learn whether
  early readings tell which jobs will run out of memory or time.
- **Training sets the models beside a simple rule:** warn about a job when
  the same person's last job did it (the dataset carries, per job, what that
  last job did: numbers only). In every test: how often each model, warning
  about the tenth it ranked first, would have been right and how much it
  would have caught; the rule's figures and each model warning about as many;
  and whether any is good enough to warn people (`warn_right`, 0.8;
  `warn_caught`, 0.5). `nomad ml status` says each in those words.

## v1.50.0 (November 2026)

A fairer test of TESSERA: whether a result holds beyond one holdout, beyond
a few people's job arrays, and for people the models never saw.

- **`[ml.train] thin`** (0: all): of the jobs one person submitted on one day
  with the same request, at most this many, the same ones each time; before
  `max_jobs`, so the newest `max_jobs` reach further back.
- **`rolling`** and **`rolling_days`** (0: off; weeks): each of the last
  periods held out in turn, both models trained again on what ended before
  it; no later job, and none running or waiting, in TESSERA's network.
- **`people_folds`** (0: off; 2 to 10): new people. Everyone dealt into
  groups (the busiest first, each to the group with the fewest jobs); each
  group's held-out jobs tested on models trained on everyone else's earlier
  jobs. Only group numbers leave the hub.
- Per test: sizes, how often the outcome happened, each model's AUC and the
  95% range of their difference (with `compare`, without partition and
  cluster too); over the tests, each model's mean AUC and how often the
  difference was clear of zero. `nomad ml status` prints them; Data
  readiness shows them with Console fix 131.
- **`nomad ml preview`:** what a request would be sent now, in counts: the
  jobs and when they ended, how many people and how much the busiest weigh,
  each target, each test's size. Nothing is sent or trained.
- The summary kept on the hub goes three levels deeper (the tests' ranges
  were cut off).
- `nomad ml status` says "left most of their cores idle" for the idle target
  (it said "wasted their time").

## v1.49.1 (November 2026)

The lab check, ready to go to PIs in the middle of a term.

- **A reminder waits a week after the lab's last email** (`remind_gap_days`,
  7, in `[console.labs.check]`). Reminders fall on days counted from the
  check's opening, so a lab first emailed later (once `review_to` is cleared
  mid-term, or a lab new to the check) got its opening one day and the
  reminder the next. Now: the opening, a reminder a week later, the next one a
  week after that or on its own day if later, none after the check closes.
- **`nomad lab check mail --counts`:** how many emails are due today, openings
  and reminders, for review or to the PIs, with no lab or name.

## v1.49.0 (November 2026)

Alerts that say what is real, and are mailed when it matters. hpc1, one
week of November: about 100 alert emails, 24 of them CPU clock dips of 15 to
90 minutes on nodes running every core.

- **The CPU clock of a busy host** is judged against what it gives busy
  (load per CPU 0.5 or more): the median of its own busy readings and of the
  busy hosts alike, else its CPU's rated clock (or 60% of its top clock),
  below `busy_min_fraction` (0.4) in `[alerts.clock]`. With every core at
  work a CPU runs far below its top clock, and lower on heavy vector code:
  hpc1's Xeon 6230Rs, 3,970 MHz idle, about 2,700 busy, dips to 1,420, none
  of it a brake. A brake (hpc2's 400 of 3,700 MHz) is still found at any
  load; the message says "under load (0.95 per CPU)".
- **What may pass on its own waits** (`[alerts.wait]`, minutes by source or
  source.kind; defaults: CPU clock 60, heavy use of a login node 30; critical
  never waits), and **what keeps coming back is mailed**: the `recur_times`-th
  (3) episode within `recur_days` (7), saying when the earlier ones were and how
  long each lasted, once in `recur_days`. Every episode is kept
  (`alert_episodes`, 90 days), mailed or not; `nomad alerts` says of a
  condition not mailed yet that it is waiting.
- **What an alert says:** a CPU clock alert names the jobs running on the node
  (job ids); heavy use of a login node says how much ("python, ~4 cores,
  sustained; 2.3 GB"); each alert ends with the Console's page for it (a node's
  timeline, Policy watch, Alerts) where nomad knows the Console's address
  (`[alerts] link`, else `[notices] link`). People are named only with
  `owners_in_alerts`, as before.
- **A person's weekly note** names the jobs it is about: "5 of your last 5
  completed jobs (job IDs 4521, 4519, ... and 3 more) asked for more memory".
- The Console's part is fix 130: Alerts > Now shows what nomad sent in the
  last 7 days, still seen or over.
- tests/test_release_1490.py.

## v1.48.3 (November 2026)

- **Policies in the Console** (`[[console.policies]]` in nomad.toml;
  `nomad.config.policies`; docs/config.md): research computing's policy
  documents, each a file the Console serves (PDF, HTML, Markdown or text, at
  most 25 MB, only the files listed) or a link, with a title, a line on what
  it covers and its date. `nomad console policies` lists them and says what
  is wrong with any (no such file, not readable by every account, an
  unknown key); `nomad console policy TITLE --file PATH | --url URL
  [--about] [--updated] [--remove] --apply` writes one with nomad's careful
  edit (a backup, nothing else changed; the same entry again changes
  nothing). The Console's Help > Policies is its fix 129.
- **Term reports:** a run for every lab takes away the term's earlier files
  of a lab that gets no report now, so the folder holds only this run's
  (mail always went from the run's own); "under 1 core-hour", not "under 1
  core-hours".
- tests/test_release_1483.py.

## v1.48.2 (November 2026)

The term reports, as the first run of Fall 2026 so far read on a real hub:

- **No report about nothing.** 52 of 66 labs had run no job and got a report
  only for the space they held, most of it under 1 GB (an empty home folder's
  worth). A lab with no job all term now gets one when it holds at least
  `term_min_space` (`[report.labs]`, default 1 GB; `0` for any space). Named
  with `--lab`, or opened by its PI in the Console, it is written anyway.
- **What the failed share is of.** It is of the jobs that ran to an end, so
  "6 jobs ended, 80% failed" was 4 of 5, with one cancelled. The command now
  says "6 jobs ended; 4 failed of the 5 that ran to an end (80%)", the report's
  tile "4 failed, 1 cancelled", and the tables' note says what is left out.
  Counts of jobs have their thousands separators.
- **Under 1, not 0.** A lab whose jobs ran a few seconds each showed 0
  core-hours beside 158 jobs ended; it says "under 1" now (hours are kept to
  four places).
- **Someone in two labs.** The summary says how many people are in more than
  one of its labs, and that the rows add up to more than the clusters' use;
  the command too.
- tests/test_release_1482.py.

## v1.48.1 (November 2026)

- **A GPU job's advice from the work its GPUs did.** When GPUs average 15–40%
  real activity, the advice was always one GPU fewer than asked: four GPUs
  that together did less than one GPU's work were told to ask for three. Now,
  when the average is the job's own GPUs, the advice is the fewest GPUs that,
  kept 70% busy, would do that work (never more than one fewer than asked),
  and the job's page says how much work that was. Otherwise one fewer, as
  before.
- **What the GPU average covers.** It is every GPU on the job's node(s) while
  it ran (Slurm doesn't say which GPUs a job had). `nomad edu explain` (and
  the Console's job page) counts them (`nomad.db.jobkeys.gpus_during`); when
  the node has more GPUs than the job asked for, the job's page says the
  average covers them all.
- docs/proficiency.md: the GPU section as nomad scores it now.
- tests/test_release_1481.py.

## v1.48.0 (November 2026)

- **Each lab's term report** (`nomad usage-report labs`; docs/lab-reports.md):
  for the PI who leads each lab, what the lab used over the term that ended,
  as usage policies promise each sponsor. Core-hours, GPU-hours, jobs and how
  they ended, the median wait, how much of the cores and memory its jobs
  asked for they used, by cluster and for each member by NetID; the lab's
  storage on each server and how it changed; the term before, for
  comparison. Research computing gets a summary with a row per lab. Labs and
  members are the lab check's ([console.labs]), a lab of its PI only
  included; labs that hold condos get the monthly condo report instead
  (`term_condo_owners = true` adds them). Terms are `[report.labs] terms`
  (default Fall 08-25, Spring 01-10, Summer 05-10); `--term current` writes
  the term so far, never sent; `--from`/`--to` any period. Delivery is the
  condo reports': HTML email with a PDF, JSON kept, review_to first.
  `nomad usage-report labs timer --apply` makes and mails them on the first
  day of each term.
- `nomad.lab_check.labs(..., alone=True)` keeps labs of their PI only.
- tests/test_term_reports.py.

## v1.47.1 (November 2026)

- **What each compute node's memory holds** (`node_disks`, `memory = true`
  by default; table `node_memory`): the collector's login to each node, every
  half hour, also reads `/proc/meminfo`. Slurm's `FreeMem` is MemFree, which
  counts the file cache as used, so a node left idle after a long job read as
  nearly full: n001 showed 82% in use with nothing allocated and a load of
  0.2. Total less MemAvailable is what programs hold; the cache is kept
  apart. A node's timeline draws "Memory in use by programs" from it, in
  place of the cache-counted line, where it is read. The Console's Nodes page
  uses it in fix 116.
- tests/test_node_disks.py: a node answering here now gives its memory too.

## v1.47.0 (November 2026)

- **Which jobs** (`nomad edu me`, the Console's Recommendations and My
  Activity): each recommendation carries the jobs it was found in, newest
  first, at most 50 (`jobs`): each one's ID, site, partition, name, when it
  ended and how, its score, and what it asked and used for that dimension
  (`asked`, `used`, `unit`; for GPUs `busy_pct`). A "Jobs that failed" card
  lists the jobs that failed. The text output names the first five ("Jobs:
  4521, 4519 … and 3 more"). From a user meeting: people wanted to know
  which of their jobs a card meant.
- **The time limit counts a quarter** (`[edu.weights]`): an overall score (a
  job's, a person's, a week's, a group's) is the dimensions counted by their
  weights, CPU, memory and GPU 1, I/O 0.5, the time limit 0.25. Before, all
  counted the same, and a generous limit, which mostly makes the job itself
  start later, pulled the overall down as much as idle cores or memory, which
  keep others waiting. Every overall is worked out when it's shown, so the
  history moves with the weights. `nomad config check` says what's wrong
  with an `[edu.weights]` table. Each issue carries its dimension's `weight`;
  `nomad edu me --json` has `weights`.
- **Time Limit** (was Time Estimation): "Ran 1h of the 1d 0h it asked for
  (4%). A limit closer to how long it runs lets Slurm start it sooner, in a
  gap between other jobs; the limit doesn't change how fast it runs." A
  job stopped at its limit: "Stopped at its time limit (1h) before it
  finished". docs/proficiency.md had the time score's old formula; it now
  has the bands the code uses.
- **Cores and memory first**: within a cluster and partition, a "Jobs that
  failed" card, then the dimensions that count fully, then those that count
  less (I/O, the time limit), each by severity.

The Console's part is fix 114 (the jobs under each card, linked to their
pages; the cards that count less under "Also worth a look"; the weights said
wherever an overall is explained).

## v1.46.0 (November 2026)

- **Cores left idle** (`idle`, now asked by default with failure): a
  completed job of 2 cores or more that ran 5 minutes or more and was
  measured, which on average left more than `[ml.train] idle_threshold`
  (0.5) of the cores it asked for unused. These are the jobs the
  Recommendations judge for cores, judged the same way, matched to
  job_summary as they match it. Time unused (`waste`) stays available: at the
  first site it was trained for, half the completed jobs used under 1% of the time
  they asked, and 89% counted as wasted even at 0.9, so its AUCs said little.
  Each of idle and waste carries its spread (what share of the cores or the
  time the jobs used), counts only.
- **Ranges** (`[ml.train] bootstrap`, 1000 resamples): the 95% range of each
  model's AUC and of the difference between them, paired (the same held-out
  jobs for both in each resample), on all columns and without partition and
  cluster.

## v1.45.1 (November 2026)

- **A fair comparison.** The first run on real jobs had the logistic
  regression ahead of TESSERA for failure (AUC 0.87 against 0.59). TESSERA
  had been handicapped: partition and cluster reached it as plain numbers,
  and its default similarity (simpson) cuts each feature into three
  equal-width bins. Both models now get partition and cluster as one column
  per value, and TESSERA's similarity is set in `[ml.train.tessera]`
  (`similarity`, default `euclidean` on scaled features; `n_bins`;
  `k_neighbors`). On made-up jobs where partition decides failure, TESSERA
  went from 0.70–0.81 to 0.92–0.96, level with the logistic regression.
- **What partition and cluster carry** (`[ml.train] compare`, default true):
  each model is also measured without them, and the logistic regression with
  them alone.
- **The spread of used time**, for choosing `waste_threshold`: how much of
  their asked time the completed jobs used, at the tenth to nine tenths of
  them, and how many count as wasted at 0.5, 0.6, 0.75 and 0.9 (counts only).
  On the first run 99% counted as wasted at 0.6, so waste's AUCs meant little.
- Training worker: two passes asking at the same instant never both take the
  same request; `nomad ml work`'s lines reach the journal as they are said
  (line-buffered under systemd), without matplotlib's font-cache notices;
  docs/ml-training.md puts the worker's environment in `/opt/nomad-ml`,
  since SELinux keeps a system service from running programs in a home
  folder.
- Data readiness's recommendation points to Train… (or `nomad ml ask`)
  rather than only `nomad train`.
- `nomad facts node`: on a cluster whose Slurm doesn't allocate memory
  (SelectTypeParameters without `_Memory`), the memory series carries a note
  saying so, which the Console's node timeline shows, instead of the
  "Memory allocated" line simply being absent.
- The hub keeps a training result's summary six levels deep (it kept four,
  which would have dropped 1.45.1's comparisons).

## v1.45.0 (November 2026)

- **Training the model from the Console** (`nomad.learn`; `nomad ml`;
  `[ml.train]`, `[ml.worker]`; docs/ml-training.md). An administrator asks on
  Data readiness; a worker with a GPU asks the Console every 5 minutes over
  HTTPS with its own key (`nomad ml work`, `nomad ml timer`), takes the
  request, trains TESSERA (tessera-ml 0.3) and a logistic regression, and
  sends back how well each ranked the newest jobs (held out: given to TESSERA
  as unknown, learned from by nothing) and the scores of those and of the jobs
  running or waiting. Predicts failure and waste. What leaves the hub: per
  job, only what Slurm was asked, as numbers, and what became of it; never a
  person, job name or ID, partition or cluster name. Requests and results in
  ml.db (beside lab_check.db). One request at a time; a run not heard from in
  `stale_minutes` is given up. `nomad ml check` on the worker says what the
  Console answered and whether TESSERA can train there (its version,
  PyTorch's, the GPU). The worker never follows a redirect, so a sign-in page
  in front of the Console is said, and never sent the key.
- **Advice about size from jobs that completed** (`nomad edu me`, the
  Console's Recommendations and My Activity, the job notices). Cores and GPUs
  are worked out from jobs that completed, memory from those that completed or
  ran out of memory, time from those that completed or reached their limit: a
  job that failed early used little because it never got to its work, and
  three such jobs had been enough to advise "52 cores → 2" and "12 days →
  2:30". Each issue carries how many of the place's jobs completed and how
  many failed (`completed_jobs`, `failed_jobs`). Where most of the measured
  jobs on a cluster and partition failed (at least 2), a "Jobs that failed"
  card (`failed`) leads that place's cards instead of advice to ask for less.
- `nomad config check` no longer calls `[console.labs] accounts` an unknown
  setting: the account requests' table (1.42.0) was always read.

## v1.44.0 (November 2026)

- **Request numbers, as a ticket system's** (`nomad.tickets`;
  `[console.tickets] prefix, digits`). Every account request has a number,
  REQ-0012: on the PI's card, first in the subject of both emails (so a
  reply keeps it), on the Admin page and in the log. Requests made before
  keep theirs (#12 is REQ-0012). The numbers are one sequence, kept in
  lab_check.db, which other kinds of request will share.
- **Finding a request**: `nomad lab accounts list --find TEXT` and `show
  REQ-0012`; by its number, or a NetID, a name, a lab or the PI who asked.
  `close` takes the number too.
- **The account-requests report** (`nomad lab accounts report --since
  --until [--cluster] [--json | --csv]`): the requests asked in a period and
  what became of each account as of now, in all, by cluster, lab and month;
  days from asked to made (median, 9 in 10 within, longest, and which); what
  is still to make now and the oldest. `--csv` is one row per account for a
  spreadsheet (text a spreadsheet would run as a formula is kept as text).
- **Data unchanged for a year, one list with its cases** (`nomad.storage.cold`;
  `nomad storage cold`; `[console.cold_data]`). Everyone holding at least
  `min_tb` unchanged a year on a path, on every scanned server (copies
  apart), with their last job, labs, PIs and what the lab check said of
  them. Each can become a case (REQ-0013, the same sequence) that moves from
  to contact, contacted, moving it, to moved or kept (and why), with notes.
  No alert for each person: a weekly email to Research Computing (`digest
  --send`, `timer`) says first any path nearly full with data on the list,
  then what is new, the open cases and those not updated lately.
- **Usage report, section 15: accounts asked for by PIs**, read from the
  requests (lab_check.db, where `[console.labs.check] db` keeps it, else
  beside the database): requests, labs, PIs and
  people counted, accounts made, not made, withdrawn and still to make,
  days to make them, by month. No lab, PI or person is named; run as the
  account the Console runs as (lab_check.db is its own), else "not measured".

## v1.43.0 (November 2026)

- **Acting on an interactive server's sessions** (`nomad.interactive_admin`;
  `nomad interactive sessions|stop|clear|restart`; four actions, on sites).
  Suspend a person's RStudio session (Workbench's own `suspend-session`: R
  saves it, and it comes back when they next open RStudio), stop their
  Jupyter server or kernel as them, clear every session idle so many hours,
  restart RStudio or JupyterHub. Each is a dry run unless applied, does only
  what sudo already lets the account do (asked first with `sudo -n -l`),
  checks that the process is that person's session and the very one looked
  at, and is logged. Restarting JupyterHub says how many people's servers it
  stops, and needs that number. Off until `[actions] interactive = true`.
  The Console's part is fix 104.
- **When each session was last busy** (`interactive_state.busy_at`): the
  interactive collector keeps it, for what `clear` calls idle, and writes it
  for the hub in `interactive_idle` (a row for each open session, changed
  only when it is busy again), so the Console shows how long each session
  has been idle.

## v1.42.0 (November 2026)

- **A lab's PI asks for accounts** (`nomad.account_requests`; `nomad lab
  accounts`). On My lab, a PI types or pastes NetIDs, addresses or names, or
  gives a table (CSV, tab-separated, Excel), and picks the clusters. Before
  anything goes to Research Computing, nomad says who each one is from the
  campus directory: found, with their name; several people of that name
  (the PI picks); not found; already has an account there (nomad has their
  jobs, logins or groups); already asked for. The request is emailed to
  `notify`; research computing closes each account, made or not made and why, and the PI
  is emailed (review_to while set). Every request and close is kept, with
  who and when: a record for a center with no ticket system. nomad makes no
  account itself. The Console's part is fix 102.
- **The campus directory, as a service account** (`nomad.directory`;
  `[directory]`). Through `ldapsearch`, over ldaps only, with the password
  in the nomad account's own file and handed over in a file deleted after,
  never on a command line. Only a person's NetID and name are read, and only
  of what a PI typed.

## v1.41.0 (November 2026)

- **One node over a window** (`nomad.facts.node`; `nomad facts node SITE
  NODE`). What Grafana answers with a query, answered once: a node's cores
  allocated and load, memory allocated and held, GPUs busy (DCGM), GPU
  memory and temperature, the hottest CPU or board sensor, the CPU clock as a
  share of its top speed and the fullest local disk, at one step for the
  whole window; and what happened on it: drained, draining, down and back
  (Slurm's reason for staff), gaps in the readings, jobs started and ended,
  out-of-memory kills, power events, alerts and declared maintenance, with
  a summary in sentences. Staff see every job on the node and whose; anyone
  else their own, the others counted. The Console's node timeline (fix 101)
  reads it, and a local AI model will.

## v1.40.0 (November 2026)

- **The gate through another host** (`gate_jump` in a site's
  `[[hub.sites]]`; `nomad gate jump-key`). A cluster the hub reaches only
  through another host (hpc3, through labhead1) can have the Console's
  Submit page and live jobs too: the gate's own key, with the same strict
  settings, opens a forwarded connection to the cluster's ssh on that host
  (`ssh -W`), and its line there allows nothing else (no terminal, no
  command, forwarding only to the cluster's address, from the hub's). The
  hub's own ssh settings are still never used. Tried against real sshd: the
  gate answers through the jump; the jump key gets no shell and can forward
  nowhere else.
- **How often the hub reads the sites, from nomad.toml** (`[hub]
  sync_interval_minutes`; `nomad sync timer`). `--apply` writes a drop-in
  for nomad-sync.timer: every that many minutes, two minutes after the
  five-minute marks the sites read themselves on. `nomad config check` says
  when the value isn't minutes that divide an hour. Five minutes (from
  twenty) costs no storage and about 2% of one of the hub's cores; a job that
  started shows as running in the Console within minutes.

## v1.39.1 (November 2026)

- **The weekly email, as people read it.** What is alike is one note: the
  times of one kind of login-node use (five shown, the rest on My
  activity), or one kind of asking for too much over a person's partitions
  with an `#SBATCH` line each; why it matters and the better way are said
  once a note, not under every entry (a week's email had the same paragraph
  eight times). Sizes and times in words ("asked for 1 day; they used about
  50 min", "32 GB", "8 cores") instead of "2988.5 seconds" and "4903.61 MB";
  the reason lines are the email's own, without contractions. The subject
  counts notes.
- **sshd-session is what a login node is for.** Newer OpenSSH (9.8+) runs
  each login and transfer as `sshd-session` (and `sshd-auth`): skipped like
  `sshd` and `scp`, on My activity and in the email.

## v1.39.0 (November 2026)

- **A weekly email to each person about their own use** (`nomad notices`,
  docs/notices.md). Once a week at most, and only with something new: what
  of theirs a login node's monitoring caught (1.38.0), and a pattern of jobs
  asking for far more than they use (most of at least 5 jobs on a
  partition, high or critical), with the better way and a link to My
  activity. Never the same thing twice (a jobs pattern again after 30 days
  if it still holds). On for everyone by default: a person turns it off on
  My activity in the Console (Console fix 96), an admin for them with
  `nomad notices set NETID off --apply`. Accounts only for a course are left
  out (`courses = true` includes them). Review first: while `review_to` is
  set every email goes there; people get them only once `[notices]
  review_to = []` (report.toml's review_to holds them until then; the lab
  check's never decides them). `nomad notices mail [--send]`, `nomad
  notices timer [--apply]` (Mondays 09:10 from systemd). The record is
  `notices.db` beside the combined database.

## v1.38.0 (November 2026)

- **Heavy use of a login node, told to the person.** What the per_user
  collector flags on a login node was read only by the admins' insights
  brief; the person who ran the work never heard of it. `nomad edu me` now
  ends with "On the login nodes": what ran, on which cluster, when, for how
  long and how much, why it matters on a machine everyone logs in to, and
  the better way (Submit a job, an `srun` session, a build or an archive
  inside a job), without blame. The Console's My activity and Home show the
  same (Console fix 95). What is told is set in `[notices.login_node]`: one
  program holding half a core or more for 15 minutes, someone's programs
  together keeping two cores busy or holding 32 GB, one program holding
  16 GB, a large transfer; never the 10%-for-5-minutes rule (a `pip
  install` reaches it), and never programs that move data in or out (`scp`,
  `sftp-server`, `rsync`, `sshd`). One entry per program run, the last 30
  days, local time. `nomad config check` says what is wrong in the section.

## v1.37.0 (November 2026)

- **A site watches its hub.** The hub said so when a site stopped
  answering; nothing said so when the hub itself stopped (its disk died one
  night, and every page showed that evening's data until someone looked).
  Each time the hub reads a site it now leaves a note there (its name, when
  it read), and after each collection the site's own nomad checks: a hub
  that read it regularly (twenty times over a day) and has not for
  `[alerts.hub] after_minutes` (60; three of its usual intervals when that
  is longer) is said so through the site's own alert backends, source
  `hub`: a warning, critical after a day, once, again when worse, then
  every `reminder_hours`. Only silence the site saw counts: after its own
  outage the hub has the time again. A hub silent for a week is taken as
  retired. Starts a day after the hub and the site are on 1.37.
- **Declared maintenance**: `nomad maintenance start SITE --until WHEN
  --reason WHY [--from WHEN]`, `nomad maintenance end SITE` (both show what
  they would do; `--apply` does it), `nomad maintenance` (now, coming,
  lately). SITE is one of the hub's sites, `all`, or `hub`. While a site's
  window lasts, and `[hub] maintenance_grace_minutes` (60) after it, the hub
  holds every alert it raises about that site, and the site's own nomad
  holds its alerts too (the hub tells it at once, and with each read;
  `[alerts] maintenance_hold = false` at a site keeps them coming; the hold
  lapses a day after the hub's last read). What still holds afterwards is
  raised then, as news, with when the window ended; what came and went
  during the window is not sent afterwards. For `hub`, the sites don't
  report the hub as silent. A window always ends (`--until`, at most `[hub]
  maintenance_max_days`, 14); one per site at a time. The windows are kept
  in `maintenance.json` beside the hub's combined database.
- `nomad sync` says what is in maintenance; its "not synced" alerts name
  their site, so one in maintenance is held.
- The Console may ask for them: actions `maintenance` (what is declared),
  `maintenance.start` and `maintenance.end` (a dry run unless applied, as a
  node's drain).

## v1.36.0 (November 2026)

- **`nomad lab check names --set`**: the PIs' names for the lab check's
  email, found and asked for in one command. nomad looks for each missing
  name on the system, read-only: the account's full name, then the
  directory without a login (`[console.labs.check] directory`, else the
  system's ldap.conf; an anonymous `ldapsearch -x`, never a password). It
  shows what it found for you to keep, asks for the rest one at a time (a
  name, Enter for later, or `-` when the group is not a lab: it goes to
  `[console.labs] not_labs`), shows the change, and writes it only when you
  say so, with nomad's careful edit of nomad.toml (a backup, owner and mode
  kept, nothing else changed, never over someone else's edit). It also
  says when nomad.toml can be read by anyone on the machine.
- `--from FILE [--apply]`: the answers from a file (the names table, or
  lines `NETID,First Last`); `--no-lookup`: ask only.
- **`nomad lab check name NETID First Last [--apply]`** for one PI later
  (`First | Last` for a last name of more than one word; `--remove`).
- New setting: `[console.labs.check] directory` (`"auto"`, `false`, or
  `{ uri, base, id }`).
- nomad.toml edits can write inline tables (`{ first = "Maria", last = "de la Cruz" }`).

## v1.35.5 (November 2026)

- The lab check's email: "Nothing happens automatically. Our team reviews
  your answers before making any change." (was "Nothing changes
  automatically: we make only the changes your answers ask for.").
- `names` in `[console.labs.check]`: a name left empty (`netid = ""`, a
  list not filled in yet) is as if not there, without a note; `nomad lab
  check names --missing` lists it.

## v1.35.4 (November 2026)

- **The lab check's email reads as a letter** to the lab's PI: "Dear Dr.
  Smith," (the name from `names` in `[console.labs.check]`, else the
  account's full name; "Dear colleague," without one), who asks and why,
  what about (a line for the members, one for condo users outside the
  group), where to answer and until when ("Monday, December 14, 2026"),
  and that nothing changes automatically. No contractions, no word said
  twice where once will do. It ends with the Console's `[console.branding]`
  lines (e.g. Academic Research Computing, Office of the Provost, the
  university), as the sign-in page and the condo reports do.
- Subject: "Please confirm the members of the Smith Lab (smith$)";
  reminders start "Reminder:".
- New settings in `[console.labs.check]`: `salutation` ("Dr. {last}"),
  `names`, `signature`, `contact`, `date_format`.
- `nomad lab check names [--missing]`: how each lab's email greets its
  PIs, and where each name came from; `nomad lab check email LAB
  [--reminder]`: a lab's email as its PIs would get it now, whatever has
  been sent (nothing is sent).

## v1.35.3 (November 2026)

- `columbus-water` keeps its first run on hpc1 (9 November, job 89551:
  condos, 1 CPU, 1 s, 121 MB) and what it wrote: the SCF energy
  -76.0253553484, the CI energy -76.2305400880 and the dipole moment
  1.98007125 D, exactly as COLUMBUS's own example has them.
- Its log entry reads what runc 7.2.2 writes (when it started, and the
  energies along the way); its timings list names the programs only.

## v1.35.2 (November 2026)

- **A memory request of 2 GB or less isn't judged** ("not judged", with
  why; no advice): asking 1 or 2 GB is the least anyone usually asks, and
  what it leaves unused is too little to matter on a node. A 2 GB job that
  peaked at 92 MB scored 11 ("Needs Work") before. `[edu] memory_floor_gb`
  sets the floor (0 turns it off).
- Unused memory is said to a tenth of a GB under 10 GB ("3.9GB was unused",
  not "4GB").
- **A Columbus practice run** (`columbus-water`): COLUMBUS 7.2.2's own water
  example (EXAMPLES/FFIELD/h2o-srci, LGPL-3): Hartree-Fock, then a
  single-reference CI with a weak electric field, and their dipole moments,
  in seconds on one core. The folder is the input, as the Columbus template
  takes it; what to look at is in LISTINGS/ and runls.

## v1.35.1 (November 2026)

A practice run is known for what it is (with Console fix 92):

- Its job is named `practice-KIT` (`nomad.demos.kits.mark`): squeue, sacct,
  the hub's records and the Console say what it is. Each copy's
  `README-practice.txt` names its kit (`Kit: NAME`, and `Kit folder:` for a
  site's own).
- The hub tells one from its records (`practice_names`, `practice_label`,
  `practice_row`): a folder named after a kit (`KIT`, `KIT-2`,
  `KIT-YYYYMMDD-HHMMSS`; the hub keeps a job's folder's last two parts only)
  and its job named `practice-KIT` or, before 1.35.1, as the kit's script
  names it. A practice script copied into real work is not one.
- Scores and advice leave practice runs out (`nomad.edu.population`,
  `progress`): they say nothing of anyone's work.
- The gate's answer for one of the person's jobs (`job`) carries `practice`:
  for a job that ran in a practice copy, its kit (a site's own from the
  folder the copy names, once checked as `kits` checks it), what to look at
  in its folder now -- that job's own files first, else the newest -- and
  the kit's recorded run (`practice_of`); `null` for any other job.
- `look()` reads the last 4 MB of a file and 2,000 entries of a folder (a
  named file directly), shows 6 files a pattern and 400 characters of a
  line, and opens only plain files, never through a link.

## v1.35.0 (November 2026)

### New
- **Practice runs from the Console** (with Console fix 91): the gate's
  `kits` (the kits ready at the cluster, with `--kits-dir`), `practice`
  (copy one, as the person, into a new or empty folder of theirs) and
  `mkdir` (a new folder of theirs). `practice` and `mkdir` write: audited,
  and only with the gate's editing on. `[submit.demos] site_dirs` (the
  hub's): each cluster's built kits; `kits` names a site's own kit's folder
  (`from`), for `nomad demos copy --from` where copying from the Console is
  off.
- A kit's job script (`nomad.demos.kits.kit_values`, `job_values`, `mark`):
  the kit's own size, the partition practice runs go to, its choices, and
  two lines under `#!` saying it is a practice run. A choice of the person's
  own is sized as the template sizes it (R's 8 cores; AMBER's one CPU core:
  no GPU, not the GPU nodes); choosing an option's first choice changes
  nothing. A kit may be a gate's description of one (the hub may not have a
  site's own kit). `nomad demos scripts` writes them so too.
- The gate's `practice` and `mkdir` write in no hidden folder; a copy is made
  through folder descriptors and never follows a link; a site's kit folder
  is used only when no one but root, nomad's installer, the person or Slurm
  could have changed it (`kits` says why not, in `problems`); `nomad demos
  build` leaves what it makes writable by no one else.
- **Recorded runs**: a kit's `[recorded]` table keeps one real run of it
  (site, date, module, partition, CPUs, GPUs, run time, CPU time, cores
  busy, peak memory) and, in its `recorded/` folder, what it wrote.
  `nomad demos show`, `look` (and `look NAME --recorded`), each copy's
  README and the Console show it. cp2k-water, gromacs-water, amber-peptide
  (numbers only), r-bootstrap and rfdiffusion-backbone carry their hpc1
  runs of 9 November. A built kit with none takes nomad's; `nomad demos
  build` carries it along.

### Changed
- Submit's "jobs like this one" leave out practice runs (a folder holding
  `README-practice.txt`), unless it is the same folder or script: a
  practice run's size says nothing about real work.
- The kits' "about N minutes" from their recorded runs (CP2K, R, AMBER: 1;
  GROMACS, RFdiffusion: 2). AMBER's look says the last two lines are the
  run's average and how much it varied.

## v1.34.1 (November 2026)

From the practice runs' first runs on hpc1 (9 Nov):

- `[submit.demos] partition` and `gpu_partition` (a name, or `{ site =
  partition }`): where practice runs are sent, so they don't wait behind
  long research jobs (hpc1: the condo guest queue).
- amber-peptide: a box pmemd.cuda accepts (16 A of water around the
  peptide; the GPU code refused a smaller one), and 100 ps.
- gromacs-water: 2 ns, about a minute and a half on an A40 (100 ps took 7 s).
- rfdiffusion-backbone: RFdiffusion keeps its noise schedules in the job's
  folder (`inference.schedule_directory_path`); its own folder in the
  container is read-only, so a run without it fails. The template's run line
  needs the same for everyone's jobs (docs/demos.md).

## v1.34.0 (November 2026)

### New
- **Practice runs** (`nomad demos`, docs/demos.md): kits of small inputs,
  known to work, that show a newcomer how a job runs: how it is sent, waits
  and runs, what it writes, and where its time, memory and cores are read.
  Their results mean nothing for research, and their size says nothing about
  what a real calculation needs: every kit and every copy says so.
- Kits that come with nomad, fitted to one site's job-script templates: Gaussian,
  Q-Chem and ORCA (benzene), Molcas and CP2K (water), NAMD on CPUs and on a
  GPU (a box of water, made by scripts/demos/make_namd_water.py and checked
  with OpenMM), R (a bootstrap), Python (pi from random points), RFdiffusion
  (one backbone); GROMACS (a box of water) and AMBER (a peptide in water),
  whose inputs a site makes once with `nomad demos build`.
- Each kit is labelled: open source, free for academic use, or needs a
  licence (it runs only where the HPC has one). A kit's input is the
  template's, so a practice run runs the way real work will.
- `nomad demos list | show | copy | look | build | check | scripts`; `[submit.demos]` dirs,
  bundled, into. A copy is made as the person, in a new folder, and never
  writes over a file.

## v1.33.1 (November 2026)

### Fixes
- **Lab membership check:** a condo two labs share made each lab's PI one
  of the other's too (leepatel: patel answered for lee$, and lee for
  patel$). A condo's owners now answer only for a group with no PI of its
  own (`members = "group:chemlab$"`).

### New
- `[console.labs.check] not_sites`: sites whose groups the check leaves out,
  members, condos, jobs and to-do alike. On a teaching server an
  instructor's group holds their course's students, which a PI is not the
  one to answer for (say, `not_sites = ["interactive1"]`).
- Each person's last job on any cluster, beside the question, most recent
  first, on My lab and in `nomad lab check show`. Members with no job in a
  year who were in the group before that can be marked as having left at
  once, with what to do with their data (`nomad.lab_check.record_many`; the
  Console's fix 90); each answer can still be changed after.

## v1.33.0 (November 2026)

### New
- **Lab membership check** (`nomad lab check`, docs/lab-check.md). Once a
  term, on dates `[console.labs.check] opens` sets, each lab's PI is asked on
  My lab who is still in the lab: each member of its group (still here, has
  left with what to do with their data, or not in the lab), and each person
  who used its condo without being in its group (in the lab, or a guest).
  The answers become research computing's to-do a cluster at a time: take someone out of a
  group, put someone in one, a leaver's data with where it is and how big,
  labs that didn't answer. A group change is done once nomad's groups
  reading shows it; the rest is marked done with a note. Emails when the
  check opens and reminders, to review_to while it is set
  (`nomad lab check mail --send`, `nomad lab check timer`). The answers are
  kept in lab_check.db beside combined.db, with a log of every change.
  nomad changes no group, account or file itself. A condo's owners answer
  for its group; a Console administrator may answer for a PI (kept as
  such). Off until `opens` is set. The Console's pages come with its fix 89.

## v1.32.2 (November 2026)

### Fixes
- A job's memory peak for a job of many tasks at once. Slurm's MaxRSS is the
  peak of a job's largest task, not of the job: a 40-task MPI job whose
  tasks each held 2 GB of the 100 GB it asked read 2 GB, while it held 80.
  `job_live` now keeps, since each run of a job started, the most all its
  tasks held together at any of nomad's readings (`held_most_mb`) and the
  most its running steps' tasks' own peaks came to, added up
  (`peaks_sum_mb`: while no step has gone unseen, never less than what they
  held at once, wherever Slurm placed them), and whether a step ended or
  came and went between readings (`steps_unseen`). Both figures outlast the
  steps that set them, and count the extern step's memory (processes started
  by ssh into the job's node). Tables made by 1.32.0 and 1.32.1 gain the
  columns.
- An ended job's `max_tasks` is now the most tasks that ran at once: steps
  run side by side (`srun -n1 ... &`) added up, the batch step's shell left
  out while they run unless it held more than 1 GB. Before, it was the most one step ran, so twenty
  one-task steps at once read as one task, and their memory peak (one
  task's) was scored as the job's. Such a job's memory isn't scored now.

## v1.32.1 (November 2026)

### Fixes
- `job_live`: each step of a job counted once. Asked for an array's own id,
  sstat also answers for its other running tasks, so a task asked for by
  its own id as well came back twice: on hpc3, 12266_48 and 12266_81 read
  10.7 and 10.5 cores busy of the 6 asked, twice their 5.3.
- `job_live`: when nothing runs, its table is emptied (a collector that
  collects nothing isn't stored, so rows of jobs that had ended stayed), and
  it is there from the first run.
- `job_live`: the cores kept busy since the last run are no longer held to
  the cores asked for: a cluster that doesn't keep jobs to them shows.
- nomad.toml.example: `[actions]` (agent_key, allow_unrestricted, slurm_as,
  with the sudo lines a site needs) and `[collectors.job_live]` (enabled,
  interval, sstat_as); preemptions, clock, modules and job_live among the
  collectors off unless turned on.

## v1.32.0 (November 2026)

### Features
- **What running jobs use now** (the `job_live` collector, off unless
  enabled): per running job, the cores it keeps busy (now, since the last
  run, and on average) and the memory it holds (now, and its peak so far),
  from `sstat`, run as Slurm's account through sudo (`sstat_as`, by default
  `[actions] slurm_as`). One row per running job (`job_live`), gone when the
  job ends; synced to the hub like any table. For the Console's running jobs.
  On hpc1, one person's job 87790 asked for 350 GB and held 31 GB (`sstat`), while
  Slurm's free memory for its node (the file cache counted as used) said
  726 GB in use.

## v1.31.2 (November 2026)

### Fixes
- `nomad node drain|resume`: where sudo insists on a terminal (`Defaults
  requiretty`, as on RHEL 7), the dry run says so, with the line that lets
  the account's agent through (`Defaults:ACCOUNT !requiretty`); it said "sudo
  would not let ACCOUNT run this ... without a password". Slurm's programs
  and sudo now run without a terminal by hand too (a session of their own),
  so a dry run in a terminal meets what the Console's agent meets.

## v1.31.1 (November 2026)

### Fixes
- `nomad node drain|resume`: the check of the nomad running here no longer
  refuses what lies below a folder only its owner can pass through: hpc2's
  `~/.local` (700) over `~/.local/lib` (775, its group the account's primary group
  with others in it), as pip leaves it under umask 002. Such a folder must
  itself be safe; files below it must still be root's or the account's.
- When sudo wants a password for the change (`sudo -n -l` can't tell
  beforehand), the answer says so, with the NOPASSWD line that would do.

## v1.31.0 (November 2026)

### Features
- **Draining a node and resuming it** (`nomad node drain NODE --reason TEXT`,
  `nomad node resume NODE`; the actions `node.drain` and `node.resume`, for
  the Console's Nodes page): a dry run unless `--apply`, showing the node's
  state as Slurm has it, the jobs running there, the scontrol command that
  would run and whether sudo would let it. Applied, the node is read again:
  Slurm's state decides whether it was done. scontrol runs as Slurm's own
  account through sudo (`[actions] slurm_as = "slurm"` and one sudo line
  that allows these two commands only) or as an account that is a Slurm
  administrator (`"self"`); off until set. Nothing runs when someone else
  could change the nomad that would run it. Slurm keeps the reason with who
  asked ("TEXT (NETID via nomad)"); each change, and each refusal, goes to
  syslog and `~/.local/share/nomad/nodes.log`.
- **Actions that change something:** the catalog's first two. Each is a dry
  run unless its `apply` flag is true (`read_only: false` and `apply` in the
  catalog). New parameter kinds: `text` (a note, passed as one word),
  `caller` (who asked, filled in by the Console or `nomad actions run`) and
  `flag`. The catalog also says `hub_db` and `notes`.

### Fixes
- `nomad facts share`: when every day of other people's use is left out, the
  lab's part of everyone's use is not given (it said "at most 100%"); what
  others held while people waited is said "on the days that can be shown"
  when some are left out.

## v1.30.1 (November 2026)

### Features
- **A lab's quiet condo, said** (`condo_notes`; `nomad facts share`, the
  Console's Cluster use): where a lab's own condo was under 25% busy while its
  jobs that could have run there (no more cores than it has, no GPUs where it
  has none) waited a median of an hour or more elsewhere: the condo, how busy,
  where they waited, and the partition that would have run them.

### Fixes
- `nomad facts share`: "off its condo" only where the lab has one; a cluster
  the lab didn't use is one line ("didn't run on: ...").

## v1.30.0 (November 2026)

### Features
- **A lab's share of each cluster** (`nomad facts share NETID`, the Console's
  My Lab > Clusters): over the last days, the lab's core-hours and GPU-hours
  on its own condo, the shared nodes and other labs' condos, against
  everyone else's and what the nodes could have run (their hours in
  service), and what was left idle; how full it kept its own condo; on a
  condo two labs share, the partner lab's part. Who waited for room while
  the lab's jobs ran on the nodes they could use (off its own condo), and the
  share of the busy cores the lab held then; the lab's own waits, and what
  others held then. A trend by day, week or four weeks, against its own
  condo's capacity when it has one. With `--min-others`, every figure about
  people outside the lab is a sum of days, a day resting on fewer of them is
  left out (and counted), and the window ends at the last midnight.
- **My Lab counts a member's jobs from the day they joined** (`nomad facts
  lab`, the Console's Members): the groups collector's first sight of them in
  the group (first_seen, since 1.11); a new student's earlier jobs are not the
  lab's, here as in its share of the clusters.
- **Node hours over any days** (`nomad.condo.figures.node_hours`): what the
  condo reports count by month, by spans of whole days (node_months is it
  by month, the same figures as before).

## v1.29.0 (November 2026)

### Features
- **A template's options.** A job-script template may offer a few choices
  (`[[submit.templates.options]]`: at most four, two to six choices each, the
  first chosen unless the person picks another): how it runs in parallel
  (threads, MPI, or MPI processes of several threads: `parallel = "hybrid"`
  with `threads_per_task`), which program of a suite, what it does when it
  is put back in the queue. A choice changes only what it names (the run
  line, setup and after lines, outputs, sizes, #SBATCH options). `{tasks}` and
  `{threads}` in a template's lines; `omp = true` exports `OMP_NUM_THREADS`.
  `nomad templates --site S` lists them; `--make ... --choose NAME=N`.
- **Made scripts keep what they printed when requeued** (`--open-mode=append`),
  name the choices made in their heading, read their counts as the job has
  them (`{tasks}` is `${SLURM_NTASKS:-N}`: a job resized when sent runs as many
  processes as it has), and export `SRUN_CPUS_PER_TASK` where threads and
  `srun` meet (a step would otherwise get one CPU). `{mem_mb_each}` is each
  process's share: all of it for one process of threads.
- **`nomad templates --site S --hub --check`**: every script each template can
  make, made; a template that can't be read fails it. One program may have
  one template a site (CP2K: `mpirun` at one cluster, `srun` at another).

## v1.28.1 (November 2026)

### Features
- **A condo two labs share** (or whose lab is in two groups): report.toml's
  `members` names several groups, `members = "group:lee$,patel$"`, anyone
  in any of them its lab's. `nomad partitions --condos` proposes
  `AllowGroups=lee$,patel$` (Slurm admits anyone in either), the condo
  reports count both groups' members as the lab's, and the condo is on each
  group's My lab page. A group named twice, or an empty name, is refused.
  Before, a second group could only be added in the directory, which also
  gives its people the first lab's files.

## v1.28.0 (November 2026)

### Features
- **Guests on condos, and the owners' first claim.** A condo's owners get
  their nodes back from a guest's job through Slurm's own preemption (the
  owners' partition at a higher PriorityTier admitting their lab; a guests'
  partition, `condo_overflow`, with PreemptMode=REQUEUE and a GraceTime:
  SIGTERM, the grace, then back in the queue). Slurm's configuration is the
  switch; nomad follows it. `nomad partitions --site S --condos` checks each
  condo of report.toml against Slurm (the owners' tier and group, every
  other partition on their nodes) and prints the slurm.conf lines that turn
  it on, and the same lines as they are now. Slurm's preemption settings are
  read with the partitions (`slurm_settings`).
- **Whether a job survives a requeue**: `nomad size --requeue job.sh`
  (`--no-requeue`, a log written anew, a program that starts over instead of
  resuming from its checkpoint, steps that fail the second time, files on the
  node's own disk), each with what to change.
- **Where it starts soonest** tells a guest what happens when the owners need
  their nodes, where Slurm preempts.
- **A message when it happens** (`[submit.preemption] notices = true`): the
  `preemptions` collector keeps each preempted job instance and whether it
  came back; the hub emails the person, one message a person a run, each job
  once, only where Slurm preempts that partition.

## v1.27.0 (November 2026)

### Features
- **How fast each CPU really runs when busy** (the `clock` collector,
  `[alerts.clock]`, `nomad clock`). hpc2's node01-03 lost a power
  supply's input on 4 October 2026 and their boards braked the CPUs to about
  400 MHz instead of 3,700: no failure, healthy in Slurm, every job ten times
  slower for a month. Each host runs a short busy loop and reads its CPU's
  cycle counter (no root: perf for that process only; its sha256 rate where
  there is no counter); a reading below half of what it should give (its
  usual clock, hosts with the same CPU, the CPU's top clock), twice in a row,
  is alerted: critical when its power readings show a supply problem too.
  On hpc2, 5 Nov: node02 396 MHz, node51 3,730.
- **Where a job starts soonest** leaves out partitions whose nodes are all
  throttled, says which nodes run slow in the others, and never picks one
  with slow nodes while another has none.
- **A board that can't be read in-band** (no /dev/ipmi0) is NOT WATCHED in
  `nomad power`, not shown as if healthy; the clock alert says its supplies
  can't be seen. Sites whose alerts the hub sends get the clock alerts from
  the hub.

## v1.26.0 (November 2026)

### Features
- **Job scripts for people with none** (`[[submit.templates]]`, the
  `modules` collector, `nomad templates`; the Console's "No script yet? Make
  one", Console fix 81). A template for each program, written once by a site's
  staff in the hub's nomad.toml, says how the site runs it (its modules,
  setup, run line, outputs; Gaussian, Q-Chem, ORCA, Columbus, GROMACS,
  VASP...); the person picks the program, the version and their input (a
  file, or a folder of inputs), and nomad writes the script: text only,
  shown in full, saved as a new file beside the input as them. The versions
  are the modules the cluster really has: the new `modules` collector reads
  `module -t avail` once a day (after `module use` for folders a login
  doesn't add: hpc1's `/usr/local/sw/modulefiles`), copies kept aside
  (`.bak`) left out; chosen first, the template's default, else the
  cluster's, else the highest. A version that runs otherwise (g09, g16)
  gets its own run line. A script with a scratch folder stops at once
  outside Slurm (its `rm -rf` would take the whole scratch folder), and a
  name with a control character, or one that looks like an option, never
  reaches a command. `nomad templates --site S` lists what a site offers
  and what is wrong in a template; `--make P --input PATH` writes one.

### Fixes
- **A fan header with no fan isn't a stopped fan.** hpc3's CPU nodes have
  four fan headers at 0 RPM on every board, and 1.25.8 alerted them (the hub
  had them in `[alerts.power] ignore`). A fan nomad has never seen turning
  is now said in the host's notes, not alerted; one that turned and stops
  still is, also after a read with no reading and across the upgrade
  (1.25.8's rows are judged by their own history). `nomad power`'s label
  for a host is its worst problem after `ignore` and `fans`, not as stored.

## v1.25.8 (November 2026)

### Features
- **Power supplies, voltages and fans** (the `power` collector,
  `[alerts.power]`, `nomad power`): what each server's board controller
  knows, through `ipmitool`: each supply's state and power, the voltages, the
  fans, the board's event log. hpc3's gpu09 ran on one supply from February
  to November with nothing saying so. Root reads the boards (a small
  read-only helper, `scripts/power_root_probe.py`, by root's cron: on a head
  node, itself and every Slurm node over root's ssh); nomad reads its file.
  Alerts for a supply with no input power, failed or failing, redundancy
  lost, one supply carrying the node, a voltage past its thresholds, a fan
  stopped, and new problem entries in a board's log; a threshold of 0 isn't
  one (hpc3's CPU nodes log "0 W below 0 W" at every start). Sites whose
  alerts the hub sends (`alerts = "hub"`) get them from the hub.

## v1.25.7 (November 2026)

### Fixes
- **A CPU's cores are one temperature: their hottest.** Intel's coretemp
  gives each core its own reading (26 a socket on hpc1's Xeons: 1,674
  rows a round, and their hours kept for good). Now one row a chip, `cores`
  ("Cores (hottest)"); migration 29 takes out the per-core rows already
  kept. The package's own reading is still the alert's.
- **An alert with nowhere to go isn't counted as sent.** Raised with no
  alert backend (the hub's `[alerts.email]` was off), it counted as raised,
  so once email was set up it waited for its daily reminder. Now it is
  tried again as a failed send is: 15 minutes later, then 30, an hour...
- **`nomad temps --check --send` always sends** (a test, never counted as
  raised), and says why when it can't: no alert backends, or below
  `[alerts] min_severity`.
- **The GPU collector over ssh** skips what a login prints first (a
  workstation's banner) and logs in as ssh's own settings say unless
  `ssh_user` is set (it forced `$USER`).

## v1.25.6 (November 2026)

### Features
- **Hardware temperatures** (the `temps` collector, `[alerts.temps]`, `nomad
  temps`): what the kernel's sensors read (`/sys/class/hwmon`: CPU, drives,
  integrated GPU), on this host or over ssh: the hosts listed, the
  workstations the workstation collector reads (`workstations = true`), a
  head node's Slurm nodes that answer (`slurm_nodes = true`); each reading
  kept 30 days and each hour's lowest, mean and highest for good.
  The CPU package's own sensor (k10temp Tctl, coretemp Package id) alerts
  when every reading for `sustain_minutes` (3) is at or above `warning` (90
  °C) or `critical` (95), a host's own limits in its own table; sent through
  the collecting host's alerts. `nomad temps` shows each host's sensors now
  and the CPU's last hours, day and night; `--check --warning N --send`
  tests the alert. For peterslabworkstation, whose CPU cooler's fan died.

### Fixes
- **`[alerts.node_state]` and `[alerts.node_jobs]` now apply.** The
  node_state collector read them from its own `[collectors.node_state]`
  table, where nobody puts them, so the defaults always applied.
- **"Your lab's condo" only for its owners and the members report.toml
  names.** Without `members`, nomad took the owners' lab groups, as the
  condo reports do; hpc1's lee$ holds some 170 people (staff, other
  PIs, a demo account), and all of them saw lee1, lee2 and leepatel as
  their own, with no guest limit, for "Fastest start" to take. Now a condo
  without `members` is its owners' own, a guest's for everyone else.
  `nomad partitions --site S --sorted` lists the condos without `members`.

## v1.25.5 (November 2026)

### Fixes
- **Where a job starts soonest showed no estimate on hpc1**: its sbatch
  (Slurm 25.11) says a word between the start time and "using" ("to start
  at 2026-11-03T09:49:39 a using 1 processors ..."), which nomad didn't
  expect, so every partition's row came back as an error with Slurm's line
  in it. nomad now reads whatever Slurm puts there.

## v1.25.4 (November 2026)

### Features
- **Where a job starts soonest** (the Console's Submit page; `nomad.submit.where`,
  `nomad-gate starts`, `nomad submit --starts`): the partitions a person may
  send a job to, in the site's order, each with Slurm's own estimate of when
  it would start there (`sbatch --test-only` on the very text shown, as nomad
  would send it; nothing submitted), the usual wait from nomad's records, and
  why any can't be suggested. The order: the person's lab's condo (its
  owners and members, from report.toml), the shared nodes, other labs'
  condos as a guest (a job within the condo policy's guest limit), and the
  few big-memory nodes last (a job that doesn't need them only with a time
  limit of at most `overflow_max_hours`, and only while more than
  `reserve_nodes` of them are idle). Partitions with the same nodes count as
  one; one that spans nodes of several kinds isn't suggested; the default
  partition always is. Whose condo it is: as the condo reports read
  `members`. What nomad doesn't know it doesn't offer: a node without a
  memory reading, a condo not yet confirmed, a guest partition's nodes
  report.toml lists no condo for (to guests only), a site with no condos
  table in report.toml or a condo whose nodes can't be found (then only the
  default partition, and why). A start
  Slurm puts 7 days or more away (where jobs have no time limits) is "later",
  not ranked by. "Fastest start" takes nomad's pick, never another lab's
  condo unless `fastest_guests`, and never over a partition the person
  chose meanwhile. Run it again asks too (`starts --job N`). Up to 12
  partitions, four at a time, each at most 60 s; an estimate for another
  partition than the one asked isn't taken; the gate answers two at once
  at most (`STARTS_HERE`), so sending is never held up. `[submit.where]` in the
  hub's nomad.toml; `nomad partitions --site S --sorted` shows the sort.
- **Text files edited from the Console**, besides job scripts: a person's
  own `.py .R .m .jl .sh .in .inp .com .gjf .yaml .yml .json .toml .cfg .conf
  .txt .md` (`TEXT_EXTENSIONS`), UTF-8, at most 256 KB, never hidden, no NUL.
  `nomad-gate read --path PATH` gives one (only with `serve --edit`, as
  `save`); `save` takes them too, with every safeguard it has for scripts
  (the text opened, the earlier text kept, the group and access lists, the
  folder as it really is). A file with another name (a hard link) is
  neither read nor saved. `ls` marks them (`text`).
- **A node that fails every job at start** (`[alerts.node_jobs]`, raised by
  the node_state collector): one where, among the jobs that started there in
  the last hour, at least 5 failed within a minute and they are at least 80%
  of them, while the very same work (the array's other tasks, the person's
  jobs of the same name) ran on other nodes and hardly failed there. A node
  that looks idle and healthy to Slurm can take a whole array this way in
  minutes. The alert names a job to look at before draining (an array's last
  tasks without input fail the same way) and how many different works
  failed there. A node already drained or down is left out; the alert names
  no one. A new index on jobs(start_time) (migration 28) keeps the
  minute's look cheap.

### Changes
- **`nomad config check` says a switch written as text** (`edit = "true"`
  is the word true, which nomad never takes for a yes), with the line, the
  table it is in and the fix.
- **`nomad-gate versions` and `recall`** (the earlier texts saving kept) are
  served only with `serve --edit`, as `save` and `read`.

## v1.25.3 (November 2026)

### Changes
- **A job's scores hold against the person only what they could have asked
  less of.** One core is the least a job can ask, and a memory request
  already as small as nomad would suggest can't be smaller: neither is
  "Needs Work" any more ("not judged", with why), and no recommendation is
  the value already asked (a one-minute test job asking 1 CPU and 1G was
  told to ask for 1 CPU and 1G). A job that ran under five minutes isn't
  judged on its CPU use or its time limit (one that ran out of time still
  is). A job with nothing to judge has no overall score (`overall_score`
  null, "Not scored"), isn't stored as a score, and isn't told "all good".
- **Sync alerts count hours by the clock.** How long a site hasn't synced,
  or the combined database hasn't been replaced, was an hour off across a
  change of daylight saving time (45 hours said as 44).

### Features
- **nomad-gate save**: a job script written as the person, for the
  Console's editor. Off unless both sides say so: the hub (`edit = true` in
  the site's `[[hub.sites]]`) and the cluster (`nomad gate install-key
  --edit`, so sshd runs `nomad-gate serve --edit` for the hub's key: with
  it, that key could run code as anyone the gate acts for, so it is the
  cluster's own choice). Only their own job script (a regular file they
  own, not a link, beginning with `#!`, as the new text must; no hidden
  part in its path as given nor in its folder as it really is), only over
  the very text they opened (`--sha256`, checked again just before it is
  replaced) or as a new file (`--new`, never over one that is there; it is
  the person's alone, mode 600, since the gate can't know the umask their
  login sets). A script that isn't UTF-8 isn't saved over (the editor would
  change it where it wasn't edited; `show` says `utf8`). The text comes on
  standard input (`--body-sha256` its sha256, at most 256 KB of UTF-8); it
  is written beside the file and put in its place in one step, with the
  file's permissions, group and access lists (POSIX and NFSv4; none taken
  from the folder's default list); the text before is kept first, private,
  in `~/.local/share/nomad/versions` (the last 20 of each script, ids in
  UTC; never through a link nor a folder someone else owns):
  `versions` lists them, `recall` gives one back. Each save is in the
  gate's syslog with the sha256 before and after. `nomad gate test` says
  whether saving is on, on each side.
- **Pressure stall information** (`pressure` collector, on by default):
  how much of the time work on a host waited for CPU, memory or I/O
  (/proc/pressure: "some" and "full", over 10 s, 1 and 5 minutes). Where
  the kernel has it off (RHEL and Rocky leave it off: boot with `psi=1`),
  it says so (`pressure_status`) and records nothing, until the host is
  booted with it.

## v1.25.2 (November 2026)

### Changes
- **sbatch reads what nomad sends on its standard input.** The text the
  Console showed (or nomad's local-scratch script, which carries a script's
  text) goes to sbatch itself, never as a file of nomad's that someone could
  change before sbatch reads it (`/dev/stdin` before the job's arguments when
  it has some). So the Console sends from accounts set up as they are on
  hpc1, where `~/.local` is writable by everyone's group: 1.25.1 refused
  them. nomad still keeps its record of what it sent (private, in
  `~/.local/share/nomad/staged/`) and notes which record each job came from
  by its cluster and number (`staged/jobs/CLUSTER.JOBID`, with the job's
  folder and when it was sent, checked against Slurm's record of the job),
  for `--again` and past runs: Slurm keeps no file name for a script it read
  on its standard input. A record it can't keep is said, not a reason not to
  send.
- **Who else could run programs as the person** is said when the Console
  shows a script (`show`'s `warning`, after the script's own): the first of
  their home folder, their login files and `~/.local` that others could
  change, with the `chmod` that closes it. Not refused: it is open with or
  without the Console, and nothing is said once it is closed.
- From the Console, Slurm's programs (`sbatch`, `scontrol`, `sinfo`, `sacct`,
  `sacctmgr`, `squeue`, `scancel`) are found once on the person's login PATH,
  before any runs, and run by their full paths; nothing runs when one could
  have been put there by someone else (it, a folder above it or a link on the
  way to it is another account's -- not root's, the person's, nomad's
  the installing account's or Slurm's -- or others may write it). `nomad size` takes the gate's `--via console` too, and the gate's
  own steps go through `nomad-gate exec`. By hand, as before.

## v1.25.1 (November 2026)

### Changes
- **What the Console shows is what it sends.** A job sent from the Console
  carries the sha256 of the script text the person was shown (`--sha256`);
  the gate refuses a script that has changed since ("look at it again"),
  `nomad submit` checks it once more, and sbatch is given nomad's own copy of
  that text, never the path: the local-scratch script, else a private copy in
  `~/.local/share/nomad/staged/` that knows the person's own script (so the
  job is sent again from theirs). A folder others can change no longer stops
  a job being sent from the Console (on hpc1 every `/scratch/USER` is
  writable by everyone's group): the gate says so instead (`show`'s
  `warning`), with the `chmod` that closes it. The script is read once and
  that text is what is sized, staged and sent; nomad's own folder for its
  copies is made private, and a send is refused while a folder above it
  (`~/.local`, the home folder) can be changed by others. `keep()` always
  writes its copy anew.

### Features
- `nomad-gate job --job N`: one of the person's jobs -- Slurm's view of it
  now (`scontrol`), its accounting (`sacct`: steps, memory, CPU time) and the
  end of its output, read as them; someone else's job is refused. For the
  Console's job details.

## v1.25.0 (November 2026)

### Features
- **nomad-gate**: the one way the hub acts on a cluster as a person, for the
  Console's Submit page and Run it again. The hub's own gate key (`nomad gate
  key`) can run nothing but `nomad-gate serve` on the cluster (`nomad gate
  install-key`: `restrict`, `from=` the hub, `command=`); the gate takes a
  short list (`version`, `size`, `submit`, `again`, `jobs`, `cancel`, `ls`,
  `show`), checks every value on the hub, as the cluster's account and again
  as the person, and acts as the person with that account's sudo (`sudo -n -u
  PERSON`), never as root or a system account. nomad runs in the person's
  login environment, from the script's folder; the script must be their own
  file, in folders no one else can change (checked again just before sbatch).
  Each request is logged to syslog; each answer is one line of JSON; at most
  four are served at once. It refuses to serve when anything in its release
  could be changed by anyone but its owner or root (`nomad-gate check`).
- `scripts/install_nomad_for_users.sh` installs `bin/nomad-gate` beside
  `bin/nomad` (same release, switched with it, kept as `.before`).
- `nomad gate test --site S --user U` (is it there, may it act as U) and
  `nomad gate ask --site S --user U OP ...` (one request, its JSON answer), on
  the hub; `submit = "gate"` in a site's `[[hub.sites]]` turns it on for the
  Console.
- `nomad submit --via console` (hidden): the tag says where the job was sent
  from (`via=console`).

## v1.24.1 (November 2026)

### Fixes
- A job sent through local scratch runs nomad's own steps on the node (the
  copy in and back, the checks, Slurm's commands, the node's `python3` and
  `rsync`) without the job's `LD_LIBRARY_PATH` and `LD_PRELOAD`: a cluster's
  login environment can point those at libraries that break system tools (on
  hpc1, `ssh` fails with `undefined symbol: EVP_KDF_ctrl`). The person's
  script gets them back exactly as they were, and so does a job it sends
  through nomad's `sbatch` stand-in.

## v1.24.0 (November 2026)

### Features
- `nomad submit` runs a job on one node **through its node's local scratch**,
  by default. nomad sends its own small script in place of the person's; on
  the node the job copies its folder to `/localscratch/USER/job_JOBID`
  (private, locked while the job lives; after checking the node keeps room),
  runs the person's script there, then copies **only what is new or changed**
  back to the folder it ran from (as if it had run there), checks every file it
  copied (sha256 on both sides, read back from the server), and only then
  removes the local copy. What doesn't check out stays on the node, the `.out`
  says so, and a job that had succeeded ends with exit 75. What changed in the
  folder while the job ran is never undone: the job's version of such a file
  goes in `nomad-conflicts-JOBID/` (exit 75), and a file both only added to
  (a log, a table of rows) gets the job's new lines after the others'.
  - Before the time limit (`--signal=B:USR1`, 10 minutes, less for limits under
    an hour) the job stops the program, copies back, then waits for the limit
    so Slurm still records `TIMEOUT`; `scancel -b -s USR1 JOB` stops it the same
    way any time. Cancelled or preempted jobs keep part of `KillWait` for the
    program, the rest for the copy back.
  - What a stopped job leaves on a node is brought back by a small job it sends
    pinned to that node (`nomad-recover-JOBID`, after it ends) or by the
    person's next staged job there, only once its lock is free, and always into
    a folder of its own (`nomad-recovered-NODE-TIME/` in the job's folder):
    nothing recovered overwrites anything.
  - Sent as it is, saying why: jobs on several nodes, arrays (unless
    `--localscratch`), limits under 30 minutes, scripts that `cd` out of their
    folder or send jobs themselves (sbatch, workflow tools), folders over 50 GB
    (`NOMAD_STAGE_MAX`), the home folder itself, no `#!` or DOS line breaks,
    `--wrap`/`--test-only`/heterogeneous jobs; on the node, no `/localscratch`,
    no `python3` or no room: it runs where it is.
  - `--no-localscratch` / `--localscratch`; `NOMAD_LOCALSCRATCH=off` (a site or
    a person), or another folder with `{user}`. The node needs only its own
    `python3` (and uses `rsync` where there is one): the script carries
    `nomad/submit/stage_helper.py` (stdlib, Python 3.6+).
  - nomad's copy of the script is kept in `~/.local/share/nomad/staged/` and
    names the person's own, so `nomad submit --again` and past-run comparison
    still use the person's script; the tag gains `stage=l`. See
    docs/submit.md, "Through local scratch". No database change.

## v1.23.0 (October 2026)

### Features
- The `auth_failures` and `setuid_new` signals (failed `sudo`/`su` per account,
  and a person's setuid/setgid files) can now be read **unprivileged**, by the
  probe itself, with no root helper and no cron — retiring the only part of the
  watch that needed root:
  - **`watch_auth` (on by default):** failed `sudo`/`su` in the last
    `auth_window_hours` (24), counted per account, read straight from the auth
    log (`/var/log/secure` or `auth_log`) **wherever the collector's account may
    read it** — e.g. where it's group-readable (the collector's account is in `securegrp` on
    one cluster). A no-op, with no error, where the log is root-only. The actor is
    taken from the log's structured fields, matched on the line's head before any
    `COMMAND=` so a command string can't inject a fake account, and `su` to root
    is counted against whoever ran it.
  - **`setuid_roots` (off until set):** the probe scans the directories listed
    (e.g. `["/localscratch"]`) for a person's setuid/setgid files (basename
    only), staying on each root's own filesystem, following no symlink, bounded.
    "New" comes from the finding's first-seen — a file that appears alerts once.
  - The kinds, folding, severities and Console labels already existed (1.20), so
    these just add an unprivileged source. The root helper
    (`scripts/watch_root_probe.py` + `root_report`) still works where root is
    available instead. No database change.

## v1.22.0 (October 2026)

### Features
- The policy watch gains behaviour signals: the tells an AI agent (or a
  careless script) driving the cluster over the user's *own* ssh leaves — which
  look like the user typing to the /proc watch, so the watch reads what was
  done, not who typed it. All read-only, thresholds in the TOML, info/warning
  only.
  - **`heavy` (warning):** a user process holding real CPU — by lifetime
    average (its whole CPU time / its age), so a steady computation shows and a
    brief spike doesn't — of at least `heavy_cpu` cores (default 2), on a
    **login** node only (a compute node is where jobs are meant to be heavy).
    The long-standing "work running on the head node" catch; no root needed.
  - **`job_burst` (listed, not alerted):** at least `burst_jobs` sbatches by
    one user within `burst_minutes`. An array counts as one, so a big array
    isn't a burst; listed rather than alerted because a parameter sweep bursts
    the same way.
  - **`fail_fast` (warning):** at least `fail_fast_jobs` of a user's jobs that
    FAILED within `fail_fast_seconds` — an agent resubmitting what it doesn't
    understand (node failures don't count).
  - **`job_churn` (warning):** the same job name resubmitted `churn_repeats`
    times with cancellations between — a cancel/resubmit loop.
  - Config: `watch_heavy`, `heavy_cpu`, `heavy_min_seconds`, `watch_jobs`,
    `job_window_hours`, `burst_jobs`, `burst_minutes`, `fail_fast_jobs`,
    `fail_fast_seconds`, `churn_repeats` in `[collectors.policy_watch]` (both
    watches on by default; each no-ops where there's nothing to see). The job
    signals read this site's `jobs` table; `heavy` adds `--heavy` to the probe.
    No database change — new `kind` values in `policy_findings`, already synced.
- Console: the Policy watch page labels the four new kinds and names them in
  its intro (nomad_fix_73.py). No new route or scoping change.

## v1.21.0 (October 2026)

### Features
- The policy watch reaches GPU workstations and keys on the GPU. `workstations`
  lists GPU boxes to probe over ssh (role "workstation"); the findings travel
  the same pipeline to the hub and the Console. With `watch_gpu` (on by
  default; nothing where there is no GPU), the probe reads GPU **compute**
  processes with `nvidia-smi` — unprivileged, and never graphics (Xorg, a
  browser), so a desktop's ordinary GPU use doesn't show:
  - `gpu` (listed, not alerted): a GPU compute process, with the memory held,
    whether it is detached (no terminal — the shape of an unattended job) and
    whether it is an AI agent.
  - `gpu_served` (warning): a GPU reachable from the network — it listens on a
    port open to the network, or its account also runs a tunnel/relay/forward.
    The shape of reselling or an open inference server.
  - `gpu_min_mem` (256 MiB) drops a trivial compute context; `gpu_serve_hosts`
    names boxes where serving a GPU is sanctioned (then listed, not alerted);
    `ignore_programs`/`ignore_users` apply as everywhere.
  - Under-claim by design: detached only annotates, never alerts on its own;
    per-process GPU attribution is opaque under MIG or in containers, and a
    GPU another account serves is caught through its account's exposure unless
    the probe runs as root. See docs/policy_watch.md.
- Console: the Policy watch page labels the two new kinds (`gpu`, `gpu_served`)
  and names the workstations in its intro. No new route or scoping change.

## v1.20.1 (October 2026)

### Fixes
- Signals place an alert by what it is *about*, not where it was stored. A
  hub that raises a site's node alerts on its behalf (`alerts = "hub"`, 1.17.3)
  stores them in its own rows (`source_site` = the hub) while naming the site
  in `details.site`; the Insight engine attributed them by `source_site`, so
  the hub's Signals showed another site's "node down" and that
  site's own Signals hid it. The alert signal now reads unscoped
  and places each alert by `details.site`, falling back to `source_site`. No
  database change; the Console picks it up once nomad is upgraded on the hub.

## v1.4.0 to v1.20.0 (April to October 2026)

These releases' summaries were written afterwards from their commits, a
minor version at a time. Each release's own notes are with its GitHub release.

### v1.20.0 (October 2026)
- The policy watch, for the harms named for AI agents, keyed on what happens
  rather than the tool: a process reaching root from a regular account
  (`escalation`, critical); a network service on a compute node; AI-agent
  programs listed but not alerted (using one is not misuse); and a root
  helper (`scripts/watch_root_probe.py`) for failed `sudo` and new setuid
  files.

### v1.19.0 to v1.19.1 (October 2026)
- **The policy watch** (`nomad watch`): tunnels, miners, relays and exposed
  services on login and compute nodes, the most serious first.
- ssh forwards to servers the site lists in `trusted_hosts` are verified and
  shown as information, not alerts.

### v1.18.0 to v1.18.2 (October 2026)
- **`nomad size` and `nomad submit`**: what a job should ask for (cores,
  memory, time, GPUs, partition), each value with where it comes from, and
  submitting it with nomad's values or the person's own.
- `scripts/install_nomad_for_users.sh`: one install for everyone on a cluster,
  each release in its own folder, switched in one step.
- Each job's Slurm output in a folder of its own.

### v1.17.0 to v1.17.10 (October 2026)
- **The hub syncs only what changed**, in place: each site logs the rows its
  collectors add, change and delete, and a sync applies just those. A run
  writes megabytes instead of copying every site whole. `nomad sync status`.
- Partition settings and their changes (`nomad partitions`), why jobs wait,
  and idle condos while jobs waited elsewhere.
- Node alerts sent by the hub for a site that can't send its own
  (`alerts = "hub"`); runaway jobs.
- `nomad demo --console`: a demo with a cast to sign in as; `nomad console role`.
- Labs: research assistants, what needs a PI's attention, who holds the lab's
  data and where, a lab's condo nodes, and groups that are never labs.
  A course this term is a class, not a lab.
- `nomad machine note`: what each machine is, shown beside its name.
- Storage measured as each owner where sudo allows it.

### v1.16.0 to v1.16.1 (October 2026)
- **Storage use** (`nomad storage`): who holds each storage server's space,
  and on what; `--over`, `--list`, `--binary`.

### v1.15.0 to v1.15.5 (October 2026)
- **Monthly condo reports** (`nomad usage-report condos`): each owner's
  report, headed with the institution's logo and name, and a summary;
  `condos init`, `set`, `status` and `timer`, and the setup wizard asks how
  reports go out.

### v1.14.0 to v1.14.8 (October 2026)
- Compute nodes' local disks, read from the head node, and who holds the data
  on them.
- Alerts for workstations' own disks; the hub says when a site stops
  collecting (`nomad collection-check`).
- `nomad facts busy`: when each machine is busiest.
- Workstations by lab; a lab's members by NetID.
- Fixes: memory requests as sacct records them, per node; GPU jobs from before
  Slurm recorded GPUs; readiness and a person's own page no longer read whole
  tables.

### v1.13.0 to v1.13.3 (October 2026)
- **Impact** (`nomad impact`): jobs before and after NØMAÐ's launch, the CPU
  use of every task, and advice shown and taken.
- Advice names the flag a job used.
- Workstation sessions: memory, computing, and long runs found inside them.
- Stored measurements are kept, and lost ones brought back.

### v1.12.0 to v1.12.6 (October 2026)
- **Courses** (`nomad course`): a course's students this term, for its
  instructors and the usage report; who teaches it, from who joined the group
  and who was active, and what instructors say they teach.
- **The hub as a service account**: settings in `/etc/nomad`, and the hub's
  own site read without ssh.

### v1.11.0 to v1.11.1 (October 2026)
- Interactive servers keep daily and hourly totals for courses and the usage
  report, with a backfill from the older snapshots.

### v1.10.0 to v1.10.1 (October 2026)
- **`nomad facts`**: sites, a person and a lab, as data the Console and the
  command line share.
- A site's sync snapshot goes where there is room and is always removed; an
  alert when a site stops syncing.

### v1.9.0 to v1.9.1 (October 2026)
- **Actions** (`nomad actions`, `nomad agent`): the catalog of commands the
  Console can start, run on a site through a key held to that one command.
- The name's expansion spelled with Ð: NØde Monitoring And Ðiagnostics.

### v1.8.0 to v1.8.2 (October 2026)
- **`nomad usage-report`**: the administrators' report for a period: use,
  people, waits, GPUs, storage and capacity, in Markdown and JSON.

### v1.7.5 to v1.7.44 (September to October 2026)
- **The Console's way in**: `nomad console launch` opens it through an SSH
  tunnel; on a cluster, `nomad console` prints the line for your own
  computer; `--key-setup` for a key with no password.
- Who may see what in the Console, set in nomad.toml: roles, labs and their
  leads (`nomad lab lead`), a lab's own workstations and storage.
- `nomad config check`: a nomad.toml that can't be read is said so, by file
  and line.
- `nomad import sacct`: jobs from before nomad; monthly usage totals from
  sreport (`slurm_usage`).
- Site settings in `[mail]` and `[support]`, with one mail sender.
- Heavy use of login nodes, measured under cron (`per_user`).
- Fixes: scores and advice only from what was measured, and fitting the jobs
  they are about; the alert cooldown holds across cron runs; disk alerts warn
  in time, once per problem; every collector says when it collects nothing;
  `nfsiostat` found in `/usr/sbin`; jobs that leave the queue get their real
  outcome; a job number Slurm gives out again is a new job; jobs recorded
  from every partition; a lab's members are the people its group lists now.

### v1.7.0 to v1.7.4 (September 2026)
- The educational analytics' verdicts: queue-aware promotion from a
  workstation to a cluster, chronic memory pressure, GPU scoring from DCGM's
  real utilization, issues scoped to each cluster and partition, and honest
  job counts on every page.
- The energy module (`nomad energy`): consumption, waste, carbon, forecasts
  and before/after comparisons.
- The interactive collector registers, so it collects on a real deployment.
- License: the full AGPL-3.0 text (the abbreviated text and its commercial
  clause are gone).
- Sync: the combined database is indexed before it is published; one sync at
  a time; a site's copy is never taken from a live database after a failed
  backup, a corrupt cached copy is removed, and every attempted site is
  recorded in `sync_sites`.
- A start time in the future (Slurm's estimate for a waiting job) is never
  recorded as one.

### v1.6.0 to v1.6.5 (May 2026)
- A restructured recommendation system.
- `per_user`: CPU and memory per user on shared hosts, with alerting that
  allows for listed programs.
- Workstation sessions scored; node-state alerts set per site.
- `nomad test-alerts` tests delivery end to end; `nomad collect` starts the
  alert dispatcher; `nomad.toml.example` is valid TOML and matches what is read.

### v1.5.0 to v1.5.7 (April to May 2026)
- GPU monitoring with DCGM: real utilization, workload classes and hardware
  health; `nomad diag gpu` and `nomad insights gpu`; GPUs read over ssh from
  a head node.
- `[hub]` in nomad.toml (`sync.toml` deprecated), and a hub branch in the
  setup wizard; remote snapshots taken with SQLite's `.backup`.
- `nomad edu me`.
- The dashboard's Education and Reference panels, workstation rows with
  per-user detail and mounts, and the Dynamics page by cluster.
- Fixes: `job_metrics` no longer misses long jobs, and aggregates job steps;
  DCGM field IDs for newer cards.

### v1.4.0 (April 2026)
- **Multi-site**: `nomad sync` merges each site's database into a combined
  one, and the dashboard shows each cluster on its own.
- Workstations collected over ssh.
- The alert pipeline from collection to email.
- Dynamics computed per cluster; umbrella groups left out of niche overlap.
- The brand spelled NØMAÐ.

### v1.3.2 (April 2026)
- The developer toolchain (`nomad dev`).
- Network analytics and dynamics in the Insight Engine.

## v1.3.1 (April 2026)

### Fixes
- Dashboard blank page regression from NumPy 2.x ABI incompatibility
- Metadata-based probe guards torch_geometric import against C-extension crashes
- Broadened exception handling in ML modules for non-ImportError failures

### Features
- Integrated issue reporting system (`nomad issue report/search/info`)
- Dashboard "Report Issue" tab with structured form and duplicate detection
- GitHub issue templates (bug report, feature request, question)
- Auto-acknowledgment bot via GitHub Actions
- Auto-labeling by source, component, version, and institution
- `nomad ref` entries for issue module and configuration

## v1.3.0 (April 2026)

### Features
- Reference system (`nomad ref`) with 60+ searchable topics
- `nomad ref search` for full-text documentation search
- Reference entries for all commands, configuration, and concepts

### Improvements
- Ruff linting fixes across reference module
- CI configuration excludes generated snippet files

## v1.2.6 (March 2026)

### Features
- System Dynamics module (`nomad dyn`) with 5 ecological/economic metrics
- Insight Engine (`nomad insights`) with multi-signal analysis and narratives
- Cloud monitoring (`nomad cloud`) for AWS, Azure, and GCP
- Dashboard tabs for Insights, Dynamics, and Cloud
- Alert enrichment with insight narratives and recommendations

### Improvements
- Console backend routes for insights and dynamics
- Demo data generator includes stress scenarios for insights
- MkDocs documentation for dynamics, insights, cloud, and reference

## v1.2.1 (February 2026)

### Features
- Proficiency score persistence to database
- Light/dark theme toggle in dashboard
- Combined edu figure in documentation

### Bug Fixes
- Fixed `_resolve_db_path` error in edu commands
- Text wrapping for recommendations output

### Documentation
- Expanded Educational Analytics section in paper
- Added Community Data Sharing details
- Reordered bibliography to match citation order

## v1.2.0 (January 2026)

### Features
- Educational Analytics module (`nomad edu`)
- Community dataset export (`nomad community`)
- Multi-cluster dashboard tabs
- Interactive session monitoring
- 3D force-directed network visualization

### Improvements
- Partition-specific dashboard views
- Node health reflects CPU/memory pressure
- Failed jobs modal with categories

## v1.1.0 (December 2025)

### Features
- ML prediction ensemble (GNN, LSTM, Autoencoder)
- Derivative analysis for trend detection
- Slack and webhook alert backends

## v1.0.0 (November 2025)

Initial release.
