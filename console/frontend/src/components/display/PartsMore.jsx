// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
//
// What a cluster is made of, touched (1.84.0): a node, a core, a GPU, a job
// or the queue opens its own view -- what it is in a sentence, and a picture
// that is its figures (1.84.1: the picture says what the words say, and fits
// whatever the clusters hold): the nodes here, a row of servers for each kind,
// lit where they run jobs now; the cores at work as a ring beside a chip; the
// GPUs here, a row of cards for each model; the week's jobs day by day beside
// a typical job's script; the jobs running and waiting as blocks. Aggregates
// only, as everything on the screen.
import {
  COLOURS as C, fitRows, gpuModels, grouped, marks, nodeKinds, runWords, scriptLines, specWords, waitWords,
} from '@/lib/display'
import { BackButton } from '@/components/display/DisplayMore'

const DIM = 'rgba(243, 239, 230, 0.13)'
const MONO = "'JetBrains Mono', ui-monospace, 'SFMono-Regular', Menlo, monospace"

// ── the sketches: line drawings in the screen's colours, lit where things are at work ──

function RackSketch({ slabs = 10, busy = 0, width = 360 }) {
  const n = Math.max(4, Math.min(12, slabs))
  const lit = Math.round((busy || 0) * n)
  const h = 40
  return (
    <svg aria-hidden="true" viewBox="0 0 360 600" width={width} height={width * 600 / 360} style={{ display: 'block', flex: 'none' }}>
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

function ChipSketch({ share = 0, width = 520 }) {
  const n = 36
  const lit = Math.round(share * n)
  const order = [...Array(n).keys()].sort((a, b) => (Math.imul(a + 1, 2654435761) >>> 0) - (Math.imul(b + 1, 2654435761) >>> 0))
  const on = new Set(order.slice(0, lit))
  return (
    <svg aria-hidden="true" viewBox="0 0 520 520" width={width} height={width} style={{ display: 'block', flex: 'none' }}>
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

function GpuSketch({ width = 640 }) {
  return (
    <svg aria-hidden="true" viewBox="0 0 640 360" width={width} height={width * 360 / 640} style={{ display: 'block', flex: 'none' }}>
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

function ScriptSketch({ lines, width = 600 }) {
  return (
    <svg aria-hidden="true" viewBox="0 0 600 560" width={width} height={width * 560 / 600} style={{ display: 'block', flex: 'none' }}>
      <path d="M40 20h430l90 90v430H40z" fill={C.plate} stroke={C.outline} strokeWidth="4" strokeLinejoin="round" />
      <path d="M470 20v90h90" fill="none" stroke={C.outline} strokeWidth="4" strokeLinejoin="round" />
      {lines.map((t, k) => (
        <text key={k} x="80" y={150 + k * 52} fontSize="27" fontFamily={MONO}
              fill={t.startsWith('#SBATCH') ? C.accent : t.startsWith('#!') ? C.muted : C.text}>{t}</text>
      ))}
    </svg>
  )
}

// How many jobs a block of the queue's picture stands for: 48 running and 14 waiting fit.
function blockOf(running, waiting) {
  return Math.max(1, Math.ceil(running / 48), Math.ceil(waiting / 14))
}

// Jobs as blocks: the running ones inside the cluster's box, lit; the waiting ones in a line outside.
function QueueSketch({ running = 0, waiting = 0, width = 840 }) {
  const per = blockOf(running, waiting)
  const inside = Math.ceil(running / per)
  const outside = Math.ceil(waiting / per)
  const rows = Math.max(3, Math.ceil(inside / 6))
  const tall = 56 + rows * 52
  const top = Math.max(40, (520 - tall) / 2)
  return (
    <svg aria-hidden="true" viewBox="0 0 900 520" width={width} height={width * 520 / 900} style={{ display: 'block', flex: 'none' }}>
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

function DayBars({ days, width = 760 }) {
  const top = Math.max(1, ...days.map((d) => d.finished || 0))
  const name = (d) => new Date(`${d.date}T12:00`).toLocaleDateString('en-US', { weekday: 'short' })
  return (
    <svg aria-hidden="true" viewBox="0 0 760 250" width={width} height={width * 250 / 760} style={{ display: 'block', flex: 'none' }}>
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

// A server seen from the front: gold when it runs jobs, dark when idle, dashed when out of service.
function Server({ w, look }) {
  const h = 30
  const fill = look === 'busy' ? C.accent : look === 'out' ? 'transparent' : C.plate
  const edge = look === 'busy' ? 'transparent' : C.outline
  return (
    <svg aria-hidden="true" viewBox={`0 0 ${w} ${h}`} width={w} height={h} style={{ display: 'block', flex: 'none' }}>
      <rect x="1" y="1" width={w - 2} height={h - 2} rx="3" fill={fill} stroke={edge} strokeWidth="2"
            strokeDasharray={look === 'out' ? '4 3' : undefined} />
      {w >= 22 && <circle cx={w - 8} cy={h / 2} r="3" fill={look === 'busy' ? C.ground : look === 'out' ? C.outline : C.live} />}
    </svg>
  )
}

// A GPU card, small.
function Card({ w }) {
  const h = Math.round(w * 0.55)
  return (
    <svg aria-hidden="true" viewBox="0 0 80 44" width={w} height={h} style={{ display: 'block', flex: 'none' }}>
      <rect x="2" y="2" width="76" height="34" rx="5" fill={C.plate} stroke={C.soft} strokeWidth="3" />
      <circle cx="26" cy="19" r="10" fill="none" stroke={C.soft} strokeWidth="3" />
      <circle cx="54" cy="19" r="10" fill="none" stroke={C.soft} strokeWidth="3" />
      <rect x="20" y="36" width="40" height="6" fill={C.accent} />
    </svg>
  )
}

function Key({ children, mark }) {
  return <span style={{ display: 'inline-flex', alignItems: 'center', gap: 10 }}>{mark}{children}</span>
}

const ROW_W = 1000          // the marks' room in a row
const big = { fontSize: 30, lineHeight: 1.35 }

// The nodes here: a row for each kind (the biggest five, the rest added up), a server for each node.
function NodeFigure({ data }) {
  const kinds = nodeKinds(data)
  const rows = fitRows(kinds, 6)
  const total = kinds.reduce((n, k) => n + k.nodes, 0)
  const out = kinds.reduce((n, k) => n + (k.out || 0), 0)
  const many = rows.some((r) => marks(r.nodes, ROW_W).per > 1)
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 14, flex: 1, minWidth: 0 }}>
      {rows.map((r) => {
        const m = marks(r.nodes, ROW_W)
        const lit = Math.round((r.busy || 0) / m.per)
        const gone = Math.round((r.out || 0) / m.per)
        return (
          <div key={r.more ? 'more' : `${r.cores}-${r.memory_gb}-${r.gpus}-${r.gpu_model}`}
               style={{ display: 'grid', gridTemplateColumns: `minmax(0, 1fr) ${ROW_W}px`, alignItems: 'center', gap: 28 }}>
            <span style={{ display: 'flex', alignItems: 'baseline', gap: 14, minWidth: 0 }}>
              <span className="nd-serif" style={{ fontSize: 40, lineHeight: 1 }}>{grouped(r.nodes)}</span>
              <span style={{ fontSize: 24, color: r.more ? C.muted : C.soft, lineHeight: 1.25 }}>
                {r.more ? `nodes of ${r.more} other kinds` : specWords(r)}
              </span>
            </span>
            <span style={{ display: 'flex', gap: m.pitch >= 20 ? 6 : 3, flexWrap: 'nowrap', overflow: 'hidden' }}>
              {Array.from({ length: m.shown }, (_, i) => (
                <Server key={i} w={m.pitch - (m.pitch >= 20 ? 6 : 3)} look={i < lit ? 'busy' : i >= m.shown - gone ? 'out' : 'idle'} />
              ))}
            </span>
          </div>
        )
      })}
      <div style={{ marginTop: 'auto', display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: '10px 30px', fontSize: 24, color: C.muted }}>
        <Key mark={<Server w={30} look="busy" />}>running jobs now</Key>
        <Key mark={<Server w={30} look="idle" />}>idle</Key>
        {out > 0 && <Key mark={<Server w={30} look="out" />}>out of service</Key>}
        <span>{many ? 'a server for several nodes · ' : 'a server for each node · '}{grouped(total - out)} of {grouped(total)} in service now</span>
      </div>
    </div>
  )
}

// A model's cards: one for each GPU, two lines of 20 at most (more: a card for several).
function cardsOf(n) {
  const per = n > 40 ? Math.ceil(n / 40) : 1
  return { per, shown: Math.ceil(n / per) }
}

// The GPUs here: a row of cards for each model (the biggest four, the rest added up).
function GpuFigure({ data, t, pct }) {
  const models = gpuModels(data).map(([model, n]) => ({ model, nodes: n }))
  const rows = fitRows(models, 5)
  const W = 760
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16, flex: 1, minWidth: 0 }}>
      {rows.map((r) => {
        const m = cardsOf(r.nodes)
        return (
          <div key={r.more ? 'more' : r.model}
               style={{ display: 'grid', gridTemplateColumns: `minmax(0, 1fr) ${W}px`, alignItems: 'start', gap: 24 }}>
            <span style={{ display: 'flex', alignItems: 'baseline', gap: 12, minWidth: 0 }}>
              <span className="nd-serif" style={{ fontSize: 40, lineHeight: 1 }}>{grouped(r.nodes)}</span>
              <span style={{ fontSize: 26, color: r.more ? C.muted : C.soft }}>{r.more ? `of ${r.more} other models` : r.model}</span>
            </span>
            <span style={{ display: 'flex', flexWrap: 'wrap', gap: '6px 4px', paddingTop: 8 }}>
              {Array.from({ length: m.shown }, (_, i) => <Card key={i} w={34} />)}
            </span>
          </div>
        )
      })}
      <div style={{ marginTop: 'auto', display: 'flex', flexDirection: 'column', gap: 10 }}>
        <div aria-hidden="true" style={{ height: 14, borderRadius: 3, background: DIM, overflow: 'hidden' }}>
          <div style={{ height: 14, width: `${t.gpus ? Math.round((100 * (t.gpus_in_use || 0)) / t.gpus) : 0}%`, background: C.accent }} />
        </div>
        <span style={{ fontSize: 26, color: C.soft }}>
          {grouped(t.gpus_in_use)} of {grouped(t.gpus)} given to jobs now{pct != null ? `; busy ${pct}% of the time` : ''}
          {rows.some((r) => cardsOf(r.nodes).per > 1) ? ' · a card for several GPUs' : ' · a card for each GPU'}
        </span>
      </div>
    </div>
  )
}

// ── one part's view: what it is in a sentence, then its picture, which is its figures ──

function Layout({ title, words, onBack, children }) {
  return (
    <section aria-label={title} className="nd-scene" style={{ flex: 1, display: 'flex', flexDirection: 'column', gap: 26, minHeight: 0 }}>
      <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 32 }}>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8, maxWidth: 1480 }}>
          <span className="nd-eyebrow">What a cluster is made of</span>
          <h2 className="nd-serif" style={{ margin: 0, fontSize: 72, lineHeight: 1, fontWeight: 300 }}>{title}</h2>
          <p style={{ margin: '6px 0 0', fontSize: 30, lineHeight: 1.35, textWrap: 'pretty' }}>{words}</p>
        </div>
        <BackButton onClick={onBack}>The parts</BackButton>
      </div>
      <div className="nd-card" style={{ flex: 1, minHeight: 0, padding: '28px 36px', display: 'flex', alignItems: 'stretch',
                                         gap: 56, overflow: 'hidden' }}>
        {children}
      </div>
    </section>
  )
}

