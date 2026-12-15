// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
//
// The corridor display (fix 99): scenes on a loop -- What it is (1.84.0,
// IntroScene.jsx), Now, This week, Getting better, Start here -- and,
// touched, one cluster's nodes and partitions,
// back to the tour on its own. Drawn at 1920 x 1080; the page around it
// scales it to the screen (DisplayPage) or into the Admin page's preview
// (CorridorPage). Everything it shows is /api/display's answer: aggregates
// any signed-in person already sees. Touched (fix 103), a node, a partition,
// a day, a card or "What is a cluster made of?" opens more (DisplayMore.jsx).
//
// Accessible as built: text 7:1 or more on the ground and 24 px or larger;
// nodes told apart by shape and counted in words; a Pause button on every
// scene and touching anything pauses too (WCAG 2.2.2); reduced motion
// honoured; touch targets 56 px and up, along the bottom; headings,
// labels, and the chart's figures in words for a screen reader.
import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import './display.css'
import {
  COLOURS as C, SCENE_NAMES, nodeLook, grouped, waitWords, ago, countsText, gridLabel, coresText,
  jobsText, share, tour, hostOf, hourWords, timeWords, clock, spanWords, weekChart, betterCards,
  betterTitle, partitionRows, squares, localDate, RAMP, gpuShapes, gpuMarks, markColour, nodeWords,
} from '@/lib/display'
import { qrMatrix, qrPath, qrSize } from '@/lib/qr'
import { dayBands, dayOf, moreQuery } from '@/lib/displayMore'
import { ClusterExplainer, DayView, ExplainView, NodePanel, PartitionPanel } from '@/components/display/DisplayMore'
import { IntroScene } from '@/components/display/IntroScene'
import wordmark from '@/assets/nomad-wordmark.webp'

const FRESH_MINUTES = 20        // a reading older than this isn't "Live"
const HEADER = 150              // the wordmark band's height, at its own pixels

function useReducedMotion(forced) {
  const [reduced, setReduced] = useState(() => {
    try { return window.matchMedia('(prefers-reduced-motion: reduce)').matches } catch { return false }
  })
  useEffect(() => {
    let mq
    try { mq = window.matchMedia('(prefers-reduced-motion: reduce)') } catch { return undefined }
    const on = () => setReduced(mq.matches)
    mq.addEventListener?.('change', on)
    return () => mq.removeEventListener?.('change', on)
  }, [])
  return forced || reduced
}

function Cross({ size }) {
  return (
    <svg aria-hidden="true" width={size} height={size} viewBox="0 0 16 16" fill="none" stroke={C.muted}
         strokeWidth="2" strokeLinecap="round"><path d="M3 3l10 10M13 3L3 13" /></svg>
  )
}

// One GPU's mark: its shape says the GPUs' model (fix 105).
const SHAPE_PATHS = {
  circle: <circle cx="8" cy="8" r="6.5" />,
  triangle: <path d="M8 1.5L15 14.5H1z" />,
  diamond: <path d="M8 0.8L15.2 8L8 15.2L0.8 8z" />,
  square: <rect x="2" y="2" width="12" height="12" rx="1" />,
  hexagon: <path d="M4.5 1.5h7L15 8l-3.5 6.5h-7L1 8z" />,
}

function GpuMark({ shape, size, colour }) {
  return (
    <svg aria-hidden="true" width={size} height={size} viewBox="0 0 16 16" fill={colour} style={{ display: 'block', flex: 'none' }}>
      {SHAPE_PATHS[shape] || SHAPE_PATHS.circle}
    </svg>
  )
}

// A node's GPUs: a mark for each along its bottom edge (one and the number
// past four), or one mark in the middle of a square too small for more.
function GpuMarks({ gpu, size, shapes, level, stale }) {
  const m = gpu ? gpuMarks(gpu[1], size) : null
  if (!m) return null
  const shape = shapes?.get(gpu[0] || '') || 'circle'
  const colour = markColour(level, stale)
  const where = m.pad ? { left: m.pad, bottom: m.pad } : { left: '50%', top: '50%', transform: 'translate(-50%, -50%)' }
  return (
    <span aria-hidden="true" style={{ position: 'absolute', display: 'flex', alignItems: 'center', gap: m.gap, ...where }}>
      {Array.from({ length: m.n }, (_, k) => <GpuMark key={k} shape={shape} size={m.mark} colour={colour} />)}
      {m.more && <span style={{ fontSize: Math.round(m.mark * 1.15), lineHeight: 1, color: colour, fontWeight: 600 }}>{m.more}</span>}
    </span>
  )
}

function Node({ level, size, stale, radius, gpu, shapes }) {
  const look = nodeLook(level, stale)
  return (
    <span style={{ width: size, height: size, borderRadius: radius, background: look.fill, border: look.edge,
                   display: 'flex', alignItems: 'center', justifyContent: 'center', flex: 'none',
                   opacity: stale ? 0.5 : 1, position: 'relative' }}>
      {look.out && <Cross size={Math.round(size / (gpu ? 2.6 : 2))} />}
      <GpuMarks gpu={gpu} size={size} shapes={shapes} level={level} stale={stale} />
    </span>
  )
}

// What the shapes on GPU nodes mean: only the models in ``only`` (a cluster's), when given.
function GpuLegend({ shapes, only = null, size = 26, label = 'GPU nodes, a mark for each GPU card:' }) {
  const models = [...(shapes || new Map())].filter(([m]) => !only || only.has(m))
  if (!models.length) return null
  return (
    <div aria-hidden="true" style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: '10px 14px',
                                     fontSize: 24, color: C.muted }}>
      <span>{label}</span>
      {models.map(([model, shape]) => (
        <span key={model} style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
          <GpuMark shape={shape} size={size} colour={C.accentSoft} />
          <span style={{ color: C.soft }}>{model || 'GPU'}</span>
        </span>
      ))}
    </div>
  )
}

