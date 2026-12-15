import { Fragment, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { useWords } from '@/hooks/useWords'
import { cap } from '@/lib/words'
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import { useApi } from '@/hooks/useApi'
import { useSubmitOpen, useTeam } from '@/hooks/useMenu'
import { ProgressBar } from '@/components/common/ProgressBar'
import {
  GraduationCap, Loader2, AlertTriangle, ChevronRight,
} from 'lucide-react'
import { cn } from '@/lib/utils'
import { InlineDetail, LOADING, holdInPlace, reveal, useRevealOnLoad, useWide } from '@/hooks/useWide'
import { InfoTip } from '@/components/common/InfoTip'
import { ScrollBox } from '@/components/common/ScrollBox'
import { JobsNow, nowUrl } from '@/components/JobsNow'
import { stateWords as stateWord } from '@/components/layout/Search'
import { currentUser, isStaff, viewingAs } from '@/lib/session'
import { DIM_HELP, LEVELS, jobOverallHelp } from '@/lib/help'
import { q, parse, span, ago, waitWords, asked, outcome, jobLink, runWords, sameJob, PAUSED, FINISHING, jobNumber, isEarlier, stateWord as tableWord } from '@/lib/jobs'
import { coreFit, memFit, liveFit, TONE } from '@/lib/fit'
import { askGate } from '@/lib/gate'
import { gateJob } from '@/lib/practice'
import { PracticeLook } from '@/components/PracticeLook'
import { askedWords } from '@/lib/asked'

const LEVEL_COLORS = {
  Excellent: 'bg-emerald-500/20 text-emerald-400',
  Good: 'bg-brand-500/20 text-brand-400',
  Developing: 'bg-amber-500/20 text-amber-400',
  'Needs Work': 'bg-red-500/20 text-red-400',
  excellent: 'bg-emerald-500/20 text-emerald-400',
  proficient: 'bg-brand-500/20 text-brand-400',
  developing: 'bg-amber-500/20 text-amber-400',
  beginner: 'bg-red-500/20 text-red-400',
}

// The same bands as the level badges (and nomad's levels): 85, 65, 40.
const SCORE_COLORS = (s) =>
  s >= 85 ? 'bg-emerald-500' : s >= 65 ? 'bg-brand-500' : s >= 40 ? 'bg-amber-500' : 'bg-red-500'

const dimName = (name) => (name === 'io' ? 'I/O' : name === 'cpu' ? 'CPU' : name === 'gpu' ? 'GPU'
  : name.charAt(0).toUpperCase() + name.slice(1).replace('_', ' '))

function LevelBadge({ level }) {
  if (!level) return <span className="text-xs text-muted-foreground">{'\u2014'}</span>
  return (
    <span className={cn('text-[12px] font-medium px-2 py-0.5 rounded-full', LEVEL_COLORS[level] || 'bg-muted text-muted-foreground')}>
      {level}
    </span>
  )
}

// A suggestion worth showing: never the value the job already asked
// (nomad before 1.25.3 could suggest --mem=1G to a job that asked 1G). One
// that asks for more (out of memory, out of time) is the one to show.
const worthSaying = (sg) => Boolean(sg) && !(typeof sg === 'object' && sg.suggested_value != null &&
  Number(sg.suggested_value) === Number(sg.current_value))

// What wasn't judged, and why (fix 77, nomad 1.25.3): one core, the least
// memory, a job of a few minutes -- nothing that could have been asked less.
const SAID_WHEN_NOT_JUDGED = new Set(['cpu', 'memory', 'time'])

function DimensionBar({ name, dim }) {
  if (!dim) return null
  if (!dim.applicable) {
    if (!SAID_WHEN_NOT_JUDGED.has(name) || !dim.detail || /^No .* data available/.test(dim.detail)) return null
    return (
      <div className="space-y-0.5">
        <div className="flex items-center justify-between">
          <span className="text-sm">{dimName(name)}</span>
          <span className="text-xs text-muted-foreground">not judged</span>
        </div>
        <p className="text-[12px] text-muted-foreground">{dim.detail}</p>
      </div>
    )
  }
  return (
    <div className="space-y-1">
      <div className="flex items-center justify-between">
        <span className="inline-flex items-center gap-1 text-sm">
          {dimName(name)}
          {DIM_HELP[name] && <InfoTip label={`What ${dimName(name)} measures`}>{DIM_HELP[name]}</InfoTip>}
        </span>
        <div className="flex items-center gap-2">
          <span className="text-sm font-medium">{Math.round(dim.score ?? 0)}<span className="text-[0.75em] text-muted-foreground font-normal">/100</span></span>
          <LevelBadge level={dim.level} />
        </div>
      </div>
      <ProgressBar value={dim.score || 0} color={SCORE_COLORS(dim.score || 0)} />
      {dim.detail && <p className="text-[12px] text-muted-foreground">{dim.detail}</p>}
    </div>
  )
}

// nomad's comparison (nomad.edu.explain.compute_progress): this job's score
// next to the average of the person's recent jobs; more than 5 points either
// way is a direction.
function ProgressArrow({ label, before, now }) {
  if (before == null || now == null) return null
  const delta = now - before
  const arrow = delta > 5 ? '↑ better' : delta < -5 ? '↓ worse' : '→ about the same'
  const color = delta > 5 ? 'text-emerald-400' : delta < -5 ? 'text-red-400' : 'text-muted-foreground'
  return (
    <div className="flex items-center justify-between text-sm">
      <span>{dimName(label)}</span>
      <div className="flex items-center gap-2 text-xs">
        <span className="text-muted-foreground">{Math.round(before)}</span>
        <span>→</span>
        <span className="font-medium">{Math.round(now)}</span>
        <span className={cn('font-medium', color)}>{arrow}</span>
      </div>
    </div>
  )
}

// Slurm states of a job that hasn't ended (nomad's ACTIVE_STATES).
const UNFINISHED = new Set(['RUNNING', 'PENDING', 'COMPLETING', 'CONFIGURING', 'SUSPENDED', 'REQUEUED',
  'REQUEUE_HOLD', 'REQUEUE_FED', 'RESIZING', 'SIGNALING', 'STAGE_OUT', 'STOPPED', 'RESV_DEL_HOLD',
  'SPECIAL_EXIT', 'EXPEDITING'])

// A job running or waiting (fix 56), as nomad last read its cluster: how
// long it has run of its limit, or why it waits and since when; what it
// asked for; its nodes now. GET /api/job holds it to the same people as
// this page's list.
function Fact({ label, children }) {
  return (
    <div className="flex justify-between gap-4 border-b border-border/50 py-1.5 text-sm last:border-0">
      <span className="text-muted-foreground">{label}</span>
      <span className="text-right">{children}</span>
    </div>
  )
}

// An ended job's use of what it asked for (fix 86): cores kept busy and memory
// at its peak, said when far under or near it; for one's own job, the way to
// ask better next time (Submit a job sizes it from how it ran: fix 75).
const PRACTICE_FIT = 'A practice run: what it used, of what it asked. Its small size says nothing about real work.'

function UsedAsked({ j, summary }) {
  const submitOpen = useSubmitOpen()
  const fits = [coreFit(summary?.avg_cpu_percent, j?.req_cpus),
    memFit(summary?.peak_memory_gb, j?.req_mem_mb, j?.req_nodes, summary?.max_tasks)]   // tasks: fix 88
  // A practice run (fix 92): what it used is the lesson, not a fault -- said without colour or advice.
  const [cores, mem] = j?.practice ? fits.map((f) => f && { ...f, tone: null, said: null, title: PRACTICE_FIT }) : fits
  const me = currentUser()?.username
  // Theirs (the server says, fix 85's /api/job), not while viewing as someone.
  const mine = (typeof j?.mine === 'boolean' ? j.mine : Boolean(me && j?.user_name === me))
    && Boolean(j?.site && j?.job_id) && !viewingAs()
  if (!cores && !mem) return null
  const said = [cores, mem].filter((f) => f?.tone || f?.said)
  return (
    <div className="space-y-1.5">
      <h4 className="text-sm font-semibold">What it used, of what it asked</h4>
      <div>
        {cores && <Fact label="Cores kept busy"><span className={cn(TONE[cores.tone])} title={cores.title}>{cores.text}</span></Fact>}
        {mem && <Fact label="Memory at its peak"><span className={cn(TONE[mem.tone])} title={mem.title}>{mem.text}</span></Fact>}
      </div>
      {said.map((f) => <p key={f.title} className="text-xs text-muted-foreground">{f.title}.</p>)}
      {j?.practice && (
        <p className="text-xs text-muted-foreground">
          A practice run: this is where a job&apos;s cores and memory are read, against what it asked. Its own small size
          says nothing about what real work needs.
        </p>
      )}
      {mine && submitOpen && (
        <p className="text-xs text-muted-foreground">
          <Link to={`/submit?${q({ site: j.site, again: j.job_id })}`} className="font-medium text-brand-400 hover:underline">
            Run it again, sized from how it ran</Link>
          {' '}(and your other runs of it): Submit a job asks Slurm for what it needed.
        </p>
      )}
    </div>
  )
}

const when = (t) => {
  const d = parse(t)
  return d ? d.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : null
}

// When a job was sent, started and ended (fix 77): in its details' first
// lines and in the list. The start, when nomad didn't keep it, from the end
// and how long it ran.
function startOf(j) {
  if (j?.start_time) return j.start_time
  const end = parse(j?.end_time)
  return end && Number.isFinite(j?.runtime_seconds) ? new Date(end.getTime() - j.runtime_seconds * 1000) : null
}

const whenShort = (t) => {
  const d = t instanceof Date ? t : parse(t)
  return d ? d.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }) : null
}

