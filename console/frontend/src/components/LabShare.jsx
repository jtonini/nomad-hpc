// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// My Lab > Cluster use (fix 83, nomad 1.30.0): how much of each cluster the
// lab's jobs used, and where -- its own condo, the shared nodes, other labs'
// condos -- against everyone else's use and what the nodes could have run;
// who waited for room while the lab's jobs ran there, and the lab's own
// waits. /api/v1/lab/share gives a PI their own labs, others' figures resting
// on fewer than 3 people left out; staff name the lab (``group``).
import { useState } from 'react'
import { Loader2, PieChart } from 'lucide-react'
import {
  Bar, CartesianGrid, ComposedChart, Legend, Line, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts'
import { useApi } from '@/hooks/useApi'
import { cn } from '@/lib/utils'
import { InfoTip } from '@/components/common/InfoTip'
import { span } from '@/lib/jobs'
import { WHERE_LABEL, segments, splitClusters, trendPoints, whoOf } from '@/lib/share'

const WINDOWS = [7, 30, 90, 365]
const LAB = '#6366f1'
const OTHERS = '#94a3b8'
const ELSEWHERE = '#a5b4fc'
const AXIS = { fontSize: 11, fill: '#94a3b8' }
const TOOLTIP_STYLE = { backgroundColor: 'hsl(240 10% 3.9%)', border: '1px solid hsl(240 3.7% 15.9%)',
                        borderRadius: 6, fontSize: 12 }
const num = (v, digits = 0) =>
  v == null ? '—' : Number(v).toLocaleString(undefined, { maximumFractionDigits: digits })
// One decimal near the ends, so 0.4% isn't 0% nor 99.5% all of it.
const pct = (v) => (v == null ? '—' : `${num(v, (v > 0 && v < 1) || (v > 99 && v < 100) ? 1 : 0)}%`)
const people = (n) => `${num(n)} ${n === 1 ? 'person' : 'people'}`
const times = (n) => (n === 1 ? 'once' : `${num(n)} times`)

const PART = {
  lab: 'bg-brand-500',
  partners: 'bg-sky-400',
  others: 'bg-slate-400 dark:bg-slate-500',
  idle: 'bg-muted',
  rest: '',
}
// Everyone else and idle together, where others' figures aren't shown: hatched.
const STYLE = { rest: { backgroundImage: 'repeating-linear-gradient(135deg, rgba(148,163,184,.5) 0 4px, transparent 4px 8px)' } }

// "N days left out": days of others' figures resting on too few people.
const daysOut = (n) => (n ? `${num(n)} ${n === 1 ? 'day' : 'days'} left out` : null)

function ShareBar({ row, label, who, few }) {
  const parts = segments(row)
  const out = daysOut(row.others_left_out_days)
  return (
    <div className="space-y-1">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3 text-sm">
        <span className="font-medium">{label}</span>
        <span className="text-xs text-muted-foreground">
          {num(row.nodes)} node{row.nodes === 1 ? '' : 's'}, {num(row.cores)} cores
          {row.gpus ? `, ${num(row.gpus)} GPUs` : ''}
        </span>
      </div>
      <div className="flex h-3 w-full overflow-hidden rounded bg-muted" role="img"
           aria-label={`${who}: ${pct(row.lab_pct)} of what these nodes could run`}>
        {parts.map((s) => (
          <div key={s.key} className={cn('h-full', PART[s.key])} style={{ width: `${s.pct}%`, ...STYLE[s.key] }} />
        ))}
      </div>
      <p className="text-xs leading-relaxed text-muted-foreground">
        <span className="text-foreground">{who} {num(row.lab_core_hours)} core-hours ({pct(row.lab_pct)})</span>
        {row.lab_gpu_hours ? `, ${num(row.lab_gpu_hours)} GPU-hours (${pct(row.lab_gpu_pct)})` : ''}
        {row.partners_core_hours != null && <> · the partner lab {num(row.partners_core_hours)}</>}
        {row.partners_core_hours != null ? <> · guests {num(row.guests_core_hours)}</>
          : !row.others_core_hours && !out ? <> · no one else</>
            : <> · everyone else {num(row.others_core_hours)} ({pct(row.others_pct)}, {people(row.others_people)}
                {out ? `; ${out}: ${few} those days` : ''})</>}
        {' '}· idle {row.idle_pct == null ? 'not shown' : pct(row.idle_pct)}
      </p>
    </div>
  )
}

function Waits({ waits, who, few, condo }) {
  if (!waits) return null
  const o = waits.others || {}
  const b = waits.behind_lab || {}
  const mine = waits.lab || {}
  const whoLow = who.toLowerCase()
  const out = daysOut(o.left_out_days)
  const dropped = out ? ` (${out}: ${few} waited those days)` : ''
  let others
  if (!o.jobs && out) {
    others = <>Other people's waits for room: {out} ({few} waited those days), and none on the other days.</>
  } else if (!o.jobs) others = <>No one else's job waited {waits.wait_minutes} minutes or more for room.</>
  else {
    // Of the days that can be shown, when some are left out (fix 85).
    const heldOut = daysOut(b.busy_left_out_days)
    const held = b.lab_of_busy_pct == null
      ? (heldOut ? `; what others held: ${heldOut}, ${few} those days` : '')
      : `, ${pct(b.lab_of_busy_pct)} of those in use${heldOut
        ? ` on the days that can be shown (${heldOut}: ${few} those days)` : ''}`
    others = (
      <>
        Other people's jobs waited {waits.wait_minutes} minutes or more for room {times(o.jobs)} ({people(o.people)},{' '}
        {span(o.mean_minutes)} on average){dropped}.{' '}
        {!b.jobs ? (
          <>None of them while {whoLow}'s jobs ran on the nodes they could use.</>
        ) : (
          <>
            {num(b.jobs)} of them ({people(b.people)}) waited while {whoLow}'s jobs ran on the nodes they could
            use, {num(b.hours)} hours of waiting in all; {whoLow} held on average {num(b.lab_cores_avg)} of
            the {num(b.cores_there_avg)} cores there{condo ? ' off its condo' : ''} then{held}.
          </>
        )}
      </>
    )
  }
  const heldOut = daysOut(mine.busy_left_out_days)
  const othersHeld = mine.others_of_busy_pct == null
    ? (heldOut ? `; what others held then: ${heldOut}, ${few} those days` : '')
    : heldOut
      ? `; on the days that can be shown, others held ${pct(mine.others_of_busy_pct)} of the cores in use then (${heldOut}: ${few} those days)`
      : `; others held ${pct(mine.others_of_busy_pct)} of the cores in use then`
  const own = mine.jobs ? (
    <>
      {who}'s own jobs waited {times(mine.jobs)} (typically {span(mine.median_minutes)}){othersHeld}.
    </>
  ) : <>{who}'s jobs didn't wait {waits.wait_minutes} minutes or more for room.</>
  return (
    <div className="space-y-1 text-sm leading-relaxed">
      <div className="flex items-center gap-1.5 font-medium">
        Waiting for room
        <InfoTip label="What waiting for room means">
          A job that waited {waits.wait_minutes} minutes or more for the cluster: Slurm said it waited for free
          nodes or for its turn (Resources, Priority), not for its own limits, a job it depends on, a hold or
          nodes down. It counts on the day it stopped waiting (it started, or was cancelled); a job still
          waiting counts when it stops. Which nodes it could use: its partitions' nodes now. While the lab's
          jobs ran there counts the lab's jobs off its own condo (its own nodes are its own to use). At the
          same time is not because of: Slurm's priorities, the jobs' sizes and everyone's jobs decide who
          starts when.
        </InfoTip>
      </div>
      <p className="text-muted-foreground">{others}</p>
      <p className="text-muted-foreground">{own}</p>
    </div>
  )
}