function Legend({ size = 28, words = ['idle', 'busier'], gap = 16 }) {
  const box = { width: size, height: size, borderRadius: 6 }
  return (
    <div aria-hidden="true" style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: `12px ${gap}px`,
                                     fontSize: 24, color: C.muted }}>
      <span style={{ ...box, background: C.card, border: `2px solid ${C.outline}` }} /><span>{words[0]}</span>
      <span style={{ display: 'flex', gap: 4 }}>
        {RAMP.slice(1).map((c) => <span key={c} style={{ ...box, background: c }} />)}
      </span><span>{words[1]}</span>
      <span style={{ ...box, border: `2px dashed ${C.outline}`, display: 'flex', alignItems: 'center',
                     justifyContent: 'center', marginLeft: 8 }}><Cross size={Math.round(size * 0.6)} /></span>
      <span>out of service</span>
    </div>
  )
}

// The Console's own picture (the sidebar's wordmark band) and the
// institution's logo and name, as the sign-in page shows them
// ([console.branding] in nomad.toml): a logo drawn for white paper on a
// white plate, unless there is one for dark backgrounds (logo_dark).
function Brand({ branding }) {
  const [failed, setFailed] = useState(false)
  const b = branding || {}
  const src = failed ? null : b.logo_dark ? '/api/branding/logo?variant=dark' : b.logo ? '/api/branding/logo' : null
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 36, minWidth: 0 }}>
      <div className="nd-band">
        <img src={wordmark} alt="NØMAÐ" width="768" height="303" decoding="async" />
        <div className="nd-tagline">
          <span aria-hidden="true"><b>N</b><b>Ø</b>de <b>M</b>onitoring <b>A</b>nd <b>Ð</b>iagnostics</span>
          <span className="nd-sr">Node Monitoring And Diagnostics</span>
        </div>
      </div>
      {(src || b.institution) && (
        <div style={{ display: 'flex', alignItems: 'center', gap: 22, minWidth: 0 }}>
          {src && (
            <img src={src} alt={b.institution ? '' : 'Institution logo'} onError={() => setFailed(true)}
                 style={b.logo_dark ? { height: 96, width: 'auto', display: 'block' }
                   : { height: 100, width: 'auto', display: 'block', background: '#fff', borderRadius: 12, padding: 8 }} />
          )}
          {b.institution && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 4, minWidth: 0 }}>
              <span style={{ fontSize: 30, fontWeight: 600, lineHeight: 1.15 }}>{b.institution}</span>
              {b.unit && <span style={{ fontSize: 24, color: C.muted, lineHeight: 1.2 }}>{b.unit}</span>}
            </div>
          )}
        </div>
      )}
    </div>
  )
}

function Header({ data, now, fresh, opened, onBack, remaining }) {
  const asOf = data?.now?.as_of
  const read = localDate(asOf)
  const live = fresh && read && (now - read) / 60000 < FRESH_MINUTES
  return (
    <header style={{ height: HEADER, padding: '0 64px', display: 'flex', alignItems: 'center', gap: 36,
                     justifyContent: 'space-between', borderBottom: `1px solid ${C.line}`, flex: 'none' }}>
      {opened ? (
        <div style={{ display: 'flex', alignItems: 'center', gap: 28 }}>
          <button type="button" onClick={onBack} data-control className="nd-square"
                  style={{ fontSize: 28, padding: '14px 30px', minHeight: 64, display: 'flex', alignItems: 'center', gap: 12 }}>
            <svg aria-hidden="true" width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor"
                 strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M15 18l-6-6 6-6" /></svg>
            Back to the tour
          </button>
          {remaining != null && (
            <span style={{ fontSize: 26, color: C.muted }}>or it goes back on its own in {remaining} s</span>
          )}
        </div>
      ) : <Brand branding={data?.branding} />}
      <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-end', gap: 6, flex: 'none' }}>
        <span className="nd-serif" style={{ fontSize: 48, lineHeight: 1, color: C.text }} aria-label={`The time: ${timeWords(now)}`}>
          {clock(now)}
        </span>
        <span style={{ display: 'flex', alignItems: 'center', gap: 12, fontSize: 24, color: C.muted }}>
          <span aria-hidden="true" className={live ? 'nd-live' : undefined}
                style={{ width: 14, height: 14, borderRadius: '50%', background: live ? C.live : C.outline,
                         boxShadow: live ? '0 0 0 5px rgba(159,212,174,0.2)' : 'none' }} />
          {live ? <><span style={{ color: C.text }}>Live</span> · read at {timeWords(asOf)}</>
            : asOf ? <>Last read at {timeWords(asOf)}</> : <>No cluster reporting</>}
        </span>
      </div>
    </header>
  )
}

function Footer({ scenes, at, onScene, paused, onPause, progress, link, touch }) {
  return (
    <footer style={{ height: 112, padding: '0 64px', borderTop: `1px solid ${C.line}`, display: 'flex',
                     alignItems: 'center', justifyContent: 'space-between', flex: 'none' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 20 }}>
        <button type="button" onClick={onPause} data-control className="nd-square"
                aria-label={paused ? 'Play the tour' : 'Pause the tour'}
                style={{ padding: '14px 26px', display: 'flex', alignItems: 'center', gap: 10 }}>
          {paused ? (
            <svg aria-hidden="true" width="24" height="24" viewBox="0 0 24 24" fill="currentColor"><path d="M7 5l12 7-12 7z" /></svg>
          ) : (
            <svg aria-hidden="true" width="24" height="24" viewBox="0 0 24 24" fill="currentColor">
              <rect x="6" y="5" width="4" height="14" rx="1" /><rect x="14" y="5" width="4" height="14" rx="1" /></svg>
          )}
          {paused ? 'Play' : 'Pause'}
        </button>
        <span aria-hidden="true" className="nd-serif" style={{ fontSize: 30, marginLeft: 8, color: C.soft, whiteSpace: 'nowrap' }}>See the clusters by</span>
        <nav aria-label="Scenes" className="nd-segments">
          {scenes.map((s) => (
            <button key={s} type="button" className="nd-pill" data-control aria-current={s === at ? 'true' : undefined}
                    onClick={() => onScene(s)}>{SCENE_NAMES[s]}</button>
          ))}
        </nav>
      </div>
      <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-end', gap: 10 }}>
        <span className="nd-eyebrow" style={{ display: 'flex', alignItems: 'center', gap: 12, whiteSpace: 'nowrap' }}>
          <span aria-hidden="true" style={{ width: 10, height: 10, borderRadius: '50%', background: paused ? C.outline : C.accent }} />
          {touch ? 'Touch anywhere to explore' : paused ? 'Paused' : 'The tour'}
        </span>
        <div style={{ display: 'flex', alignItems: 'center', gap: 20 }}>
          <div aria-hidden="true" style={{ width: 160, height: 3, background: C.line, overflow: 'hidden' }}>
            <div className="nd-fill" style={{ width: `${Math.round(progress * 100)}%`, height: 3, background: C.accent }} />
          </div>
          <span style={{ fontSize: 26, color: C.muted }}>{hostOf(link)}</span>
        </div>
      </div>
    </footer>
  )
}

