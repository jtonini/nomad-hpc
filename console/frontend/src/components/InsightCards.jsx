import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  AlertCircle, ArrowUpCircle, Check, CheckCircle2, ChevronDown, ChevronRight, Clock, Copy, HardDrive, Server, Users,
} from 'lucide-react'
import { cn } from '@/lib/utils'
import { issueCounts, isFailedCard } from '@/lib/issueCounts'
import { FIRST, countsLess, jobRow, listNote, weightWords, weightsOrNull } from '@/lib/flaggedJobs'
import { InfoTip } from '@/components/common/InfoTip'

// The cards that present nomad's per-user insights. Shared by My Activity and
// Recommendations so the two pages always show the same guidance: My Activity
// once read field names the API never sent, and showed bare headings.

const SEVERITY_STYLES = {
  critical: 'bg-red-500/20 text-red-400 border-red-500/30',
  high: 'bg-amber-500/20 text-amber-400 border-amber-500/30',
  medium: 'bg-sky-500/20 text-sky-400 border-sky-500/30',
}

// Human-readable severity: reads as guidance, not a bare grade.
const SEVERITY_LABEL = {
  critical: 'Priority',
  high: 'Needs attention',
  medium: 'Worth reviewing',
}

const VERDICT_META = {
  promote: {
    icon: ArrowUpCircle,
    accent: 'text-emerald-400',
    ring: 'border-emerald-500/40 bg-emerald-500/5',
    badge: 'bg-emerald-500/20 text-emerald-400',
    label: 'Cluster Promotion',
  },
  workload_fits_tool: {
    icon: CheckCircle2,
    accent: 'text-sky-400',
    ring: 'border-sky-500/40 bg-sky-500/5',
    badge: 'bg-sky-500/20 text-sky-400',
    label: 'Workstation Is Right',
  },
  exhausted_everywhere: {
    icon: AlertCircle,
    accent: 'text-amber-400',
    ring: 'border-amber-500/40 bg-amber-500/5',
    badge: 'bg-amber-500/20 text-amber-400',
    label: 'Exceeds Local Capacity',
  },
}

function CopyButton({ text }) {
  const [copied, setCopied] = useState(false)
  const onCopy = () => {
    navigator.clipboard.writeText(text)
    setCopied(true)
    setTimeout(() => setCopied(false), 1500)
  }
  return (
    <button
      onClick={onCopy}
      className="inline-flex items-center gap-1 text-[12px] text-muted-foreground hover:text-foreground transition-colors"
    >
      {copied ? <Check className="h-3 w-3 text-emerald-400" /> : <Copy className="h-3 w-3" />}
      {copied ? 'Copied' : 'Copy'}
    </button>
  )
}

// A size in GB as people read it: "0.4 GB" under 10, whole GB above.
function gbText(gb) {
  return gb < 10 ? `${Number(gb).toFixed(1)} GB` : `${Math.round(gb)} GB`
}

// Humanize a queue wait (mirrors the CLI's _format_wait): min / hours / days.
function formatWait(hours) {
  if (hours < 1) return `${Math.max(1, Math.round(hours * 60))} min`
  if (hours < 48) return hours >= 2 ? `${Math.round(hours)}h` : '1h'
  return `${Math.round(hours / 24)} days`
}

