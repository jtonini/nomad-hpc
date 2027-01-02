// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// A lab's NAS copy, picked by its PI (1.88.0): what the page keeps while they
// tick, and its words. Each copied folder: the files at its top (or not) and
// the ids of the folders chosen in it; "once" (1.98.0), those among them
// copied once, when there are any.

const onceOf = (p) => new Set(p?.once || [])

export function picksOf(copy) {
  const out = {}
  for (const r of copy?.roots || []) {
    if (r.error) continue
    const chosen = (r.folders || []).filter((f) => f.chosen)
    const once = chosen.filter((f) => f.once).map((f) => f.id).sort()
    out[r.root] = { files: Boolean(r.has_files && r.files), folders: chosen.map((f) => f.id).sort(), ...(once.length ? { once } : {}) }
  }
  return out
}

// A root's picks with "once" kept to its folders (and left out when empty).
function keepOnce(p, once) {
  const folders = new Set(p.folders)
  const kept = [...once].filter((id) => folders.has(id)).sort()
  const { once: _drop, ...rest } = p
  return kept.length ? { ...rest, once: kept } : rest
}

export function samePicks(a, b) {
  const keys = new Set([...Object.keys(a || {}), ...Object.keys(b || {})])
  for (const k of keys) {
    const x = (a || {})[k] || { files: false, folders: [] }
    const y = (b || {})[k] || { files: false, folders: [] }
    if (x.files !== y.files || x.folders.length !== y.folders.length) return false
    const ys = new Set(y.folders)
    if (x.folders.some((id) => !ys.has(id))) return false
    const xo = onceOf(x)
    const yo = onceOf(y)
    if (xo.size !== yo.size || [...xo].some((id) => !yo.has(id))) return false
  }
  return true
}

export function countPicks(picks) {
  return Object.values(picks || {}).reduce((n, p) => n + p.folders.length + (p.files ? 1 : 0), 0)
}

// One folder (or the files at the top) turned on or off.
export function toggled(picks, root, id, on) {
  const p = picks[root] || { files: false, folders: [] }
  if (id === '@files') return { ...picks, [root]: { ...p, files: on } }
  const folders = on ? [...new Set([...p.folders, id])].sort() : p.folders.filter((x) => x !== id)
  return { ...picks, [root]: keepOnce({ ...p, folders }, onceOf(p)) }
}

// Every folder of one copied folder on (with its files when it has any), or off.
export function allOf(picks, root, on) {
  const r = root
  const p = { files: on && Boolean(r.has_files), folders: on ? (r.folders || []).map((f) => f.id).sort() : [] }
  return { ...picks, [r.root]: keepOnce(p, onceOf(picks[r.root])) }
}

// What is chosen, in words: "3 folders and the loose files", "1 folder", "the loose files", "nothing".
export function pickedWords(picks) {
  const folders = Object.values(picks || {}).reduce((n, p) => n + p.folders.length, 0)
  const files = Object.values(picks || {}).some((p) => p.files)
  const f = folders === 1 ? '1 folder' : `${folders} folders`
  if (folders && files) return `${f} and the loose files`
  if (folders) return f
  return files ? 'the loose files' : 'nothing'
}

// The sentence under a copy's name: what is copied now, and what to do.
export function statusWords(copy, picks, changed) {
  const what = pickedWords(picks)
  if (changed) return `Not saved yet: from tonight, ${what === 'nothing' ? 'nothing would be copied' : `${what} would be copied`}. Save to keep it.`
  if (!copy.chose && copy.until_chosen === 'everything') {
    return 'Everything here is copied until you choose. Untick what doesn\u2019t need copying, then Save.'
  }
  if (!copy.chose) return 'Nothing is copied yet. Tick the folders your lab needs on the NAS, then Save.'
  return what === 'nothing' ? 'Your choice: nothing is copied.' : `Your choice: ${what}, copied every night.`
}

// A folder copied once (1.98.0), in words: "" for one copied every night.
export function onceWords(f, fmt = (t) => t) {
  if (!f?.once) return ''
  return f.once_done ? `copied once, ${fmt(f.once_done)}; not updated since` : "copied once: the next night's copy takes it"
}

export function lastWords(last, fmt = (t) => t) {
  if (!last) return 'not yet'
  return last.ok ? fmt(last.at) : `not copied, ${fmt(last.at)}`
}

export function savedWords(picks, at, demo = false) {
  return `Saved. ${at ? `Tonight\u2019s copy, at ${at},` : 'The next copy'} takes ${pickedWords(picks)}.${demo ? ' (The demo keeps your choice until you leave it.)' : ''}`
}
