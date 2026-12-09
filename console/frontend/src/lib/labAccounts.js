// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// Account requests (fix 102; nomad 1.42.0): what the check against the campus
// directory said of each line, which of them the PI is sending, and what
// became of each account, in words.

import { words } from './words.js'

export const STATE_LABELS = {
  asked: 'asked for',
  made: 'made',
  not_made: 'not made',
  withdrawn: 'withdrawn',
}

export const FILE_TYPES = '.csv,.tsv,.txt,.xlsx'
export const MOST_BYTES = 2_000_000

// What a line of the check is, in words; '' for one found (its name says it).
export function statusOf(row) {
  switch (row?.status) {
    case 'found': return ''
    case 'choose': return `${row.choices.length} people of that name: pick the one you mean`
    case 'too_many': return `Too many people of that name: give their ${words().username}`
    case 'not_found': return row.why ? `Not found: ${row.why}` : 'Not found in the campus directory'
    case 'need_first': return `A surname alone: add the first name, or give the ${words().username}`
    default: return row?.why ? row.why[0].toUpperCase() + row.why.slice(1) : `Not understood: a ${words().username}, an address or a name`
  }
}

// The clusters, of those picked, a person needs no request for: they have an
// account there already, or are asked for already.
export function coveredOn(person, sites) {
  const have = new Set([...(person?.has || []), ...(person?.asked || [])])
  return (sites || []).filter((s) => have.has(s))
}

// A person's hints: "has an account on hpc1", "already asked for on hpc0".
export function hintsOf(person) {
  const out = []
  if (person?.has?.length) out.push(`has an account on ${person.has.join(', ')}`)
  if (person?.asked?.length) out.push(`already asked for on ${person.asked.join(', ')}`)
  return out
}

// Who is picked to start with: everyone found who still needs an account on
// one of the clusters picked; nobody where the PI has to choose.
export function firstPicks(rows, sites) {
  const picks = {}
  ;(rows || []).forEach((r, i) => {
    const need = !sites?.length || coveredOn(r, sites).length < sites.length
    picks[i] = r.status === 'found' && need ? r.netid : null
  })
  return picks
}

// The people a request sends: each NetID once, in the order of the lines.
export function picked(rows, picks) {
  const out = []
  const seen = new Set()
  ;(rows || []).forEach((r, i) => {
    const n = picks?.[i]
    if (!n || seen.has(n)) return
    const person = r.status === 'choose' ? r.choices.find((c) => c.netid === n) : r
    if (!person) return
    seen.add(n)
    out.push({ netid: n, name: person.name })
  })
  return out
}

// How many lines need the PI: several of a name not chosen, or not found.
export function needsLook(rows, picks) {
  return (rows || []).filter((r, i) => (r.status === 'choose' && !picks?.[i])
    || !['found', 'choose'].includes(r.status)).length
}

// A request in a line: "3 people on hpc1, hpc0 · 5 accounts: 2 made, 3 asked for"
// (an account is a person on a cluster).
export function summaryOf(req) {
  const people = new Set((req?.people || []).map((p) => p.netid))
  const sites = [...new Set((req?.people || []).map((p) => p.site))].sort()
  const counts = {}
  for (const p of req?.people || []) counts[p.state] = (counts[p.state] || 0) + 1
  const n = (req?.people || []).length
  const states = ['made', 'asked', 'not_made', 'withdrawn'].filter((k) => counts[k])
    .map((k) => `${counts[k]} ${STATE_LABELS[k]}`)
  const head = `${people.size} ${people.size === 1 ? 'person' : 'people'} on ${sites.join(', ')}`
  if (n === people.size * sites.length && n === people.size) return `${head} · ${states.join(', ')}`
  return `${head} · ${n} accounts: ${states.join(', ')}`
}

// Accounts still to make, in words.
export function stillToMake(n) {
  return `${n} ${n === 1 ? 'account' : 'accounts'} still to make`
}

// A file's bytes as base64, a piece at a time (a big file in one call
// overflows the call stack).
export function toBase64(bytes) {
  const u8 = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes)
  let s = ''
  for (let i = 0; i < u8.length; i += 0x8000) s += String.fromCharCode(...u8.subarray(i, i + 0x8000))
  return btoa(s)
}

// --- request numbers and the report (fix 108; nomad 1.44.0) ---------------------------

// A request's number as shown: REQ-0012 (from nomad), else #12 (an older nomad).
export function refOf(req) {
  return req?.ref || (req?.id != null ? `#${req.id}` : '')
}