function ClusterCard({ site, onOpen, touch, accent, width, height, shapes }) {
  // Its GPU models, said under its nodes (fix 105): a line, two for many models.
  const mine = new Set((site.nodes.gpus || []).filter(Boolean).map((g) => g[0] || ''))
  const legend = mine.size ? (mine.size > 2 || width < 500 ? 78 : 40) : 0
  // What the card holds besides the nodes: padding, name, counts, bar, two lines, gaps.
  const fit = squares(site.nodes.total, width - 56, Math.max(40, height - 256 - legend), [40, 32, 28, 24, 18, 14, 10])
  const pct = share(site.cores.in_use, site.cores.in_service)
  const body = (
    <>
      <div style={{ display: 'flex', alignItems: 'baseline', justifyContent: 'space-between', gap: 16 }}>
        <h2 className="nd-serif" style={{ margin: 0, fontSize: 40, lineHeight: 1.15 }}>{site.name}</h2>
        {site.note && <span className="nd-italic" style={{ fontSize: 26, color: C.muted, textAlign: 'right' }}>{site.note}</span>}
      </div>
      <div role="img" aria-label={gridLabel(site)}
           style={{ display: 'flex', flexWrap: 'wrap', gap: fit.gap, alignContent: 'flex-start' }}>
        {site.nodes.levels.map((lv, i) => (
          <Node key={i} level={lv} size={fit.size} stale={site.stale} radius={fit.size >= 24 ? 8 : 4}
                gpu={site.nodes.gpus?.[i]} shapes={shapes} />
        ))}
      </div>
      {!site.stale && <GpuLegend shapes={shapes} only={mine} size={22} label="GPU nodes:" />}
      {site.stale ? (
        <span style={{ fontSize: 26, color: C.text, marginTop: 'auto' }}>Not reporting: last heard from {ago(site.age_minutes)}</span>
      ) : (
        <div style={{ marginTop: 'auto', display: 'flex', flexDirection: 'column', gap: 12 }}>
          <span style={{ fontSize: 24, color: C.muted }}>{countsText(site.nodes)}</span>
          <div aria-hidden="true" style={{ height: 6, background: C.line, overflow: 'hidden' }}>
            <div style={{ height: 6, width: `${pct}%`, background: accent }} />
          </div>
          <span style={{ fontSize: 26 }}>{coresText(site)}</span>
          <span style={{ fontSize: 24, color: C.muted }}>{jobsText(site)}</span>
        </div>
      )}
    </>
  )
  const style = { padding: '22px 28px', display: 'flex', flexDirection: 'column', gap: 12, minWidth: 0, minHeight: 0,
                  overflow: 'hidden' }
  if (!touch) return <article className="nd-card" style={style}>{body}</article>
  return (
    <button type="button" className="nd-card" data-control onClick={() => onOpen(site.name)} style={style}
            aria-label={`${gridLabel(site)}. Open ${site.name}`}>{body}</button>
  )
}

