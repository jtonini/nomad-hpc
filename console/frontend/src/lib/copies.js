// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// Copies between machines (fix 139, nomad 1.58.0): what the page says of each.
// The hub does the copying, as the person on both machines, and goes on with
// the browser closed; the page only asks (POST /api/files/copy) and shows how
// far each is (GET /api/files/copies). No JSX.
import { sizeWords } from './upload.js'

export const IF_THERE = [
  { id: 'skip', label: 'Skip', said: 'A file there already by that name is left as it is.' },
  { id: 'replace', label: 'Replace', said: 'A file of yours there already by that name is replaced.' },
  { id: 'keep', label: 'Keep both', said: 'The copy goes beside it, as "name (2)".' },
]

export const nameOf = (path) => String(path || '').replace(/\/+$/, '').split('/').pop() || '/'

const plural = (n, one, many = `${one}s`) => `${n.toLocaleString('en-US')} ${n === 1 ? one : many}`

// "project → hpc1: /home/kim (as project (2))"
export function copyTitle(c) {
  const name = nameOf(c.from_path)
  const as = c.to_name && c.to_name !== name ? ` (as ${c.to_name})` : ''
  return `${name} → ${c.to_site}: ${c.to_dir}${as}`
}

// How far it is, in words: "3 of 14 files, 1.2 GB of 4.0 GB".
export function copyProgress(c, binary) {
  if (!c.files_total && !c.bytes_total) return ''
  const files = c.kind === 'folder' || c.files_total > 1
    ? `${(c.files_done || 0).toLocaleString('en-US')} of ${plural(c.files_total || 0, 'file')}` : ''
  const bytes = c.bytes_total ? `${sizeWords(c.bytes_done || 0, binary)} of ${sizeWords(c.bytes_total, binary)}` : ''
  return [files, bytes].filter(Boolean).join(', ')
}

// What it is doing, or how it ended.
export function copyState(c, binary) {
  const left = []
  if (c.files_skipped) left.push(`${plural(c.files_skipped, 'file')} there already, left as ${c.files_skipped === 1 ? 'it was' : 'they were'}`)
  if (c.files_failed) left.push(`${plural(c.files_failed, 'file')} not copied`)
  if (c.folders_failed) left.push(`${plural(c.folders_failed, 'folder')} not made`)
  const out = left.length ? ` (${left.join('; ')})` : ''
  switch (c.state) {
    case 'queued': return 'Waiting to start'
    case 'copying':
      if (!c.files_total && !c.bytes_total) return `Looking at what to copy on ${c.from_site}`
      return `Copying: ${copyProgress(c, binary)}${c.current ? ` · ${c.current}` : ''}`
    case 'cancelling': return 'Stopping after this piece'
    case 'done': {
      if (!c.files_done && c.files_total) return `Nothing copied${out}`
      const what = [c.kind === 'folder' ? plural(c.files_done || 0, 'file') : '',
        c.bytes_done ? sizeWords(c.bytes_done, binary) : ''].filter(Boolean).join(', ')
      return `Copied${what ? `: ${what}` : ''}${out}`
    }
    case 'cancelled': return `Stopped${c.files_done ? `: ${copyProgress(c, binary)} copied` : ''}`
    case 'failed': return `Stopped: ${c.error || 'it went wrong'}`
    default: return c.state || ''
  }
}

// Hidden files and links left out of a folder, said once.
export function leftOutWords(leftOut) {
  const x = leftOut || {}
  const parts = []
  if (x.hidden) parts.push(plural(x.hidden, 'hidden file or folder', 'hidden files or folders'))
  if (x.links) parts.push(plural(x.links, 'link'))
  if (x.other) parts.push(plural(x.other, 'special file'))
  if (x.unreadable) parts.push(`${plural(x.unreadable, 'folder')} you can't read`)
  return parts.length ? `Left out, as My files always does: ${parts.join(', ')}.` : ''
}

export const canStartAgain = (c) => ['failed', 'cancelled'].includes(c.state)
  || (c.state === 'done' && (c.files_failed > 0 || c.folders_failed > 0))

// Polling: often while one of theirs is going, seldom otherwise.
export const pollEvery = (copies) => ((copies || []).some((c) => c.going) ? 2000 : 30000)
