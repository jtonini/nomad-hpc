// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
//
// What a cluster is made of, touched (1.84.0): a node, a core, a GPU, a job
// or the queue opens its own view -- a sketch of it, a sentence of what it
// is, and this minute's (or this week's) figure drawn: the kinds of nodes
// here, the cores at work as a ring, the GPU models and which are in use,
// the week's jobs day by day with a typical job's script, the jobs running
// and waiting as blocks. Aggregates only, as everything on the screen.
import {
  COLOURS as C, gpuModels, grouped, kindWords, nodeKinds, runWords, scriptLines, waitWords,
} from '@/lib/display'
import { BackButton } from '@/components/display/DisplayMore'

const DIM = 'rgba(243, 239, 230, 0.13)'
const MONO = "'JetBrains Mono', ui-monospace, 'SFMono-Regular', Menlo, monospace"

// ── the sketches: line drawings in the screen's colours, lit where things are at work ──

function RackSketch({ slabs = 10, busy = 0 }) {
  const n = Math.max(4, Math.min(12, slabs))
  const lit = Math.round((busy || 0) * n)
  const h = 40
  return (
    <svg aria-hidden="true" viewBox="0 0 360 600" width="360" height="600" style={{ display: 'block' }}>
      <rect x="40" y="10" width="280" height="580" rx="8" fill="none" stroke={C.outline} strokeWidth="4" />
      <rect x="40" y="10" width="280" height="22" fill={C.outline} />
      {Array.from({ length: n }, (_, k) => {
        const y = 48 + k * (h + 6)
        return (
          <g key={k}>
            <rect x="58" y={y} width="244" height={h} rx="4" fill={C.plate} stroke={C.outline} strokeWidth="2" />
            {Array.from({ length: 9 }, (_, v) => (
              <line key={v} x1={74 + v * 14} y1={y + 10} x2={74 + v * 14} y2={y + h - 10} stroke={C.outline} strokeWidth="2" />
            ))}
            <circle cx="262" cy={y + h / 2} r="6" fill={k < lit ? C.accent : DIM} className={k < lit ? 'nd-twinkle' : undefined}
                    style={k < lit ? { animationDelay: `${k * 600}ms` } : undefined} />
            <circle cx="284" cy={y + h / 2} r="6" fill={C.live} />
          </g>
        )
      })}
    </svg>
  )
}

function ChipSketch({ share = 0 }) {
  const n = 36
  const lit = Math.round(share * n)
  const order = [...Array(n).keys()].sort((a, b) => (Math.imul(a + 1, 2654435761) >>> 0) - (Math.imul(b + 1, 2654435761) >>> 0))
  const on = new Set(order.slice(0, lit))
  return (
    <svg aria-hidden="true" viewBox="0 0 520 520" width="520" height="520" style={{ display: 'block' }}>
      {Array.from({ length: 12 }, (_, k) => {
        const t = 110 + k * 27
        return (
          <g key={k} stroke={C.outline} strokeWidth="5" strokeLinecap="round">
            <line x1={t} y1="40" x2={t} y2="80" /><line x1={t} y1="440" x2={t} y2="480" />
            <line x1="40" y1={t} x2="80" y2={t} /><line x1="440" y1={t} x2="480" y2={t} />
          </g>
        )
      })}
      <rect x="80" y="80" width="360" height="360" rx="18" fill={C.plate} stroke={C.outline} strokeWidth="4" />
      <rect x="118" y="118" width="284" height="284" rx="8" fill="none" stroke={C.line} strokeWidth="2" />
      {Array.from({ length: n }, (_, i) => (
        <rect key={i} x={130 + (i % 6) * 44} y={130 + Math.floor(i / 6) * 44} width="36" height="36" rx="5"
              fill={on.has(i) ? C.accent : DIM} className={on.has(i) ? 'nd-twinkle' : undefined}
              style={on.has(i) ? { animationDelay: `${(i * 377) % 5000}ms` } : undefined} />
      ))}
    </svg>
  )
}