function NowScene({ data, onOpen, touch }) {
  const now = data.now || {}
  const t = now.totals || {}
  const sites = now.sites || []
  const shapes = gpuShapes(sites)
  // Two across, or three for five clusters or more; the rows share the height
  // (1080 less the header, the footer and the padding: 746 px).
  const cols = sites.length > 4 ? 3 : sites.length > 1 ? 2 : 1
  const rows = Math.max(1, Math.ceil(sites.length / cols))
  const width = (1136 - 24 * (cols - 1)) / cols          // 1920 less the padding, the left column and the gap
  const height = (1080 - HEADER - 112 - 72 - 24 * (rows - 1)) / rows
  const wait = data.week?.wait_median_minutes
  return (
    <main className="nd-scene" style={{ flex: 1, padding: '40px 64px 32px', display: 'grid',
                                        gridTemplateColumns: '600px minmax(0, 1fr)', gridTemplateRows: 'minmax(0, 1fr)',
                                        gap: 56, minHeight: 0 }}>
      <section aria-label="All the clusters now" style={{ display: 'flex', flexDirection: 'column', gap: 22, minHeight: 0 }}>
        <h1 className="nd-eyebrow" style={{ margin: 0 }}>
          Right now · across {t.clusters === 1 ? 'one cluster' : `${t.clusters || 0} clusters`}
        </h1>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
          <span className="nd-serif" style={{ fontSize: 150, lineHeight: 0.92, fontWeight: 300 }}>{grouped(t.in_use)}</span>
          <span className="nd-serif" style={{ fontSize: 46, lineHeight: 1.1 }}>cores running jobs</span>
          <span style={{ fontSize: 28, color: C.muted }}>of {grouped(t.cores)} in service</span>
        </div>
        <ul style={{ margin: 0, padding: 0, listStyle: 'none', display: 'flex', flexDirection: 'column' }}>
          {[
            ['Jobs running', grouped(t.running), null, C.live],
            ['Waiting', grouped(t.pending), wait != null ? `usual wait ${waitWords(wait)}` : null, C.accent],
            t.gpus > 0 && ['GPUs in use', grouped(t.gpus_in_use), `of ${grouped(t.gpus)}`, RAMP[3]],
          ].filter(Boolean).map(([label, value, more, tone]) => (
            <li key={label} style={{ display: 'flex', alignItems: 'baseline', justifyContent: 'space-between', gap: 16,
                                     padding: '12px 0', borderBottom: `1px solid ${C.line}` }}>
              <span style={{ fontSize: 30, display: 'flex', alignItems: 'baseline', gap: 14 }}>
                <span aria-hidden="true" style={{ width: 12, height: 12, borderRadius: '50%', background: tone, flex: 'none',
                                                  alignSelf: 'center' }} />
                <span>{label}{more && <span className="nd-italic" style={{ color: C.muted }}> · {more}</span>}</span>
              </span>
              <span className="nd-serif" style={{ fontSize: 48, lineHeight: 1 }}>{value}</span>
            </li>
          ))}
        </ul>
        <div className="nd-card" style={{ marginTop: 'auto', padding: '16px 22px', display: 'flex', flexDirection: 'column', gap: 10 }}>
          <span style={{ display: 'flex', alignItems: 'baseline', gap: 14 }}>
            <span className="nd-serif" style={{ fontSize: 32 }}>Legend</span>
            <span style={{ fontSize: 24, color: C.muted }}>each square is a node</span>
          </span>
          <Legend />
        </div>
      </section>
      <section aria-label="Each cluster"
               style={{ display: 'grid', gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))`,
                        gridTemplateRows: `repeat(${rows}, minmax(0, 1fr))`, gap: 24, minHeight: 0 }}>
        {sites.map((s) => (
          <ClusterCard key={s.name} site={s} onOpen={onOpen} touch={touch} accent={C.accent} width={width} height={height}
                       shapes={shapes} />
        ))}
        {!sites.length && <p style={{ fontSize: 30, color: C.muted }}>No cluster has reported this week.</p>}
      </section>
    </main>
  )
}

function Stat({ label, value, words }) {
  return (
    <div className="nd-card" style={{ padding: '24px 30px', display: 'flex', flexDirection: 'column', gap: 10 }}>
      <span className="nd-eyebrow">{label}</span>
      <span className="nd-serif" style={{ fontSize: 76, lineHeight: 1, fontWeight: 300 }}>{value}</span>
      <span style={{ fontSize: 26, color: C.soft }}>{words}</span>
    </div>
  )
}

function WeekScene({ data, touch, onExplore }) {
  const w = data.week || {}
  const [day, setDay] = useState(null)
  const openDay = (date) => { setDay(date); onExplore(true) }
  const closeDay = () => { setDay(null); onExplore(false) }
  // The chart takes the height left to it, measured (the screen's scale doesn't change layout sizes).
  const holder = useRef(null)
  const [tall, setTall] = useState(300)
  useEffect(() => {
    const el = holder.current
    if (!el) return undefined
    const fit = () => setTall(Math.max(120, el.clientHeight))
    fit()
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(fit) : null
    ro?.observe(el)
    return () => ro?.disconnect()
  }, [])
  const box = { x0: 96, x1: 1720, y0: tall - 40, y1: 16 }
  const chart = useMemo(() => weekChart(w.hours || [], box), [w.hours, tall])     // eslint-disable-line react-hooks/exhaustive-deps
  const peak = w.busiest ? chart.at(w.hours.find((h) => h.hour === w.busiest.hour)) : null
  const stats = [
    w.finished != null && { label: 'Jobs', value: grouped(w.finished), words: 'finished' },
    w.core_hours != null && { label: 'Computing', value: grouped(w.core_hours), words: 'core-hours' },
    w.gpu_hours > 0 && { label: 'GPU time', value: grouped(w.gpu_hours), words: 'GPU-hours' },
    w.cores_used_pct != null && { label: 'Cores used', value: `${Math.round(w.cores_used_pct)}%`, words: 'of what jobs asked for' },
  ].filter(Boolean)
  const said = w.busiest && w.quietest
    ? `The most, ${grouped(w.busiest.cores)}, ${hourWords(w.busiest.hour)}; the fewest, ${grouped(w.quietest.cores)}, ${hourWords(w.quietest.hour)}`
    : 'Not enough readings yet'
  const dated = new Set((w.days || []).map((d) => d.date))
  const bands = touch && w.days ? dayBands(w, box.x0, box.x1).filter((b) => dated.has(b.date)) : []
  if (day) {
    return (
      <main className="nd-scene" style={{ flex: 1, padding: '40px 64px 32px', display: 'flex', flexDirection: 'column', minHeight: 0 }}>
        <DayView day={dayOf(w, day)} onBack={closeDay} />
      </main>
    )
  }
  return (
    <main className="nd-scene" style={{ flex: 1, padding: '48px 64px 40px', display: 'flex', flexDirection: 'column',
                                        gap: 36, minHeight: 0 }}>
      <div style={{ display: 'flex', alignItems: 'flex-end', justifyContent: 'space-between' }}>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          <span className="nd-eyebrow">The last seven days</span>
          <h1 className="nd-serif" style={{ margin: 0, fontSize: 72, lineHeight: 1 }}>This week</h1>
        </div>
        <span className="nd-italic" style={{ fontSize: 30, color: C.muted }}>{spanWords(w.window?.since, w.window?.until)}</span>
      </div>
      {stats.length > 0 && (
        <div style={{ display: 'grid', gridTemplateColumns: `repeat(${stats.length}, minmax(0, 1fr))`, gap: 28 }}>
          {stats.map((s) => <Stat key={s.label} {...s} />)}
        </div>
      )}
      <figure className="nd-card" style={{ margin: 0, flex: 1, padding: '28px 32px 20px', display: 'flex',
                                           flexDirection: 'column', gap: 12, minHeight: 0 }}>
        <figcaption style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', gap: 24, fontSize: 26 }}>
          <span><span className="nd-serif" style={{ fontSize: 32 }}>Cores running jobs, hour by hour</span>{bands.length > 0 && <span style={{ color: C.muted }}> · touch a day to see it</span>}</span>
          {w.busiest && w.quietest && (
            <span style={{ color: C.muted }}>
              busiest: {hourWords(w.busiest.hour)}, {grouped(w.busiest.cores)} · quietest: {hourWords(w.quietest.hour)}, {grouped(w.quietest.cores)}
            </span>
          )}
        </figcaption>
        <div ref={holder} style={{ flex: 1, minHeight: 0 }}>
        <svg role="img" aria-label={`Cores running jobs each hour of the last seven days. ${said}.`}
             viewBox={`0 0 1720 ${tall}`} width="100%" height={tall} style={{ display: 'block' }}>
          <g stroke={C.line} strokeWidth="1">
            {chart.ticks.map((t) => <line key={t.v} x1={box.x0} y1={t.y} x2={box.x1} y2={t.y} />)}
          </g>
          <g fill={C.muted} fontSize="24" fontFamily="Inter, sans-serif" textAnchor="end">
            {chart.ticks.map((t) => <text key={t.v} x={box.x0 - 14} y={t.y + 8}>{grouped(t.v)}</text>)}
          </g>
          <path d={chart.area} fill={C.accent} fillOpacity="0.16" />
          <path d={chart.line} fill="none" stroke={C.accent} strokeWidth="3" strokeLinejoin="round" />
          {peak && <circle cx={peak.x} cy={peak.y} r="9" fill={C.live} stroke={C.ground} strokeWidth="3" />}
          <g fill={C.soft} fontSize="24" fontFamily="Inter, sans-serif" textAnchor="middle">
            {chart.days.map((d) => <text key={d.x} x={d.x} y={tall - 6}>{d.name}</text>)}
          </g>
          {bands.map((b) => (
            <rect key={b.date} x={b.from} y={0} width={Math.max(1, b.to - b.from)} height={tall} fill="transparent"
                  className="nd-band-day" role="button" tabIndex={0} aria-label={`See ${b.date}`}
                  onClick={() => openDay(b.date)} onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') openDay(b.date) }} />
          ))}
        </svg>
        </div>
      </figure>
      {w.left_out > 0 && (
        <p style={{ margin: 0, fontSize: 24, color: C.muted }}>
          {w.left_out === 1 ? 'One cluster is' : `${w.left_out} clusters are`} left out of these figures: three people
          or fewer ran jobs there this week, and their figures would be their own.
        </p>
      )}
    </main>
  )
}

function BetterScene({ data, preview, touch, onExplore }) {
  const b = data.better || {}
  const cards = betterCards(b)
  const [card, setCard] = useState(null)
  const shown = cards.find((c) => c.key === card)
  if (shown) {
    return (
      <main className="nd-scene" style={{ flex: 1, padding: '48px 64px 40px', display: 'flex', flexDirection: 'column', minHeight: 0 }}>
        <ExplainView card={shown} better={b} onBack={() => { setCard(null); onExplore(false) }} />
      </main>
    )
  }
  return (
    <main className="nd-scene" style={{ flex: 1, padding: '48px 64px 40px', display: 'flex', flexDirection: 'column',
                                        gap: 36, minHeight: 0 }}>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
        <span className="nd-eyebrow">What changed</span>
        <h1 className="nd-serif" style={{ margin: 0, fontSize: 64, lineHeight: 1.05 }}>{b.ready ? betterTitle(b) : 'Getting better'}</h1>
        <p style={{ margin: 0, fontSize: 28, color: C.muted }}>
          Since nomad started showing people how their own jobs ran: the 30 days before, and the last 30
        </p>
      </div>
      {b.ready ? (
        <>
          <div style={{ display: 'grid', gridTemplateColumns: `repeat(${cards.length}, minmax(0, 1fr))`, gap: 28, flex: 1 }}>
            {cards.map((c) => {
              const Tag = touch ? 'button' : 'article'
              return (
              <Tag key={c.key} className="nd-card" {...(touch ? { type: 'button', onClick: () => { setCard(c.key); onExplore(true) },
                                                                 'aria-label': `${c.what}: ${c.change}. Touch to see what it means.` } : {})}
                   style={{ padding: 36, display: 'flex', flexDirection: 'column', gap: 28 }}>
                <h2 className="nd-serif" style={{ margin: 0, fontSize: 36, fontWeight: 400, lineHeight: 1.2 }}>{c.what}</h2>
                <span className="nd-serif" style={{ fontSize: 112, lineHeight: 1, fontWeight: 300, color: c.better ? C.live : C.text }}>{c.change}</span>
                <div style={{ display: 'flex', flexDirection: 'column', gap: 16, marginTop: 'auto' }}>
                  {[['before', c.before, c.beforeW, C.bar, C.muted], ['now', c.now, c.nowW, C.accent, C.text]].map(([k, v, wd, fill, tone]) => (
                    <div key={k} style={{ display: 'grid', gridTemplateColumns: '120px minmax(0, 1fr) 150px', alignItems: 'center',
                                          gap: 18, fontSize: 26 }}>
                      <span style={{ color: tone }}>{k}</span>
                      <div aria-hidden="true" style={{ height: 20, borderRadius: 2, background: C.track, overflow: 'hidden' }}>
                        <div style={{ height: 20, borderRadius: 2, width: wd, background: fill }} />
                      </div>
                      <span style={{ textAlign: 'right' }}>{v}</span>
                    </div>
                  ))}
                </div>
              </Tag>
              )
            })}
          </div>
          <p style={{ margin: 0, fontSize: 24, color: C.muted }}>
            People and courses change from term to term too: this is what changed, not all of it nomad's doing.
            {touch && ' Touch a card to see what it measures.'}
          </p>
        </>
      ) : (
        <div className="nd-card" style={{ padding: 48, display: 'flex', flexDirection: 'column', gap: 20, maxWidth: 1300 }}>
          <h2 className="nd-serif" style={{ margin: 0, fontSize: 44 }}>Not on the screen yet</h2>
          <p style={{ margin: 0, fontSize: 30, lineHeight: 1.4 }}>
            {preview && b.why ? b.why : `This scene starts once there are ${b.need_days || 30} days on each side of the launch.`}
          </p>
          <p style={{ margin: 0, fontSize: 26, color: C.muted }}>The screen leaves this scene out until then; this preview shows it to say why.</p>
        </div>
      )}
    </main>
  )
}

function QR({ link }) {
  const m = useMemo(() => qrMatrix(link), [link])
  if (!m) return null
  const n = qrSize(m)
  return (
    <svg role="img" aria-label={`QR code for ${hostOf(link)}`} viewBox={`0 0 ${n} ${n}`} width="330" height="330"
         shapeRendering="crispEdges" style={{ display: 'block', borderRadius: 6, background: C.text }}>
      <path d={qrPath(m)} fill={C.ground} />
    </svg>
  )
}

function StartScene({ data, link, touch, onExplore }) {
  const [explain, setExplain] = useState(false)
  const unit = data.branding?.unit || 'research computing'
  const contact = data.settings?.contact
  const host = hostOf(link)
  const step = (n, text) => (
    <li style={{ display: 'grid', gridTemplateColumns: '88px minmax(0, 1fr)', gap: 28, alignItems: 'start' }}>
      <span aria-hidden="true" className="nd-serif"
            style={{ width: 72, height: 72, borderRadius: '50%', border: `1px solid ${C.accent}`, color: C.accent, display: 'flex',
                     alignItems: 'center', justifyContent: 'center', fontSize: 40 }}>{n}</span>
      <span style={{ fontSize: 34, lineHeight: 1.3 }}>{text}</span>
    </li>
  )
  if (explain) {
    return (
      <main className="nd-scene" style={{ flex: 1, padding: '40px 64px 32px', display: 'flex', flexDirection: 'column', minHeight: 0 }}>
        <ClusterExplainer data={data} onBack={() => { setExplain(false); onExplore(false) }} />
      </main>
    )
  }
  return (
    <main className="nd-scene" style={{ flex: 1, padding: '36px 64px 32px', display: 'grid',
                                        gridTemplateColumns: 'minmax(0, 1fr) 560px', gap: 80, alignItems: 'center', minHeight: 0 }}>
      <section aria-label="Getting started" style={{ display: 'flex', flexDirection: 'column', gap: touch ? 20 : 32 }}>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          <span className="nd-eyebrow">Start here</span>
          <h1 className="nd-serif" style={{ margin: 0, fontSize: 76, lineHeight: 1.02, fontWeight: 300, textWrap: 'balance' }}>
            Take your research further, right here.
          </h1>
          <p style={{ margin: 0, fontSize: 30, color: C.muted }}>
            Students compute on these clusters with a faculty sponsor, in a lab or a course.
          </p>
        </div>
        <ol style={{ margin: 0, padding: 0, listStyle: 'none', display: 'flex', flexDirection: 'column', gap: touch ? 16 : 24 }}>
          {step(1, <>Talk with your faculty advisor: they ask {unit} for your account</>)}
          {step(2, <>Sign in at <span style={{ color: C.accentSoft }}>{host}</span> with your campus account</>)}
          {step(3, <>Submit your first job: nomad sizes it from how your jobs ran, or starts you with a practice run</>)}
        </ol>
        {contact && (
          <p style={{ margin: 0, fontSize: 30, color: C.muted }}>
            Faculty: sponsor a student, or ask anything, at <span style={{ color: C.accentSoft }}>{contact}</span>
          </p>
        )}
        {touch && (
          <button type="button" className="nd-square" onClick={() => { setExplain(true); onExplore(true) }}
                  style={{ alignSelf: 'flex-start', fontSize: 28, padding: '12px 32px', minHeight: 60 }}>
            What is a cluster made of?
          </button>
        )}
      </section>
      {/* Within the scene's height whatever the branding above (1.84.1: it ran under the footer). */}
      <aside aria-label={`Scan to open ${host}`} className="nd-card"
             style={{ padding: '32px 40px', display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 16,
                      maxHeight: '100%', boxSizing: 'border-box' }}>
        <span className="nd-eyebrow" style={{ alignSelf: 'flex-start' }}>On your phone</span>
        <QR link={link} />
        <span className="nd-serif" style={{ fontSize: 34 }}>Scan to open</span>
        <span className="nd-serif" style={{ fontSize: 38, color: C.accent, textAlign: 'center', overflowWrap: 'anywhere', lineHeight: 1.1 }}>{host}</span>
        <span style={{ fontSize: 26, color: C.muted, textAlign: 'center', maxWidth: 400, lineHeight: 1.3 }}>
          With your account: your own jobs, your lab, and the clusters
        </span>
      </aside>
    </main>
  )
}

// A partition's share of its cores in use (0 to 1), and the thin bar drawn
// under its row for it (fix 136: the library's list of species).
const useOf = (p) => (p && p.cores > 0 ? Math.min(1, Math.max(0, (p.in_use || 0) / p.cores)) : 0)
function ShareBar({ p, busiest }) {
  return (
    <div style={{ height: 4, background: C.line }}>
      <div style={{ height: 4, width: `${Math.round(useOf(p) * 1000) / 10}%`, background: busiest ? C.accent : RAMP[3] }} />
    </div>
  )
}

// How many nodes across a cluster's own scene.
const across0 = (site) => (site.nodes.total <= 60 ? 10 : site.nodes.total <= 120 ? 15 : 20)

function ClusterScene({ site, touch, fetchMore, shapes }) {
  const rows = partitionRows(site)
  const mine = new Set((site.nodes.gpus || []).filter(Boolean).map((g) => g[0] || ''))
  const cell = (860 - (across0(site) - 1) * (across0(site) > 10 ? 8 : 14)) / across0(site)
  const [pick, setPick] = useState(null)          // {node: i} or {row: k}
  useEffect(() => { setPick(null) }, [site.nodes.total])
  const raw = site.partitions || []
  const across = across0(site)
  const busiest = raw.reduce((best, p, k) => (useOf(p) > useOf(raw[best] || {}) ? k : best), 0)
  return (
    <main className="nd-scene" style={{ flex: 1, padding: '48px 64px', display: 'grid',
                                        gridTemplateColumns: '860px minmax(0, 1fr)', gap: 56, minHeight: 0 }}>
      <section aria-label={`${site.name}'s nodes`} style={{ display: 'flex', flexDirection: 'column', gap: 28, minHeight: 0 }}>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          <span className="nd-eyebrow">A cluster</span>
          <h1 className="nd-serif" style={{ margin: 0, fontSize: 84, lineHeight: 1, fontWeight: 300 }}>{site.name}</h1>
          <p style={{ margin: 0, fontSize: 30, color: C.muted }}>
            {site.note && <span className="nd-italic">{site.note}: </span>}
            {`${grouped(site.nodes.total)} nodes, ${grouped(site.cores.in_service)} cores in service`}
          </p>
        </div>
        <div role="img" aria-label={gridLabel(site)}
             style={{ display: 'grid', gridTemplateColumns: `repeat(${across}, minmax(0, 1fr))`, gap: across > 10 ? 8 : 14 }}>
          {site.nodes.levels.map((lv, i) => {
            const look = nodeLook(lv, site.stale)
            const chosen = pick?.node === i
            const style = { aspectRatio: '1', borderRadius: across > 10 ? 8 : 12, background: look.fill,
                            border: look.edge, display: 'flex', alignItems: 'center', justifyContent: 'center',
                            opacity: site.stale ? 0.5 : 1, padding: 0, minWidth: 0, position: 'relative',
                            outline: chosen ? `4px solid ${C.accentSoft}` : undefined, outlineOffset: chosen ? 4 : undefined }
            const marks = <GpuMarks gpu={site.nodes.gpus?.[i]} size={cell} shapes={shapes} level={lv} stale={site.stale} />
            if (!touch) {
              return <span key={i} style={style}>{look.out && <Cross size={across > 10 ? 20 : 32} />}{marks}</span>
            }
            return (
              <button key={i} type="button" style={style} aria-pressed={chosen}
                      aria-label={`${nodeWords(site, i)}. Touch to see its day.`}
                      onClick={() => setPick(chosen ? null : { node: i })}>
                {look.out && <Cross size={across > 10 ? 20 : 32} />}
                {marks}
              </button>
            )
          })}
        </div>
        <span style={{ fontSize: 26 }}>
          {site.stale ? `Not reporting: last heard from ${ago(site.age_minutes)}` : `${countsText(site.nodes)} · ${jobsText(site)}`}
        </span>
        <Legend size={32} words={['idle', 'all cores busy']} gap={18} />
        <GpuLegend shapes={shapes} only={mine} />
        {touch && !site.stale && <span style={{ fontSize: 24, color: C.muted }}>Touch a node, or a partition, to see its day</span>}
      </section>
      {pick?.node != null ? <NodePanel key={`n${pick.node}`} site={site} i={pick.node} fetchMore={fetchMore} onBack={() => setPick(null)} />
        : pick?.row != null ? <PartitionPanel key={`p${pick.row}`} site={site} row={raw[pick.row]} fetchMore={fetchMore} onBack={() => setPick(null)} />
        : (
      <section aria-label={`Where jobs wait on ${site.name}`} className="nd-card"
               style={{ padding: '36px 40px', display: 'flex', flexDirection: 'column', gap: 22, alignSelf: 'start' }}>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
          <span className="nd-eyebrow">Partitions</span>
          <h2 className="nd-serif" style={{ margin: 0, fontSize: 44, fontWeight: 400 }}>Where a job would wait</h2>
        </div>
        {rows.length ? (
          <table style={{ borderCollapse: 'collapse', fontSize: 28, width: '100%' }}>
            <thead>
              <tr style={{ color: C.muted, fontSize: 24 }}>
                <th scope="col" style={{ textAlign: 'left', fontWeight: 400, padding: '0 0 12px' }}>Partition</th>
                <th scope="col" style={{ textAlign: 'right', fontWeight: 400, padding: '0 0 12px' }}>Cores in use</th>
                <th scope="col" style={{ textAlign: 'right', fontWeight: 400, padding: '0 0 12px' }}>Waiting</th>
                <th scope="col" style={{ textAlign: 'right', fontWeight: 400, padding: '0 0 12px' }}>Usual wait</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r, k) => (
                <Fragment key={r.name}>
                <tr>
                  <th scope="row" style={{ textAlign: 'left', fontWeight: 400, padding: '8px 16px 8px 0' }}>
                    {touch && raw[k]?.kind !== 'other' ? (
                      <button type="button" onClick={() => setPick({ row: k })} aria-label={`${r.name}: touch to see its day`}
                              style={{ background: 'none', border: 'none', padding: '6px 0', minHeight: 48, fontSize: 28, fontWeight: 400,
                                       textAlign: 'left', textDecoration: 'underline', textDecorationColor: C.outline,
                                       textUnderlineOffset: 8 }}>{r.name}</button>
                    ) : r.name}
                  </th>
                  <td style={{ textAlign: 'right', padding: '8px 0 8px 16px' }}>{r.use}</td>
                  <td style={{ textAlign: 'right', padding: '8px 0 8px 16px' }}>{r.waiting}</td>
                  <td style={{ textAlign: 'right', padding: '8px 0 8px 16px', color: r.long ? C.long : C.text }}>{r.wait}</td>
                </tr>
                <tr aria-hidden="true"><td colSpan={4} style={{ padding: '0 0 6px' }}><ShareBar p={raw[k]} busiest={k === busiest} /></td></tr>
                </Fragment>
              ))}
            </tbody>
          </table>
        ) : <p style={{ margin: 0, fontSize: 28, color: C.muted }}>No partitions to show.</p>}
        <p style={{ margin: 0, fontSize: 24, color: C.muted }}>
          The line under each is the share of its cores in use, the busiest in gold. The usual wait is this
          week's, for jobs that have ended; — where too few people's jobs would say it. Labs' own nodes are
          counted together.
        </p>
      </section>
        )}
    </main>
  )
}

