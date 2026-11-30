// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// Alerts > Now, what nomad sent (fix 130, nomad 1.49.0): how each condition
// nomad emailed about, or held, is said on its row.

const SOURCES = {
  clock: 'CPU clock', node_state: 'Node', power: 'Power', temps: 'CPU temperature', disk: 'Disk',
  nfs: 'NFS', policy_watch: 'Policy watch', sync: 'Sync', collection: 'Collection', gpu: 'GPU',
  node_disks: 'Node disk', smart: 'Disk health',
}
export const sourceWords = (s) => SOURCES[s] || (s ? String(s).replace(/_/g, ' ') : 'Alert')

function hm(iso) {
  const t = new Date(String(iso || '').replace(' ', 'T'))
  if (Number.isNaN(t.getTime())) return ''
  return t.toLocaleString('en-GB', { weekday: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })
    .replace(',', '')
}

export function lastedWords(min) {
  if (min == null) return ''
  if (min < 1) return 'one reading'
  if (min < 90) return `${min} min`
  if (min < 48 * 60) return `${Math.round(min / 6) / 10} h`.replace('.0 h', ' h')
  return `${Math.round(min / 1440)} days`
}

// "Still seen Mon 16 10:40, since Fri 30 10:46" / "Over: Sat 14 06:40, after 30 min"
export function stateWords(r) {
  if (!r.last_seen) return r.last_mail ? `Last emailed ${hm(r.last_mail)}` : ''
  if (r.now) return `Still seen ${hm(r.last_seen)}` + (r.first_seen ? `, since ${hm(r.first_seen)}` : '')
  return `Over: ${hm(r.last_seen)}` + (r.minutes != null ? `, after ${lastedWords(r.minutes)}` : '')
}

// "Emailed once; 2 other times it passed within its 60-minute wait"
// "Not emailed: it passed within its 60-minute wait, 3 times"
export function mailWords(r) {
  const wait = `its ${r.wait_minutes ? `${Math.round(r.wait_minutes)}-minute ` : ''}wait`
  const times = (n) => (n === 1 ? 'once' : `${n} times`)
  if (!r.mails) {
    return r.passed ? `Not emailed: it passed within ${wait}, ${times(r.passed)}`
      : (r.now ? `Not emailed yet: within ${wait}` : 'Not emailed')
  }
  return `Emailed ${times(r.mails)}`
    + (r.passed ? `; ${r.passed === 1 ? 'one other time' : `${r.passed} other times`} it passed within ${wait}` : '')
}

// The Console's page for it: a node's timeline, Policy watch.
export function linkFor(r) {
  if (['clock', 'node_state', 'power', 'temps'].includes(r.source) && r.site && r.host) {
    return { to: `/nodes/timeline?site=${encodeURIComponent(r.site)}&node=${encodeURIComponent(r.host)}`,
      words: `${r.host}'s timeline` }
  }
  if (r.source === 'policy_watch') return { to: '/watch', words: 'Policy watch' }
  return null
}