function GpuSketch() {
  return (
    <svg aria-hidden="true" viewBox="0 0 640 360" width="640" height="360" style={{ display: 'block' }}>
      <rect x="20" y="40" width="600" height="240" rx="16" fill={C.plate} stroke={C.outline} strokeWidth="4" />
      {[170, 400].map((cx) => (
        <g key={cx}>
          <circle cx={cx} cy="160" r="88" fill="none" stroke={C.outline} strokeWidth="4" />
          {Array.from({ length: 9 }, (_, k) => {
            const a = (k / 9) * Math.PI * 2
            const x = cx + Math.cos(a) * 76
            const y = 160 + Math.sin(a) * 76
            return <path key={k} d={`M${cx} 160 Q${cx + Math.cos(a + 0.6) * 60} ${160 + Math.sin(a + 0.6) * 60} ${x} ${y}`}
                         fill="none" stroke={C.soft} strokeWidth="3" />
          })}
          <circle cx={cx} cy="160" r="18" fill={C.outline} />
        </g>
      ))}
      {Array.from({ length: 6 }, (_, k) => (
        <line key={k} x1="520" y1={80 + k * 28} x2="596" y2={80 + k * 28} stroke={C.outline} strokeWidth="4" />
      ))}
      <rect x="110" y="280" width="300" height="34" fill="none" />
      {Array.from({ length: 30 }, (_, k) => (
        <rect key={k} x={110 + k * 10} y="282" width="6" height="30" fill={C.accent} />
      ))}
      <rect x="40" y="18" width="60" height="22" rx="3" fill={C.outline} />
    </svg>
  )
}

function ScriptSketch({ lines }) {
  return (
    <svg aria-hidden="true" viewBox="0 0 600 560" width="600" height="560" style={{ display: 'block' }}>
      <path d="M40 20h430l90 90v430H40z" fill={C.plate} stroke={C.outline} strokeWidth="4" strokeLinejoin="round" />
      <path d="M470 20v90h90" fill="none" stroke={C.outline} strokeWidth="4" strokeLinejoin="round" />
      {lines.map((t, k) => (
        <text key={k} x="80" y={150 + k * 52} fontSize="27" fontFamily={MONO}
              fill={t.startsWith('#SBATCH') ? C.accent : t.startsWith('#!') ? C.muted : C.text}>{t}</text>
      ))}
    </svg>
  )
}

// Jobs as blocks: the running ones inside the cluster's box, lit; the waiting ones in a line outside.
function QueueSketch({ running = 0, waiting = 0 }) {
  const inside = Math.min(running, 48)
  const outside = Math.min(waiting, 14)
  const rows = Math.max(3, Math.ceil(inside / 6))
  const tall = 56 + rows * 52
  const top = Math.max(40, (520 - tall) / 2)
  return (
    <svg aria-hidden="true" viewBox="0 0 900 520" width="840" height="486" style={{ display: 'block' }}>
      <rect x="430" y={top} width="440" height={tall} rx="14" fill="none" stroke={C.outline} strokeWidth="4" />
      <text x="650" y={top - 12} fontSize="24" fill={C.muted} textAnchor="middle" fontFamily="Inter, sans-serif">the cluster</text>
      {Array.from({ length: inside }, (_, k) => (
        <rect key={k} x={458 + (k % 6) * 66} y={top + 28 + Math.floor(k / 6) * 52} width="54" height="40" rx="6"
              fill={C.accent} className="nd-twinkle" style={{ animationDelay: `${(k * 433) % 6000}ms` }} />
      ))}
      {Array.from({ length: outside }, (_, k) => {
        const row = Math.floor(k / 7)
        return (
          <rect key={k} x={384 - 52 * ((k % 7) + 1)} y={210 + row * 60} width="42" height="40" rx="6"
                fill="none" stroke={C.soft} strokeWidth="3" strokeDasharray="6 5" />
        )
      })}
      {waiting > 0 && (
        <path d="M386 250 h28 m-12 -12 l12 12 l-12 12" fill="none" stroke={C.soft} strokeWidth="4" strokeLinecap="round" />
      )}
      <text x="200" y="370" fontSize="24" fill={C.muted} textAnchor="middle" fontFamily="Inter, sans-serif">
        {waiting > 0 ? 'waiting their turn' : 'no one waiting'}
      </text>
    </svg>
  )
}

// ── the figures ──

function Ring({ part, whole, size = 300 }) {
  const r = size / 2 - 22
  const len = 2 * Math.PI * r
  const share = whole ? Math.max(0, Math.min(1, part / whole)) : 0
  return (
    <svg aria-hidden="true" viewBox={`0 0 ${size} ${size}`} width={size} height={size} style={{ display: 'block', flex: 'none' }}>
      <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke={DIM} strokeWidth="26" />
      <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke={C.accent} strokeWidth="26" strokeLinecap="round"
              strokeDasharray={`${share * len} ${len}`} transform={`rotate(-90 ${size / 2} ${size / 2})`} />
      <text x={size / 2} y={size / 2 + 22} textAnchor="middle" fontSize="72" fill={C.text}
            fontFamily="'Source Serif 4', Georgia, serif">{Math.round(share * 100)}%</text>
    </svg>
  )
}

