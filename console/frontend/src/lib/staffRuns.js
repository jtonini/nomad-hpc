// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// Buttons that run a site's own commands (nomad 1.77.0): GET /api/admin/runs
// says which clusters have which commands; POST /request and /lab run one.

export const ACTION = { make: 'Make it', remove: 'Take out', add: 'Put in' }
export const ACTION_MANY = { make: 'Make them', remove: 'Take them out', add: 'Put them in' }
export const DOING = { make: 'make the account', remove: 'take them out of the lab\'s group', add: 'put them in the lab\'s group' }

// Whether a button runs ``kind`` on ``site``: a command there, and the Shell on.
export function canRun(runs, site, kind) {
  const s = runs?.on ? runs.sites?.[site] : null
  return Boolean(s && s.ready && (s.kinds || []).includes(kind))
}

// A command as nomad.toml writes it, with what is known here filled in; the
// lab's PI is the Console's to find.
export function filled(text, fields) {
  return (text || '').replace(/\{(netid|group|site|pi)\}/g, (m, k) => (k === 'pi' ? "(the lab's PI)" : (fields?.[k] ?? m)))
}

// How a run's answer reads: ok (closed), done (a preview, or ran but not closed), bad (an error).
export function toneOf(r) {
  if (!r) return null
  if (r.closed) return 'ok'
  if (r.rc === 0 && r.step === 'preview') return 'done'
  if (r.rc === 0) return 'warn'
  return 'bad'
}

// What is said after a run, closing words included.
export function resultWords(r, who) {
  if (!r) return ''
  const said = r.said ? r.said[0].toUpperCase() + r.said.slice(1) : ''
  if (!r.closed) return `${said}.`
  if (r.closed.state === 'made') {
    const mail = r.closed.email === 'sent' ? `${who || 'The PI'} was emailed`
      : r.closed.email === 'demo' ? 'the demo sends no email' : `the email to the PI: ${r.closed.email}`
    return `${said}. Marked made; ${mail}${r.closed.email_person === 'sent' ? ', and the person who asked too' : ''}.`
  }
  return `${said}. Marked done.`
}

// An answer that stops a batch: the password (empty, wrong, resting), or the
// Console itself; anything else is that one item's, and the next goes on.
export function stopsBatch(status) {
  return [400, 401, 403, 429, 500, 502, 503].includes(status)
}

// A batch in a line: "3 done; 1 with an error".
export function batchWords(results) {
  const done = results.filter((r) => r && !r.running && r.closed).length
  const previews = results.filter((r) => r && !r.running && !r.failed && r.step === 'preview').length
  const bad = results.filter((r) => r && !r.running && (r.failed || toneOf(r) === 'bad')).length
  const open = results.filter((r) => r && !r.running && !r.failed && r.step === 'do' && !r.closed && toneOf(r) !== 'bad').length
  const parts = []
  if (done) parts.push(`${done} done`)
  if (previews) parts.push(`${previews} previewed`)
  if (open) parts.push(`${open} ran but not closed`)
  if (bad) parts.push(`${bad} with an error`)
  return parts.length ? `${parts.join('; ')}.` : ''
}
