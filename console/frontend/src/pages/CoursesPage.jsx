import { useEffect, useRef, useState } from 'react'
import { useWords } from '@/hooks/useWords'
import { useSearchParams } from 'react-router-dom'
import { useApi } from '@/hooks/useApi'
import { READ_ONLY, isStaff, viewingAs } from '@/lib/session'
import { ViewAsButton } from '@/components/common/ViewAsButton'
import { School, Loader2, AlertTriangle, Check, X, Table2, BarChart3 } from 'lucide-react'
import { InfoTip } from '@/components/common/InfoTip'

// A course's students this term, for its instructors: the class together,
// each student as a row (their typical week and its range: a caterpillar
// plot), and when the class works. nomad decides who teaches a course
// (nomad.toml, what faculty members said here, then its guess); the
// questions at the top are how faculty members tell it.

const WHY = {
  added: 'listed by the administrators',
  confirmed: 'you said so',
  only: 'its only faculty member',
  joined: 'joined the group this term',
  environment: "used the course's environment this term",
  active: 'active this term where its students work',
}
const WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']

const hours = (v) => (v == null ? '–' : v >= 100 ? Math.round(v).toString() : (+v.toFixed(1)).toString())
const plural = (n, one, many = one + 's') => `${n} ${n === 1 ? one : many}`

function Card({ title, sub, children, right }) {
  return (
    <section className="rounded-lg border border-border bg-card p-5">
      {(title || right) && (
        <div className="mb-3 flex items-start justify-between gap-4">
          <div>
            {title && <h2 className="text-sm font-semibold">{title}</h2>}
            {sub && <p className="mt-0.5 text-xs text-zinc-500 dark:text-zinc-400">{sub}</p>}
          </div>
          {right}
        </div>
      )}
      {children}
    </section>
  )
}

function Stat({ label, value, sub, help }) {
  return (
    <div className="rounded-lg border border-border bg-card p-4">
      <p className="flex items-center gap-1 text-xs uppercase tracking-wide text-zinc-500 dark:text-zinc-400">
        {label}
        {help && <InfoTip label={`What "${label}" means`}>{help}</InfoTip>}
      </p>
      <p className="mt-1 text-2xl font-semibold tracking-tight">{value}</p>
      {sub && <p className="mt-0.5 text-xs text-zinc-500 dark:text-zinc-400">{sub}</p>}
    </div>
  )
}

// ── What nomad asks a faculty member ──

