// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// Data unchanged for a year (fix 109; nomad 1.44.0): the list Research
// Computing works from, in words, and which rows a filter keeps.

export const TB = 1e12

// Bytes as decimal TB: "3.2 TB" ("< 0.1 TB" for a little, "–" for none known).
export function tb(n) {
  if (n == null || Number.isNaN(Number(n))) return '–'
  const v = Number(n) / TB
  if (v > 0 && v < 0.05) return '< 0.1 TB'
  return `${v.toLocaleString('en-US', { minimumFractionDigits: 1, maximumFractionDigits: 1 })} TB`
}

export function pct(share) {
  return share == null ? '–' : `${Math.round(100 * share)}%`
}

export function dayOf(iso) {
  return typeof iso === 'string' ? iso.slice(0, 10) : ''
}

// How long ago a day was, in words: "14 months ago", "3 weeks ago", "today".
export function agoWords(iso, now = new Date()) {
  if (!iso) return ''
  const d = new Date(iso.length === 10 ? `${iso}T00:00:00` : iso)
  if (Number.isNaN(d.getTime())) return ''
  const days = Math.floor((now - d) / 86400000)
  if (days < 1) return 'today'
  if (days < 14) return `${days} ${days === 1 ? 'day' : 'days'} ago`
  if (days < 60) return `${Math.round(days / 7)} weeks ago`
  if (days < 730) return `${Math.round(days / 30.4)} months ago`
  return `${Math.floor(days / 365.25)} years ago`
}

// The labs a person is in or leads: "pmorgan$ (PI)", or that they are in none now.
export function labsWords(labs) {
  if (!labs?.length) return 'in no lab group now'
  return labs.map((l) => (l.pi ? `${l.name || l.lab} (PI)` : `${l.name || l.lab}, PI ${l.pis.join(', ')}`)).join('; ')
}

// A row's key, as the cases name the data.
export const keyOf = (r) => `${r.person}|${r.server}|${r.path}`

// Which rows a filter keeps: every row, those with no case yet, those with an
// open case, one server's; and a search through person, place, labs and case.
// Fix 138: those to write to again (``again``: the list's, by person).
export function filtered(rows, { show = 'all', server = '', text = '', again = {} } = {}) {
  const q = text.trim().toLowerCase()
  return (rows || []).filter((r) => {
    if (server && r.server !== server) return false
    if (show === 'again' && !(again || {})[r.person]) return false
    if (show === 'none' && r.case) return false
    if (show === 'open' && !r.case?.open) return false
    if (show === 'closed' && (!r.case || r.case.open)) return false
    if (!q) return true
    const hay = [r.person, `${r.server}:${r.path}`, r.case?.ref, ...(r.labs || []).flatMap((l) => [l.lab, l.name, ...l.pis])]
    return hay.some((x) => typeof x === 'string' && x.toLowerCase().includes(q))
  })
}

// What a filter's rows add up to: "5 people, 21.4 TB".
export function totalWords(rows) {
  const people = new Set((rows || []).map((r) => r.person)).size
  const bytes = (rows || []).reduce((n, r) => n + (r.unchanged_bytes || 0), 0)
  return `${people} ${people === 1 ? 'person' : 'people'}, ${tb(bytes)}`
}

// A case in a line: "REQ-0013 · contacted · 2026-11-02".
export function caseWords(c) {
  if (!c) return ''
  return [c.ref, c.said, dayOf(c.updated_at || c.opened_at)].filter(Boolean).join(' · ')
    + (c.reason ? `: ${c.reason}` : '')
}

// The states a case can move to from where it is, in order.
export function nextStates(states, current) {
  return (states || []).filter((s) => s !== current)
}

// A path nearly full, as the list says it first.
export function fullWords(p) {
  return `${p.server}:${p.path} is ${pct(p.full_share)} full; ${tb(p.listed_bytes)} of it hasn't changed in a year.`
}