function DayBars({ days }) {
  const top = Math.max(1, ...days.map((d) => d.finished || 0))
  const name = (d) => new Date(`${d.date}T12:00`).toLocaleDateString('en-US', { weekday: 'short' })
  return (
    <svg aria-hidden="true" viewBox="0 0 760 250" width="760" height="250" style={{ display: 'block' }}>
      {days.map((d, k) => {
        const h = Math.round(((d.finished || 0) / top) * 160)
        const x = 20 + k * 106
        return (
          <g key={d.date}>
            <rect x={x} y={200 - h} width="76" height={Math.max(2, h)} rx="4" fill={k === days.length - 1 ? C.accentSoft : C.accent} />
            <text x={x + 38} y={190 - h} textAnchor="middle" fontSize="26" fill={C.text} fontFamily="Inter, sans-serif">{grouped(d.finished)}</text>
            <text x={x + 38} y="240" textAnchor="middle" fontSize="24" fill={C.muted} fontFamily="Inter, sans-serif">{name(d)}</text>
          </g>
        )
      })}
    </svg>
  )
}

function GpuCards({ total, inUse }) {
  const n = Math.min(total, 24)
  const lit = Math.min(n, Math.round(((inUse || 0) / Math.max(1, total)) * n))
  return (
    <div aria-hidden="true" style={{ display: 'flex', flexWrap: 'wrap', gap: 14 }}>
      {Array.from({ length: n }, (_, k) => (
        <svg key={k} viewBox="0 0 80 44" width="80" height="44">
          <rect x="2" y="2" width="76" height="34" rx="5" fill={k < lit ? C.accent : DIM} />
          <circle cx="26" cy="19" r="10" fill="none" stroke={k < lit ? C.ground : C.outline} strokeWidth="3" />
          <circle cx="54" cy="19" r="10" fill="none" stroke={k < lit ? C.ground : C.outline} strokeWidth="3" />
          <rect x="20" y="36" width="40" height="6" fill={k < lit ? C.accentSoft : C.outline} />
        </svg>
      ))}
    </div>
  )
}

// ── one part's view ──

function Layout({ eyebrow, title, words, sketch, onBack, children, label }) {
  return (
    <section aria-label={label || title} className="nd-scene"
             style={{ flex: 1, display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) minmax(0, 1fr)', gap: 64, minHeight: 0 }}>
      <div className="nd-card" style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 24, minHeight: 0,
                                         overflow: 'hidden' }}>
        {sketch}
      </div>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 26, minHeight: 0 }}>
        <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 24 }}>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            <span className="nd-eyebrow">{eyebrow}</span>
            <h2 className="nd-serif" style={{ margin: 0, fontSize: 76, lineHeight: 1, fontWeight: 300 }}>{title}</h2>
          </div>
          <BackButton onClick={onBack}>The parts</BackButton>
        </div>
        <p style={{ margin: 0, fontSize: 32, lineHeight: 1.35, textWrap: 'pretty' }}>{words}</p>
        {children}
      </div>
    </section>
  )
}

const big = { fontSize: 30, lineHeight: 1.35 }