export function VerdictCard({ issue }) {
  const ctx = issue.context || {}
  const meta = VERDICT_META[ctx.verdict] || VERDICT_META.workload_fits_tool
  const Icon = meta.icon

  return (
    <div className={cn('rounded-lg border p-5', meta.ring)}>
      <div className="flex items-start gap-3">
        <Icon className={cn('h-6 w-6 mt-0.5 shrink-0', meta.accent)} />
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2 mb-1">
            <h3 className="text-base font-semibold">{issue.dimension}</h3>
            <span className={cn('text-[12px] font-medium px-2 py-0.5 rounded-full', meta.badge)}>
              {meta.label}
            </span>
          </div>

          {/* Stat row */}
          <div className="flex flex-wrap gap-4 mt-2 mb-3 text-xs text-muted-foreground">
            {/* The host's memory only when it is known (a compute verdict
                may not have it: it showed "0 GB host" before 1.84.2). */}
            {ctx.peak_gb != null && (
              <span className="inline-flex items-center gap-1.5">
                <HardDrive className="h-3.5 w-3.5" />
                {ctx.host_gb > 0
                  ? `Peak ${gbText(ctx.peak_gb)} / ${gbText(ctx.host_gb)} host`
                  : `Memory peak ${gbText(ctx.peak_gb)}`}
              </span>
            )}
            {ctx.busy_cores != null && ctx.host_cores > 0 && (
              <span className="inline-flex items-center gap-1.5">
                <Server className="h-3.5 w-3.5" />
                About {Math.round(ctx.busy_cores)} of {ctx.host_cores} cores busy
              </span>
            )}
            {ctx.span_hours != null && (
              <span className="inline-flex items-center gap-1.5">
                <Clock className="h-3.5 w-3.5" />
                {ctx.span_hours.toFixed(1)}h avg span
              </span>
            )}
            {ctx.session_count != null && (
              <span className="inline-flex items-center gap-1.5">
                <Users className="h-3.5 w-3.5" />
                {ctx.session_count} sessions
              </span>
            )}
            {ctx.queue && ctx.queue.wait_hours != null && (
              <span className={cn(
                'inline-flex items-center gap-1.5 font-medium',
                ctx.queue.zone === 'hedge' ? 'text-red-400'
                  : ctx.queue.zone === 'caveat' ? 'text-amber-400'
                  : 'text-muted-foreground'
              )}>
                <Clock className="h-3.5 w-3.5" />
                {formatWait(ctx.queue.wait_hours)} queue
              </span>
            )}
          </div>

          <p className="text-sm text-foreground/90 leading-relaxed">{issue.rationale}</p>

          {/* Promote: target + sbatch snippet */}
          {ctx.verdict === 'promote' && (
            <div className="mt-4 space-y-3">
              <div className="flex items-center gap-2 text-xs">
                <Server className="h-3.5 w-3.5 text-emerald-400" />
                <span className="text-muted-foreground">Suggested target:</span>
                <span className="font-medium text-foreground">
                  {ctx.target_cluster} · {Math.round(ctx.target_memory_gb)} GB
                  {ctx.target_partition ? ` · ${ctx.target_partition}` : ''}
                </span>
                {ctx.headroom_ratio != null && (
                  <span className="text-emerald-400 font-medium">room for {ctx.headroom_ratio}× your peak</span>
                )}
              </div>
              {ctx.sbatch_snippet && (
                <div className="rounded-md border border-border bg-background/60 overflow-hidden">
                  <div className="flex items-center justify-between px-3 py-1.5 border-b border-border bg-muted/30">
                    <span className="text-[12px] font-medium text-muted-foreground uppercase tracking-wide">sbatch directives</span>
                    <CopyButton text={ctx.sbatch_snippet} />
                  </div>
                  <pre className="px-3 py-2.5 text-xs font-mono text-foreground/90 overflow-x-auto whitespace-pre">{ctx.sbatch_snippet}</pre>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

// How many jobs a card rests on (fix 111): advice about size from the jobs
// that completed, the others said; a "Jobs that failed" card, how many failed.
// The count is a button when nomad sent the jobs (1.47.0, fix 114): it opens
// them under the card.
function Counts({ issue, open, onToggle }) {
  const c = issueCounts(issue)
  const n = (issue.jobs || []).length
  const main = <span className="font-medium text-foreground">{c.main}</span>
  return (
    <span>
      {n ? (
        <button type="button" onClick={onToggle} aria-expanded={open}
                title={open ? 'Hide the jobs' : 'Show the jobs'}
                className="inline-flex items-center gap-0.5 rounded underline decoration-dotted underline-offset-2 hover:decoration-solid focus:outline-none focus-visible:ring-1 focus-visible:ring-brand-400">
          {main}
          <ChevronDown className={cn('h-3 w-3 text-foreground transition-transform', open && 'rotate-180')} aria-hidden="true" />
        </button>
      ) : main}
      {isFailedCard(issue) || c.said ? '' : ' flagged for this'}
      {c.left && <span title="A job that failed early used little because it never reached its work, so it says nothing of what the work needs: no advice to ask for less is drawn from it."> · {c.left}</span>}
    </span>
  )
}

// The jobs a card was found in, newest first (fix 114): each one's page, when
// it ended, what it asked and used for this, how it ended.
export function FlaggedJobs({ issue, viewer = {} }) {
  const [all, setAll] = useState(false)
  const jobs = issue.jobs || []
  const shown = all ? jobs : jobs.slice(0, FIRST)
  const note = listNote(issue, shown.length)
  const failed = isFailedCard(issue)
  return (
    <div className="mt-3 rounded-md border border-border bg-background/40">
      <ul className="divide-y divide-border">
        {shown.map((j) => {
          const r = jobRow(j, viewer)
          return (
            <li key={`${j.site}-${r.id}`} className="px-3 py-2 text-[12px]">
              <div className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5">
                <Link to={r.link} className="font-mono font-medium text-brand-400 hover:underline">{r.id}</Link>
                {r.name && <span className="min-w-0 max-w-[16rem] truncate text-foreground/80" title={r.name}>{r.name}</span>}
                {!failed && r.use && <span className="w-full text-foreground sm:w-auto sm:ml-auto">{r.use}</span>}
              </div>
              <div className="mt-0.5 text-[12px] text-muted-foreground">
                {[r.ended && `ended ${r.ended}`, r.outcome, !failed && r.score != null && `scored ${r.score}`]
                  .filter(Boolean).join(' · ')}
              </div>
            </li>
          )
        })}
      </ul>
      {(note.more > 0 || note.text) && (
        <div className="flex items-center justify-between gap-2 border-t border-border px-3 py-1.5 text-[12px] text-muted-foreground">
          <span>{note.text}</span>
          {note.more > 0 && (
            <button type="button" onClick={() => setAll(true)} className="text-brand-400 hover:underline">
              Show all {jobs.length}
            </button>
          )}
        </div>
      )}
    </div>
  )
}

// compact (fix 114): a card that counts less in the overall score (the time
// limit, I/O); its reasoning behind the (i), not a paragraph.
// openKey ({key, n}): a page asked for this dimension's jobs (How I'm doing's
// scores, fix 114): the card opens them, and the first such card comes into view.
// number: its place in a page's list of what to change (the page rules: the
// title and how much it matters first, the change itself the largest line,
// why in a sentence, the numbers behind it on asking).
export function DimensionCard({ issue, showFraming = true, compact = false, viewer = {}, openKey = null, first = false, number = null }) {
  const sev = SEVERITY_STYLES[issue.severity] || SEVERITY_STYLES.medium
  const [open, setOpen] = useState(false)
  const ref = useRef(null)
  useEffect(() => {
    if (!openKey || openKey.key !== issue.dimension_key || !(issue.jobs || []).length) return
    setOpen(true)
    if (first) ref.current?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }, [openKey?.n])
  const jobs = (issue.jobs || []).length
  const change = issue.directive_label ? (
    <>Change <span className="font-mono font-medium text-foreground">{issue.directive_label}</span></>
  ) : issue.suggested_display ? (
    <>Use <span className="font-medium text-foreground">{issue.suggested_display}</span>
      {issue.current_display ? <span className="text-muted-foreground"> (now {issue.current_display})</span> : null}</>
  ) : null
  // How the number was found: with the jobs when they open; on its own line when there are none to open.
  const how = issue.suggestion_rationale
    ? <p className="text-xs text-muted-foreground">How this was worked out: {issue.suggestion_rationale}.</p>
    : null
  return (
    <div ref={ref} className={cn('scroll-mt-4 rounded-lg border border-border bg-card', compact ? 'px-4 py-3' : 'p-4')}>
      <div className="flex items-start gap-3">
        {number != null && (
          <span aria-hidden="true"
                className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-brand-500/15 text-sm font-semibold text-brand-400">
            {number}
          </span>
        )}
        <div className="min-w-0 flex-1 space-y-2">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <h4 className={cn('flex items-center gap-1 font-semibold', compact ? 'text-sm' : 'text-base')}>
              {issue.dimension}
              {compact && issue.rationale && <InfoTip label={`Why ${issue.dimension}`}>{issue.rationale}</InfoTip>}
            </h4>
            <span className={cn('rounded-full border px-2 py-0.5 text-[12px] font-medium', sev)}>
              {SEVERITY_LABEL[issue.severity] || issue.severity}
            </span>
            {issue.cluster && issue.partition && (
              <span className="text-xs text-muted-foreground">on {issue.cluster} / {issue.partition}</span>
            )}
          </div>
          {!compact && showFraming && issue.rationale && (
            <p className="max-w-prose text-sm text-muted-foreground">{issue.rationale}</p>
          )}
          {change && (
            <p className={cn('rounded-md border border-border bg-muted/40 px-3 py-2 [overflow-wrap:anywhere]', compact ? 'text-xs' : 'text-sm')}>{change}</p>
          )}
          <div className="text-xs text-muted-foreground">
            <Counts issue={issue} open={open} onToggle={() => setOpen(!open)} />
          </div>
          {!jobs && how}
          {open && (
            <>
              {how}
              <FlaggedJobs issue={issue} viewer={viewer} />
            </>
          )}
        </div>
      </div>
    </div>
  )
}

// The cards that count less (the time limit, I/O), after the others under
// their own heading (fix 114). weights: the page's data says them.
export function CountsLessHeading({ weights }) {
  return (
    <h3 className="flex items-center gap-1 text-base font-semibold pt-2">
      Also worth a look
      <InfoTip label="Why these come last">
        {weightsOrNull(weights)
          ? `These count less in the overall score. ${weightWords(weights)}: the cores and memory a job holds keep others waiting, while a generous time limit mostly makes the job itself start later.`
          : 'The time limit and I/O: the cores and memory a job holds keep others waiting, while a generous time limit mostly makes the job itself start later.'}
      </InfoTip>
    </h3>
  )
}

// Verdicts first (a verdict changes where the work should run), then the
// per-dimension issues, explaining each dimension once; those that count
// less in the overall last, shorter (fix 114).
// only: 'main' (verdicts and the cards that count fully) or 'less' (the others,
// without their heading), for a page that sets them apart itself (How I'm doing).
export function IssueList({ issues, weights = null, viewer = {}, only = null, openKey = null, numbered = false }) {
  const verdicts = only === 'less' ? [] : issues.filter((i) => i.kind === 'verdict')
  const dimensions = issues.filter((i) => i.kind !== 'verdict')
  const main = only === 'less' ? [] : dimensions.filter((d) => !countsLess(d))
  const less = only === 'main' ? [] : dimensions.filter(countsLess)
  const seen = new Set()
  const firstOf = new Set()
  const isFirst = (d) => !firstOf.has(d.dimension_key) && firstOf.add(d.dimension_key)
  return (
    <div className="space-y-3">
      {verdicts.map((v, i) => <VerdictCard key={`v-${i}`} issue={v} />)}
      {main.map((d, i) => {
        const first = !seen.has(d.dimension_key)
        seen.add(d.dimension_key)
        return <DimensionCard key={`d-${i}`} issue={d} showFraming={first} viewer={viewer} openKey={openKey}
                              first={isFirst(d)} number={numbered ? verdicts.length + i + 1 : null} />
      })}
      {less.length > 0 && !only && <CountsLessHeading weights={weights} />}
      {less.map((d, i) => <DimensionCard key={`l-${i}`} issue={d} compact viewer={viewer} openKey={openKey}
                                         first={isFirst(d)} />)}
    </div>
  )
}

// The change an issue asks for, in a line (fix 53): the setting to use, or
// for a verdict where the work should run. null when nomad suggests none.
export function issueChange(issue) {
  if (issue.kind === 'verdict') {
    const ctx = issue.context || {}
    if (ctx.verdict === 'promote' && ctx.target_cluster) {
      return `Run it on ${ctx.target_cluster}${ctx.target_partition ? ` (${ctx.target_partition})` : ''}`
        + (ctx.target_memory_gb ? ` with ${Math.round(ctx.target_memory_gb)} GB` : '')
    }
    return VERDICT_META[ctx.verdict]?.label || null
  }
  if (issue.directive_label) return `Change ${issue.directive_label}`
  if (issue.suggested_display) {
    return `Use ${issue.suggested_display}` + (issue.current_display ? ` (currently ${issue.current_display})` : '')
  }
  return null
}

// No setting to change (I/O, say): what nomad's own words say to do -- its
// rationale after the first sentence, which says why it matters.
export function issueAdvice(issue) {
  const parts = String(issue.rationale || '').match(/[^.!?]+[.!?]+(\s|$)/g) || []
  return parts.length > 1 ? parts.slice(1).join('').trim() : null
}

// The few that would help most, each with its change, and a way to the
// rest with the reasoning (Trajectory, fix 53). Verdicts first, as on
// Recommendations; the server orders the rest by severity.
export function TopIssues({ issues, limit = 3, moreTo, moreLabel }) {
  // The cores and memory before the time limit and I/O (fix 114).
  const dims = issues.filter((i) => i.kind !== 'verdict')
  const ordered = [...issues.filter((i) => i.kind === 'verdict'),
    ...dims.filter((i) => !countsLess(i)), ...dims.filter(countsLess)]
  const shown = ordered.slice(0, limit)
  return (
    <div className="space-y-2">
      <ul className="space-y-2">
        {shown.map((issue, i) => {
          const change = issueChange(issue)
          const snippet = issue.kind === 'verdict' ? issue.context?.sbatch_snippet : null
          const sev = issue.kind === 'verdict'
            ? VERDICT_META[issue.context?.verdict]?.badge || 'bg-muted text-muted-foreground'
            : SEVERITY_STYLES[issue.severity] || SEVERITY_STYLES.medium
          return (
            <li key={i} className="rounded-md border border-border bg-muted/20 px-3 py-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-baseline gap-2 min-w-0">
                  <span className="text-sm font-medium">{issue.dimension}</span>
                  {issue.cluster && issue.partition && (
                    <span className="text-[12px] text-muted-foreground font-mono truncate">{issue.cluster} / {issue.partition}</span>
                  )}
                </div>
                <span className={cn('text-[12px] font-medium px-2 py-0.5 rounded-full border border-transparent', sev)}>
                  {issue.kind === 'verdict' ? 'Where to run it' : (SEVERITY_LABEL[issue.severity] || issue.severity)}
                </span>
              </div>
              <div className="mt-1 text-xs">
                {change
                  ? <span className="font-mono text-foreground">{change}</span>
                  : issueAdvice(issue)
                    ? <span className="text-foreground">{issueAdvice(issue)}</span>
                    : <span className="text-muted-foreground">No single setting fixes this; the reasoning is on Recommendations.</span>}
                {issue.kind !== 'verdict' && issue.total_applicable > 0 && (() => {
                  const c = issueCounts(issue)
                  return <span className="text-muted-foreground"> · {c.main}{c.left ? ` · ${c.left}` : ''}</span>
                })()}
              </div>
              {snippet && (
                <div className="mt-1.5 flex items-start justify-between gap-2 rounded border border-border bg-background/60 px-2 py-1">
                  <pre className="text-[12px] font-mono text-foreground/90 overflow-x-auto whitespace-pre">{snippet}</pre>
                  <CopyButton text={snippet} />
                </div>
              )}
            </li>
          )
        })}
      </ul>
      {moreTo && (
        <Link to={moreTo} className="inline-flex items-center gap-1 text-xs text-brand-400 hover:underline">
          {moreLabel || (ordered.length > shown.length
            ? `${ordered.length - shown.length} more, and why each, on Recommendations`
            : 'Why each, on Recommendations')}
          <ChevronRight className="h-3 w-3" />
        </Link>
      )}
    </div>
  )
}
