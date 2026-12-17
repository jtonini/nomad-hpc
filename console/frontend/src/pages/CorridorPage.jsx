// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
//
// Admin > Corridor display (fix 99): the hallway screen's preview, how it is
// set up in nomad.toml ([console.display], read as the Console reads it),
// and how to put it on the screen. The settings are changed in nomad.toml;
// display_settings.py turns it on and makes its key.
import { here } from '@/lib/base'
import { useEffect, useRef, useState } from 'react'
import { Loader2, ExternalLink, AlertTriangle, CheckCircle2, CircleOff } from 'lucide-react'
import { useApi } from '@/hooks/useApi'
import { DisplayScreen } from '@/components/display/DisplayScreen'
import { SCENE_NAMES, hostOf } from '@/lib/display'

function Scaled({ children }) {
  const box = useRef(null)
  const [scale, setScale] = useState(0.5)
  useEffect(() => {
    const el = box.current
    if (!el) return undefined
    const fit = () => setScale(el.clientWidth / 1920)
    fit()
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(fit) : null
    ro?.observe(el)
    return () => ro?.disconnect()
  }, [])
  return (
    <div ref={box} className="relative w-full overflow-hidden rounded-lg border border-border"
         style={{ height: 1080 * scale }}>
      <div style={{ width: 1920, height: 1080, transform: `scale(${scale})`, transformOrigin: 'top left' }}>
        {children}
      </div>
    </div>
  )
}

function Row({ label, children }) {
  return (
    <div className="grid grid-cols-[minmax(0,12rem)_minmax(0,1fr)] gap-3 border-b border-border py-2 last:border-0">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="min-w-0 break-words">{children}</dd>
    </div>
  )
}

