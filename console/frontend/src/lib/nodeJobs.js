// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// A job in a node's panel (Nodes, Diagnostics → Nodes), opened below its row
// (nomad 1.87.3): one's own (or a PI's lab's, or anyone's for staff) shows
// its whole details, as My jobs does; someone else's running job, what
// Slurm's queue shows anyone on the cluster (when it was sent and started,
// until when it may run, what it asked for), nothing of what it uses; an
// ended job of someone else's doesn't open (nothing of it is theirs to show).
// No JSX here: node --test reads it as it is.
import { asked, parse, span } from './jobs.js'

// What opens below a row: 'full' (its details), 'queue' (as squeue shows it), or null.
export function opensAs(j, { ended = false } = {}) {
  if (!j) return null
  if (!j.other) return j.job_id ? 'full' : null
  return ended ? null : 'queue'
}

// A row's key in the panel: the same job keeps it while the panel refreshes.
export const rowKey = (j, i, ended = false) =>
  `${ended ? 'end' : 'run'}:${j.site ?? ''}:${j.job_id ?? `#${i}`}:${j.submit_time ?? ''}`

const at = (d) => (d ? d.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : null)

// Someone else's running job, as lines of [label, words]: what the queue shows of it.
export function queueFacts(j, now = new Date()) {
  const out = []
  const sent = parse(j.submit_time)
  const started = parse(j.start_time)
  if (j.partition) out.push(['Partition', String(j.partition)])
  if (sent) out.push(['Sent', at(sent)])
  if (started) {
    const waited = sent && started >= sent ? span((started - sent) / 60000) : null
    out.push(['Started', at(started) + (waited ? ` (after ${waited} in the queue)` : '')])
    out.push(['Running for', span((now - started) / 60000)])
  }
  if (j.req_time_seconds) {
    const limit = span(j.req_time_seconds / 60)
    const until = started ? new Date(started.getTime() + j.req_time_seconds * 1000) : null
    out.push(['Time asked for', limit + (until ? `: it ends by ${at(until)} at the latest` : '')])
  }
  const what = asked(j)
  if (what) out.push(['Asked for', what + (j.nodes > 1 ? `, on ${j.nodes} nodes` : '')])
  return out
}

export const QUEUE_NOTE =
  "As Slurm's queue shows it to anyone on the cluster. What it uses, and how it went, are only its owner's to see."
