// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
//
// Help > Guide (fix 121): how to read the Console and how to ask the clusters
// for what a job needs, for everyone signed in. Before, Guide opened nomad's
// reference (collectors, commands, settings), which is for staff and stays
// under Reference for them. The pages listed are the reader's own menu's; the
// scores are said in help.js's words, the ones beside each score, so the two
// never disagree; the weights and the support address are the site's own.
import { BookOpen, LifeBuoy } from 'lucide-react'
import { Link } from 'react-router-dom'
import { useApi } from '@/hooks/useApi'
import { useHere } from '@/hooks/useMenu'
import { currentUser, isStaff } from '@/lib/session'
import { weightsOrNull } from '@/lib/flaggedJobs'
import { ADVICE_NOTE, DIM_HELP, overallHelp } from '@/lib/help'

// What each page of the menu is for, by its name there.
const PAGES = {
  Home: 'Your jobs running and waiting now, your sessions, the jobs that ended lately, and anything worth a look.',
  'My jobs': 'Each job of yours: open one to see what it asked for beside what it used, and what to ask for next time.',
  'Submit a job': 'A job script of yours on a cluster, sized from your past runs and sent as you.',
  "How I'm doing": 'Your scores over the last 90 days, how they are moving, and what would help most.',
  'My storage': 'Your space on each storage server, how it changed, and what has not changed in a year.',
  'My courses': 'Your courses’ students and their work on the clusters.',
  Members: 'Your lab’s people, what each ran, and what needs attention.',
  "The lab's jobs": 'Your lab’s jobs, each one opening as on My jobs.',
  'Cluster use': 'Where your lab’s jobs ran, against everyone else’s use, and how long they waited.',
  Workstations: 'Your lab’s workstations and who used them.',
  Storage: 'Your lab’s space on the storage servers, person by person.',
  Overview: 'The clusters now: nodes, cores, memory and GPUs, and when they are busiest.',
  Nodes: 'Each node now; click one for the jobs running on it, the last that ended there, and its timeline.',
  Policies: 'Research computing’s policies: who may use the clusters and storage, and how.',
}

const DIMS = [
  ['cpu', 'Cores'],
  ['memory', 'Memory'],
  ['time', 'Time limit'],
  ['gpu', 'GPUs'],
  ['io', 'I/O'],
]

const SIZING = [
  {
    what: 'Memory',
    flag: '#SBATCH --mem=8G',
    say: 'Ask for your job’s peak with room to spare. Too little and Slurm stops the job (OUT_OF_MEMORY); much more ' +
      'holds memory no other job on the node can use. A job’s page shows its peak; What would help suggests a ' +
      'value from your jobs like it.',
  },
  {
    what: 'Cores',
    flag: '#SBATCH --cpus-per-task=4',
    say: 'Only for a program that runs threads (OpenMP, a parallel library in R or Python); an MPI program asks ' +
      'with --ntasks and starts with srun. A program that uses one core gains nothing from more: ask for one. A ' +
      'job’s page shows how many of its cores were busy.',
  },
  {
    what: 'Time',
    flag: '#SBATCH --time=4:00:00',
    say: 'A limit closer to how long the job runs lets Slurm start it sooner, in a gap between other jobs; the ' +
      'limit doesn’t make it run faster. Leave some room: a job that reaches its limit is stopped (TIMEOUT).',
  },
  {
    what: 'GPUs',
    flag: '#SBATCH --gres=gpu:1',
    say: 'Only when your program uses a GPU, and in a partition that has them; a GPU asked for and left idle ' +
      'keeps someone else’s job waiting.',
  },
]

function Section({ title, children }) {
  return (
    <section className="space-y-3">
      <h2 className="text-lg font-semibold">{title}</h2>
      {children}
    </section>
  )
}

