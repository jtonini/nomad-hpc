// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// A person's storage lines, calm (nomad 1.82.0): when the figures are from is
// said once under the table, and on a line only where it differs; a line with
// nothing on it is named once at the end; copies are apart; each line has a
// bar for its size and how much of it hasn't changed in a long while.
import { fmtSize } from './storage.js'
import { coversWords, didWords } from './backups.js'

const DAY = 86400000

function at(t) {
  if (!t) return null
  // A day alone ("2027-01-05") is that day here, not midnight in UTC (1.83.0:
  // west of Greenwich it read as the day before).
  const s = String(t).replace(' ', 'T')
  const d = new Date(/^\d{4}-\d{2}-\d{2}$/.test(s) ? `${s}T00:00` : s)
  return Number.isNaN(d.getTime()) ? null : d
}

const midnight = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime()

// "today", "yesterday", "Dec 13", or "Oct 22, 2025" in another year.
export function shortDay(t, now = new Date()) {
  const d = at(t)
  if (!d) return '—'
  const days = Math.round((midnight(now) - midnight(d)) / DAY)
  if (days === 0) return 'today'
  if (days === 1) return 'yesterday'
  return d.toLocaleDateString(undefined, d.getFullYear() === now.getFullYear()
    ? { month: 'short', day: 'numeric' } : { month: 'short', day: 'numeric', year: 'numeric' })
}

// A date without "today" or "yesterday": "Dec 14", or with its year when not this one.
export function plainDay(t, now = new Date()) {
  const d = at(t)
  if (!d) return '—'
  return d.toLocaleDateString(undefined, d.getFullYear() === now.getFullYear()
    ? { month: 'short', day: 'numeric' } : { month: 'short', day: 'numeric', year: 'numeric' })
}

// "today 12:04 AM", "yesterday 11:41 PM", "Dec 13, 11:41 PM".
export function shortWhen(t, now = new Date()) {
  const d = at(t)
  if (!d) return '—'
  const clock = d.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })
  const day = shortDay(t, now)
  return day === 'today' || day === 'yesterday' ? `${day} ${clock}` : `${day}, ${clock}`
}

// A backup of a person's, in parts for one row: what it copies, when it last
// ran and what it did. Anything but a good run keeps its full sentence.
export function backupRow(b, binary = false, now = new Date()) {
  return {
    system: b.system,
    lead: b.in_folders ? 'your folders in' : '',
    covers: (b.covers || []).filter(Boolean),
    what: b.in_folders ? `your folders in ${coversWords(b.covers)}` : coversWords(b.covers),
    last: shortWhen(b.finished_at, now),
    did: didWords(b, binary),
  }
}

const minute = (t) => (t ? String(t).slice(0, 16) : '')
const dayOf = (t) => (t ? String(t).slice(0, 10) : '')

function mostOf(values) {
  const n = new Map()
  for (const v of values) if (v) n.set(v, (n.get(v) || 0) + 1)
  let best = null
  for (const [v, k] of n) if (best == null || k > n.get(best)) best = v
  return best
}

// The size a line shows: the filesystem's count, else the scans'.
export const lineSize = (p) => (p.used_bytes ?? p.scan?.bytes ?? 0)

// Of what the scans found in the person's folders there, the share unchanged
// for the longer age (a year): 0 to 1, or null with no scan.
export function oldShare(p) {
  const s = p.scan
  if (!s || !(s.bytes > 0)) return null
  return Math.max(0, Math.min(1, (s.older2_bytes || 0) / s.bytes))
}