function Questions({ questions, onAnswered }) {
  const [busy, setBusy] = useState(null)
  const [error, setError] = useState(null)
  if (!questions?.length) return null

  const answer = async (group, teaches) => {
    setBusy(group)
    setError(null)
    try {
      const res = await fetch('/api/v1/course/answer', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ group, teaches }),
      })
      const data = await res.json().catch(() => ({}))
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`)
      await onAnswered()
      window.dispatchEvent(new Event('nomad:courses-changed'))
    } catch (e) {
      setError(`${group}: ${e.message}`)
    } finally {
      setBusy(null)
    }
  }

  return (
    <Card
      title="Which of these do you teach this term?"
      sub="You are a faculty member of these course groups. Groups are kept from term to term, so nomad asks: your answer decides which classes you see here, for this term only. Once someone says they teach a course, nomad stops guessing for it: colleagues it had guessed see it only if they say so too."
    >
      <ul className="divide-y divide-zinc-200 dark:divide-zinc-800">
        {questions.map((q) => (
          <li key={q.group} className="flex flex-wrap items-center justify-between gap-3 py-3">
            <div>
              <p className="font-medium">
                {q.name}
                {q.name !== q.group && <span className="ml-2 font-mono text-xs text-zinc-500 dark:text-zinc-400">{q.group}</span>}
              </p>
              <p className="text-xs text-zinc-500 dark:text-zinc-400">
                {plural(q.students_this_term, 'student')} this term
                {q.answer == null && (q.teaches
                  ? ` · nomad takes you as teaching it (${WHY[q.why] || q.why})`
                  : ' · nomad does not take you as teaching it')}
              </p>
            </div>
            <div className="flex items-center gap-2">
              {q.answer != null && (
                <span className="text-xs text-zinc-500 dark:text-zinc-400">
                  You said {q.answer ? 'you teach it' : "you don't teach it"}.
                </span>
              )}
              <button
                type="button"
                aria-label={`I teach ${q.name} this term`}
                disabled={busy === q.group || q.answer === true || Boolean(viewingAs())}
                title={viewingAs() ? READ_ONLY : undefined}
                onClick={() => answer(q.group, true)}
                className="inline-flex items-center gap-1 rounded-md border border-border px-3 py-1.5 text-sm hover:bg-zinc-100 dark:hover:bg-zinc-800 disabled:opacity-50"
              >
                <Check className="h-4 w-4" /> I teach it
              </button>
              <button
                type="button"
                aria-label={`I don't teach ${q.name} this term`}
                disabled={busy === q.group || q.answer === false || Boolean(viewingAs())}
                title={viewingAs() ? READ_ONLY : undefined}
                onClick={() => answer(q.group, false)}
                className="inline-flex items-center gap-1 rounded-md border border-border px-3 py-1.5 text-sm hover:bg-zinc-100 dark:hover:bg-zinc-800 disabled:opacity-50"
              >
                <X className="h-4 w-4" /> I don't
              </button>
              {q.answer != null && (
                <button
                  type="button"
                  aria-label={`Undo my answer for ${q.name}`}
                  disabled={busy === q.group || Boolean(viewingAs())}
                  onClick={() => answer(q.group, null)}
                  className="text-xs text-zinc-500 dark:text-zinc-400 underline-offset-2 hover:underline"
                >
                  undo
                </button>
              )}
            </div>
          </li>
        ))}
      </ul>
      <p className="mt-2 text-sm text-red-600 dark:text-red-400" aria-live="polite">{error}</p>
    </Card>
  )
}

// Charts are drawn at the width they are shown at (text stays its size).
function useWidth(fallback = 640) {
  const ref = useRef(null)
  const [width, setWidth] = useState(fallback)
  useEffect(() => {
    if (!ref.current || typeof ResizeObserver === 'undefined') return
    const ro = new ResizeObserver(([e]) => setWidth(Math.max(320, Math.floor(e.contentRect.width))))
    ro.observe(ref.current)
    return () => ro.disconnect()
  }, [])
  return [ref, width]
}

// ── Each student as a row: typical week (dot) and range (bar) ──

// A clean axis: steps of 1, 2 or 5 (times a power of ten), at most five.
function niceScale(v) {
  const top = v > 0 ? v : 1
  const base = Math.pow(10, Math.floor(Math.log10(top / 5)))
  const step = [1, 2, 5, 10].map((m) => m * base).find((st) => top / st <= 5)
  const max = Math.ceil(top / step - 1e-9) * step
  const ticks = []
  for (let t = 0; t <= max + step / 2; t += step) ticks.push(+t.toFixed(6))
  const places = step >= 1 ? 0 : step >= 0.1 ? 1 : 2
  return { max, ticks, label: (t) => t.toFixed(places) }
}