function JobTimes({ j }) {
  if (!j) return null
  const sent = whenShort(j.submit_time)
  const started = whenShort(startOf(j))
  const ended = whenShort(j.end_time)
  const ran = Number.isFinite(j.runtime_seconds) ? span(j.runtime_seconds / 60) : null
  if (!sent && !started && !ended) return null
  return (
    <div>
      {[sent && `Submitted ${sent}`, started && `started ${started}`,
        ended && `ended ${ended}${ran ? ` (ran ${ran})` : ''}`].filter(Boolean).join(' · ')}
    </div>
  )
}

// What a job is called in the details' first lines (fixes 54 and 56).
function JobHead({ j }) {
  return (
    <div className="text-xs text-muted-foreground space-y-0.5">
      <div>
        User: <span className="text-foreground font-medium">{j.user_name}</span>
        {j.site && <> · Cluster: <span className="text-foreground font-medium">{j.site}</span></>}
        {j.partition && <> · Partition: {j.partition}</>}
      </div>
      <div>State: <span className="text-foreground font-medium" title={j.state}>{tableWord(j.state)}</span>{j.job_name ? <> · {j.job_name}</> : null}</div>
      {j.end_time && <JobTimes j={j} />}
    </div>
  )
}

// Other jobs that had this number (Slurm gives numbers out again; two sites
// can have the same one): each opens on its own.
function OtherJobs({ data }) {
  const others = data?.others || []
  if (!others.length) return null
  return (
    <p className="text-xs text-muted-foreground">
      Job number {jobNumber(data.job.job_id)} was also used for{' '}
      {others.map((o, i) => (
        <span key={o.job_id}>
          {i ? '; ' : ''}
          <Link to={jobLink(o)} className="text-brand-400 hover:underline">
            {[o.site, o.job_name, stateWord(o.state), when(o.submit_time) && `submitted ${when(o.submit_time)}`].filter(Boolean).join(', ')}
          </Link>
        </span>
      ))}.
    </p>
  )
}

