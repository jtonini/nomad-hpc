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
  // Repeated files (1.96.0): extra copies of the same files, where NØMAÐ has counted them
  const repeats = (d.rows || []).filter((r) => !r.own).reduce((n, r) => n + (r.repeats?.extra_bytes || 0), 0)
  if (repeats > 0) out.repeats = `${fmtSize(repeats, binary)} of it is extra copies of the same files.`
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
    // Files inside copies of another server (a backup of the shared home)
    // are the same people's files held twice: said apart (1.97.0).
    const inCopies = (dev.in_copies || []).filter((c) => c.bytes > 0)
    const who = dev.people ? ` (${dev.people} ${dev.people === 1 ? 'person' : 'people'})` : ''
    if (!inCopies.length) {
      out.held = `Your lab's people hold ${fmtSize(dev.lab_bytes, binary)} here${who}.`
    } else {
      const copies = inCopies.map((c) => `${fmtSize(c.bytes, binary)} in the copies of ${c.of} kept here (backups of their files there)`)
      const list = copies.length > 1 ? `${copies.slice(0, -1).join(', ')} and ${copies[copies.length - 1]}` : copies[0]
      const own = dev.own_bytes ?? Math.max(0, dev.lab_bytes - inCopies.reduce((n, c) => n + c.bytes, 0))
      out.held = own > 0 ? `Your lab's people hold ${fmtSize(own, binary)} of their own here${who}, and ${list}.`
        : `Your lab's people${who} have ${list}.`
    }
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

// A person's repeated files at a place (1.96.0), in words: what the extra
// copies take, and what sharing their space would free where the place can.
export function repeatWords(r, binary = false) {
  const x = r?.repeats
  if (!x || !(x.extra_bytes > 0)) return null
  const size = fmtSize(x.extra_bytes, binary)
  return {
    short: `${size} extra copies`,
    words: `${size} of this is extra copies of the same files (${x.extra_files.toLocaleString('en-US')} files repeating ${x.groups.toLocaleString('en-US')}).`,
    share: x.sharing ? `Sharing their space here would free about ${size}, without changing a file: research computing staff can do it, when the folder's owner agrees.` : null,
  }
}

// What a machine that didn't answer is said as (1.96.0): its name, and why.
export function notReached(problems) {
  const out = (problems || []).map((p) => {
    const i = String(p).indexOf(': ')
    return i > 0 ? `${p.slice(0, i)} (${p.slice(i + 2)})` : String(p)
  })
  if (!out.length) return null
  return `${out.length === 1 ? 'A machine' : `${out.length} machines`} didn't answer just now: ${out.join('; ')}. A copy ${out.length === 1 ? 'it has' : 'they have'}, if any, isn't listed here.`
}

// A step of a lab's storage plan (1.97.0): how much what it does changes,
// as a tone for its tag: "safe" (read only, changes no file), "adds" (adds
// files or a copy), "undo" (can be undone), "final" (can't be undone).
export function changeTone(changes) {
  const c = String(changes || '').toLowerCase()
  if (c.includes("can't be undone")) return 'final'
  if (c.includes('can be undone')) return 'undo'
  if (c === 'read only' || c.includes('changes no file')) return 'safe'
  return 'adds'
}

// A plan step as one line of the plan's list (1.97.0): what it is, what it
// frees, and how much it changes at most (its by-hand parts' tags).
// A step that copies first and removes only in its last part (an older
// copy retired, a folder moved off the cluster) says so, calmly: "later".
const RANK = { safe: 0, adds: 1, undo: 2, final: 3 }
const SAYS = { safe: 'Changes no file', adds: 'Adds files; removes nothing', undo: 'Can be undone',
               final: "Its last part can't be undone", later: 'Copies first; removes only at the end' }
export function planRow(step) {
  const tones = (step?.todo || []).map((t) => changeTone(t.changes))
  let tone = tones.reduce((a, b) => (RANK[b] > RANK[a] ? b : a), 'safe')
  if (tone === 'final' && tones.indexOf('adds') > -1 && tones.indexOf('adds') < tones.indexOf('final')) tone = 'later'
  return { n: step?.n, short: step?.short || step?.title || '', gain: step?.gain || '', tone, change: SAYS[tone] }
}
