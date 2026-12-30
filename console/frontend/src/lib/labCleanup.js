// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// My lab > Storage (nomad 1.78.0; 1.94.0: "Data in shared places" and "Your
// lab's storage"): the lab's data in shared places (the clusters, shared
// homes) that hasn't changed in a year, whether NØMAÐ knows of a copy of it,
// and the lab's own storage devices (never offered for cleaning), in words.
import { fmtSize } from './storage.js'

export const placeName = (p) => `${p.server}:${p.path}`

// "in a year", or the scans' own age when it isn't a year.
export function ageWords(days) {
  if (days == null) return 'in a year'
  if (days === 365) return 'in a year'
  if (days % 365 === 0) return `in ${days / 365} years`
  return `in ${days} days`
}

// Shared places with something unchanged, largest first.
export function sharedPlaces(d) {
  return (d?.places || []).filter((p) => !p.own && (p.unchanged_bytes || 0) > 0)
    .sort((a, b) => b.unchanged_bytes - a.unchanged_bytes)
}

// Whether NØMAÐ knows of a copy of a line's folders: a backup system copies
// them, or the same files are somewhere else.
export const hasCopy = (r) => Boolean(r?.backup) || (r?.also_in || []).length > 0

// The sentences at the top (1.94.0, shorter): { lead, copy, left, none }. The
// places themselves are the table's: no list of them in a sentence.
export function summary(d, binary = false) {
  if (!d || d.error) return null
  const age = ageWords(d.days)
  const shared = sharedPlaces(d)
  const out = {}
  if (!shared.length) {
    const any = (d.places || []).some((p) => !p.own)
    out.none = any
      ? `Nothing of your lab's in shared places is unchanged ${age}.`
      : "NØMAÐ's storage scans find none of your lab's data in shared places."
    return out
  }
  const total = shared.reduce((n, p) => n + p.unchanged_bytes, 0)
  out.lead = `${fmtSize(total, binary)} of your lab's data in shared places hasn't changed ${age}.`
  const holders = new Set(), gone = new Set()
  let copied = 0
  for (const r of d.rows || []) {
    if (r.own || !(r.unchanged_bytes > 0)) continue
    holders.add(r.person)
    if (r.left || r.former) gone.add(r.person)
    if (hasCopy(r)) copied += r.unchanged_bytes
  }
  out.copy = copied <= 0 ? 'NØMAÐ knows of no copy of it.'
    : copied >= total ? 'NØMAÐ knows of a copy of all of it.'
    : `NØMAÐ knows of a copy of ${fmtSize(copied, binary)} of it.`
  if (gone.size) {
    out.left = gone.size === holders.size
      ? `${gone.size === 1 ? 'The person holding it has' : `All ${gone.size} people holding it have`} left the lab.`
      : `${gone.size} of the ${holders.size} people holding it ${gone.size === 1 ? 'has' : 'have'} left the lab.`
  }
  return out
}

// The shared places for the table, largest unchanged first, each with its
// lines and how much of it has a copy: { key, server, path, bytes,
// unchanged_bytes, people, rows, copied, copy: 'all'|'some'|'none' }.
export function placeTable(d) {
  const out = []
  for (const p of d?.places || []) {
    if (p.own || !(p.bytes > 0)) continue
    const rows = (d.rows || []).filter((r) => !r.own && r.server === p.server && r.path === p.path)
    const copied = rows.reduce((n, r) => n + (hasCopy(r) ? (r.bytes || 0) : 0), 0)
    out.push({ key: placeName(p), server: p.server, path: p.path, bytes: p.bytes, unchanged_bytes: p.unchanged_bytes || 0,
               people: p.people ?? rows.length, rows, copied,
               copy: copied <= 0 ? 'none' : copied >= p.bytes ? 'all' : 'some' })
  }
  return out.sort((a, b) => b.unchanged_bytes - a.unchanged_bytes || b.bytes - a.bytes || a.key.localeCompare(b.key))
}

// One of the lab's storage devices, in words: { room, held, copies: [..] }.
export function deviceWords(dev, binary = false, fmtDay = (t) => t) {
  const out = { copies: [] }
  if (dev?.available_bytes != null) {
    out.room = dev.total_bytes ? `${fmtSize(dev.available_bytes, binary)} free of ${fmtSize(dev.total_bytes, binary)}`
      : `${fmtSize(dev.available_bytes, binary)} free`
  }
  if (dev?.lab_bytes > 0) {
    out.held = `Your lab's people hold ${fmtSize(dev.lab_bytes, binary)} here` + (dev.people ? ` (${dev.people} ${dev.people === 1 ? 'person' : 'people'}).` : '.')
  }
  for (const c of dev?.copies || []) {
    const from = c.from ? ` from ${c.from}` : ''
    const last = !c.at ? 'no night read yet' : c.ok === false ? `last night had a problem (${fmtDay(c.at)})` : `last copied ${fmtDay(c.at)}`
    out.copies.push(`${c.name}: copies${from} every night; ${last}${c.late ? ', late' : ''}.`)
  }
  return out
}

// What the lab check said of someone, short, for a badge: "has left the lab".
export function leftWords(r) {
  if (!r?.lab_check) return r?.former ? 'not in the lab now' : null
  const a = r.lab_check.answer
  if (a === 'left') return 'has left the lab'
  if (a === 'here' || a === 'mine') return r.former ? 'in the lab, not in its group' : null
  return null
}
