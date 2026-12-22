// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// The same folders in more than one place (nomad 1.90.0): the words of the
// panels in My storage, My lab > Storage and Diagnostics > Storage.
import { fmtSize } from './storage.js'

export const ROLE_WORDS = { kept: 'kept', backup: 'its backup', also: 'another copy' }

const WHOSE = { me: 'your folders', lab: "your lab's folders", all: 'folders' }

function plural(n, one, many) {
  return `${n} ${n === 1 ? one : many}`
}

// The panel's first line: how many folders are in more than one place, the
// space beyond one copy of each, and the backups (set up so, not counted).
export function summaryWords(data, whose = 'me', binary = false) {
  const t = data?.totals
  if (!t) return ''
  const what = WHOSE[whose] || WHOSE.all
  const parts = []
  if (t.with_more) {
    const n = t.with_more
    const who = whose === 'all' ? plural(n, 'folder', 'folders') : `${n} of ${what}`
    parts.push(`${who} ${n === 1 ? 'is' : 'are'} in more than one place, ` +
               `taking ${fmtSize(t.extra_bytes, binary)} beyond one copy of ${n === 1 ? 'it' : 'each'}.`)
  } else {
    parts.push(whose === 'all' ? 'No folder is in more than one place, apart from backups.'
                               : `None of ${what} is in more than one place, apart from backups.`)
  }
  if (t.backups) {
    parts.push(`${plural(t.backups, 'copy is a backup', 'copies are backups')} ` +
               `(${fmtSize(t.backup_bytes, binary)}), as intended: not counted.`)
  }
  return parts.join(' ')
}

// A match's heading: the same or maybe, its name, its places, the space beyond one.
export function groupWords(g, binary = false) {
  const kind = g.kind === 'same' ? 'The same' : 'Maybe the same'
  const name = g.name ? ` “${g.name}”` : ' (different names)'
  const places = plural(g.places.length, 'place', 'places')
  return `${kind}${name}: ${fmtSize(g.bytes, binary)} in ${places}, ${fmtSize(g.extra_bytes, binary)} beyond one`
}

// Why a match is one, said once for the group.
export function kindWords(g) {
  return g.kind === 'same'
    ? 'Same size to the byte and same number of files.'
    : 'Same name, close in size and number of files: an older or newer copy, or another folder with this name.'
}

// What a place is in its match: kept (changed last, or on a server with no
// backup), its backup (set up so, or the copy of a server's with no backup),
// or another copy.
export function roleWords(p) {
  if (p.role === 'kept') return p.why === 'no_backup' ? 'kept: this server has no backup' : 'kept: changed last'
  if (p.role === 'backup') {
    if (p.why === 'no_backup') return `its backup: ${p.backup_of} has none of its own`
    return p.backup_of ? `its backup: a backup of ${p.backup_of}` : 'its backup'
  }
  return ROLE_WORDS[p.role] || String(p.role || '')
}

// One place's line after its server and path: what it is, when it last
// changed, and its size when the places differ.
export function placeWords(p, g, day, binary = false) {
  const parts = [roleWords(p), `last change ${day(p.newest)}`]
  if (g.kind !== 'same') parts.push(fmtSize(p.bytes, binary))
  if (p.complete === false) parts.push('its scan not finished')
  return parts.join(' · ')
}

// Matches listed beyond the first few, and those left out of the answer.
export function moreWords(data, shown) {
  const listed = data?.listed ?? (data?.groups || []).length
  const all = data?.totals?.with_more ?? listed
  const left = listed - shown
  const out = []
  if (left > 0) out.push(`${plural(left, 'more match', 'more matches')}`)
  if (all > listed) out.push(`${all - listed} not listed here (the largest are)`)
  return out.join('; ')
}
