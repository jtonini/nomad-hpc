// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// My files (fix 135, nomad 1.55.0): a file sent to a cluster in pieces, and
// what the page says of files and folders. A file goes piece by piece
// (POST /api/files/put), its fingerprint (sha256) worked out as it goes; the
// cluster checks each piece and, with the last, the whole file, before it is
// put in place. A break costs nothing: sending the same file to the same
// place again asks the cluster how much of it is there (put-status), works
// the fingerprint out over that part here, and goes on from there. No JSX.
import { Sha256, sha256Hex, textBytes } from './sha256.js'
import { binaryNow } from './units.js'

export const uploadId = (user, site, path, size, modified) =>
  sha256Hex(textBytes(`${user}|${site}|${path}|${size}|${modified}`)).slice(0, 24)

export const joinPath = (folder, name) => `${folder.replace(/\/+$/, '')}/${name}`
export const parentOf = (path) => path.replace(/\/[^/]+\/?$/, '') || '/'
export const NAME_OK = (name) => typeof name === 'string' && name.length > 0 && name.length <= 200
  && !name.startsWith('.') && !name.includes('/') && !/[\u0000-\u001f\u007f]/.test(name)

// A file's size in the person's units (fix 136, lib/units.js: TB, GB, MB in 1000s unless they chose 1024s).
export function sizeWords(n, binary = binaryNow()) {
  if (!Number.isFinite(n)) return ''
  const k = binary ? 1024 : 1000
  if (n < k) return `${n} bytes`
  const units = binary ? ['KiB', 'MiB', 'GiB', 'TiB'] : ['KB', 'MB', 'GB', 'TB']
  let v = n / k
  let i = 0
  while (v >= k && i < units.length - 1) { v /= k; i += 1 }
  return `${v >= 100 ? Math.round(v) : v.toFixed(1)} ${units[i]}`
}

// "about 3 minutes left", from what went in the last while (bytes, ms)
export function timeLeft(left, bytesPerMs) {
  if (!(bytesPerMs > 0) || !(left > 0)) return ''
  const s = left / bytesPerMs / 1000
  if (s < 50) return 'less than a minute left'
  const m = Math.round(s / 60)
  if (m < 60) return `about ${m} minute${m === 1 ? '' : 's'} left`
  const h = Math.floor(m / 60)
  return `about ${h} hour${h === 1 ? '' : 's'} ${m % 60 ? `${m % 60} min ` : ''}left`
}

export const whoReads = (reads) => ({
  you: 'Only you can read it.',
  group: "Others in the folder's group can read it, as they can the folder.",
  anyone: 'Anyone who can open the folder can read it, as the folder allows.',
}[reads] || '')

const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const detailOf = (d, status) => (typeof d?.detail === 'string' ? d.detail
  : d?.detail?.message || `the Console refused it (${status})`)

// The file's pieces from ``from`` to ``to`` fed to the fingerprint (to go on after a break).
async function hashUpTo(file, hasher, from, to, piece, onProgress, signal) {
  for (let at = from; at < to; at += piece) {
    if (signal?.aborted) throw new DOMException('cancelled', 'AbortError')
    const end = Math.min(to, at + piece)
    hasher.update(new Uint8Array(await file.slice(at, end).arrayBuffer()))
    onProgress?.({ phase: 'checking', done: end, total: file.size })
  }
}