function Beside({ sketch, caption }) {
  return (
    <figure style={{ margin: 0, display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', gap: 14,
                     flex: 'none' }}>
      {sketch}
      {caption && <figcaption style={{ fontSize: 24, color: C.muted, textAlign: 'center', maxWidth: 380 }}>{caption}</figcaption>}
    </figure>
  )
}

export function PartView({ part, data, onBack }) {
  const t = data?.now?.totals || {}
  const w = data?.week || {}
  const sites = (data?.now?.sites || []).filter((s) => !s.stale)
  if (part === 'node') {
    return (
      <Layout title="A node" onBack={onBack}
              words="One computer, much bigger than a laptop. A cluster is many of them in racks, joined by a fast network: a job runs on one, or on several at once.">
        <Beside sketch={<RackSketch slabs={8} busy={t.cores ? t.in_use / t.cores : 0} width={170} />} caption="a rack of nodes" />
        <NodeFigure data={data} />
      </Layout>
    )
  }
  if (part === 'core') {
    return (
      <Layout title="A core" onBack={onBack}
              words="One worker inside a node's processor: it does one thing at a time, billions of small steps a second. A job asks for as many cores as its program can keep busy.">
        <Beside sketch={<ChipSketch share={t.cores ? t.in_use / t.cores : 0} width={330} />}
                caption="a processor: each square a core, gold when at work" />
        <div style={{ display: 'flex', alignItems: 'center', gap: 48, flex: 1 }}>
          <Ring part={t.in_use || 0} whole={t.cores || 0} />
          <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
            <span className="nd-serif" style={{ fontSize: 76, lineHeight: 1 }}>{grouped(t.in_use)}</span>
            <span style={big}>of the {grouped(t.cores)} cores in service are at work this minute</span>
          </div>
        </div>
      </Layout>
    )
  }
  if (part === 'gpu') {
    const busy = sites.map((s) => s.gpus?.busy_pct).filter((x) => x != null)
    const pct = busy.length ? Math.round(busy.reduce((a, b) => a + b, 0) / busy.length) : null
    return (
      <Layout title="A GPU" onBack={onBack}
              words="A graphics processor: thousands of small workers doing the same sum at once. It trains AI models, and speeds up images and simulations many times over.">
        <Beside sketch={<GpuSketch width={330} />} caption="one GPU card: a node holds several" />
        <GpuFigure data={data} t={t} pct={pct} />
      </Layout>
    )
  }
  if (part === 'job') {
    const typical = w.typical || {}
    return (
      <Layout title="A job" onBack={onBack}
              words="A piece of work for the cluster: a short script saying what to run and what it needs. It runs when there is room, and you collect the results.">
        <Beside sketch={<ScriptSketch lines={scriptLines(typical)} width={400} />}
                caption={typical.cores != null ? `like a typical job here: ${grouped(typical.cores)} ${typical.cores === 1 ? 'core' : 'cores'}${typical.minutes != null ? `, ${runWords(typical.minutes)}` : ''}` : 'a job script'} />
        <div style={{ display: 'flex', flexDirection: 'column', gap: 14, flex: 1, minWidth: 0, justifyContent: 'center' }}>
          {(w.days || []).some((d) => d.finished) ? (
            <>
              <span className="nd-eyebrow">Jobs finished each day this week</span>
              <DayBars days={w.days} width={900} />
            </>
          ) : <span style={{ ...big, color: C.muted }}>No jobs have finished this week yet.</span>}
        </div>
      </Layout>
    )
  }
  return (
    <Layout title="The queue" onBack={onBack}
            words="Everyone shares the cluster, so jobs take turns. Slurm, the cluster's scheduler, starts each one as soon as what it asked for is free, fitting jobs together like a puzzle.">
      <Beside sketch={<QueueSketch running={t.running || 0} waiting={t.pending || 0} width={760} />}
              caption={blockOf(t.running || 0, t.pending || 0) > 1
                ? `a block for every ${blockOf(t.running || 0, t.pending || 0)} jobs` : 'a block for each job'} />
      <div style={{ display: 'flex', flexDirection: 'column', gap: 22, flex: 1, justifyContent: 'center' }}>
        {[[t.running, 'running now', C.accent], [t.pending, 'waiting their turn', C.soft]].map(([n, what, tone]) => (
          <div key={what} style={{ display: 'flex', alignItems: 'baseline', gap: 18 }}>
            <span className="nd-serif" style={{ fontSize: 84, lineHeight: 1, color: tone }}>{grouped(n)}</span>
            <span style={big}>{what}</span>
          </div>
        ))}
        {w.wait_median_minutes != null && (
          <span style={{ ...big, color: C.soft }}>This week, a job usually waited {waitWords(w.wait_median_minutes)} to start.</span>
        )}
      </div>
    </Layout>
  )
}

export default PartView
