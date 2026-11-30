// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// One request to a cluster's nomad-gate, as the person signed in (POST
// /api/submit/ask, then its answer): the Submit page's since fix 75, here
// since fix 92 so a job's page can ask it too (what to look at in a
// practice run's folder). No JSX here.

const POLL_MS = 1000
const GIVE_UP_MS = 14 * 60 * 1000               // the hub waits up to about 13 minutes for a cluster's answer
export const JOB = /^\d{1,12}(_\d{1,9})?$/
export const detailText = (detail, status) => (typeof detail === 'string' ? detail
  : Array.isArray(detail) ? detail.map((d) => d?.msg || JSON.stringify(d)).join('; ')
    : `the Console refused it (${status})`)

const SENDS = ['submit', 'again', 'start']                     // start: a job on a lab machine (fix 148)
const READS = ['version', 'size', 'jobs', 'job', 'ls', 'show', 'versions', 'recall', 'where', 'read', 'kits',
  'machine', 'runs', 'run']
export const CHANGED = 'changed since you looked at it'
export const LOST = ': it may have been submitted; check your jobs before sending it again'

// One request to the cluster's gate, as you: started, then asked for its
// answer. Once a send has started, losing track of it (the Console restarted,
// the network) means it may have been sent: said so, never "not sent".
export async function askGate(body, onWait) {
  const sends = SENDS.includes(body.op)
  const lost = (why) => ({ ok: false, maybe: sends, error: sends ? why + LOST : why })
  let start
  try {
    // A read isn't a change: other pages' answers stay (main.jsx).
    const headers = { 'Content-Type': 'application/json', ...(READS.includes(body.op) ? { 'X-Nomad-Reads': '1' } : {}) }
    const res = await fetch('/api/submit/ask', { method: 'POST', headers, body: JSON.stringify(body) })
    start = await res.json().catch(() => ({}))
    // A save that needs you to say it is you first (fix 78): how, and why.
    if (res.status === 428 && start.detail?.confirm) {
      return { ok: false, confirm: start.detail.confirm, error: String(start.detail.message || '') }
    }
    if (!res.ok) return { ok: false, error: detailText(start.detail, res.status) }
  } catch {
    return { ok: false, error: 'the Console could not be reached: nothing was sent' }
  }
  const t0 = Date.now()
  for (;;) {
    await new Promise((r) => setTimeout(r, POLL_MS))
    let r, d
    try {
      r = await fetch(`/api/submit/ask/${start.id}`)
      d = await r.json().catch(() => ({}))
    } catch {
      if (Date.now() - t0 > GIVE_UP_MS) return lost('the Console stopped answering')
      continue                                  // the network blinked: ask again
    }
    if (!r.ok) return lost(detailText(d.detail, r.status))
    if (d.done) return d.answer || lost('an empty answer')
    onWait?.(d.seconds)
    if (Date.now() - t0 > GIVE_UP_MS) return lost('no answer in 14 minutes')
  }
}

