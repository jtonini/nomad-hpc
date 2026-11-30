// What each action shows, where its data comes from and how to read the
// output (fix 53), by nomad's action name. Written here, in the Console, not
// in nomad's catalog: an action nomad adds later simply has no tip.

import { Username } from '@/components/common/Words'

const P = ({ children }) => <p className="mb-1.5 last:mb-0">{children}</p>

export const ACTION_HELP = {
  version: (
    <P>
      The nomad release installed on the host you pick: the hub, or a site, asked through its agent.
      Use it to check that a site runs the release you expect after an upgrade. The version at the top
      right of this page is the Console&apos;s own.
    </P>
  ),
  'config.check': (
    <P>
      Reads that host&apos;s nomad.toml the way nomad does and says whether it reads. If it doesn&apos;t,
      the output names the line and what is wrong there. Nothing is changed.
    </P>
  ),
  collectors: (
    <P>
      Every collector nomad has, whether that host&apos;s nomad.toml turns it on, what it needs that the
      host lacks, and how its runs went over the window (from nomad&apos;s collection log). On the hub,
      how each site&apos;s collectors ran, from the combined database.
    </P>
  ),
  syscheck: (
    <P>
      Checks what nomad needs on that site&apos;s host: Python and its packages, Slurm&apos;s commands,
      the system tools collectors call, the database and nomad.toml. A ✓ is fine, a ✗ is an error to fix;
      run it after installing nomad or when a site stops collecting.
    </P>
  ),
  status: (
    <P>
      An overview of the latest readings in nomad&apos;s database there: storage servers&apos; fullness,
      the queue, I/O and CPU cores. On the hub it reads the combined database, so every site&apos;s.
    </P>
  ),
  alerts: (
    <P>
      The latest 20 alerts nomad raised and hasn&apos;t marked resolved, newest first, optionally of one
      severity (info, warning, critical): when, how severe, and nomad&apos;s message. It reads nomad&apos;s
      own alert table on that host (the hub: every site&apos;s). The Alerts page works its alerts out from
      the latest readings instead, so the two lists can differ.
    </P>
  ),
  per_user: (
    <>
      <P>
        <strong>Where it comes from:</strong> the per_user collector, which runs on a cluster&apos;s login
        (head) node, or on an interactive server (RStudio, JupyterHub: role = &quot;interactive&quot;, with
        rules of its own). It reads every process every few minutes. Each block of the output starts with
        the host the readings came from (on the hub, site · host).
      </P>
      <P>
        <strong>Actionable (!)</strong>, on a login node: one process at 50% CPU or more for 2 minutes, or
        at 16 GB of memory or more for 2 minutes; or one person&apos;s processes together at 200% CPU or more,
        or 32 GB or more, for 10 minutes. 100% is one core kept busy.
      </P>
      <P>
        <strong>Informational (i):</strong> one process at 10% CPU or more for 5 minutes (a pip install or a
        short compile reaches it), 4 GB or more for 10 minutes, or 50 MB/s of I/O or more for 10 minutes.
        On an interactive server, where heavy use is the point, only one person&apos;s processes holding
        800% CPU or 64 GB for 30 minutes, and only as informational. A site can set its own rules in
        nomad.toml.
      </P>
      <P>
        <strong>Flagged</strong>: one line per process (or per stretch of one person&apos;s processes
        together), newest first: from when to when it was last seen, for how long, who, which command, its
        peak CPU and memory, the mark (! or i), and at the end the rules it crossed.
      </P>
      <P>
        <strong>Most CPU here (daily totals)</strong>: each person&apos;s use of that host summed over the
        window, most first: core-hours, time busy, the most cores and memory held at once, the days they were
        seen, and their I/O where it was measured.
      </P>
      <P>
        The collector reads other users&apos; I/O only when it runs as root; the output says when I/O was
        measured for only some processes.
      </P>
    </>
  ),
  'insights.brief': (
    <P>
      A short written briefing on one site from nomad&apos;s Insight engine, the same engine as the Insights
      page: the site&apos;s overall health, the findings that link several signals, then each signal, over
      the lookback window (24 hours unless you change it).
    </P>
  ),
  'console.roles': (
    <P>
      Who may see what in this Console, as the hub&apos;s nomad.toml says: how many admins and operators,
      the rule that makes someone a lab&apos;s PI (a group pattern, leads listed by name), the machines and
      storage listed for labs; anyone else who signs in sees only their own work. With a <Username />, what that
      one person would see. Counts only, no names.
    </P>
  ),
  'lab.show': (
    <P>
      What the hub&apos;s nomad.toml says about labs, or about one (by its PI&apos;s <Username />, group or name):
      each lab&apos;s workstations collected there and listed for the Console, its storage, who else leads
      it; then machines in no lab and shared NAS. This is what PIs&apos; My Lab pages rest on.
    </P>
  ),
  'usage.report': (
    <P>
      The administrators&apos; report on one site for a period (from the first day up to, not including, the
      end day): headline figures, who uses what, waits, held against used, memory, GPUs, storage,
      reliability, capacity and more, as Markdown and JSON files to download. Counts of fewer people than
      the &quot;min cell&quot; you set show as &quot;fewer than N&quot;. It reads the hub&apos;s combined
      database and takes a few minutes on a year of data.
    </P>
  ),
}

export const actionHelp = (name) => ACTION_HELP[name] ?? null
