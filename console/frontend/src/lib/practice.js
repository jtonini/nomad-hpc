// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// Practice runs on the Submit page (fix 91, nomad 1.35.0): which kits go
// with a program, where a copy goes, a new folder's name, and the folder a
// job starts in. No JSX here: node --test reads it as it is.
import { freeName } from './names.js'

const FOLDER = /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/

// The kits ready there for this program (its template's name, any case), as the gate listed them.
export function kitsFor(kits, program) {
  if (!Array.isArray(kits) || !program) return []
  const p = String(program).toLowerCase()
  return kits.filter((k) => k && k.ready !== false && String(k.program || '').toLowerCase() === p)
    .sort((a, b) => String(a.title).localeCompare(String(b.title)))
}

const joined = (d, n) => (d.endsWith('/') ? d + n : `${d}/${n}`)

// Where a copy of kit `name` goes in the folder open (`dir`, holding `names`): a new folder, its name
// not taken (r-bootstrap, then r-bootstrap-2 ...). null when no folder is open.
export function exampleFolder(dir, name, names) {
  if (!dir || !name) return null
  return joined(dir, freeName(name, names instanceof Set ? names : new Set(names || [])))
}

// Why a new folder's name won't do ('' when it will): one name, no path, nothing hidden.
export function folderNameProblem(name, names) {
  const n = String(name || '')
  if (!n.trim()) return 'Give it a name'
  if (n.includes('/')) return 'A name, not a path: it is made in the folder open'
  if (n.startsWith('.')) return "A name that doesn't start with a dot (hidden folders aren't listed)"
  if (!FOLDER.test(n)) return 'Letters, digits, . _ and - only (at most 64)'
  if (names && (names instanceof Set ? names.has(n) : names.includes(n))) return `${n} is there already`
  return ''
}

// A kit's "about", as written in its kit.toml (lines broken by hand), as paragraphs to wrap.
export function paragraphs(text) {
  return String(text || '').split(/\n\s*\n/).map((x) => x.replace(/\s+/g, ' ').trim()).filter(Boolean)
}

// A word for a shell, quoted only when it needs to be (a folder someone else named can hold anything).
export function shellWord(w) {
  const t = String(w)
  return /^[A-Za-z0-9_./:@%+=,-]+$/.test(t) ? t : `'${t.replace(/'/g, "'\\''")}'`
}

// The command that copies kit k there, where copying from the Console is off: a site's own kit is
// named by its folder (--from).
export function copyCommand(k, dest) {
  const parts = ['nomad', 'demos', 'copy', shellWord(k.name)]
  if (k.from) parts.push('--from', shellWord(k.from))
  if (dest) parts.push('--to', shellWord(dest))
  return parts.join(' ')
}

// Where the next copy goes: the folder open, unless that is the copy just made (then beside it).
export function copyBase(dir, practiceFolder) {
  if (!dir) return null
  if (practiceFolder && dir.replace(/\/+$/, '') === practiceFolder.replace(/\/+$/, '')) {
    return dir.replace(/\/+$/, '').replace(/\/[^/]*$/, '') || '/'
  }
  return dir
}

// The kit, as the make request carries it: what the gate said of it (the hub may not have a site's own kit).
export function kitForMake(k) {
  return { name: k.name, program: k.program, cpus: k.cpus, mem: k.mem, time: k.time, gpus: k.gpus || 0,
           choose: k.choose || {} }
}

// How a kit's licence is said, and its colour.
export function licenceTone(licence) {
  if (licence === 'open') return 'border-emerald-500/40 bg-emerald-500/10 text-emerald-400'
  if (licence === 'academic') return 'border-sky-500/40 bg-sky-500/10 text-sky-400'
  return 'border-amber-500/40 bg-amber-500/10 text-amber-400'
}

// A kit's size in a few words.
export function kitSize(k) {
  if (!k) return ''
  const parts = [`${k.cpus} CPU${k.cpus === 1 ? '' : 's'}`]
  if (k.gpus) parts.push(`${k.gpus} GPU${k.gpus === 1 ? '' : 's'}`)
  if (k.mem) parts.push(k.mem)
  return `${parts.join(', ')}; about ${k.minutes} minute${k.minutes === 1 ? '' : 's'}`
}

// The folder a sent script starts in: its own folder, unless its #SBATCH lines move it (--chdir, -D),
// where nomad can't say from here (null). Only the #SBATCH lines before the first command count.
export function startsIn(script, text) {
  if (!script || !script.startsWith('/')) return null
  for (const line of String(text || '').split('\n')) {
    const t = line.trim()
    if (!t || (t.startsWith('#') && !t.startsWith('#SBATCH'))) continue
    if (!t.startsWith('#SBATCH')) break
    if (/^#SBATCH\s+(--chdir(=|\s)|-D(\s|\S))/.test(t)) return null
  }
  return script.replace(/\/[^/]*$/, '') || '/'
}

// A file a practice run's look found, as it is shown: its path in the run's folder (or the recorded run's).
export function practiceFiles(path, folder) {
  const p = String(path || '')
  const f = String(folder || '').replace(/\/+$/, '')
  if (f && p.startsWith(`${f}/`)) return p.slice(f.length + 1)
  return p
}

// Whether a job of the hub's (its id) can be asked of the cluster's gate as its own: a plain Slurm
// number, not one nomad kept aside as an earlier job of that number (NUMBER@... or NUMBER~2).
export function gateJob(jobId) {
  const j = String(jobId || '')
  return /^\d{1,12}(_\d{1,9})?$/.test(j) ? j : null
}

// The recorded run's lines for a practice run's look entry i (x): the gate gives both lists in the kit's
// own order, and one file can have several entries, so by position, checked against the entry itself.
export function recordedFor(p, i, x) {
  const r = ((p && p.recorded) || [])[i]
  return r && x && r.file === x.file && r.what === x.what ? r.found : null
}