export function CorridorPage() {
  const { data, loading, error } = useApi('/display', { refreshInterval: 60_000 })
  if (loading && !data) {
    return <div className="flex items-center gap-2 py-8 text-sm text-muted-foreground"><Loader2 className="h-4 w-4 animate-spin" />Loading…</div>
  }
  if (!data) return <p className="text-sm text-red-400" role="alert">{error || 'The display could not be read.'}</p>
  const a = data.admin || {}
  const s = data.settings || {}
  const host = hostOf(s.link || window.location.origin)
  const on = a.enabled && a.key_set
  const better = data.better || {}
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold">Corridor display</h1>
        <p className="mt-1 max-w-3xl text-sm text-muted-foreground">
          A screen for the hallway: what a research computing cluster is, for someone who has never used one; the clusters
          now, this week, how jobs have changed since nomad started showing people their own, and how to start. It shows only what anyone signed in already sees on Overview and Nodes: never a
          person, a job, a lab or a course, and no figure that rests on three people or fewer.
        </p>
      </div>

      <section aria-labelledby="corridor-state" className="rounded-lg border border-border bg-card p-4">
        <h2 id="corridor-state" className="sr-only">The screen</h2>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2 text-sm">
            {on ? <CheckCircle2 className="h-4 w-4 text-emerald-400" aria-hidden="true" />
              : <CircleOff className="h-4 w-4 text-muted-foreground" aria-hidden="true" />}
            <span>
              {on ? 'On: a screen with the key can show it.'
                : a.enabled ? 'On in nomad.toml, but with no key: only administrators can open it.'
                  : 'Off: only administrators can open it, to preview it.'}
            </span>
          </div>
          <a href={here('/display')} target="_blank" rel="noopener"
             className="inline-flex items-center gap-1.5 rounded-md border border-border px-3 py-1.5 text-sm hover:bg-accent">
            Open full screen <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
          </a>
        </div>
        {a.notes?.length > 0 && (
          <div className="mt-3 rounded-md border border-amber-500/40 bg-amber-500/10 p-3 text-sm">
            <div className="flex items-center gap-1.5 font-medium text-amber-300">
              <AlertTriangle className="h-4 w-4" aria-hidden="true" />In [console.display]
            </div>
            <ul className="mt-1 list-disc space-y-0.5 pl-5">
              {a.notes.map((n) => <li key={n}>{n}</li>)}
            </ul>
          </div>
        )}
      </section>

      <section aria-labelledby="corridor-preview" className="space-y-2">
        <h2 id="corridor-preview" className="text-sm font-medium">Preview</h2>
        <p className="text-xs text-muted-foreground">
          The page the screen shows, as it is now. It moves on every {s.seconds} seconds; Pause, or touch it, to stop it.
          {!better.ready && ' Getting better is here to say why the screen leaves it out for now.'}
        </p>
        <Scaled><DisplayScreen data={data} preview /></Scaled>
      </section>

      <section aria-labelledby="corridor-settings" className="rounded-lg border border-border bg-card p-4">
        <h2 id="corridor-settings" className="text-sm font-medium">As nomad.toml has it</h2>
        <dl className="mt-2 text-sm">
          <Row label="Scenes">{(s.scenes || []).map((x) => SCENE_NAMES[x] || x).join(', ')}{' '}
            <span className="text-muted-foreground">(Who computes here waits for a decision on department shares)</span></Row>
          <Row label="Each scene">{s.seconds} seconds</Row>
          <Row label="Touch">{s.touch ? `touching a cluster opens it; back to the tour after ${s.idle_reset_seconds} seconds untouched` : 'off: the screen only shows'}</Row>
          <Row label="Reads again">every {s.pulse_seconds} seconds</Row>
          <Row label="Motion">{s.reduced_motion ? 'reduced: no fading or pulsing' : "as the screen's own setting says (reduced motion is honoured)"}</Row>
          <Row label="Clusters">
            {(data.now?.sites || []).map((x) => x.name).join(', ') || 'none'}{' '}
            <span className="text-muted-foreground">
              {a.sites?.length ? '(sites in nomad.toml)' : "(each site whose Slurm nodes nomad read this week; sites = [...] chooses)"}
            </span>
          </Row>
          <Row label="Partitions named">
            {Object.keys(a.partitions || {}).length
              ? Object.entries(a.partitions).map(([k, v]) => `${k}: ${v.join(', ') || 'none'}`).join('; ')
              : "those more than three people used this week; condos' are counted together as lab nodes"}
          </Row>
          <Row label="Address shown">{host} {!s.link && <span className="text-muted-foreground">(this page's own; link = "..." sets another)</span>}</Row>
          <Row label="Contact">{s.contact || <span className="text-muted-foreground">none ([support] email, or contact = "...")</span>}</Row>
        </dl>
      </section>

      <section aria-labelledby="corridor-setup" className="rounded-lg border border-border bg-card p-4 text-sm">
        <h2 id="corridor-setup" className="font-medium">Putting it on the screen</h2>
        <ol className="mt-2 list-decimal space-y-1.5 pl-5">
          <li>On the hub, as root, <code className="font-mono text-xs">display_settings.py on --apply</code> turns it on and makes its key,
            kept in the nomad account's <code className="font-mono text-xs">~/.config/nomad/display_key</code>, not in nomad.toml.</li>
          <li>On the screen's computer, open <code className="font-mono text-xs">https://{host}/display#key=</code> followed by the key, full
            screen (a browser's kiosk mode). The key goes after #, so no server is sent it or logs it; the page takes it out of the
            address once read.</li>
          <li>Mount the screen with its bottom edge low enough that the controls along it are within reach from a wheelchair (no
            higher than 48 inches), and so it doesn't stick out more than 4 inches into the corridor between 27 and 80 inches
            up, or set it in an alcove.</li>
          <li>To change the key, run <code className="font-mono text-xs">display_settings.py key --apply</code> and open the address
            on the screen again; to turn it off, <code className="font-mono text-xs">display_settings.py off --apply</code>.</li>
        </ol>
      </section>
    </div>
  )
}

export default CorridorPage
