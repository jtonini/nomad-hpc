// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// My lab > Storage, "Move to…" (nomad 1.94.0): a line of the lab's data in a
// shared place copied to one of the lab's storage devices, through the NAS
// copy that takes that place (the PI's, picked by the PI or a research
// assistant). Here: where it can go, and the picks that add its folders.
import { picksOf } from './nasCopies.js'

// The places this line's folders can go: the copies whose "on" is the line's
// place, on the lab's own devices (when it has any listed). A copy of the
// place itself offers the line's own folders; a copy of one of the line's
// folders (set up deeper, for a folder too big to move whole) offers the
// folders inside it, named "folder/inside" (top: the line's folder).
// [{ copy, root, top, entries: [{ id, name, sub, top, chosen }] }]
export function destinationsFor(row, copies, devices = []) {
  if (!row) return []
  const here = `${row.server}:${row.path}`
  const base = String(row.path || '').replace(/\/+$/, '')
  const mine = new Set((devices || []).map((d) => d.server))
  const names = new Set(row.folders || [])
  const out = []
  for (const c of copies || []) {
    if (c.on !== here) continue
    if (mine.size && !mine.has(c.nas)) continue
    for (const root of c.roots || []) {
      if (root.error) continue
      let top = null
      let entries = []
      if (root.root === row.path) {
        entries = (root.folders || []).filter((f) => names.has(f.name))
          .map((f) => ({ id: f.id, name: f.name, sub: null, top: null, chosen: Boolean(f.chosen) }))
      } else if (root.root.startsWith(`${base}/`)) {
        const rest = root.root.slice(base.length + 1)
        if (rest.includes('/') || !names.has(rest)) continue
        top = rest
        entries = (root.folders || [])
          .map((f) => ({ id: f.id, name: `${rest}/${f.name}`, sub: f.name, top: rest, chosen: Boolean(f.chosen) }))
      }
      if (entries.length) out.push({ copy: c, root: root.root, top, entries })
    }
  }
  return out
}

// Each entry's size, where the scans know it: a line's own folder from its
// folder_bytes; a folder inside one from the scans' folders of that folder
// ({ tops: [{ top, folders: [{ folder, bytes }] }] }, /storage/lab/folders).
export function entrySize(entry, row, inside) {
  if (!entry.top) return (row?.folder_bytes || {})[entry.name] ?? null
  const t = (inside?.tops || []).find((x) => x.top === entry.top)
  const f = (t?.folders || []).find((x) => x.folder === entry.sub || String(x.folder || '').split('/').pop() === entry.sub)
  return f ? f.bytes ?? null : null
}

// The copy's picks as they are, with these folders added in that root.
export function withAdded(copy, root, ids) {
  const picks = picksOf(copy)
  const p = picks[root] || { files: false, folders: [] }
  return { ...picks, [root]: { ...p, folders: [...new Set([...p.folders, ...ids])].sort() } }
}

// What a move would take, against the room there: { bytes, fits, words }.
export function roomWords(bytes, available, fmt) {
  if (available == null) return { bytes, fits: null, words: `${fmt(bytes)} to copy; the room there isn't known.` }
  const fits = bytes <= available
  return { bytes, fits, words: fits ? `${fmt(bytes)} to copy; ${fmt(available - bytes)} would be left free there.`
    : `${fmt(bytes)} to copy, but only ${fmt(available)} is free there: pick fewer folders.` }
}
