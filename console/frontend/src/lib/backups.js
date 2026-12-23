// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// Backups another tool makes (nomad 1.79.0), in words: a person's own line,
// a night for staff, and a PI's line on What could be cleaned up. A lab's NAS
// copying the lab's folders (1.80.0): "your folders in /scratch/lab1", the
// files it couldn't read (someone else's) said apart from folders not copied,
// and a result NØMAÐ can't read said as that.
import { fmtSize } from './storage.js'

const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`

// "~/backedup and ~/shared", "~/a, ~/b and ~/c", or "your folders".
export function coversWords(covers, fallback = 'your folders') {
  const c = (covers || []).filter(Boolean)
  if (!c.length) return fallback
  if (c.length === 1) return c[0]
  return `${c.slice(0, -1).join(', ')} and ${c[c.length - 1]}`
}

function day(t) {
  if (!t) return '—'
  const d = new Date(String(t).replace(' ', 'T'))
  if (Number.isNaN(d.getTime())) return String(t).slice(0, 16)
  return d.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })
}

// What the last run did: "3 files (120.0 MB) copied", "nothing new to copy".
export function didWords(b, binary = false) {
  if (!b) return ''
  if (b.unread) return "its result can't be read here, so NØMAÐ can't say how it went"
  if (!b.summary) return 'it stopped before saying what it copied'
  const n = b.uploaded || 0
  const copied = n ? `${plural(n, 'file', 'files')} (${fmtSize(b.bytes || 0, binary)}) copied` : 'nothing new to copy'
  if (b.format === 'nomad') {
    const parts = [copied]
    if (b.errors) parts.push(`${plural(b.errors, 'folder', 'folders')} not copied`)
    if (b.failed) parts.push(`${plural(b.failed, 'file', 'files')} it couldn't read (someone else's)`)
    return parts.join(', ')
  }
  return b.failed ? `${copied}, ${plural(b.failed, 'file', 'files')} not copied` : copied
}

// A person's own line: { tone, text }.
export function personLine(b, binary = false) {
  const what = coversWords(b.covers)
  const head = b.in_folders
    ? `${b.system}: your folders in ${what} are copied every night.`
    : `${b.system}: ${what} ${b.covers?.length === 1 ? 'is' : 'are'} copied every night.`
  if (b.late) {
    return { tone: 'warn', text: `${head} The last copy was ${day(b.finished_at)}: none since. Research Computing is told.` }
  }
  if (b.unread) return { tone: 'muted', text: `${head} Last run ${day(b.finished_at)}: ${didWords(b, binary)}.` }
  if (!b.ok) {
    const told = b.told === undefined ? true : b.told
    return { tone: 'warn', text: `${head} Last run ${day(b.finished_at)}: ${didWords(b, binary)}.${told ? ' Research Computing is told.' : ''}` }
  }
  return { tone: 'ok', text: `${head} Last run ${day(b.finished_at)}: ${didWords(b, binary)}.` }
}

// A night for staff, in one line.
export function nightWords(n, binary = false) {
  // A nightly rsync copy of a whole place (nomad 1.92.0): one result a night,
  // its problem in its own words.
  if (n.format === 'rsync') {
    if (!n.results) return 'no copy this night'
    const did = n.files ? `${plural(n.files, 'changed file', 'changed files')} (${fmtSize(n.bytes, binary)}) copied` : 'nothing new to copy'
    const said = [did, ...(n.problems || []).map((p) => p.problem).filter(Boolean), ...(n.notes || [])]
    return said.join(' · ')
  }
  const parts = []
  if (n.started != null) parts.push(`${n.started} started`)
  parts.push(`${n.results} with a result`)
  parts.push(n.files ? `${plural(n.files, 'file', 'files')} (${fmtSize(n.bytes, binary)}) copied` : 'nothing new copied')
  if (n.problems?.length) parts.push(`${plural(n.problems.length, 'person', 'people')} with a problem`)
  if (n.missing?.length) parts.push(`${plural(n.missing.length, 'person', 'people')} left no result`)
  if (n.unread) parts.push(`${plural(n.unread, 'result', 'results')} NØMAÐ can't read`)
  for (const note of n.notes || []) parts.push(note)
  return parts.join(' · ')
}

export const nightTone = (n) => (n.problems?.length || n.missing?.length || n.unread || n.notes?.length ? 'warn' : 'ok')

// The cell on a PI's line, in two parts: ["S3: ~/backedup and ~/shared only", "Dec 14, 12:04 AM"].
// No backup known (nomad 1.92.0): where the same files are found instead
// (alsoIn, from the line's also_in), else "no copy known".
export function cellParts(backup, alsoIn = null, copied = 0, folders = 0) {
  if (!backup) {
    const places = (alsoIn || []).map((a) => a.place)
    if (!places.length) return ['no copy known', '']
    const some = folders > 1 && copied < folders ? `${copied} of ${folders} folders` : 'same files'
    return [`${some} also on ${places.join(', ')}`, '']
  }
  const state = backup.late ? 'late' : backup.unread ? "result can't be read" : backup.ok ? day(backup.at) : 'a problem'
  if (backup.nightly) return [`copied nightly to ${backup.said || backup.system}`, state]
  if (backup.folders) return [backup.said || `${backup.system}: ${coversWords(backup.covers)}`, state]
  const what = backup.covers?.length ? `${coversWords(backup.covers)} only` : 'copied'
  return [`${backup.system}: ${what}`, state]
}

export function cellWords(backup, alsoIn = null, copied = 0, folders = 0) {
  const [what, state] = cellParts(backup, alsoIn, copied, folders)
  return state ? `${what}, ${state}` : what
}

// A night ("2026-12-13", the evening a run belongs to) as a local date: a
// date alone would be read as midnight UTC, the day before in the Americas.
export function nightLabel(night) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(night || ''))
  if (!m) return String(night || '—')
  const d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]))
  return d.toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' })
}

// The sentence on What could be cleaned up about backups.
export function backupSentence(backups) {
  const systems = backups?.systems || []
  if (!(backups?.known > 0) || !systems.length) return 'NØMAÐ knows of no backup of it.'
  const each = systems.map((s) => (s.covers?.length ? `${coversWords(s.covers)} to ${s.name}` : `to ${s.name}`))
  return `Part of it is backed up (${each.join('; ')}); the rest has no backup NØMAÐ knows of.`
}
