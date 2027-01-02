// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// My lab > Storage, "Save to NAS…" (nomad 1.94.0; "Move to…" before 1.98.0): a line of the lab's data in a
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
// A folder copied once (1.98.0): when it was picked, and when a copy of it went well; and
// its last copy (1.99.0: whole or not, one going on), for Set aside.
const onceBits = (f) => ({
  ...(f.chosen && f.once ? { once: f.once, onceDone: f.once_done || null } : {}),
  ...(f.chosen && f.copied ? { copied: f.copied } : {}),
})

export function destinationsFor(row, copies, devices = []) {
  if (!row) return []
  const here = `${row.server}:${row.path}`
  const base = String(row.path || '').replace(/\/+$/, '')
  const mine = new Set((devices || []).map((d) => d.server))
  const names = new Set(row.folders || [])
  const out = []
  for (const c of copies || []) {
    if (c.on !== here) continue
    if (mine.size && !mine.has(nasOf(c))) continue
    for (const root of c.roots || []) {
      if (root.error) continue
      let top = null
      let entries = []
      if (root.root === row.path) {
        entries = (root.folders || []).filter((f) => names.has(f.name))
          .map((f) => ({ id: f.id, name: f.name, sub: null, top: null, chosen: Boolean(f.chosen), ...onceBits(f) }))
      } else if (root.root.startsWith(`${base}/`)) {
        const rest = root.root.slice(base.length + 1)
        if (rest.includes('/') || !names.has(rest)) continue
        top = rest
        entries = (root.folders || [])
          .map((f) => ({ id: f.id, name: `${rest}/${f.name}`, sub: f.name, top: rest, chosen: Boolean(f.chosen), ...onceBits(f) }))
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
// ratio (1.97.3): how many times less room the lab's data takes on that NAS
// than its size (ZFS compression), when known: a copy bigger than the room
// that would fit once compressed "may fit" (fits: 'maybe').
export function roomWords(bytes, available, fmt, ratio = null) {
  if (available == null) return { bytes, fits: null, words: `${fmt(bytes)} to copy; the room there isn't known.` }
  const fits = bytes <= available
  if (fits) return { bytes, fits, words: `${fmt(bytes)} to copy; ${fmt(available - bytes)} would be left free there.` }
  if (ratio && ratio > 1.01 && bytes / ratio <= available) {
    return { bytes, fits: 'maybe', words: `${fmt(bytes)} to copy, ${fmt(available)} free there: it may fit, as your lab's data there takes ${ratio.toFixed(2)} times less space than its size (about ${fmt(bytes / ratio)}).` }
  }
  return { bytes, fits, words: `${fmt(bytes)} to copy, but only ${fmt(available)} is free there: pick fewer folders.` }
}

// -- Each folder its own NAS (1.95.0) ------------------------------------------------------
// A lab with more than one NAS splits a person's folders between them: each
// folder gets its own "Goes to". A folder sent to a NAS leaves the others it
// is on (it switches): the NAS it leaves keeps the copy it has, no longer
// updated. Nothing here removes a file anywhere.

export const destKey = (d) => `${d.copy.site}|${d.copy.nas}|${d.root}`

// The NAS a copy lands on, as the storage scans name it (1.96.0: its `nas`
// setting; the copy's own name before).
export const nasOf = (c) => c?.to || c?.nas

// One row per folder any destination offers, by its name ("ann", or
// "ann/runs" inside one): where it goes each night now, and where it may go.
// [{ name, entry, now: [key], offers: [{ key, nas, id }] }]
export function folderRows(dests) {
  const rows = new Map()
  for (const d of dests || []) {
    const key = destKey(d)
    for (const e of d.entries) {
      const r = rows.get(e.name) || { name: e.name, entry: e, now: [], offers: [] }
      r.offers.push({
        key, nas: nasOf(d.copy), id: e.id, once: e.once || null, onceDone: e.onceDone || null, canOnce: Boolean(d.copy.once),
        // Set aside (1.99.0): where to ask for it, and the folder's last copy
        site: d.copy.site, copyName: d.copy.nas, lead: d.copy.lead, root: d.root, copied: e.copied || null,
        canSetAside: Boolean(d.copy.set_aside), days: d.copy.set_aside_days || 30,
      })
      if (e.chosen) r.now.push(key)
      rows.set(e.name, r)
    }
  }
  return [...rows.values()].sort((a, b) => a.name.localeCompare(b.name))
}

// Set aside (1.99.0): the one NAS a row's folder is on, when its last copy there was whole and none
// is going on now (the gate checks again, and that nothing in it changed since), else null.
export function asideOffer(r) {
  if (r.now.length !== 1) return null
  const o = r.offers.find((x) => x.key === r.now[0])
  return o && o.canSetAside && o.copied?.ok && !o.copied.running ? o : null
}

// Where a row's "Goes to" starts: '' (only here), a destination, or 'keep'
// (two or more, as now).
export function startValue(r) {
  return r.now.length === 0 ? '' : r.now.length === 1 ? r.now[0] : 'keep'
}

// How often a row is copied (1.98.0): 'once', or 'night' (every night, as
// before); where it starts: as it is copied now, where it goes to one NAS.
export function startMode(r) {
  if (r.now.length !== 1) return 'night'
  return r.offers.find((o) => o.key === r.now[0])?.once ? 'once' : 'night'
}

// Whether "How often" can be chosen for a row going to key v: its copy knows
// copying once (its gate is 1.98.0 or later).
export function canOnce(r, v) {
  return Boolean(v && v !== 'keep' && r.offers.find((o) => o.key === v)?.canOnce)
}

// A folder inside another that goes somewhere goes with it: { name: key }
// for the rows covered by their folder's choice.
export function coveredBy(rows, values) {
  const whole = {}
  for (const r of rows) {
    if (r.name.includes('/')) continue
    const v = values[r.name] ?? startValue(r)
    if (v) whole[r.name] = v
  }
  const out = {}
  for (const r of rows) {
    const top = r.name.includes('/') ? r.name.split('/')[0] : null
    if (top && whole[top]) out[r.name] = whole[top]
  }
  return out
}

// What saving changes, by destination: { key: { add: [{ id, name }], drop: [{ id, name }] } },
// for the rows whose "Goes to" moved from where it started; with modes
// (1.98.0, { name: 'once' | 'night' }), also once: [...] and night: [...]
// for the folders there whose "How often" is set anew.
export function changesFor(rows, values, modes = {}) {
  const out = {}
  const at = (k) => (out[k] ||= { add: [], drop: [] })
  for (const r of rows) {
    const v = values[r.name] ?? startValue(r)
    if (v === 'keep' || v === '') continue
    const o = r.offers.find((x) => x.key === v)
    if (!o) continue
    // how often: only where the copy's gate knows copying once
    const m = modes[r.name] ?? startMode(r)
    if (!r.now.includes(v)) {
      at(v).add.push({ id: o.id, name: r.name })
      if (o.canOnce && m === 'once') (at(v).once ||= []).push({ id: o.id, name: r.name })
    } else if (o.canOnce && (o.once ? 'once' : 'night') !== m) {
      (at(v)[m] ||= []).push({ id: o.id, name: r.name })
    }
    for (const k of r.now) {
      if (k !== v) at(k).drop.push({ id: r.offers.find((x) => x.key === k).id, name: r.name })
    }
  }
  return out
}

// The saves those changes take, one per NAS copy (a copy may hold several
// copied folders), the ones that add first: a folder leaves a NAS only once
// its new one has it. [{ copy, roots: { root: { add, drop } }, adds }]
export function planSaves(dests, changes) {
  const by = new Map()
  for (const d of dests || []) {
    const c = changes[destKey(d)]
    if (!c || (!c.add.length && !c.drop.length && !c.once?.length && !c.night?.length)) continue
    const k = `${d.copy.site}|${d.copy.nas}`
    const s = by.get(k) || { copy: d.copy, roots: {}, adds: 0 }
    s.roots[d.root] = c
    s.adds += c.add.length
    by.set(k, s)
  }
  return [...by.values()].sort((a, b) => (b.adds > 0) - (a.adds > 0) || nasOf(a.copy).localeCompare(nasOf(b.copy)))
}

// The copy's picks with those folders added and dropped, root by root; the
// drops of folders named in skip (their new NAS didn't take them) kept.
export function withChanges(copy, roots, skip = new Set()) {
  const picks = picksOf(copy)
  for (const [root, c] of Object.entries(roots)) {
    const p = picks[root] || { files: false, folders: [] }
    const gone = new Set(c.drop.filter((x) => !skip.has(x.name)).map((x) => x.id))
    const folders = [...new Set([...p.folders, ...c.add.map((x) => x.id)])].filter((x) => !gone.has(x)).sort()
    // copied once (1.98.0): as before, with those set once added and those set every night taken off
    const once = new Set([...(p.once || []), ...(c.once || []).map((x) => x.id)])
    for (const x of c.night || []) once.delete(x.id)
    const kept = [...once].filter((x) => folders.includes(x)).sort()
    const { once: _was, ...rest } = p
    picks[root] = { ...rest, folders, ...(kept.length ? { once: kept } : {}) }
  }
  return picks
}

// How much newly goes to each NAS: { nas: bytes }.
export function goingTo(rows, values, sizeOf) {
  const out = {}
  for (const r of rows) {
    const v = values[r.name] ?? startValue(r)
    if (!v || v === 'keep' || r.now.includes(v)) continue
    const o = r.offers.find((x) => x.key === v)
    if (o) out[o.nas] = (out[o.nas] || 0) + (sizeOf(r.entry) || 0)
  }
  return out
}

// Save to NAS… opened from a lab's storage plan (1.97.3) with its suggestion
// set: each folder that goes nowhere yet (not inside another listed one),
// and can go to the suggested
// NAS, set to go there. Folders inside others go with theirs; a folder
// already going somewhere keeps that. { name: destination key }.
export function preferValues(rows, nas) {
  const out = {}
  if (!nas) return out
  const names = (rows || []).map((r) => r.name)
  for (const r of rows || []) {
    // a folder inside another listed one goes with it
    if (names.some((n) => n !== r.name && r.name.startsWith(`${n}/`)) || startValue(r) !== '') continue
    const offer = r.offers.find((o) => o.nas === nas)
    if (offer) out[r.name] = offer.key
  }
  return out
}