export function GuidePage() {
  const { sections } = useHere()
  const staff = isStaff(currentUser())
  // The site's own weights (nomad's [edu.weights]), as How I'm doing says
  // them; and its support address ([support] in nomad.toml).
  const { data: me } = useApi('/edu/me')
  const { data: support } = useApi('/issue/config')
  const weights = weightsOrNull(me?.insights?.weights)
  const pages = sections
    .filter((s) => s.title !== 'Help' && s.title !== 'Admin')
    .map((s) => ({ title: s.title, items: s.items.filter((i) => !i.hidden && PAGES[i.label]) }))
    .filter((s) => s.items.length)
  const email = support?.support_configured ? support.support_email : null
  const where = support?.institution && support.institution !== 'not configured' ? support.institution : null

  return (
    <div className="max-w-3xl space-y-8">
      <div className="space-y-1">
        <div className="flex items-center gap-3">
          <BookOpen className="h-6 w-6 text-brand-500" aria-hidden="true" />
          <h1 className="text-2xl font-semibold tracking-tight">Guide</h1>
        </div>
        <p className="text-sm text-muted-foreground">
          How to read these pages, and how to ask the clusters for what your jobs need.
          {staff && <> The nomad reference (collectors, commands, settings) is under <Link to="/reference" className="text-brand-400 hover:underline">Reference</Link>.</>}
        </p>
      </div>

      <Section title="What you see here">
        <p className="text-sm text-muted-foreground">
          NØMAÐ reads the clusters’ Slurm accounting, the nodes, the storage servers and the workstations every few
          minutes. Your pages show your own work, and a PI’s show their lab’s; other people’s jobs are counted, never
          named. Staff see everyone’s.
        </p>
        <div className="space-y-3">
          {pages.map((s) => (
            <div key={s.title}>
              <h3 className="text-xs font-medium uppercase tracking-wide text-muted-foreground">{s.title}</h3>
              <dl className="mt-1 divide-y divide-border rounded-lg border border-border bg-card">
                {s.items.map((i) => (
                  <div key={i.label} className="grid gap-1 px-4 py-2.5 text-sm sm:grid-cols-[10rem_1fr] sm:gap-4">
                    <dt><Link to={i.to} className="font-medium text-brand-400 hover:underline">{i.label}</Link></dt>
                    <dd className="text-muted-foreground">{PAGES[i.label]}</dd>
                  </div>
                ))}
              </dl>
            </div>
          ))}
        </div>
      </Section>

      <Section title="Reading a job">
        <p className="text-sm text-muted-foreground">
          A job’s page puts what it asked for beside what it used, from Slurm’s accounting once it ends, and what it
          uses now while it runs, where the cluster sends it. Amber marks what it used much less of than it asked
          for: next time, less would do, and the job would start sooner and leave the rest to others.
        </p>
      </Section>

      <Section title="The scores">
        <p className="text-sm text-muted-foreground">
          Each job that ends gets a score from 0 to 100 for each thing it asked for:
        </p>
        <dl className="divide-y divide-border rounded-lg border border-border bg-card">
          {DIMS.map(([k, name]) => (
            <div key={k} className="grid gap-1 px-4 py-2.5 text-sm sm:grid-cols-[7rem_1fr] sm:gap-4">
              <dt className="font-medium">{name}</dt>
              <dd className="text-muted-foreground">{DIM_HELP[k]}</dd>
            </div>
          ))}
        </dl>
        <p className="text-sm text-muted-foreground"><b className="font-medium text-foreground">Your overall score.</b> {overallHelp(90, weights)}</p>
        <p className="text-sm text-muted-foreground">
          <b className="font-medium text-foreground">What would help.</b> How I’m doing lists what most of your jobs on
          a cluster fell short on, most important first, with a setting to try taken from those jobs themselves: the
          memory and time nearly all of them used, with room to spare, and the cores they kept busy. The ⓘ there says
          exactly how.
        </p>
      </Section>

      <Section title="Asking for the right amount">
        <p className="text-sm text-muted-foreground">
          In your job script, each line below asks Slurm for one thing (the numbers are examples). Asking for what the
          job uses, with some room, is what moves the scores, and it is what lets everyone’s jobs start sooner.
        </p>
        <div className="divide-y divide-border rounded-lg border border-border bg-card">
          {SIZING.map((x) => (
            <div key={x.what} className="space-y-1 px-4 py-3 text-sm">
              <div className="flex flex-wrap items-baseline gap-x-3">
                <span className="font-medium">{x.what}</span>
                <code className="rounded bg-muted px-1.5 py-0.5 font-mono text-xs">{x.flag}</code>
              </div>
              <p className="text-muted-foreground">{x.say}</p>
            </div>
          ))}
        </div>
      </Section>

      <Section title="Where to ask">
        <div className="flex gap-3 rounded-lg border border-border bg-card p-4 text-sm">
          <LifeBuoy className="mt-0.5 h-4 w-4 shrink-0 text-brand-500" aria-hidden="true" />
          <p className="text-muted-foreground">
            {email ? (
              <>Write to {where ? `${where}’s research computing staff` : 'research computing'} at{' '}
                <a href={`mailto:${email}`} className="text-brand-400 hover:underline">{email}</a>, or use{' '}</>
            ) : 'Use '}
            <Link to="/help" className="text-brand-400 hover:underline">Ask for help</Link> (in the menu, under Help){email ? ', which writes to them too' : ''}:
            each request gets a number, can take your job's details with it once you have read them, and the
            answer comes back there and by email. On a job's page, Ask about this job starts one about it.
          </p>
        </div>
        <p className="text-xs text-muted-foreground">{ADVICE_NOTE}</p>
      </Section>
    </div>
  )
}