// What a running job uses now (fix 87): nomad 1.32's job_live at its site
// (sstat), against what it asked; said in words when far under or near it.
function LiveUse({ j, now }) {
  const f = liveFit(j.live, j)
  if (!j.running || j.old_record) return null
  if (!f) {
    return j.live ? (
      <p className="text-xs text-muted-foreground">What it uses now: Slurm had no figures for it at nomad&apos;s last reading (a job just started, or one without steps).</p>
    ) : null
  }
  const said = [f.cores, f.mem].filter((x) => x?.tone || x?.said)
  const when = ago(f.asOf, now)
  return (
    <div className="space-y-1.5">
      <h4 className="flex items-center gap-1 text-sm font-semibold">
        In use now
        <InfoTip label="Where these figures come from">
          Slurm&apos;s own accounting of running jobs (sstat), read at the cluster every few minutes:
          the cores its steps keep busy (since the last reading, else on average since it started) and
          the most memory it has held so far, against what it asked for. For a job of many tasks at
          once (MPI, or steps side by side), what they held together at nomad&apos;s readings: Slurm
          keeps only each task&apos;s own peak. The node&apos;s own figures can&apos;t say this: they
          count the file cache as memory in use.
        </InfoTip>
      </h4>
      <div>
        {f.cores && <Fact label="Cores busy"><span className={cn(TONE[f.cores.tone])} title={f.cores.title}>{f.cores.text}</span></Fact>}
        {f.mem && <Fact label="Memory, at its peak so far"><span className={cn(TONE[f.mem.tone])} title={f.mem.title}>{f.mem.text}</span></Fact>}
      </div>
      {said.map((x) => <p key={x.title} className="text-xs text-muted-foreground">{x.title}.</p>)}
      {when && <p className="text-xs text-muted-foreground">Read {when} ago.</p>}
    </div>
  )
}

function ActiveJob({ data }) {
  const w = useWords()
  const j = data.job
  const now = new Date()
  const read = data.site
  const st = String(j.state || '').split(' ')[0]
  const limit = j.req_time_seconds ? j.req_time_seconds / 60 : null
  const ranMin = j.start_time ? (now - parse(j.start_time)) / 60000 : null
  const left = limit != null && ranMin != null ? limit - ranMin : null
  const share = limit && ranMin != null ? Math.max(0, Math.min(100, (ranMin / limit) * 100)) : null
  const waited = ago(j.submit_time, now)
  const shown = data.nodes?.length || 0
  const all = data.node_count ?? shown
  return (
    <div className="space-y-4">
      <JobHead j={j} />

      {j.old_record ? (
        <p className="text-sm text-muted-foreground">
          Slurm's accounting still lists this job as {String(j.state).toLowerCase()}, but by nomad's reading it is an old
          record, not a job {j.running ? 'running' : 'waiting'} now: {j.running ? 'a day past its own time limit' : 'waiting for over two months'}.
          {cap(w.staff)} can clear such records.
        </p>
      ) : j.running ? (
        <div className="space-y-2">
          <p className="text-sm font-medium">{runWords(st, ranMin, limit, left)}</p>
          {share != null && !PAUSED.has(st) && !FINISHING.has(st) && <ProgressBar value={share} />}
        </div>
      ) : (
        <div className="space-y-1">
          <p className="text-sm font-medium">
            {waited ? `Waiting ${waited}` : 'Waiting'}{waitWords(j.pending_reason) ? `: ${waitWords(j.pending_reason)}` : '.'}
          </p>
          {j.ready_since && (
            <p className="text-xs text-muted-foreground">Waiting for the cluster since {when(j.ready_since)}, without a break.</p>
          )}
          {!j.pending_reason && (
            <p className="text-xs text-muted-foreground">Slurm gave no reason yet: it is usually given within a few minutes of submission.</p>
          )}
        </div>
      )}

      <div>
        <Fact label="Asked for">{asked(j) || '—'}{j.req_nodes > 1 ? ` · ${j.req_nodes} nodes` : ''}</Fact>
        <Fact label="Submitted">{when(j.submit_time) || '—'}</Fact>
        {j.eligible_time && j.eligible_time !== j.submit_time && <Fact label="Could start from">{when(j.eligible_time)}</Fact>}
        {j.start_time && <Fact label="Started">{when(j.start_time)}{j.submit_time ? ` (waited ${span((parse(j.start_time) - parse(j.submit_time)) / 60000)})` : ''}</Fact>}
        {j.account && <Fact label="Account">{j.account}</Fact>}
      </div>

      <LiveUse j={j} now={now} />

      {shown > 0 && (
        <div className="space-y-1.5">
          <h4 className="text-sm font-semibold">
            Its nodes now{all > shown ? ` (${shown} of ${all})` : ''}
          </h4>
          {data.nodes.map((n) => (
            <Link key={n.node} to={`/nodes?${q({ node: n.node, cluster: j.site })}`}
                  className="flex justify-between gap-3 rounded-md border border-border px-3 py-2 text-sm hover:bg-muted/30">
              <span className="shrink-0 font-mono">{n.node}</span>
              <span className="min-w-0 text-right text-muted-foreground">
                {String(n.state || '').toLowerCase()}
                {n.cpus_total ? ` · ${n.cpus_alloc ?? 0} of ${n.cpus_total} cores handed out` : ''}
                {n.cpu_load != null && n.cpus_total ? ` · load ${Math.round(n.cpu_load)}` : ''}
              </span>
            </Link>
          ))}
        </div>
      )}

      <p className="text-xs text-muted-foreground">
        {read?.as_of ? `As nomad last read ${read.name} ${ago(read.as_of, now) || 'just now'} ago` : 'As nomad last read the cluster'}
        {read?.stale ? ' (it has not reported since: this may have ended).' : '.'}
        {' '}Its analysis appears here once it ends.
      </p>
      <OtherJobs data={data} />
    </div>
  )
}