export function PartView({ part, data, onBack }) {
  const t = data?.now?.totals || {}
  const w = data?.week || {}
  const sites = (data?.now?.sites || []).filter((s) => !s.stale)
  const nodes = sites.reduce((n, s) => n + (s.nodes?.total || 0), 0)
  const inService = sites.reduce((n, s) => n + (s.nodes?.total || 0) - (s.nodes?.out || 0), 0)
  const eyebrow = 'What a cluster is made of'
  if (part === 'node') {
    const kinds = nodeKinds(data)
    return (
      <Layout eyebrow={eyebrow} title="A node" onBack={onBack}
              sketch={<RackSketch slabs={nodes} busy={t.cores ? t.in_use / t.cores : 0} />}
              words="One computer, much bigger than a laptop, in a rack with others like it. A cluster is many nodes joined by a fast network, so a job can use one or several.">
        <div className="nd-card" style={{ padding: '22px 28px', display: 'flex', flexDirection: 'column', gap: 14 }}>
          <span className="nd-eyebrow">The nodes here</span>
          {kinds.slice(0, 5).map((k) => (
            <span key={`${k.cores}-${k.memory_gb}-${k.gpus}-${k.gpu_model}`} style={{ ...big, display: 'flex', gap: 14, alignItems: 'baseline' }}>
              <span aria-hidden="true" style={{ width: 14, height: 14, borderRadius: 3, background: k.gpus ? C.live : C.accent, flex: 'none' }} />
              {kindWords(k)}
            </span>
          ))}
          {kinds.length > 5 && <span style={{ fontSize: 26, color: C.muted }}>and {kinds.length - 5} more kinds</span>}
        </div>
        <span style={{ ...big, color: C.soft }}>{grouped(inService)} of {grouped(nodes)} in service right now.</span>
      </Layout>
    )
  }
  if (part === 'core') {
    return (
      <Layout eyebrow={eyebrow} title="A core" onBack={onBack} sketch={<ChipSketch share={t.cores ? t.in_use / t.cores : 0} />}
              words="One worker inside a node's processor: it does one thing at a time, billions of small steps a second. A node has dozens; a job asks for as many as its program can keep busy.">
        <div style={{ display: 'flex', alignItems: 'center', gap: 36 }}>
          <Ring part={t.in_use || 0} whole={t.cores || 0} />
          <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            <span className="nd-serif" style={{ fontSize: 56, lineHeight: 1 }}>{grouped(t.in_use)}</span>
            <span style={big}>of {grouped(t.cores)} cores at work this minute</span>
          </div>
        </div>
      </Layout>
    )
  }
  if (part === 'gpu') {
    const models = gpuModels(data)
    const busy = sites.map((s) => s.gpus?.busy_pct).filter((x) => x != null)
    const pct = busy.length ? Math.round(busy.reduce((a, b) => a + b, 0) / busy.length) : null
    return (
      <Layout eyebrow={eyebrow} title="A GPU" onBack={onBack} sketch={<GpuSketch />}
              words="A graphics processor: thousands of small workers doing the same sum at once. It trains AI models, and speeds up images and simulations many times over.">
        <div className="nd-card" style={{ padding: '22px 28px', display: 'flex', flexDirection: 'column', gap: 16 }}>
          <span className="nd-eyebrow">The GPUs here</span>
          {models.map(([m, n]) => <span key={m} style={big}>{grouped(n)} × {m}</span>)}
          <GpuCards total={t.gpus || 0} inUse={t.gpus_in_use || 0} />
          <span style={{ ...big, color: C.soft }}>
            {grouped(t.gpus_in_use)} of {grouped(t.gpus)} given to jobs now{pct != null ? `; working ${pct}% of the time` : ''}.
          </span>
        </div>
      </Layout>
    )
  }
  if (part === 'job') {
    const typical = w.typical || {}
    return (
      <Layout eyebrow={eyebrow} title="A job" onBack={onBack} sketch={<ScriptSketch lines={scriptLines(typical)} />}
              words="A piece of work for the cluster: a short script saying what to run and what it needs. It runs when there is room, and you collect the results.">
        {(w.days || []).some((d) => d.finished) && (
          <div className="nd-card" style={{ padding: '22px 28px', display: 'flex', flexDirection: 'column', gap: 12 }}>
            <span className="nd-eyebrow">Jobs finished each day this week</span>
            <DayBars days={w.days} />
          </div>
        )}
        {typical.cores != null && (
          <span style={{ ...big, color: C.soft }}>
            A typical job here asks for {grouped(typical.cores)} {typical.cores === 1 ? 'core' : 'cores'}
            {typical.minutes != null ? ` and runs ${runWords(typical.minutes)}` : ''}.
          </span>
        )}
      </Layout>
    )
  }
  return (
    <Layout eyebrow={eyebrow} title="The queue" onBack={onBack} sketch={<QueueSketch running={t.running || 0} waiting={t.pending || 0} />}
            words="Everyone shares the cluster, so jobs take turns. Slurm, the cluster's scheduler, starts each one as soon as what it asked for is free, fitting jobs together like a puzzle.">
      <div style={{ display: 'flex', gap: 28 }}>
        {[[t.running, 'running now', C.accent], [t.pending, 'waiting their turn', C.soft]].map(([n, what, tone]) => (
          <div key={what} className="nd-card" style={{ flex: 1, padding: '22px 28px', display: 'flex', flexDirection: 'column', gap: 8 }}>
            <span className="nd-serif" style={{ fontSize: 76, lineHeight: 1, color: tone }}>{grouped(n)}</span>
            <span style={big}>{what}</span>
          </div>
        ))}
      </div>
      {w.wait_median_minutes != null && (
        <span style={{ ...big, color: C.soft }}>This week, a job usually waited {waitWords(w.wait_median_minutes)} to start.</span>
      )}
    </Layout>
  )
}

export default PartView