// Send ``file`` as ``path`` on ``site``. The answer: { ok: true, done: true, ... the cluster's },
// or { ok: false, error } with exists (it is there: ask Replace?), confirm (say it is you first:
// then send again, it goes on), or cancelled. Network blinks and a busy cluster are waited out.
export async function sendFile({
  file, site, path, user, piece, replace = false, onProgress, onAlive, signal,
  fetchImpl = (u, o) => fetch(u, o), wait = sleep, tries = 6,
}) {
  const size = file.size
  const upload = uploadId(user, site, path, size, file.lastModified || 0)
  const q = (more) => `site=${encodeURIComponent(site)}&path=${encodeURIComponent(path)}&upload=${upload}${more}`
  const ask = async (url, init) => {
    // a blink of the network, the Console restarting: asked again, then said
    for (let i = 0; ; i += 1) {
      if (signal?.aborted) throw new DOMException('cancelled', 'AbortError')
      try {
        const res = await fetchImpl(url, init)
        const d = await res.json().catch(() => ({}))
        // the web server's own refusals while the Console restarts carry no detail of the Console's
        const blink = [502, 504, 429].includes(res.status) || (res.status === 503 && (d?.detail?.busy || d?.detail === undefined))
        if (blink && i < tries * 4) {
          await wait(Math.min(30000, 2000 * (i + 1)))
          continue
        }
        return { res, d }
      } catch (e) {
        if (e?.name === 'AbortError') throw e
        if (i >= tries) return { res: null, d: { detail: 'the Console could not be reached' } }
        await wait(Math.min(30000, 2000 * 2 ** i))
      }
    }
  }
  try {
    // How much of it is there already (a break, or sent before)
    const st = await ask(`/api/files/put-status?${q('')}`, { headers: { 'X-Nomad-Reads': '1' } })
    if (!st.res?.ok || !st.d.ok) return { ok: false, error: st.d?.error || detailOf(st.d, st.res?.status) }
    if (st.d.there === 'folder') return { ok: false, error: `${path} is a folder there: send it under another name` }
    if (st.d.exists && !replace && !(st.d.have > 0)) return { ok: false, exists: true, error: `${path} is there already` }
    if (st.d.free != null && st.d.free < size - (st.d.have || 0)) {
      return { ok: false, error: `not enough room there: ${sizeWords(st.d.free)} free, the file is ${sizeWords(size)}` }
    }
    let hasher = new Sha256()
    let at = Math.min(st.d.have || 0, size)
    // All of it is there already, waiting (it was there when it ended): the last piece again puts it in place.
    if (at >= size && size > 0) at = Math.max(0, size - Math.min(piece, size))
    await hashUpTo(file, hasher, 0, at, piece, onProgress, signal)
    let again = 0
    for (;;) {
      if (signal?.aborted) throw new DOMException('cancelled', 'AbortError')
      const end = Math.min(size, at + piece)
      const part = new Uint8Array(await file.slice(at, end).arrayBuffer())
      // the fingerprint so far, with this piece: kept only if the piece is taken
      const before = hasher
      hasher = before.clone().update(part)
      const last = end === size
      const url = `/api/files/put?${q(`&offset=${at}&total=${size}${last ? `&sha256=${hasher.hex()}` : ''}`
        + `${replace ? '&replace=1' : ''}`)}`
      // X-Nomad-Reads: nothing of the Console's changes (the file is on the cluster): its answers are kept.
      const { res, d } = await ask(url, { method: 'POST', body: part,
        headers: { 'Content-Type': 'application/octet-stream', 'X-Nomad-Reads': '1' } })
      if (!res) return { ok: false, error: d.detail, resumable: true }
      if (res.status === 428 && d.detail?.confirm) {
        return { ok: false, confirm: d.detail.confirm, error: String(d.detail.message || '') }
      }
      if (!res.ok) return { ok: false, error: detailOf(d, res.status) }
      onAlive?.()
      if (d.busy) { await wait(4000); hasher = before; continue }
      if (!d.ok) {
        if (d.exists) return { ok: false, exists: true, error: d.error || `${path} is there already` }
        if (Number.isInteger(d.have) && d.have < end && again < 2) {
          // what is there is less than was thought (or it didn't arrive whole): from there
          again += 1
          hasher = new Sha256()
          at = d.have
          await hashUpTo(file, hasher, 0, at, piece, onProgress, signal)
          continue
        }
        return { ok: false, error: d.error || 'the cluster didn\'t take it' }
      }
      at = end
      onProgress?.({ phase: 'sending', done: at, total: size })
      if (d.done || last) return d.done ? d : { ok: false, error: 'the cluster didn\'t say it is whole' }
    }
  } catch (e) {
    if (e?.name === 'AbortError') return { ok: false, cancelled: true, error: 'cancelled' }
    return { ok: false, error: String(e?.message || e), resumable: true }
  }
}