// The lines, sorted out: { lines, copies, empty, asOf, comparedWith, scans: [from, to], quotas, age }.
// Each line gets `first` (the first of its server's), `share` (of the largest
// line's size), `old` (oldShare) and `note` (what differs from the rest).
export function sortLines(paths, days = 30, now = new Date()) {
  const all = paths || []
  const timed = all.filter((p) => !p.by_scan)
  const asOf = mostOf(timed.map((p) => minute(p.as_of)))
  const cmpDay = mostOf(timed.map((p) => dayOf(p.compared_with)))
  const comparedWith = timed.find((p) => dayOf(p.compared_with) === cmpDay)?.compared_with || null
  const scanned = all.flatMap((p) => [p.scan?.scanned_at, p.scan?.scanned_to]).filter(Boolean).sort()
  const latestScan = scanned.length ? at(scanned[scanned.length - 1]) : null
  const quotas = all.some((p) => p.hard_bytes || p.soft_bytes || (p.quotas || []).length)
  const age = all.find((p) => p.scan?.ages?.length)?.scan.ages[1] || 365

  const isEmpty = (p) => !p.copy_of && !lineSize(p) && !(p.hard_bytes || p.soft_bytes || (p.quotas || []).length)
  const empty = all.filter(isEmpty)
  const kept = all.filter((p) => !isEmpty(p))
  const largest = Math.max(0, ...kept.map(lineSize))

  const note = (p) => {
    const parts = []
    if (p.copy_of) parts.push(`copy of ${p.copy_of}${p.copy_of_path ? `:${p.copy_of_path}` : ''}`)
    if (p.by_scan) parts.push('from the folder scans')
    else {
      if (p.as_of && minute(p.as_of) !== asOf) parts.push(`read ${shortWhen(p.as_of, now)}`)
      if (!p.compared_with) parts.push(`no reading ${days} days back yet`)
      else if (dayOf(p.compared_with) !== cmpDay) parts.push(`change since ${plainDay(p.compared_with, now)}`)
    }
    const s = at(p.scan?.scanned_at)
    if (s && latestScan && latestScan - s > 7 * DAY) parts.push(`folders last scanned ${shortDay(p.scan.scanned_at, now)}`)
    if (p.same_as) parts.push(`the same counts as ${p.same_as}: counted once`)
    return parts.join(' · ')
  }
  const dress = (rows) => rows.map((p, i) => ({
    ...p,
    first: i === 0 || rows[i - 1].server !== p.server,
    share: largest > 0 ? lineSize(p) / largest : 0,
    old: oldShare(p),
    note: note(p),
  }))
  return {
    lines: dress(kept.filter((p) => !p.copy_of)),
    copies: dress(kept.filter((p) => p.copy_of)),
    empty,
    asOf: timed.find((p) => minute(p.as_of) === asOf)?.as_of || null,
    comparedWith,
    scans: scanned.length ? [scanned[0], scanned[scanned.length - 1]] : null,
    quotas,
    age,
  }
}

// "a year", or "365 days" said as people say it; and the legend's two parts.
export const ageWords = (days) => (days === 365 ? 'a year' : `${days} days`)
export const recentWords = (days) => (days === 365 ? 'changed in the last year' : `changed in the last ${days} days`)
export const oldWords = (days) => `not changed in ${ageWords(days)}`

// Under the table, once: when the figures are from.
export function whenWords(sorted, days, now = new Date()) {
  const parts = []
  if (sorted.asOf) {
    parts.push(`Read ${shortWhen(sorted.asOf, now)}`
      + (sorted.comparedWith ? `; the ${days}-day change is since ${plainDay(sorted.comparedWith, now)}` : `; no reading ${days} days back yet`))
  }
  if (sorted.scans) {
    const [a, b] = sorted.scans.map((t) => plainDay(t, now))
    parts.push(a === b ? `Folders scanned ${a}` : `Folders scanned ${a} to ${b}`)
  }
  return parts.length ? `${parts.join('. ')}.` : ''
}

// A line's bar, said: "19.8 TB; 95% of it unchanged in a year".
export function barWords(p, binary, age = 365) {
  const size = fmtSize(lineSize(p), binary)
  if (p.old == null) return `${size}; no folder scan yet, so its age isn't known`
  return `${size}; ${Math.round(100 * p.old)}% of what's in your folders there unchanged in ${ageWords(age)}`
}

// The other ruler, short: "30.5 TiB as du -h counts" or "33.5 TB as disks are sold".
export function otherRulerShort(bytes, binary) {
  if (bytes == null || !(bytes >= 1000)) return null
  return binary ? `${fmtSize(bytes, false)} as disks are sold` : `${fmtSize(bytes, true)} as du -h counts`
}