// An ended job whose analysis can't be shown: nomad found none of it, or
// its analysis is of another job with the same number (fix 56; nomad
// 1.17.3 tells them apart).
function EndedJob({ data, why }) {
  const j = data.job
  const o = outcome(j)
  const ran = j.runtime_seconds ? span(j.runtime_seconds / 60) : null
  return (
    <div className="space-y-4">
      <JobHead j={j} />
      <p className="text-sm font-medium">{o.word}{j.end_time ? `, ${when(j.end_time)}` : ''}{ran ? ` after running ${ran}` : ''}.</p>
      <div>
        <Fact label="Asked for">{asked(j) || '—'}</Fact>
        <Fact label="Submitted">{when(j.submit_time) || '—'}</Fact>
        {j.start_time && <Fact label="Started">{when(j.start_time)}</Fact>}
        {j.exit_code != null && j.exit_code !== 0 && <Fact label="Exit code">{j.exit_code}</Fact>}
      </div>
      <UsedAsked j={j} summary={data.summary} />
      {why && <p className="text-xs text-muted-foreground">{why}</p>}
      <OtherJobs data={data} />
    </div>
  )
}

// A practice run's What to look at (fix 92, nomad 1.35.1): its folder read by
// the cluster's gate, as the person, when it is theirs and the cluster can be
// asked from here; otherwise what the hub knows of its kit.
function PracticeJob({ data }) {
  const j = data.job
  const about = data.practice
  const number = gateJob(j.job_id)
  const clusters = useApi(j.mine && number && !viewingAs() ? '/submit/clusters' : null,
    { enabled: Boolean(j.mine && number && !viewingAs()) })
  const c = clusters.data
  const canAsk = Boolean(c?.may && (c.clusters || []).some((x) => x.name === j.site && x.mode === 'gate'))
  const [a, setA] = useState(null)
  const [busy, setBusy] = useState(false)
  const live = useRef(true)
  useEffect(() => { live.current = true; return () => { live.current = false } }, [])
  const load = () => {
    setBusy(true)
    askGate({ site: j.site, op: 'job', job: number }).then((x) => { if (live.current) { setA(x); setBusy(false) } })
  }
  useEffect(() => { if (canAsk) load() }, [canAsk, j.site, number])   // eslint-disable-line react-hooks/exhaustive-deps
  const where = 'Its time, memory and cores: when it ran and for how long (above), and What it used, of what it asked (below).'
  // Its gate answers practice (1.35.1): the run's lines; null: not a practice copy now; no key: an older nomad there.
  const older = Boolean(canAsk && a?.ok && !('practice' in a))
  if (canAsk && a?.ok && a.practice) {
    return (
      <div className="space-y-1">
        <PracticeLook p={a.practice} where={where} />
        <button type="button" onClick={load} disabled={busy} className="text-xs text-brand-400 hover:underline disabled:opacity-50">
          {busy ? `Asking ${j.site}…` : `Look in its folder again`}
        </button>
      </div>
    )
  }
  const look = `nomad demos look ${about?.kit || j.practice} FOLDER`
  const note = canAsk && !a ? `Asking ${j.site} what its folder shows…`
    : canAsk && a && !a.ok ? `${j.site} couldn't be asked what its folder shows: ${a.error}`
      : older ? `${j.site}'s nomad is older than 1.35.1, so this page can't show what its folder holds: there, ${look}.`
        : canAsk && a && a.ok && a.practice === null ? `Its folder on ${j.site} doesn't hold a practice copy now (moved, or removed).`
          : j.mine ? `What its folder shows: on ${j.site}, ${look}.`
            : null
  return <PracticeLook p={about || { kit: j.practice }} where={where} note={note} />
}

// Ask the computing center about this job (fix 134): its Ask page, with the
// job chosen; what goes with it is shown there in full before anything is sent.
function AskAboutJob({ j }) {
  const team = useTeam()
  const { pathname, search } = useLocation()
  if (!j || viewingAs()) return null
  const where = new URLSearchParams({ job: String(j.job_id), ...(j.site ? { site: j.site } : {}),
                                      ...(j.submit_time ? { submit: j.submit_time } : {}),
                                      from: `${pathname}${search}`.slice(0, 200) })
  return (
    <p className="text-right text-xs">
      <Link to={`/help?${where}`} className="font-medium text-brand-400 hover:underline">Ask {team} about this job</Link>
    </p>
  )
}