export async function cancelFile({ file, site, path, user, fetchImpl = (u, o) => fetch(u, o) }) {
  const upload = uploadId(user, site, path, file.size, file.lastModified || 0)
  try {
    const res = await fetchImpl('/api/files/put-cancel', {
      method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Nomad-Reads': '1' },
      body: JSON.stringify({ site, path, upload }),
    })
    return await res.json().catch(() => ({}))
  } catch {
    return { ok: false }
  }
}

// What was dropped, taken while the drop is going on (the browser forgets it right after):
// each item's entry (a file or a folder, to walk) or, where the browser has no entries, its file.
export function entriesOf(dataTransfer) {
  const items = Array.from(dataTransfer?.items || [])
  if (items.length && typeof items[0].webkitGetAsEntry === 'function') {
    return items.map((it) => {
      const entry = it.webkitGetAsEntry?.()
      const file = it.kind === 'file' && !entry?.isDirectory ? it.getAsFile() : null
      if (entry?.isDirectory) return { entry }
      return file ? { file } : entry ? { entry } : null
    }).filter(Boolean)
  }
  return Array.from(dataTransfer?.files || []).map((file) => ({ file }))
}

const readAll = (reader) => new Promise((resolve, reject) => {
  const all = []
  const more = () => reader.readEntries((batch) => {          // a batch at a time, until an empty one
    if (!batch.length) { resolve(all); return }
    all.push(...batch)
    more()
  }, reject)
  more()
})
const fileOf = (entry) => new Promise((resolve, reject) => entry.file(resolve, reject))

// The files and folders under what was dropped (fix 139): { files: [{ file, rel }], folders: [rel],
// hidden, more }, a folder before what is in it; hidden ones (and what is in them) left out and
// counted; at most ``most`` files and folders (more: true past that).
export async function walkEntries(list, most = 10000) {
  const out = { files: [], folders: [], hidden: 0, unreadable: 0, more: false }
  const count = () => out.files.length + out.folders.length
  const visit = async (entry, rel) => {
    if (out.more) return
    if (entry.name.startsWith('.')) { out.hidden += 1; return }
    if (count() >= most) { out.more = true; return }
    if (entry.isDirectory) {
      out.folders.push(rel)
      let inside
      try { inside = await readAll(entry.createReader()) } catch { out.unreadable += 1; return }
      inside.sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : 0))
      for (const e of inside) await visit(e, `${rel}/${e.name}`)
    } else if (entry.isFile) {
      try { out.files.push({ file: await fileOf(entry), rel }) } catch { out.unreadable += 1 }
    }
  }
  for (const x of list) {
    if (x.entry && !x.file) await visit(x.entry, x.entry.name)
    else if (x.file) {
      if (x.file.name.startsWith('.')) out.hidden += 1
      else if (count() >= most) out.more = true
      else out.files.push({ file: x.file, rel: x.file.name })
    }
  }
  return out
}

// A folder chosen (an input with webkitdirectory): the same, from each file's webkitRelativePath.
export function treeFromPicked(files, most = 10000) {
  const out = { files: [], folders: [], hidden: 0, unreadable: 0, more: false }
  const seen = new Set()
  for (const file of Array.from(files || [])) {
    const rel = file.webkitRelativePath || file.name
    const parts = rel.split('/').filter(Boolean)
    if (parts.some((x) => x.startsWith('.'))) { out.hidden += 1; continue }
    for (let i = 1; i < parts.length; i += 1) {
      const folder = parts.slice(0, i).join('/')
      if (!seen.has(folder)) { seen.add(folder); out.folders.push(folder) }
    }
    out.files.push({ file, rel: parts.join('/') })
  }
  if (out.files.length + out.folders.length > most) {
    out.more = true
    out.files = out.files.slice(0, Math.max(0, most - out.folders.length))
  }
  out.folders.sort((a, b) => a.split('/').length - b.split('/').length || (a < b ? -1 : a > b ? 1 : 0))
  return out
}