const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`

// The periods offered for the report, as days (the last included): the last
// twelve months, the year from July 1 (an academic and fiscal year), the one before.
export function periods(today = new Date()) {
  const t = new Date(today.getFullYear(), today.getMonth(), today.getDate())
  const yearAgo = new Date(t)
  yearAgo.setDate(yearAgo.getDate() - 365)
  const july = t.getMonth() >= 6 ? t.getFullYear() : t.getFullYear() - 1
  return [
    { key: 'year', label: 'Last 12 months', since: iso(yearAgo), until: iso(t) },
    { key: 'this', label: `Since July ${july}`, since: `${july}-07-01`, until: iso(t) },
    { key: 'last', label: `July ${july - 1} – June ${july}`, since: `${july - 1}-07-01`, until: `${july}-06-30` },
  ]
}

// A day typed in a date field, or null.
export function dayOf(text) {
  if (typeof text !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(text)) return null
  const d = new Date(`${text}T00:00:00`)
  return Number.isNaN(d.getTime()) || iso(d) !== text ? null : text
}

// What is wrong with a period, or null.
export function periodProblem(since, until) {
  if (!dayOf(since) || !dayOf(until)) return 'Give both days.'
  if (since > until) return 'The period starts after it ends.'
  return null
}

// The report's query: ?since=&until=&site= (no site: every cluster).
export function reportQuery({ since, until, site } = {}) {
  const q = new URLSearchParams()
  if (since) q.set('since', since)
  if (until) q.set('until', until)
  if (site) q.set('site', site)
  const s = q.toString()
  return s ? `?${s}` : ''
}

const plural = (n, one, many) => `${n} ${n === 1 ? one : (many || `${one}s`)}`

// "7 accounts for 4 people: 3 made, 1 not made, 1 withdrawn, 2 still to make"
export function figuresWords(t) {
  if (!t) return ''
  const parts = [['made', 'made'], ['not_made', 'not made'], ['withdrawn', 'withdrawn'], ['open', 'still to make']]
    .filter(([k]) => t[k]).map(([k, w]) => `${t[k]} ${w}`)
  return `${plural(t.accounts, 'account')} for ${plural(t.people, 'person', 'people')}`
    + (parts.length ? `: ${parts.join(', ')}` : '')
}

const days = (x) => `${Number.isInteger(x) ? x : x.toFixed(1)} ${x === 1 ? 'day' : 'days'}`

// "a median of 2 days; 9 in 10 within 4 days; the longest 9 days"
export function speedWords(d) {
  if (!d) return 'none made yet'
  if (d.made === 1) return `made in ${days(d.median)}`
  return `a median of ${days(d.median)}; 9 in 10 within ${days(d.p90)}; the longest ${days(d.longest)}`
}

// What is still to make now, in words.
export function openNowWords(o) {
  if (!o?.accounts) return 'Nothing still to make.'
  const oldest = o.oldest ? `; the oldest, ${o.oldest.ref}, asked ${days(o.oldest.days)} ago` : ''
  return `${stillToMake(o.accounts)} now, in ${plural(o.requests, 'request')}${oldest}.`
}

// "2026-04" as "Apr 2026".
export function monthWords(key) {
  const m = /^(\d{4})-(\d{2})$/.exec(key || '')
  if (!m) return key || ''
  const names = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
  return `${names[Number(m[2]) - 1] || m[2]} ${m[1]}`
}

// --- a person's own ask (nomad 1.76.0) ---------------------------------------------------

export const ASK_LABELS = {
  waiting: 'waiting for your PI',
  approved: 'approved by your PI',
  declined: 'not approved by your PI',
  withdrawn: 'withdrawn',
}

// Where the person stands on each cluster accounts are asked for on
// (GET /api/v1/lab/accounts/mine): have (nomad sees their account), making
// (asked for, research computing is making it), waiting (their own ask,
// waiting for their PI), none. [{ site, state, ref }]
export function standing(mine) {
  const have = new Set(mine?.have || [])
  return (mine?.sites || []).map((site) => {
    if (have.has(site)) return { site, state: 'have', ref: null }
    const req = (mine?.requests || []).find((r) => r.accounts.some((x) => x.site === site && x.state === 'asked'))
    if (req) return { site, state: 'making', ref: req.ref }
    const ask = (mine?.asks || []).find((a) => a.state === 'waiting' && (a.sites || []).includes(site))
    if (ask) return { site, state: 'waiting', ref: ask.ref }
    const made = (mine?.requests || []).find((r) => r.accounts.some((x) => x.site === site && x.state === 'made'))
    if (made) return { site, state: 'have', ref: made.ref }
    return { site, state: 'none', ref: null }
  })
}

// The clusters the person may still ask for.
export function canAskOn(mine) {
  return standing(mine).filter((x) => x.state === 'none').map((x) => x.site)
}

const sitesWords = (sites) => (sites.length < 2 ? sites.join('')
  : `${sites.slice(0, -1).join(', ')} and ${sites[sites.length - 1]}`)

// One line for Home, or null when there is nothing to say: what is waiting
// first, then what is being made, then that they have no account yet.
export function homeLine(mine) {
  if (!mine?.on) return null
  const st = standing(mine)
  const waiting = st.filter((x) => x.state === 'waiting')
  if (waiting.length) {
    return { tone: 'wait', text: `Your account request ${waiting[0].ref} is waiting for your PI.` }
  }
  const making = st.filter((x) => x.state === 'making')
  if (making.length) {
    return { tone: 'wait', text: `Research Computing is making your account on ${sitesWords(making.map((x) => x.site))} (${making[0].ref}).` }
  }
  const declined = (mine.asks || []).find((a) => a.state === 'declined')
  if (st.length && st.every((x) => x.state === 'none')) {
    if (declined) return { tone: 'no', text: `Your PI did not approve your account request ${declined.ref}.` }
    return mine.ask ? { tone: 'ask', text: "You don't have an account on a cluster yet." } : null
  }
  return null
}

// The person on a PI's list: "Bo Kim (bo)".
export function askWho(a) {
  return a?.name ? `${a.name} (${a.netid})` : (a?.netid || '')
}

// The labs whose name or PIs' names hold the text typed (all, with none typed).
export function labsMatching(labs, text) {
  const t = (text || '').trim().toLowerCase()
  if (!t) return labs || []
  return (labs || []).filter((l) => l.label.toLowerCase().includes(t)
    || (l.pis || []).some((p) => p.toLowerCase().includes(t)))
}
