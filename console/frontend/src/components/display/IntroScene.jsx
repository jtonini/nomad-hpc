// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
//
// The corridor display's first scene, What it is (1.84.0): for someone who
// has never used a cluster. One question and its answer in a sentence, what
// people here use it for, and the clusters' cores as a field of dots, those
// at work now lit (and slowly breathing, each at its own moment), beside a
// laptop's few. Nothing else: it is read in passing. Touched, What is it made
// of? opens the parts (ClusterExplainer).
import { useMemo, useState } from 'react'
import {
  COLOURS as C, EXAMPLES, LAPTOP_CORES, atWorkWords, coreDots, grouped, laptopsWorth, listWords,
} from '@/lib/display'
import { ClusterExplainer } from '@/components/display/DisplayMore'

const FREE = 'rgba(243, 239, 230, 0.13)'
const FIELD_W = 960
const FIELD_H = 470

// A laptop: its screen holding its cores, drawn as the cluster's are.
function Laptop({ dot }) {
  const r = Math.max(6, Math.min(12, dot))
  const pitch = r * 3
  const w = pitch * 4 + r * 2
  const h = pitch * 2 + r * 2
  return (
    <svg aria-hidden="true" width={w + 40} height={h + 44} viewBox={`0 0 ${w + 40} ${h + 44}`}
         style={{ display: 'block', flex: 'none' }}>
      <rect x="10" y="2" width={w + 20} height={h + 22} rx="10" fill="none" stroke={C.outline} strokeWidth="3" />
      <path d={`M2 ${h + 30}h${w + 36}l-8 12H10z`} fill={C.outline} />
      {Array.from({ length: LAPTOP_CORES }, (_, k) => (
        <circle key={k} cx={20 + r + (k % 4) * pitch} cy={12 + r + Math.floor(k / 4) * pitch} r={r} fill={C.accentSoft} />
      ))}
    </svg>
  )
}

function Key({ colour, children }) {
  return (
    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 10 }}>
      <span style={{ width: 18, height: 18, borderRadius: '50%', background: colour }} />{children}
    </span>
  )
}

export function IntroScene({ data, touch, onExplore }) {
  const [explain, setExplain] = useState(false)
  const t = data?.now?.totals || {}
  const examples = data?.settings?.examples?.length ? data.settings.examples : EXAMPLES
  const d = useMemo(() => coreDots(t.cores, t.in_use, FIELD_W, FIELD_H), [t.cores, t.in_use])
  const worth = laptopsWorth(t.cores)
  const many = (t.clusters || 0) > 1
  const each = d.per > 1 ? `each dot is ${grouped(d.per)} cores` : 'each dot is a core'
  if (explain) {
    return (
      <main className="nd-scene" style={{ flex: 1, padding: '40px 64px 32px', display: 'flex', flexDirection: 'column', minHeight: 0 }}>
        <ClusterExplainer data={data} back="What it is" onBack={() => { setExplain(false); onExplore(false) }} />
      </main>
    )
  }
  return (
    <main className="nd-scene" style={{ flex: 1, padding: '44px 64px 32px', display: 'grid',
                                        gridTemplateColumns: `minmax(0, 1fr) ${FIELD_W}px`, gap: 72, minHeight: 0 }}>
      <section aria-label="What is a research computing cluster?"
               style={{ display: 'flex', flexDirection: 'column', gap: 26, minHeight: 0, paddingBottom: 8 }}>
        <span className="nd-eyebrow">New here?</span>
        <h1 className="nd-serif" style={{ margin: 0, fontSize: 86, lineHeight: 1.0, fontWeight: 300, textWrap: 'balance' }}>
          What is a research computing cluster?
        </h1>
        <p style={{ margin: 0, fontSize: 36, lineHeight: 1.3, textWrap: 'pretty' }}>
          Many powerful computers, joined together and shared. Work too big or too slow for a laptop runs here,
          many jobs at once, day and night.
        </p>
        <p className="nd-italic" style={{ margin: 0, fontSize: 32, lineHeight: 1.3, color: C.soft }}>
          People here use it to {listWords(examples)}.
        </p>
        <div style={{ marginTop: 'auto', display: 'flex', flexDirection: 'column', gap: 22 }}>
          <span style={{ display: 'flex', alignItems: 'center', gap: 16, fontSize: 30 }}>
            <span aria-hidden="true" className="nd-live"
                  style={{ width: 14, height: 14, borderRadius: '50%', background: C.live, flex: 'none' }} />
            {atWorkWords(t)}
          </span>
          {touch && (
            <button type="button" className="nd-square" onClick={() => { setExplain(true); onExplore(true) }}
                    style={{ alignSelf: 'flex-start', fontSize: 28, padding: '12px 32px', minHeight: 60 }}>
              What is it made of?
            </button>
          )}
        </div>
      </section>
      <section aria-label={many ? "The clusters' cores" : "The cluster's cores"}
               style={{ display: 'flex', flexDirection: 'column', gap: 22, minHeight: 0 }}>
        <div style={{ display: 'flex', alignItems: 'flex-end', justifyContent: 'space-between', gap: 24 }}>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
            <span className="nd-eyebrow">{many ? `These ${grouped(t.clusters)} clusters` : 'This cluster'}</span>
            <span className="nd-serif" style={{ fontSize: 64, lineHeight: 1.05, fontWeight: 300 }}>{grouped(t.cores)} cores</span>
            {worth && <span style={{ fontSize: 28, color: C.muted }}>{worth} laptops' worth</span>}
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 16 }}>
            <Laptop dot={d.r} />
            <span style={{ fontSize: 24, color: C.muted, lineHeight: 1.25, maxWidth: 230 }}>
              a laptop: about {LAPTOP_CORES} cores
            </span>
          </div>
        </div>
        <svg role="img" viewBox={`0 0 ${FIELD_W} ${FIELD_H}`} width={FIELD_W} height={FIELD_H}
             style={{ display: 'block', flex: 'none' }}
             aria-label={`${grouped(t.cores)} cores, ${each}: ${grouped(t.in_use || 0)} at work now.`}>
          {Array.from({ length: d.n }, (_, i) => {
            const on = d.on.has(i)
            return (
              <circle key={i} cx={(i % d.cols) * d.pitch + d.pitch / 2} cy={Math.floor(i / d.cols) * d.pitch + d.pitch / 2}
                      r={d.r} fill={on ? C.accent : FREE} className={on ? 'nd-twinkle' : undefined}
                      style={on ? { animationDelay: `${(i * 377) % 5000}ms` } : undefined} />
            )
          })}
        </svg>
        <div aria-hidden="true" style={{ display: 'flex', alignItems: 'center', gap: 28, fontSize: 24, color: C.muted }}>
          <Key colour={C.accent}>at work now</Key>
          <Key colour={FREE}>free</Key>
          <span>{each}</span>
        </div>
      </section>
    </main>
  )
}

export default IntroScene