// What was dropped: files, and whether any folder was among them (sent later, or with rsync).
export function droppedFiles(dataTransfer) {
  const files = []
  let folders = 0
  const items = Array.from(dataTransfer?.items || [])
  if (items.length && typeof items[0].webkitGetAsEntry === 'function') {
    items.forEach((it) => {
      const entry = it.webkitGetAsEntry?.()
      if (entry?.isDirectory) folders += 1
      else if (it.kind === 'file') { const f = it.getAsFile(); if (f) files.push(f) }
    })
    return { files, folders }
  }
  return { files: Array.from(dataTransfer?.files || []), folders }
}

// "kim (2).dat" for "kim.dat": a name to keep both under
export function otherName(name, taken) {
  const m = name.match(/^(.*?)(\.[^.]+)?$/)
  for (let i = 2; i < 1000; i += 1) {
    const n = `${m[1]} (${i})${m[2] || ''}`
    if (!taken.has(n)) return n
  }
  return `${m[1]}-${Date.now()}${m[2] || ''}`
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
// "17 Nov 14:05" (this year), "17 Nov 2025" (another), from seconds
export function stamp(sec, now = new Date()) {
  const d = new Date(Number(sec) * 1000)
  if (!Number.isFinite(d.getTime()) || !sec) return ''
  const two = (n) => String(n).padStart(2, '0')
  return d.getFullYear() === now.getFullYear()
    ? `${d.getDate()} ${MONTHS[d.getMonth()]} ${two(d.getHours())}:${two(d.getMinutes())}`
    : `${d.getDate()} ${MONTHS[d.getMonth()]} ${d.getFullYear()}`
}

// A folder's path as someone typed it (1.81.1), made the full path the
// gate takes: from / as it is, ~ or ~/... from their home there, anything
// else from the folder they are in. Spaces round it, doubled and trailing
// slashes, "." and ".." are worked out here (the gate refuses them); null
// when nothing is typed. Whether they may go there is the server's to say.
export function typedPath(text, here, home) {
  let t = String(text ?? '').trim()
  if (!t) return null
  if (t === '~' || t.startsWith('~/')) t = `${home || '/'}/${t.slice(2)}`
  else if (!t.startsWith('/')) t = `${here || '/'}/${t}`
  const parts = []
  for (const p of t.split('/')) {
    if (!p || p === '.') continue
    if (p === '..') parts.pop()
    else parts.push(p)
  }
  return `/${parts.join('/')}`
}

// Tab in a typed path (1.81.1), as in a shell: the folder to read and the
// start of a name, from what is typed (as typed: "~/da" keeps its "~/").
// null when there is nothing to finish ("." or ".." last).
export function completeParts(text, here, home) {
  let t = String(text ?? '').replace(/^\s+/, '')
  if (t === '~') t = '~/'
  const cut = t.lastIndexOf('/') + 1
  const prefix = t.slice(0, cut)
  const part = t.slice(cut)
  if (part === '.' || part === '..') return null
  const dir = prefix ? typedPath(prefix, here, home) : typedPath('.', here, home)
  return { dir, part, prefix }
}

// The folders whose name starts with ``part`` (hidden ones left out unless
// asked for), and the longest start they share.
export function completeWith(names, part) {
  const matches = names.filter((n) => n.startsWith(part) && (part.startsWith('.') || !n.startsWith('.'))).sort()
  let common = matches[0] || ''
  for (const m of matches.slice(1)) {
    let i = 0
    while (i < common.length && i < m.length && common[i] === m[i]) i += 1
    common = common.slice(0, i)
  }
  return { matches, common }
}

// The folders from / to ``dir``, each with its name, for the path shown above a folder.
export function crumbs(dir) {
  const parts = String(dir || '/').split('/').filter(Boolean)
  return [{ name: '/', path: '/' }, ...parts.map((name, i) => ({ name, path: `/${parts.slice(0, i + 1).join('/')}` }))]
}

// A command shown for a folder, with a file's own name where it says FILE (quoted for the shell).
export function withName(cmd, name) {
  const quoted = /^[A-Za-z0-9._+@%=:,/-]+$/.test(name) && !name.startsWith('-') ? name
    : `'${(name.startsWith('-') ? `./${name}` : name).replace(/'/g, "'\\''")}'`
  return String(cmd || '').replace(' FILE ', ` ${quoted} `)
}