// A job's details (fix 56): what nomad stored of it first (GET /api/job, the
// site and submit time naming the one job), then, for one that ended,
// nomad's analysis. One running or waiting has no analysis yet: a score of
// 0 would read as a failing grade.
// Also opened in place from Members over time's recent jobs (fix 63).
export function JobDetail({ jobId, site, submit, onReady }) {
  const facts = useApi(jobId ? `/job?${q({ job_id: jobId, site, submit_time: submit })}` : null, { enabled: !!jobId })
  const j = facts.data?.job
  const ended = Boolean(j && !j.active && !UNFINISHED.has(String(j.state || '').split(' ')[0]))
  // By the id the job has now (nomad may have moved it aside since the link).
  const explainUrl = ended ? `/edu/explain?${q({ job_id: j.job_id ?? jobId, cluster: j.site ?? site, submit_time: j.submit_time })}` : null
  const scored = useApi(explainUrl, { enabled: !!explainUrl })
  // Asked for and not answered yet (the hook says it is loading one render
  // after its address is set: not "no analysis" in between).
  const scoring = ended && (scored.loading || (!scored.data && !scored.error))
  const drawn = Boolean(jobId) && !facts.loading && !scoring
  // Tell the page when the details are drawn (to scroll to them on a phone).
  useEffect(() => {
    if (drawn) onReady?.(`${site ?? ''}:${jobId}:${submit ?? ''}`)
  }, [drawn, jobId, site, submit])

  if (!jobId) return <p className="text-sm text-muted-foreground text-center py-8">Pick a job to see its details</p>
  const spin = <div className="flex items-center gap-2 text-muted-foreground py-8 justify-center"><Loader2 className="h-4 w-4 animate-spin" /></div>
  if (facts.loading && !facts.data) return spin
  if (facts.error || !j) {
    const code = String(facts.error || '').match(/\b\d{3}\b/)?.[0]
    return (
      <p className="text-sm text-muted-foreground text-center py-8">
        {code === '503' ? `Finding job ${jobId} this way takes too long here: open it from the jobs list.`
          : !facts.error || code === '404' || code === '422' ? `Job ${jobId} not found.`
          : `Job ${jobId}'s details could not be loaded (${facts.error}). Try again in a minute.`}
      </p>
    )
  }
  // A practice run (fix 92): said first, with what to look at
  const practice = j.practice ? <PracticeJob key={`${j.site}:${j.job_id}:${j.submit_time}`} data={facts.data} /> : null
  const ask = <AskAboutJob j={j} />
  const withPractice = (x) => <div className="space-y-4">{ask}{practice}{x}</div>
  if (!ended) return withPractice(<ActiveJob data={facts.data} />)
  if (scoring) return spin
  const data = scored.data
  if (scored.error || !data) {
    return withPractice(<EndedJob data={facts.data} why={`NØMAÐ's analysis of this job could not be loaded just now (${scored.error || 'no answer'}). Try again in a minute.`} />)
  }
  if (data.error) {
    return withPractice(<EndedJob data={facts.data} why="NØMAÐ's analysis of this job can't be shown: none was found for it. A job is measured a few minutes after it ends, at the next sync." />)
  }
  if (!sameJob(data, j)) {
    return withPractice(<EndedJob data={facts.data} why="Its analysis can't be shown: nomad's analysis took another job with the same number. NØMAÐ 1.17.3 tells them apart." />)
  }

  const dims = data.dimensions || {}
  const progress = data.progress || {}

  return (
    <div className="space-y-4">
      {ask}
      {practice}
      {/* Header */}
      <div className="text-xs text-muted-foreground space-y-0.5">
        <div>
          User: <span className="text-foreground font-medium">{data.user}</span>
          {(site || data.cluster) && <> · Cluster: <span className="text-foreground font-medium">{site || data.cluster}</span></>}
          {' '}· Partition: {data.partition}
        </div>
        <div>State: <span className="text-foreground font-medium" title={data.state}>{tableWord(data.state)}</span></div>
        <JobTimes j={facts.data?.job || j} />
      </div>

      <UsedAsked j={facts.data?.job || j} summary={facts.data?.summary} />

      {/* Proficiency Scores */}
      <div className="space-y-3">
        <h4 className="flex items-center gap-1 text-sm font-semibold">
          Proficiency Scores
          <InfoTip label="What these scores are">
            This job's score, 0 to 100, on each dimension that applies to it; one it doesn't use,
            or that wasn't measured, isn't shown. One it couldn't have asked less of (one core, the
            least memory, a job of a few minutes) is said, not scored. {LEVELS}
          </InfoTip>
        </h4>
        {Object.entries(dims).map(([name, dim]) => (
          <DimensionBar key={name} name={name} dim={dim} />
        ))}
        <div className="border-t border-border pt-3">
          <div className="flex items-center justify-between">
            <span className="inline-flex items-center gap-1 text-sm font-medium">
              Overall Score
              <InfoTip label="What the overall score is">{jobOverallHelp(data.weights)}</InfoTip>
            </span>
            {data.overall_score == null ? (
              <span className="text-xs text-muted-foreground">not scored: nothing in this job could be judged</span>
            ) : (
              <div className="flex items-center gap-2">
                <span className="text-lg font-bold">{Math.round(data.overall_score)}<span className="text-xs text-muted-foreground font-normal">/100</span></span>
                <LevelBadge level={data.overall_level} />
              </div>
            )}
          </div>
          {data.overall_score != null && (
            <ProgressBar value={data.overall_score} color={SCORE_COLORS(data.overall_score)} />
          )}
        </div>
      </div>

      {/* Suggestions: none for a practice run (fix 92): its size says nothing about real work */}
      {j.practice && (
        <p className="text-xs text-muted-foreground">
          A practice run&apos;s scores say how this small run used what it asked. No advice is given from it: its size
          says nothing about what your real work needs, and nomad leaves it out when it sizes your next jobs.
        </p>
      )}
      {!j.practice && Object.values(dims).some(d => worthSaying(d.suggestion)) && (
        <div className="space-y-2">
          <h4 className="text-sm font-semibold">Recommendations for the next job</h4>
          {Object.entries(dims).map(([name, dim]) => {
            if (!worthSaying(dim.suggestion)) return null
            return (
              <div key={name} className="text-xs text-muted-foreground bg-muted/30 rounded-md px-3 py-2">
                <span className="text-foreground font-medium capitalize">{name === 'io' ? 'I/O' : name === 'cpu' ? 'CPU' : name === 'gpu' ? 'GPU' : name.replace('_', ' ')}:</span> {typeof dim.suggestion === 'string' ? dim.suggestion : (dim.suggestion?.display || dim.suggestion?.rationale || '')}
                {/* What this job asked for, beside it (fix 128): the line alone read as what it was given. */}
                {askedWords(dim.suggestion) && (
                  <span className="text-muted-foreground"> (this job asked for {askedWords(dim.suggestion)})</span>
                )}
              </div>
            )
          })}
        </div>
      )}

      {/* Compared with the person's recent jobs. nomad sends one entry per
          dimension; the page used to look for progress.dimensions, which
          nomad never sent, so this never showed. */}
      {Object.keys(progress).length > 0 && (
        <div className="space-y-2">
          <h4 className="flex items-center gap-1 text-sm font-semibold">
            Compared with recent jobs
            <InfoTip label="What this compares">
              On the left, the average score of {data.user}'s recent finished jobs: their 30
              latest, leaving out the newest (usually this one). On the right, this job. A
              dimension needs at least 3 of those jobs to compare. Better or worse means more
              than 5 points apart.
            </InfoTip>
          </h4>
          {Object.entries(progress).map(([dim, vals]) => (
            <ProgressArrow key={dim} label={dim} before={vals?.previous_avg} now={vals?.current} />
          ))}
        </div>
      )}
      <OtherJobs data={facts.data} />
    </div>
  )
}

