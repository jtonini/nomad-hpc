// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// Acting on an interactive server's sessions from the Console (fix 104, nomad
// 1.43 on the server's site): what the Interactive servers page needs besides
// the requests. Pure, so it can be tested.

export const ACTIONS = ['interactive.sessions', 'interactive.stop', 'interactive.clear', 'interactive.restart']

// Whether this Console can act on ``site``'s sessions, from GET /api/actions:
// { ok, why, timeouts: {action: seconds} }.
export function readiness(answer, site) {
  if (!answer) return { ok: false, why: null }
  if (!answer.available) return { ok: false, why: answer.reason || "This Console's nomad has no actions." }
  const have = new Map((answer.catalog || []).map((a) => [a.name, a]))
  if (!ACTIONS.every((n) => have.has(n))) {
    return { ok: false, why: `This Console's nomad (${answer.nomad_version || 'unknown'}) can't act on sessions: `
      + 'that comes with nomad 1.43.0.' }
  }
  if (!site) return { ok: false, why: null }
  if (!(answer.targets?.sites || []).includes(site)) {
    return { ok: false, why: `${site} isn't one of the hub's sites with an agent, so the Console can't act there.` }
  }
  return { ok: true, why: null, timeouts: Object.fromEntries(ACTIONS.map((n) => [n, have.get(n).timeout || 120])) }
}

// How long to wait for an action's answer: its own time limit and a margin.
export const waitFor = (ready, action) => ((ready?.timeouts?.[action] || 120) + 30) * 1000

// The server's answer: the JSON nomad printed, or { error } in words.
export function answerOf(run) {
  if (!run) return { error: 'No answer.' }
  const text = String(run.output || '').trim()
  if (text.startsWith('{')) {
    try {
      const a = JSON.parse(text)
      if (a && typeof a === 'object') return a
    } catch { /* not JSON: said below */ }
  }
  if (run.error) {
    return { error: /no action called 'interactive\./.test(run.error)
      ? `${run.site || 'The server'} has a nomad older than 1.43: upgrade it there first.`
      : run.error }
  }
  if (run.timed_out) return { error: 'The server did not answer in time.' }
  const err = String(run.errors || '').trim().split('\n').filter(Boolean).pop()
  return { error: err || text || `The server answered nothing (exit ${run.exit_code ?? '?'}).` }
}

// A session, either way it comes: collected (session_type, start_time) or live (kind, started).
export const kindOf = (s) => s.kind || s.session_type
export const startOf = (s) => s.started || s.start_time
export const keyOf = (s) => `${s.pid}:${startOf(s)}`

// What stopping it is called: Workbench suspends RStudio; Jupyter is stopped.
export const verbOf = (s) => (kindOf(s) === 'RStudio' ? 'Suspend' : 'Stop')

// The live look's sessions, by session.
export function liveIndex(look) {
  return new Map((look?.sessions || []).map((s) => [keyOf(s), s]))
}

// "idle 28 h", "idle 3 days", "busy within the hour", "idle: not known yet";
// ``atLeast``: running when nomad began watching it, and not busy since
// ("idle 5 h or more", "watched under an hour").
export function idleWords(h, atLeast = false) {
  if (h == null) return 'idle: not known yet'
  if (h < 1) return atLeast ? 'watched under an hour' : 'busy within the hour'
  const w = h < 48 ? `idle ${Math.round(h)} h` : `idle ${Math.round(h / 24)} days`
  return atLeast ? `${w} or more` : w
}

// What the live look says of a collected session: still there, and how idle.
export function liveWords(s, index) {
  if (!index) return null
  const live = index.get(keyOf(s))
  return live ? idleWords(live.idle_hours, live.idle_at_least) : 'ended since'
}

// A service's line: "running since Thu 2026-11-12 06:00:00 EST".
export function serviceWords(v) {
  if (!v) return 'not looked at'
  if (!v.found) return `no ${v.unit} here`
  const state = v.state === 'active' ? 'running' : v.state || 'unknown'
  return v.since && v.state === 'active' ? `${state} since ${v.since}` : state
}

// The parameters of each request: the same for its look and its apply.
export function stopParams(s) {
  return { person: s.user, pid: s.pid, started: startOf(s) }
}

export function clearParams(hours, kind = 'all') {
  return { hours: Number(hours), kind }
}

export function hoursProblem(text) {
  const n = Number(text)
  if (!String(text).trim() || !Number.isInteger(n)) return 'A whole number of hours.'
  if (n < 1 || n > 1440) return 'Between 1 and 1440 hours.'
  return null
}

// Restarting JupyterHub when it stops every server: the number typed must be
// the number the look found.
export function needsCount(a) {
  return Boolean(a && a.service === 'jupyter' && a.stops_servers !== false && (a.asks || 0) > 0)
}

export function countProblem(typed, asks) {
  if (!String(typed).trim()) return `Type ${asks} to say so.`
  return Number(typed) === asks ? null : `That isn't ${asks}.`
}

// Which collected sessions an issue on the page is about.
export function issueSessions(issue, data) {
  const all = data?.sessions || []
  const alerts = data?.alerts || {}
  if (issue === 'stale') return alerts.stale_sessions || []
  if (issue === 'memory') return alerts.memory_hogs || []
  if (issue === 'idle') {
    const people = new Set((alerts.idle_session_hogs || []).map((u) => u.user))
    return all.filter((s) => people.has(s.user) && s.is_idle)
  }
  return all
}

// The issue's look, sorted for acting on: idle longest (live) or largest first.
export function sortedForAction(sessions, index, issue) {
  const idle = (s) => index?.get(keyOf(s))?.idle_hours ?? -1
  return [...sessions].sort((a, b) => (issue === 'memory'
    ? (b.mem_mb || 0) - (a.mem_mb || 0)
    : idle(b) - idle(a) || (b.age_hours || 0) - (a.age_hours || 0)))
}

// "4 RStudio sessions and 2 Jupyter servers"
export function staleWords(list) {
  const r = list.filter((s) => kindOf(s) === 'RStudio').length
  const j = list.length - r
  const parts = []
  if (r) parts.push(`${r} RStudio session${r === 1 ? '' : 's'}`)
  if (j) parts.push(`${j} Jupyter server${j === 1 ? '' : 's'}`)
  return parts.join(' and ') || 'no sessions'
}

// nomad's words as a sentence: "the hub restarts" -> "The hub restarts."
export function sentence(text) {
  const s = String(text || '').trim()
  if (!s) return ''
  return s.charAt(0).toUpperCase() + s.slice(1) + (/[.!?]$/.test(s) ? '' : '.')
}