function Caterpillar({ rows, field, unit }) {
  const [hover, setHover] = useState(null)
  const [box, W] = useWidth()
  const values = rows.map((r) => r[field]).filter(Boolean)
  const { max, ticks, label } = niceScale(Math.max(0, ...values.map((v) => Math.max(v.high ?? v.typical ?? 0, v.typical ?? 0))))
  const LABEL = 92, RIGHT = 56, ROW = 22, TOP = 22
  const plotW = W - LABEL - RIGHT
  const x = (v) => LABEL + (Math.max(0, v) / max) * plotW
  const H = TOP + rows.length * ROW + 24
  return (
    <div ref={box} className="min-w-0">
    <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} className="block" role="img"
         aria-label={`Each student's ${unit} per week: typical week and range`}>
      <text x={LABEL - 10} y={12} textAnchor="end" className="fill-zinc-500 dark:fill-zinc-400 text-[10px]">student</text>
      {ticks.map((t) => (
        <g key={t}>
          <line x1={x(t)} x2={x(t)} y1={TOP - 4} y2={H - 20} className="stroke-zinc-200 dark:stroke-zinc-800" strokeWidth="1" />
          <text x={x(t)} y={H - 6} textAnchor="middle" className="fill-zinc-500 dark:fill-zinc-400 text-[10px]">{label(t)}</text>
        </g>
      ))}
      {rows.map((r, i) => {
        const v = r[field]
        const y = TOP + i * ROW + ROW / 2
        const on = hover === i
        const tip = v
          ? `${r.user}: typically ${hours(v.typical)} h ${unit} a week` +
            (v.low != null ? `, ${hours(v.low)}–${hours(v.high)} h over ${plural(v.weeks, 'week')}` : '') +
            (v.estimated ? ` (an average week, from ${plural(v.days, 'day')} measured)` : '') +
            ` · ${hours(r.hours_open)} h with a session open in all`
          : `${r.user}: not measured`
        return (
          <g key={r.user} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
            <title>{tip}</title>
            <rect x="0" y={y - ROW / 2} width={W} height={ROW} className={on ? 'fill-zinc-100 dark:fill-zinc-800' : 'fill-transparent'} />
            <text x={LABEL - 10} y={y + 4} textAnchor="end" className="fill-zinc-900 dark:fill-zinc-100 text-[11px]">{r.user}</text>
            {v && v.low != null && v.high != null && (
              <line x1={x(v.low)} x2={x(v.high)} y1={y} y2={y} strokeWidth="4" strokeLinecap="round"
                    className="stroke-brand-300 dark:stroke-brand-700" />
            )}
            {v && v.typical != null && (
              <circle cx={x(v.typical)} cy={y} r="5" strokeWidth="2"
                      className={(v.estimated ? 'fill-white dark:fill-zinc-950 ' : 'fill-brand-600 dark:fill-brand-400 ') +
                                 'stroke-brand-600 dark:stroke-brand-400'} />
            )}
            {on && v && (
              <text x={W - RIGHT + 8} y={y + 4} className="fill-zinc-900 dark:fill-zinc-100 text-[11px] font-medium">{hours(v.typical)} h</text>
            )}
          </g>
        )
      })}
    </svg>
    <p className="pl-[92px] text-center text-[11px] text-zinc-500 dark:text-zinc-400">hours {unit} a week</p>
    </div>
  )
}