// Used against asked, in the jobs list (fix 86): cores kept busy above,
// memory at its peak below, each coloured when far under or near what was
// asked, its words in its tip.
function UsedCell({ j }) {
  const fits = [coreFit(j.avg_cpu_percent, j.req_cpus), memFit(j.peak_memory_gb, j.req_mem_mb, j.req_nodes, j.max_tasks)]   // tasks: fix 88
  // A practice run (fix 92): what it used, without colour or advice (its size is the lesson, not a fault)
  const [cores, mem] = j.practice ? fits.map((f) => f && { ...f, tone: null, title: PRACTICE_FIT }) : fits
  return (
    <td className="px-3 py-1.5 text-right text-xs whitespace-nowrap leading-tight">
      {!cores && !mem ? '\u2014' : (
        <>
          <div className={cn(cores?.tone && TONE[cores.tone])} title={cores?.title}>
            {cores ? `${cores.text}${/ of /.test(cores.text) ? ' cores' : ''}` : '\u2014'}
          </div>
          <div className={cn(mem?.tone ? TONE[mem.tone] : 'text-muted-foreground')} title={mem?.title}>{mem ? mem.text : '\u2014'}</div>
        </>
      )}
    </td>
  )
}

export function EduExplainPage() {
  // A link can open a particular job: /edu/explain?job=511492&site=clusterA,
  // and &submit= its submit time, naming one of a number used again (fix 56).
  // The job open is always the address's (fix 118): opening one puts it
  // there, so the trail names it, the link can be passed on, and Back closes
  // it.
  const [params, setParams] = useSearchParams()
  const location = useLocation()
  const navigate = useNavigate()
  const askedJob = params.get('job')
  const askedSite = params.get('site')
  const askedSubmit = params.get('submit')
  const selected = askedJob ? { id: askedJob, site: askedSite, submit: askedSubmit } : null
  // Another job asked for while the page is open (search, fix 54): that one,
  // scrolled to as a first visit's is. Not one opened here (picked).
  const firstAsk = useRef(true)
  const picked = useRef(false)
  const hold = useRef(null)
  // ... or the jobs that ended a certain way in a period, as the Dashboard
  // counts them (fix 51): ?state=FAILED,TIMEOUT&days=30, and one person's
  // (fix 52): &user_name=. The server still shows only what the caller may
  // see, so someone else's name gives a viewer an empty list, not their jobs.
  const states = (params.get('state') || '').split(',').filter((x) => /^[A-Z_]{2,20}$/.test(x)).slice(0, 12)
  const days = [7, 30, 90].includes(Number(params.get('days'))) ? Number(params.get('days')) : null
  const person = (params.get('user_name') || '').trim().slice(0, 64) || null
  // ... and one cluster's (fix 115): &cluster=, from Systems and busy times.
  const onCluster = /^[A-Za-z0-9_.-]{1,64}$/.test(params.get('cluster') || '') ? params.get('cluster') : null
  const narrowed = states.length > 0 || days != null || person != null || onCluster != null
  const listUrl = narrowed
    ? `/edu/explain?${new URLSearchParams({ limit: '200', ...(states.length ? { state: states.join(',') } : {}), ...(days ? { days: String(days) } : {}), ...(person ? { user_name: person } : {}), ...(onCluster ? { cluster: onCluster } : {}) })}`
    : '/edu/explain?limit=50'
  const { data, loading, error } = useApi(listUrl)
  const isSelected = (j) => Boolean(selected) && selected.id === j.job_id && (selected.site ?? null) === (j.site ?? null) &&
    (!selected.submit || !j.submit_time || selected.submit === j.submit_time)
  const wide = useWide()
  const [readyFor, setReadyFor] = useState(null)
  const selKey = selected ? `${selected.site ?? ''}:${selected.id}:${selected.submit ?? ''}` : null
  // Opened from a link (?job=) or a search: scrolled to once drawn, on any
  // screen now that the details open under the job's row (fix 118).
  const [selRef, ask] = useRevealOnLoad(readyFor === selKey ? selKey : LOADING, false, !!askedJob)
  useEffect(() => {
    if (firstAsk.current) { firstAsk.current = false; return }
    if (picked.current) { picked.current = false; return }
    if (askedJob) ask()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [askedJob, askedSite, askedSubmit])
  // Open a job (null: close it), in the address. Opening one where none was
  // open is a step Back undoes; opening another replaces it; closing one so
  // opened goes Back.
  const openJob = (j) => {
    picked.current = true
    const opened = location.state?.opened === true
    if (!j && opened) { navigate(-1); return }
    const next = new URLSearchParams(params)
    for (const k of ['job', 'site', 'submit']) next.delete(k)
    if (j) {
      next.set('job', String(j.job_id))
      if (j.site) next.set('site', j.site)
      if (j.submit_time) next.set('submit', j.submit_time)
    }
    setParams(next, { replace: Boolean(selected), state: j ? { opened: !selected || opened } : null })
  }
  // A row picked: its details open under it (fix 118; before, beside the
  // list from 1024 px, next to the jobs that ended even for a running one).
  // Picked again: closed. On a wide screen the row stays where it was under
  // the pointer; on a phone it goes to the top, as before.
  const pick = (j, e) => {
    const row = e?.currentTarget?.closest ? e.currentTarget.closest('tr') || e.currentTarget : null
    if (isSelected(j)) {
      // Closed: the list goes back into its box; the row kept in sight.
      if (row) hold.current = { row, top: row.getBoundingClientRect().top, at: Date.now(), once: true }
      openJob(null)
      return
    }
    if (!wide) {
      ask()
      reveal(row)
    } else if (row) {
      hold.current = { row, top: row.getBoundingClientRect().top, at: Date.now() }
    }
    openJob(j)
  }
  // Held until its details have arrived (a page short below the row can't
  // keep it there while the ones above close), at most a few seconds.
  useLayoutEffect(() => {
    const h = hold.current
    if (!h) return
    holdInPlace(h.row, h.top)
    if (h.once || readyFor === selKey || Date.now() - h.at > 3000) hold.current = null
  })
  // The running and waiting list, asked for as JobsNow asks (one request):
  // whether the job open is one of them, so its details open under its row.
  const showNow = !states.length && !days
  const { data: nowData, loading: nowLoading } = useApi(showNow ? nowUrl(person) : null, { refreshInterval: 120000 })

  if (loading) {
    return <div className="flex items-center justify-center h-64 text-muted-foreground"><Loader2 className="h-5 w-5 animate-spin mr-2" /> Loading...</div>
  }

  if (error) {
    return <div className="flex items-center justify-center h-64 text-destructive"><AlertTriangle className="h-5 w-5 mr-2" /> {error}</div>
  }

  const jobs = data?.jobs || []
  const inNow = (nowData?.now || []).some(isSelected)
  const scoped = !!data?.scoped
  // Name the owner unless every job is the caller's own (their own list would
  // repeat their name on every row): a PI's list of the lab's jobs names who
  // ran each, even when the newest are all one member's.
  const me = currentUser()?.username
  const allMine = jobs.length > 0 && jobs.every((j) => j.user_name === me)
  const showUser = !allMine && (scoped || new Set(jobs.map((j) => j.user_name)).size > 1)
  // Health, the job collector's 0–1 grade, for staff only (fix 121): beside
  // the 0–100 scores everyone else sees, a second scale says nothing new.
  const health = isStaff(currentUser())
  // Whose jobs the narrowed list is, in words.
  const other = person && person !== me ? person : null
  const whose = other ? `${other}'s ` : person || (scoped && allMine) ? 'your ' : ''

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-3">
        <GraduationCap className="h-6 w-6 text-brand-500" />
        <h1 className="text-2xl font-semibold tracking-tight">{other ? `${other}'s jobs` : person || (scoped && allMine) ? 'My jobs' : scoped && jobs.length ? "The lab's jobs" : 'Jobs'}</h1>
      </div>
      {narrowed && (
        <p className="-mt-3 text-xs rounded-md border border-border bg-card px-3 py-2 flex flex-wrap items-center gap-x-3 gap-y-1">
          <span>
            Showing {whose}{states.length ? `${states.join(', ')} ` : ''}jobs that ended
            {onCluster ? ` on ${onCluster}` : ''}
            {days ? ` in the last ${days} days` : ''}{jobs.length >= 200 ? ' (the newest 200)' : ''}.
          </span>
          <Link to="/edu/explain" className="text-brand-400 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-500 rounded">Show the latest jobs</Link>
        </p>
      )}
      {jobs.length > 0 && !narrowed && (
        <p className="-mt-3 max-w-3xl text-sm text-muted-foreground">
          {scoped && allMine ? 'Your' : scoped ? "Your and your lab's members'" : 'The'} jobs running and waiting now, then the {jobs.length} that
          ended last, newest first. Pick one to see how well it used what it asked for.
        </p>
      )}

      {/* Running and waiting now (fix 67): above the ones that ended, not when
          the list is narrowed to jobs that ended a certain way or in a period. */}
      {showNow && (
        <section className="rounded-lg border border-border bg-card p-4">
          <JobsNow user={person} show={10} title="Running and waiting now" onPick={pick}
                   isOpen={(j) => isSelected(j) && !jobs.some(isSelected)} openRef={selRef}
                   detail={() => (
                     <InlineDetail className="max-w-5xl">
                       <JobDetail key={selKey} jobId={selected.id} site={selected.site} submit={selected.submit} onReady={setReadyFor} />
                     </InlineDetail>
                   )} />
        </section>
      )}

      {/* A job asked for that is in neither list (older than the newest 50,
          say): its analysis on its own, above the list. */}
      {selected && !jobs.some(isSelected) && !inNow && !(showNow && nowLoading && !nowData) && (
        <div ref={selRef} className="scroll-mt-2 rounded-lg border border-border bg-card p-4 [overflow-wrap:anywhere]">
          <h3 className="mb-3 text-sm font-medium">Job {jobNumber(selected.id)}{selected.site ? ` on ${selected.site}` : ''}{isEarlier(selected.id) ? ' (an earlier job of this number)' : ''}</h3>
          <JobDetail key={selKey} jobId={selected.id} site={selected.site} submit={selected.submit} onReady={setReadyFor} />
        </div>
      )}
      {jobs.length === 0 ? (
        <div className="rounded-lg border border-border bg-card p-8 text-center">
          <p className="text-sm font-medium">
            {narrowed ? `No ${other ? `jobs of ${other}'s${scoped ? ' that you may see' : ''}` : scoped || person ? 'jobs of yours' : 'jobs'} ended that way${days ? ' in the period' : ''}.`
              : scoped ? 'No jobs of yours have been analysed yet.' : 'No analysed jobs in the database yet.'}
          </p>
          <p className="mt-1 text-sm text-muted-foreground">
            Jobs appear here after they finish and the next sync brings them in.
            Each one gets a breakdown of how well it used what it asked for.
          </p>
        </div>
      ) : (

      <div>
        {/* Job list: each job's details open under its row (fix 118), in a
            box about 12 rows tall that scrolls inside (the page rules); with
            a job open, the whole list, so its details have the room. */}
        <ScrollBox label="Jobs that ended" rowRem={2.85} open={jobs.some(isSelected)} className="border border-border bg-card">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border bg-muted/50">
                <th className="text-left px-3 py-2.5 font-medium text-muted-foreground text-xs">Job ID</th>
                <th className="hidden sm:table-cell text-left px-3 py-2.5 font-medium text-muted-foreground text-xs">Cluster</th>
                {showUser && <th className="hidden sm:table-cell text-left px-3 py-2.5 font-medium text-muted-foreground text-xs">User</th>}
                <th className="hidden lg:table-cell text-left px-3 py-2.5 font-medium text-muted-foreground text-xs">Name</th>
                <th className="hidden sm:table-cell text-left px-3 py-2.5 font-medium text-muted-foreground text-xs">State</th>
                <th className="hidden xl:table-cell text-left px-3 py-2.5 font-medium text-muted-foreground text-xs">Started</th>
                <th className="hidden md:table-cell text-left px-3 py-2.5 font-medium text-muted-foreground text-xs">Ended</th>
                {health && <th className="hidden lg:table-cell text-right px-3 py-2.5 font-medium text-muted-foreground text-xs">
                  <span className="inline-flex items-center gap-1">Health
                    <InfoTip label="What Health means">
                      A quick 0–1 grade the job collector gives each job: it starts at 0.5, gains
                      0.3 for finishing cleanly (loses 0.3 for failing or timing out), and moves by
                      0.1 or 0.2 for using its cores well or badly, memory near what it asked,
                      swapping, and heavy use of network storage. The scores on the right are the
                      fuller picture. “—”: not measured (yet). A job's usage is read from Slurm's
                      accounting a few minutes after it ends, and reaches this page with the next
                      sync.
                    </InfoTip>
                  </span>
                </th>}
                <th className="text-right px-3 py-2.5 font-medium text-muted-foreground text-xs">
                  <span className="inline-flex items-center gap-1 whitespace-nowrap">Used
                    <InfoTip label="What Used means">
                      What the job used of what it asked for, from Slurm's accounting once it ended
                      (each figure's tip says it in words). Above: the cores it kept busy on average,
                      of those asked; amber under half, so fewer would have done. For a job that runs
                      many tasks at once (MPI, srun -n) it reads low: nomad takes Slurm's per-task
                      average. Below: the most memory it held at once, of what it asked for (on one
                      node: Slurm asks and measures per node); amber under a quarter, so asking for
                      less would let it start sooner and leave the rest to others; red near all of
                      it, so a little more would be safer. “—”: not measured.
                    </InfoTip>
                  </span>
                </th>
                <th className="px-2 py-2.5"></th>
              </tr>
            </thead>
            <tbody>
              {jobs.map((j) => (
                <Fragment key={`${j.site}:${j.job_id}:${j.submit_time ?? ""}`}>
                <tr
                  ref={isSelected(j) ? selRef : undefined}
                  onClick={(e) => pick(j, e)}
                  aria-expanded={!!isSelected(j)}
                  className={cn(
                    'border-b border-border last:border-0 cursor-pointer transition-colors scroll-mt-2',
                    isSelected(j) ? 'bg-brand-500/10' : 'hover:bg-muted/30'
                  )}
                >
                  <td className="px-3 py-2 font-mono text-xs">
                    {j.job_id}
                    {j.practice && (
                      <span className="ml-1.5 rounded border border-amber-500/40 bg-amber-500/10 px-1 font-sans text-[12px] text-amber-400"
                            title={`A practice run (nomad's ${j.practice} kit): its results mean nothing for research`}>practice</span>
                    )}
                    {/* On a phone the columns left out, on a line of their own. */}
                    <div className="sm:hidden font-sans text-[12px] text-muted-foreground truncate max-w-[52vw]">
                      {[j.state, showUser && j.user_name, j.job_name, j.site, whenShort(j.end_time) && `ended ${whenShort(j.end_time)}`].filter(Boolean).join(' · ')}
                    </div>
                  </td>
                  <td className="hidden sm:table-cell px-3 py-2 text-xs">{j.site || '\u2014'}</td>
                  {showUser && (
                    <td className="hidden sm:table-cell px-3 py-2 text-xs font-mono">
                      {/* Their jobs only (fix 62); the row itself still opens this job. */}
                      <Link to={`/edu/explain?${new URLSearchParams({ user_name: j.user_name })}`}
                            onClick={(e) => e.stopPropagation()} title={`Only ${j.user_name}'s jobs`}
                            className="hover:underline">{j.user_name}</Link>
                    </td>
                  )}
                  <td className="hidden lg:table-cell px-3 py-2 text-xs truncate max-w-[220px]" title={j.job_name}>{j.job_name}</td>
                  {/* "CANCELLED by 238474": the word, Slurm's in its tip (fix 86: room for Used; 1.83.0 plain words). */}
                  <td className="hidden sm:table-cell px-3 py-2 text-xs whitespace-nowrap" title={j.state}>{tableWord(j.state)}</td>
                  <td className="hidden xl:table-cell px-3 py-2 text-xs whitespace-nowrap text-muted-foreground">{whenShort(startOf(j)) || '\u2014'}</td>
                  <td className="hidden md:table-cell px-3 py-2 text-xs whitespace-nowrap text-muted-foreground"
                      title={Number.isFinite(j.runtime_seconds) ? `ran ${span(j.runtime_seconds / 60)}` : undefined}>
                    {whenShort(j.end_time) || '\u2014'}
                  </td>
                  {health && <td className="hidden lg:table-cell px-3 py-2 text-right text-xs font-medium">{j.health_score?.toFixed(1) || '\u2014'}</td>}
                  <UsedCell j={j} />
                  <td className="px-2 py-2"><ChevronRight className={cn('h-3 w-3 text-muted-foreground transition-transform', isSelected(j) && 'rotate-90')} /></td>
                </tr>
                {isSelected(j) && (
                  <tr className="border-b border-border">
                    <td colSpan={8 + (showUser ? 1 : 0) + (health ? 1 : 0)} className="p-0 [overflow-wrap:anywhere]">
                      <InlineDetail className="max-w-5xl"><JobDetail key={selKey} jobId={selected.id} site={selected.site} submit={selected.submit} onReady={setReadyFor} /></InlineDetail>
                    </td>
                  </tr>
                )}
                </Fragment>
              ))}
            </tbody>
          </table>
        </ScrollBox>

      </div>
      )}
    </div>
  )
}
