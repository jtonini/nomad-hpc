// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// My lab > Storage, "What could be cleaned up" (nomad 1.78.0): the lab's data
// on shared storage that hasn't changed in a year, whether NØMAÐ knows of a
// backup of it, and the room on the lab's own storage, in words.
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

// The few sentences at the top: { lead, left, backup, room, none }.
export function summary(d, binary = false) {
  if (!d || d.error) return null
  const age = ageWords(d.days)
  const shared = sharedPlaces(d)
  const out = {}
  if (!shared.length) {
    const any = (d.places || []).some((p) => !p.own)
    out.none = any
      ? `Nothing of your lab's on shared storage is unchanged ${age}.`
      : "NØMAÐ's storage scans find none of your lab's data on shared storage."
  } else {
    const total = shared.reduce((n, p) => n + p.unchanged_bytes, 0)
    const where = shared.map((p) => `${fmtSize(p.unchanged_bytes, binary)} on ${placeName(p)}`)
    out.lead = `${fmtSize(total, binary)} of your lab's data on shared storage hasn't changed ${age}`
      + (shared.length === 1 ? `, on ${placeName(shared[0])}.` : `: ${where.join(', ')}.`)
    const holders = new Set(), gone = new Set()
    for (const r of d.rows || []) {
      if (r.own || !(r.unchanged_bytes > 0)) continue
      holders.add(r.person)
      if (r.left || r.former) gone.add(r.person)
    }
    if (gone.size) {
      out.left = gone.size === holders.size
        ? `${gone.size === 1 ? 'The person holding it has' : `All ${gone.size} people holding it have`} left the lab.`
        : `${gone.size} of the ${holders.size} people holding it ${gone.size === 1 ? 'has' : 'have'} left the lab.`
    }
    out.backup = (d.backups?.known || 0) === 0 ? 'NØMAÐ knows of no backup of it.' : null
    if (d.own_available_bytes != null) {
      const servers = [...new Set((d.own || []).map((o) => o.server))]
      out.room = `Your lab's own storage (${servers.join(', ')}) has ${fmtSize(d.own_available_bytes, binary)} free`
        + (d.fits === true ? ': room for all of it.' : d.fits === false ? ': not room for all of it.' : '.')
    }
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