// With a condo of its own: the lab's use on it and elsewhere, against what its
// condo could run (above the line, it needed more than it has). Without one:
// the lab and everyone else, against what the cluster could run.
function Trend({ trend, days, step, condo, partial }) {
  const points = trendPoints(trend)
  if (points.length < 2) return null
  const unit = step === 1 ? 'each day' : step === 7 ? 'a day, on average over each week'
    : 'a day, on average over each four weeks'
  const out = points.reduce((a, p) => a + p.leftOut, 0)
  return (
    <div>
      <p className="mb-1 text-xs text-muted-foreground">
        {condo
          ? <>The lab's core-hours {unit} over the last {days} days, on its own condo and elsewhere, against
              what its condo could have run: above the line, the lab ran more than its condo could hold</>
          : <>Core-hours {unit} over the last {days} days, against what the cluster's nodes could have run
              {out ? ` (everyone else: ${daysOut(out)})` : ''}</>}
        {partial ? '; today so far' : ''}
      </p>
      <div className="h-40">
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={points} margin={{ top: 4, right: 8, bottom: 0, left: 0 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="#334155" opacity={0.35} vertical={false} />
            <XAxis dataKey="label" tick={AXIS} interval="preserveStartEnd" minTickGap={24} />
            <YAxis tick={AXIS} width={52} tickFormatter={(v) => num(v)} />
            <Tooltip contentStyle={TOOLTIP_STYLE} formatter={(v, name) => [v == null ? 'not shown' : num(v), name]} />
            <Legend wrapperStyle={{ fontSize: 11 }} />
            {condo ? (
              <>
                <Bar dataKey="labOwn" name="On its condo" stackId="u" fill={LAB} isAnimationActive={false} />
                <Bar dataKey="labElsewhere" name="Elsewhere" stackId="u" fill={ELSEWHERE} isAnimationActive={false} />
                <Line dataKey="ownCapacity" name="What its condo could run" stroke="#f59e0b" strokeDasharray="4 3"
                      dot={false} isAnimationActive={false} />
              </>
            ) : (
              <>
                <Bar dataKey="lab" name="The lab" stackId="u" fill={LAB} isAnimationActive={false} />
                <Bar dataKey="others" name="Everyone else" stackId="u" fill={OTHERS} isAnimationActive={false} />
                <Line dataKey="capacity" name="What the nodes could run" stroke="#f59e0b" strokeDasharray="4 3"
                      dot={false} isAnimationActive={false} />
              </>
            )}
          </ComposedChart>
        </ResponsiveContainer>
      </div>
    </div>
  )
}

function ClusterCard({ c, lab, days, step, few, wholeDays }) {
  const who = whoOf(lab)
  const t = c.total || {}
  const condos = c.own_condos || []
  const labelOf = (r) => {
    if (r.where !== 'own_condo') return WHERE_LABEL[r.where]
    const names = condos.map((o) => o.label).join(', ')
    const shared = condos.flatMap((o) => o.shared_with || [])
    return `${condos.length > 1 ? 'Its own condos' : 'Its own condo'}${names ? ` (${names})` : ''}` +
      (shared.length ? `, shared with ${shared.join(', ')}` : '')
  }
  const ran = t.lab_core_hours > 0
  return (
    <div className="space-y-4 rounded-lg border border-border bg-card p-4 sm:p-5">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="text-base font-semibold">{c.label}</h3>
        {c.stale && <span className="text-xs text-amber-500">not reporting lately: its nodes as it last said</span>}
        {c.until && !c.stale && (
          <span className="text-xs text-amber-500">its readings are behind: its figures to {c.until.slice(0, 10)}</span>
        )}
      </div>
      <p className="text-sm leading-relaxed">
        {ran ? (
          <>
            {who}'s jobs used <span className="font-medium">{num(t.lab_core_hours)} core-hours</span>
            {t.lab_gpu_hours ? <> and <span className="font-medium">{num(t.lab_gpu_hours)} GPU-hours</span></> : ''}
            {' '}in the last {days} days
            {/* every day of everyone else's left out: the lab's part is not known (fix 85) */}
            {t.lab_of_used_pct != null && !(t.others_left_out_days && !t.others_core_hours) ? (
              <>: {t.others_left_out_days ? 'at most ' : ''}<span className="font-medium">{pct(t.lab_of_used_pct)}</span> of
                everyone's use of {c.label}{t.others_left_out_days ? ` (everyone else's: ${daysOut(t.others_left_out_days)})` : ''}</>
            ) : ''}.
            {c.own_condo_pct != null && (
              <> On its own condo it used <span className="font-medium">{pct(c.own_condo_pct)}</span> of what the
                condo could have run.</>
            )}
          </>
        ) : (
          <>{who}'s jobs didn't run on {c.label} in the last {days} days.</>
        )}
      </p>
      <div className="space-y-3">
        <ShareBar row={{ ...t, where: 'total' }} label="The whole cluster" who={who} few={few} />
        {(c.rows || []).map((r) => <ShareBar key={r.where} row={r} label={labelOf(r)} who={who} few={few} />)}
      </div>
      <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
        <span className="flex items-center gap-1.5"><span className={cn('h-2.5 w-2.5 rounded-sm', PART.lab)} /> {who}</span>
        {(c.rows || []).some((r) => r.partners_core_hours != null) && (
          <span className="flex items-center gap-1.5"><span className={cn('h-2.5 w-2.5 rounded-sm', PART.partners)} /> The partner lab</span>
        )}
        <span className="flex items-center gap-1.5"><span className={cn('h-2.5 w-2.5 rounded-sm', PART.others)} /> Everyone else</span>
        <span className="flex items-center gap-1.5"><span className={cn('h-2.5 w-2.5 rounded-sm border border-border', PART.idle)} /> Idle</span>
        {(c.rows || []).some((r) => r.idle_pct == null && r.others_left_out_days) && (
          <span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-sm" style={STYLE.rest} /> Not shown</span>
        )}
      </div>
      <Waits waits={c.waits} who={who} few={few} condo={condos.length > 0} />
      <Trend trend={c.trend} days={days} step={step} condo={condos.length > 0} partial={!wholeDays} />
      {(c.coverage || []).length > 0 && (
        <ul className="space-y-0.5 text-xs text-muted-foreground">
          {c.coverage.map((x) => <li key={x}>{x}</li>)}
        </ul>
      )}
    </div>
  )
}

// Its own condo kept quiet while its jobs that could have run there waited elsewhere (fix 84,
// nomad 1.30.1): said first, with the partition that would have run them.
function CondoNote({ note, lab, days }) {
  const who = whoOf(lab)
  const where = note.elsewhere.map((e) => `${num(e.jobs)} on ${e.label} (typically ${span(e.median_minutes)})`)
  const gpus = note.gpus ? `${num(note.gpus)} GPUs` : 'no GPUs'
  return (
    <div className="rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-sm leading-relaxed sm:p-4">
      <span className="font-medium">{who}'s own condo on {note.label} was {pct(note.own_condo_pct)} busy</span> in the
      last {days} days ({note.partitions.join(', ')}: {num(note.cores)} cores, {gpus}), while its jobs that could
      have run there waited: {where.join('; ')}. Sent with{' '}
      <code className="rounded bg-muted px-1 py-0.5 text-xs">-p {note.partitions[0]}</code> on {note.label}, they
      would run on it.
    </div>
  )
}

// group: staff, one lab by its group; embedded: inside a lab's card (no heading).
export function LabShare({ group = null, embedded = false }) {
  const [days, setDays] = useState(30)
  const q = new URLSearchParams({ days: String(days), ...(group ? { group } : {}) })
  const { data, loading, error } = useApi(`/v1/lab/share?${q}`)
  const labs = data?.labs || []
  const shownDays = data?.window?.days || days
  const step = data?.window?.bucket_days || 1
  const few = `fewer than ${data?.min_others || 3} people`
  const buttons = (
    <div className="flex items-center gap-2">
      {loading && data && <Loader2 className="h-3.5 w-3.5 animate-spin text-muted-foreground" />}
      <div className="flex overflow-hidden rounded-md border border-border text-xs">
        {WINDOWS.map((d) => (
          <button key={d} onClick={() => setDays(d)}
                  className={cn('px-3 py-2.5 sm:px-2.5 sm:py-1', d === days
                    ? 'bg-brand-500/20 font-medium text-foreground' : 'text-muted-foreground hover:text-foreground')}>
            {d} days
          </button>
        ))}
      </div>
    </div>
  )
  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        {!embedded ? (
          <div className="flex items-center gap-2">
            <PieChart className="h-5 w-5 text-brand-500" />
            <h2 className="text-lg font-semibold">Cluster use</h2>
            <InfoTip label="How it's counted">
              Core-hours: each job's cores times the hours it ran in the window, split over its nodes. What the
              nodes could have run: their cores times the hours they were in service (down, drained and in
              maintenance are out). The lab's jobs are its members'; on its own condo, also anyone's in the
              condo's partition. Nodes are as each cluster's latest reading has them. Figures about people
              outside the lab rest on at least 3 of them, or aren't shown.
            </InfoTip>
          </div>
        ) : (
          <p className="text-xs text-muted-foreground">Where the lab's jobs ran, against everyone else's</p>
        )}
        {buttons}
      </div>
      {loading && !data && (
        <div className="flex items-center text-sm text-muted-foreground">
          <Loader2 className="mr-2 h-4 w-4 animate-spin" /> Working it out (a year takes some seconds)...
        </div>
      )}
      {error && <p className="text-sm text-destructive">{error}</p>}
      {data?.window?.whole_days && labs.length > 0 && (
        <p className="-mt-2 text-xs text-muted-foreground">
          Up to last midnight: today's jobs count from tomorrow.
        </p>
      )}
      {data && !labs.length && (
        <p className="text-sm text-muted-foreground">NØMAÐ finds no lab you lead or assist.</p>
      )}
      {labs.map((lab) => (
        <div key={lab.group} className="space-y-3">
          {(labs.length > 1 && !embedded) && (
            <h3 className="text-base font-semibold">{lab.name}</h3>
          )}
          {lab.as === 'assistant' && (
            <p className="text-xs text-muted-foreground">
              As its research assistant you see the lab without its PI's own jobs (they count with everyone else's).
            </p>
          )}
          {!(lab.clusters || []).length && (
            <p className="text-sm text-muted-foreground">No cluster's nodes were read in the last {shownDays} days.</p>
          )}
          {(lab.condo_notes || []).map((n) => <CondoNote key={n.cluster} note={n} lab={lab} days={shownDays} />)}
          {splitClusters(lab.clusters).used.map((c) => (
            <ClusterCard key={c.cluster} c={c} lab={lab} days={shownDays} step={step} few={few}
                         wholeDays={data?.window?.whole_days} />
          ))}
          {splitClusters(lab.clusters).unused.length > 0 && (
            <p className="text-xs text-muted-foreground">
              {whoOf(lab)}'s jobs didn't run on {splitClusters(lab.clusters).unused.map((c) => c.label).join(', ')} in
              the last {shownDays} days.
            </p>
          )}
        </div>
      ))}
    </section>
  )
}