// data: /api/display's answer. preview: the Admin page or a signed-in
// administrator (no idle reset; Getting better shown to say why it waits).
// fresh: the last reading came through.
async function plainMore(params) {
  const res = await fetch(moreQuery(params), { headers: { 'X-Nomad-Session': '1' } })
  if (!res.ok) throw new Error(`HTTP ${res.status}`)
  return res.json()
}

// fetchMore(params): /api/display/more's answer (the page knows how to ask:
// with the screen's key, or signed in).
export function DisplayScreen({ data, preview = false, fresh = true, kiosk = false, fetchMore = plainMore }) {
  const s = data?.settings || {}
  const scenes = tour(data, preview)
  const seconds = Math.max(8, s.seconds || 20)
  const idle = Math.max(15, s.idle_reset_seconds || 60) * 1000
  const touch = s.touch !== false
  const still = useReducedMotion(!!s.reduced_motion)
  const [now, setNow] = useState(() => new Date())
  const [at, setAt] = useState(scenes[0] || 'now')
  const [started, setStarted] = useState(() => Date.now())
  const [paused, setPaused] = useState(false)
  const [opened, setOpened] = useState(null)
  const [exploring, setExploring] = useState(false)       // something in a scene opened (fix 103)
  const [round, setRound] = useState(0)                   // a new round closes whatever was opened
  const touched = useRef(0)
  const link = s.link || (typeof window !== 'undefined' ? window.location.origin : '')

  const go = useCallback((scene) => {
    setAt(scene); setStarted(Date.now()); setOpened(null); setExploring(false); setRound((r) => r + 1)
  }, [])

  useEffect(() => {
    const t = setInterval(() => setNow(new Date()), 1000)
    return () => clearInterval(t)
  }, [])

  // The tour: the next scene when this one's time is up, unless paused or a cluster is open.
  useEffect(() => {
    if (!scenes.includes(at)) { go(scenes[0] || 'now'); return }
    const elapsed = now - started
    if (!paused && !opened && !exploring && elapsed >= seconds * 1000) go(scenes[(scenes.indexOf(at) + 1) % scenes.length])
    // Back to the tour when no one has touched it for a while (not in the preview).
    if (!preview && touched.current && (paused || opened || exploring) && Date.now() - touched.current >= idle) {
      touched.current = 0
      setPaused(false)
      go(at)
    }
  }, [now]) // eslint-disable-line react-hooks/exhaustive-deps

  const site = opened ? (data?.now?.sites || []).find((x) => x.name === opened) : null
  useEffect(() => { if (opened && !site) setOpened(null) }, [opened, site])

  // Touching anything pauses the tour; the controls do what they say.
  const onPointerDown = (e) => {
    touched.current = Date.now()
    if (!e.target.closest?.('[data-control]')) setPaused(true)
  }
  // Escape closes what is open, wherever the focus went (a view touched away takes it with it).
  const escape = useRef(null)
  escape.current = () => { touched.current = Date.now(); if (opened || exploring) back() }
  useEffect(() => {
    const f = (e) => { if (e.key === 'Escape') escape.current() }
    window.addEventListener('keydown', f)
    return () => window.removeEventListener('keydown', f)
  }, [])
  const onKeyDown = () => { touched.current = Date.now() }
  const open = (name) => { setOpened(name); setPaused(true) }
  const back = () => { setOpened(null); setExploring(false); setRound((r) => r + 1); setPaused(false); setStarted(Date.now()) }
  const explore = (on) => { setExploring(on); if (on) setPaused(true) }
  const pick = (scene) => { go(scene); setPaused(true) }
  const togglePause = () => { setPaused((p) => !p); setStarted(Date.now()) }

  const progress = paused || opened || exploring ? 0 : Math.min(1, (now - started) / (seconds * 1000))
  const remaining = !preview && (site || exploring) && touched.current
    ? Math.max(0, Math.ceil((idle - (Date.now() - touched.current)) / 1000)) : null
  const label = site ? `${site.name}, opened` : SCENE_NAMES[at]
  const away = !!site || exploring

  return (
    <div className={`nd-screen${still ? ' nd-still' : ''}${kiosk ? ' nd-kiosk' : ''}`}
         onPointerDown={onPointerDown} onKeyDown={onKeyDown} role="region" aria-roledescription="display"
         aria-label={`Research computing now: ${label}`}>
      <Header data={data} now={now} fresh={fresh} opened={away} onBack={back} remaining={remaining} />
      {site ? <ClusterScene key={`c-${site.name}-${round}`} site={site} touch={touch} fetchMore={fetchMore}
                            shapes={gpuShapes(data?.now?.sites)} />
        : at === 'week' ? <WeekScene key={`week-${round}`} data={data} touch={touch} onExplore={explore} />
          : at === 'better' ? <BetterScene key={`better-${round}`} data={data} preview={preview} touch={touch} onExplore={explore} />
            : at === 'start' ? <StartScene key={`start-${round}`} data={data} link={link} touch={touch} onExplore={explore} />
              : at === 'intro' ? <IntroScene key={`intro-${round}`} data={data} touch={touch} onExplore={explore} />
                : <NowScene key="now" data={data} onOpen={open} touch={touch} />}
      <Footer scenes={scenes} at={away ? null : at} onScene={pick} paused={paused || away}
              onPause={away ? back : togglePause} progress={progress} link={link} touch={touch} />
      <p className="nd-sr" aria-live="polite">{paused && !site ? 'The tour is paused.' : ''}</p>
    </div>
  )
}