function StudentTable({ rows, names, admins = [], onError }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead className="text-left text-xs text-zinc-500 dark:text-zinc-400">
          <tr>
            <th className="py-1 pr-4 font-medium">Student</th>
            <th className="py-1 pr-4 font-medium">Computing a week (typical, range)</th>
            <th className="py-1 pr-4 font-medium">Session open a week</th>
            <th className="py-1 pr-4 font-medium">
              <span className="inline-flex items-center gap-1">CPU-hours
                <InfoTip label="What CPU-hours means">
                  Processor time the student's sessions used this term, in hours: one core busy
                  for an hour is one CPU-hour.
                </InfoTip>
              </span>
            </th>
            <th className="py-1 pr-4 font-medium">
              <span className="inline-flex items-center gap-1">Peak memory
                <InfoTip label="What peak memory means">
                  The most memory the student's sessions held at once on any day this term. It
                  can read high for programs that start many worker processes, which share
                  memory but are counted one by one.
                </InfoTip>
              </span>
            </th>
            <th className="py-1 font-medium">
              <span className="inline-flex items-center gap-1">Memory kills
                <InfoTip label="What memory kills means">
                  Times this term the server stopped one of the student's programs because it ran
                  out of memory (the system's out-of-memory killer).
                </InfoTip>
              </span>
            </th>
          </tr>
        </thead>
        <tbody className="divide-y divide-zinc-200 dark:divide-zinc-800">
          {rows.map((r) => {
            const c = r.computing_per_week, o = r.open_per_week
            const fmt = (v) => v ? `${hours(v.typical)} h` + (v.low != null ? ` (${hours(v.low)}–${hours(v.high)})` : v.estimated ? ' (estimate)' : '') : '–'
            return (
              <tr key={r.user}>
                <td className="py-1.5 pr-4">
                  {r.user}
                  {names && <ViewAsButton user={r.user} admin={admins.includes(String(r.user).toLowerCase())}
                                          to="/home" onError={onError} />}
                </td>
                <td className="py-1.5 pr-4 tabular-nums">{fmt(c)}</td>
                <td className="py-1.5 pr-4 tabular-nums">{fmt(o)}</td>
                <td className="py-1.5 pr-4 tabular-nums">{hours(r.cpu_hours)}</td>
                <td className="py-1.5 pr-4 tabular-nums">{r.peak_memory_gb == null ? '–' : `${hours(r.peak_memory_gb)} GB`}</td>
                <td className="py-1.5 tabular-nums">{r.oom_kills ?? 0}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

// ── The class, week by week ──

function Weeks({ weeks, field, unit }) {
  const [box, W] = useWidth()
  const shown = weeks.filter((w) => w[field] != null)
  if (!shown.length) return <p className="text-sm text-zinc-500 dark:text-zinc-400">Nothing measured yet.</p>
  const { max, ticks, label: tick } = niceScale(Math.max(...shown.map((w) => w[field])))
  const H = 176, LEFT = 50, BOTTOM = 38, TOP = 8
  const slot = (W - LEFT) / weeks.length
  const bar = Math.min(24, slot - 4)
  const y = (v) => TOP + (1 - v / max) * (H - TOP - BOTTOM)
  return (
    <div ref={box} className="min-w-0">
    <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} className="block" role="img" aria-label={`Class ${unit} per week`}>
      <text transform={`translate(10, ${(TOP + H - BOTTOM) / 2}) rotate(-90)`} textAnchor="middle"
            className="fill-zinc-500 dark:fill-zinc-400 text-[10px]">hours {unit}</text>
      <text x={LEFT + (W - LEFT) / 2} y={H - 4} textAnchor="middle" className="fill-zinc-500 dark:fill-zinc-400 text-[10px]">week starting</text>
      {ticks.map((t) => (
        <g key={t}>
          <line x1={LEFT} x2={W} y1={y(t)} y2={y(t)} className="stroke-zinc-200 dark:stroke-zinc-800" strokeWidth="1" />
          <text x={LEFT - 6} y={y(t) + 3} textAnchor="end" className="fill-zinc-500 dark:fill-zinc-400 text-[10px]">{tick(t)}</text>
        </g>
      ))}
      {weeks.map((w, i) => {
        const v = w[field]
        const cx = LEFT + i * slot + slot / 2
        const label = new Date(w.week + 'T00:00:00').toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
        const tip = `Week of ${label}: ` + (v == null ? 'not measured' :
          `${hours(v)} h ${unit}, ${hours(w.hours_open)} h with a session open, ${plural(w.students_on, 'student')} on`) +
          (w.complete ? '' : ' (this week so far)')
        const top = v == null ? null : y(v)
        const h = top == null ? 0 : H - BOTTOM - top
        return (
          <g key={w.week}>
            <title>{tip}</title>
            <rect x={cx - slot / 2} y={TOP} width={slot} height={H - TOP - BOTTOM} className="fill-transparent" />
            {v != null && h > 0 && (
              <path className={w.complete ? 'fill-brand-600 dark:fill-brand-400' : 'fill-brand-300 dark:fill-brand-700'}
                    d={`M${cx - bar / 2},${H - BOTTOM} V${top + Math.min(4, h)} q0,-${Math.min(4, h)} ${Math.min(4, bar / 2)},-${Math.min(4, h)} H${cx + bar / 2 - Math.min(4, bar / 2)} q${Math.min(4, bar / 2)},0 ${Math.min(4, bar / 2)},${Math.min(4, h)} V${H - BOTTOM} Z`} />
            )}
            {(i % Math.ceil(weeks.length / 8) === 0) && (
              <text x={cx} y={H - BOTTOM + 14} textAnchor="middle" className="fill-zinc-500 dark:fill-zinc-400 text-[10px]">{label}</text>
            )}
          </g>
        )
      })}
    </svg>
    </div>
  )
}

// ── When the class works: weekday by hour ──

function WhenGrid({ grid, label }) {
  const top = Math.max(0, ...grid.flat().filter((v) => v != null))
  if (!top) return <p className="text-sm text-zinc-500 dark:text-zinc-400">Nothing recorded yet.</p>
  const CELL = 22, LEFT = 50, TOP = 16
  const W = LEFT + 24 * CELL, H = TOP + 7 * CELL + 18
  return (
    <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} className="max-w-full h-auto" role="img"
         aria-label={`Students ${label}, on average, by weekday and hour`}>
      <text transform={`translate(10, ${TOP + 3.5 * CELL}) rotate(-90)`} textAnchor="middle"
            className="fill-zinc-500 dark:fill-zinc-400 text-[10px]">day</text>
      <text x={LEFT + 12 * CELL} y={H - 3} textAnchor="middle" className="fill-zinc-500 dark:fill-zinc-400 text-[10px]">
        hour of the day (darker: more students {label})
      </text>
      {[0, 6, 12, 18].map((h) => (
        <text key={h} x={LEFT + h * CELL + CELL / 2} y={10} textAnchor="middle" className="fill-zinc-500 dark:fill-zinc-400 text-[10px]">{h}:00</text>
      ))}
      {grid.map((row, d) => (
        <g key={d}>
          <text x={LEFT - 6} y={TOP + d * CELL + CELL / 2 + 3} textAnchor="end" className="fill-zinc-500 dark:fill-zinc-400 text-[10px]">{WEEKDAYS[d]}</text>
          {row.map((v, h) => (
            <rect key={h} x={LEFT + h * CELL + 1} y={TOP + d * CELL + 1} width={CELL - 2} height={CELL - 2} rx="3"
                  className={v ? 'fill-brand-600 dark:fill-brand-400' : 'fill-zinc-100 dark:fill-zinc-900'}
                  fillOpacity={v ? 0.12 + 0.88 * (v / top) : 1}>
              <title>{`${WEEKDAYS[d]} ${h}:00–${h + 1}:00: ` + (v == null ? 'not recorded' : `${hours(v)} students ${label}, on average`)}</title>
            </rect>
          ))}
        </g>
      ))}
    </svg>
  )
}

// ── One course ──

function Course({ course, window: win, names, admins = [] }) {
  const w = useWords()
  const s = course.students || {}
  const it = course.interactive || {}
  const rows = course.each_student || []
  const [table, setTable] = useState(false)
  const byComputing = it.ranked_by === 'computing'
  const sample = rows.find((r) => r.computing_per_week)?.computing_per_week
  const when = course.when
  const comp = when?.students_computing
  const useComp = comp && comp.flat().some((v) => v)
  const why = course.instructors_why || {}
  const [viewError, setViewError] = useState(null)
  // An instructor's view opens on this course (fix 61).
  const asInstructor = `/courses?course=${encodeURIComponent(course.group)}`

  return (
    <div className="space-y-5">
      <div>
        <h2 className="text-xl font-semibold tracking-tight">
          {course.name}
          {course.name !== course.group && <span className="ml-2 font-mono text-sm text-zinc-500 dark:text-zinc-400">{course.group}</span>}
        </h2>
        <p className="mt-1 text-sm text-zinc-500 dark:text-zinc-400">
          This term, from {win?.term_start}.{' '}
          {course.instructors?.length
            ? <>Instructors: {course.instructors.map((n, i) => (
                <span key={n}>{i ? ', ' : ''}<span className="font-mono">{n}</span>{why[n] ? ` (${WHY[why[n]] || why[n]})` : ''}<ViewAsButton user={n} admin={admins.includes(String(n).toLowerCase())} to={asInstructor} label={`View as ${n}: this course as its instructor sees it, read only`} onError={setViewError} /></span>
              ))}.</>
            : <>Nobody teaches it this term by nomad's records: {course.no_instructor}.</>}
          {viewError && <span className="block text-red-600 dark:text-red-400">{viewError}</span>}
          {course.environments?.length
            ? <>{' '}{s.by_environment
                ? "This term's students are those who joined its group this term or used "
                : 'Whoever used '}
              {course.environments.map((e, i) => (
                <span key={e}>{i ? ', ' : ''}<span className="font-mono">{e}</span></span>
              ))}
              {s.by_environment ? ' this term.' : ' this term is among its students.'}</>
            : null}
        </p>
      </div>

      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label="Students this term" value={s.this_term ?? 0}
              sub={s.left_out ? `${s.left_out} more listed in the group, not counted` : null}
              help="Students listed in the course's group who joined it this term or have been active this term (for a group reused from term to term, those who used its environment). Instructors aren't counted. Those listed but not active this term are left out, and counted underneath." />
        <Stat label="Used a server" value={s.used_a_server ?? '–'}
              sub={s.not_yet != null ? `${s.not_yet} not yet` : null}
              help="Students who had at least one session (RStudio or Jupyter) open on the interactive server this term. “Not yet” are the others." />
        <Stat label="Open, never computing" value={s.open_never_computing ?? '–'}
              sub="had sessions open but never computed"
              help="Students whose sessions were open while computing was being measured, but never used at least 2% of a core. They may be stuck, or opened a session and left it." />
        <Stat label="Memory kills" value={course.oom ? course.oom.kills : '–'}
              help="Times this term the server stopped a student's program because it ran out of memory (the system's out-of-memory killer), and how many students that happened to."
              sub={course.oom ? (course.oom.kills ? `${plural(course.oom.students, 'student')}` : 'none this term') : 'not recorded here'} />
      </div>

      {course.suppressed ? (
        <Card><p className="text-sm text-zinc-500 dark:text-zinc-400">Figures are not shown: {course.suppressed}.</p></Card>
      ) : (
        <>
          <Card
            title={byComputing ? 'Each student: hours computing a week' : 'Each student: hours with a session open a week'}
            sub={byComputing
              ? (sample?.estimated
                  ? `An average week from the ${plural(sample.days, 'whole day')} measured so far (hollow dots); each student's range shows once two whole weeks are.`
                  : `Typical week (dot) and the range of their weeks, 10th to 90th percentile (bar), over ${plural(it.weeks_counted?.computing ?? 0, 'week')}. Computing: at least 2% of a core.`)
              : 'Typical week (dot) and range (bar). A session left open counts here: computing is measured from nomad 1.11 on.'}
            right={rows.length > 0 && (
              <button type="button" onClick={() => setTable(!table)}
                      className="inline-flex items-center gap-1 rounded-md border border-border px-2 py-1 text-xs hover:bg-zinc-100 dark:hover:bg-zinc-800">
                {table ? <><BarChart3 className="h-3.5 w-3.5" /> Chart</> : <><Table2 className="h-3.5 w-3.5" /> Table</>}
              </button>
            )}
          >
            {!rows.length
              ? <p className="text-sm text-zinc-500 dark:text-zinc-400">No student has used an interactive server this term yet.</p>
              : table
                ? <StudentTable rows={rows} names={names} admins={admins} onError={setViewError} />
                : <Caterpillar rows={rows} field={byComputing ? 'computing_per_week' : 'open_per_week'}
                               unit={byComputing ? 'computing' : 'with a session open'} />}
            {!names && rows.length > 0 && (
              <p className="mt-2 text-xs text-zinc-500 dark:text-zinc-400">
                Students are numbered, busiest first; with few students the rows are still people you know.
              </p>
            )}
            {names && rows.length > 0 && !table && (
              <p className="mt-2 text-xs text-zinc-500 dark:text-zinc-400">
                By {w.username}, busiest first. The table view also offers View as for each student.
              </p>
            )}
          </Card>

          <div className="grid gap-5 lg:grid-cols-2 [&>*]:min-w-0">
            <Card title={it.hours_computing != null ? 'The class: hours computing each week' : 'The class: hours with a session open each week'}
                  sub={(it.hours_computing != null ? it.computing_measured_since : it.recorded_since)
                    ? `${it.hours_computing != null ? 'Measured' : 'Recorded'} since ${it.hours_computing != null ? it.computing_measured_since : it.recorded_since}; a week before that is left out, not counted as zero. The last bar, lighter, is this week so far.`
                    : null}>
              {it.weeks?.length
                ? <Weeks weeks={it.weeks} field={it.hours_computing != null ? 'hours_computing' : 'hours_open'}
                         unit={it.hours_computing != null ? 'computing' : 'with a session open'} />
                : <p className="text-sm text-zinc-500 dark:text-zinc-400">Nothing recorded yet.</p>}
            </Card>
            <Card title="When the class works"
                  sub={when ? `Students ${useComp ? 'computing' : 'with a session open'}, on average, at each hour of the week (since ${(useComp ? when.busy_since : when.since)?.slice(0, 10)}).` : null}>
              {when ? <WhenGrid grid={useComp ? comp : when.students_on} label={useComp ? 'computing' : 'on'} />
                    : <p className="text-sm text-zinc-500 dark:text-zinc-400">Nothing recorded yet.</p>}
            </Card>
          </div>

          {course.jobs?.students_with_jobs > 0 && (
            <Card title="Cluster jobs">
              <p className="text-sm">{plural(course.jobs.students_with_jobs, 'student')} ran jobs on a cluster this term.</p>
            </Card>
          )}
        </>
      )}
    </div>
  )
}

// Staff open any course, one at a time: only the answer for the course
// picked last is shown, whatever order the answers come back in.
function usePicked(group) {
  const [state, setState] = useState({ group: null, data: null, error: null })
  const latest = useRef(null)
  useEffect(() => {
    latest.current = group
    if (!group) return
    setState({ group, data: null, error: null })
    fetch(`/api/v1/course?group=${encodeURIComponent(group)}`)
      .then(async (r) => {
        const d = await r.json().catch(() => ({}))
        if (!r.ok) throw new Error(d.detail || `HTTP ${r.status}`)
        return d
      })
      .then((d) => { if (latest.current === group) setState({ group, data: d, error: null }) })
      .catch((e) => { if (latest.current === group) setState({ group, data: null, error: e.message }) })
  }, [group])
  const mine = group && state.group === group
  return {
    other: mine ? state.data : null,
    otherError: mine ? state.error : null,
    otherLoading: Boolean(group) && (!mine || (!state.data && !state.error)),
  }
}

export function CoursesPage() {
  const staff = isStaff()
  const { data, loading, error, refetch } = useApi('/v1/course')
  const [picked, setPicked] = useState(null)
  const mine = data?.courses || []
  // ?course=GROUP opens that course (an instructor's view from View as).
  const [params] = useSearchParams()
  const wanted = params.get('course')
  const own = mine.find((c) => c.group === picked)
  // Staff may open any course; anyone else, one of theirs (already loaded).
  const { other, otherLoading, otherError } = usePicked(picked && !own && staff ? picked : null)

  // The first course to start with; after an answer takes a course away,
  // another of theirs (staff keep what they picked: it is loaded on its own).
  useEffect(() => {
    if (staff && picked) return
    if (mine.some((c) => c.group === picked)) return
    if (wanted && !picked && (staff || mine.some((c) => c.group === wanted))) {
      setPicked(wanted)
      return
    }
    setPicked(mine.length ? mine[0].group : null)
  }, [mine, picked, staff, wanted])

  if (loading) {
    return (
      <div className="flex h-64 items-center justify-center text-zinc-500 dark:text-zinc-400">
        <Loader2 className="mr-2 h-5 w-5 animate-spin" /> Loading...
      </div>
    )
  }
  if (error) {
    return (
      <div className="flex h-64 flex-col items-center justify-center gap-1 text-center">
        <p className="flex items-center text-red-600 dark:text-red-400">
          <AlertTriangle className="mr-2 h-5 w-5" /> Your courses could not be loaded ({error}).
        </p>
        <p className="text-sm text-zinc-500 dark:text-zinc-400">Try again in a minute. If it keeps happening, tell support under Report Issue.</p>
      </div>
    )
  }

  const shown = own || other?.courses?.[0]
  const groups = staff ? (data?.course_groups || []) : mine.map((c) => ({ group: c.group, name: c.name }))

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-3">
        <School className="h-6 w-6 text-brand-500" />
        <h1 className="text-2xl font-semibold tracking-tight">{staff ? 'Courses' : 'My Courses'}</h1>
        {data?.window?.term_start && (
          <span className="text-sm text-zinc-500 dark:text-zinc-400">term from {data.window.term_start}</span>
        )}
      </div>

      {data?.enabled === false && (
        <Card><p className="text-sm text-zinc-500 dark:text-zinc-400">Courses are not set up on this installation.</p></Card>
      )}
      {data?.answers_readable === false && (
        <Card><p className="text-sm text-red-600 dark:text-red-400">What faculty members said about their courses could not be read, so it is not counted below. Tell support.</p></Card>
      )}

      <Questions questions={data?.questions} onAnswered={refetch} />

      {data?.enabled !== false && !mine.length && !staff && (
        <Card>
          <p className="text-sm">No course to show for this term.</p>
          <p className="mt-1 text-sm text-zinc-500 dark:text-zinc-400">
            {data?.questions?.length
              ? 'Say above which courses you teach, and their classes show here.'
              : "nomad has no course you teach this term. If you do teach one, ask the administrators to add you to it."}
          </p>
        </Card>
      )}

      {groups.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {groups.map((g) => (
            <button key={g.group} type="button" onClick={() => setPicked(g.group)}
                    aria-pressed={picked === g.group}
                    className={'rounded-md border px-3 py-1.5 text-sm ' +
                               (picked === g.group ? 'border-brand-500 bg-zinc-100 dark:bg-zinc-800 font-medium' : 'border-border hover:bg-zinc-100 dark:hover:bg-zinc-800')}>
              {g.name}
            </button>
          ))}
        </div>
      )}

      {staff && !picked && groups.length > 0 && (
        <p className="text-sm text-zinc-500 dark:text-zinc-400">Pick a course to see its class this term.</p>
      )}
      {picked && !shown && otherError && (
        <Card><p className="text-sm text-red-600 dark:text-red-400">This course could not be loaded ({otherError}).</p></Card>
      )}
      {picked && !shown && !otherError && otherLoading && (
        <div className="flex h-32 items-center justify-center text-zinc-500 dark:text-zinc-400">
          <Loader2 className="mr-2 h-5 w-5 animate-spin" /> Loading...
        </div>
      )}
      {shown && <Course key={shown.group} course={shown} window={own ? data.window : other?.window}
                        names={own ? data.names : other?.names} admins={own ? [] : other?.admins || []} />}

      {shown && (data?.notes || []).length > 0 && (
        <ul className="list-disc space-y-1 pl-5 text-xs text-zinc-500 dark:text-zinc-400">
          {data.notes.map((n) => <li key={n}>{n}</li>)}
        </ul>
      )}
    </div>
  )
}
