// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// Tab completion (nomad 1.81.1), wherever the Console has a box for a path or
// for a name it knows (a folder, a partition, a lab, a person, a node...). As
// in a shell: one that fits is finished; several go as far as they share, and
// are offered to pick from; none says so. What a box completes from is the
// page's own: what it shows already, or a folder read as the person.
import { completeParts, completeWith } from './upload.js'

const SEP = /[\s,]/

// From a list of names. ``many``: the box takes several, separated by commas
// or spaces ("kim, lee"): the last one is finished. A name fits when it starts
// with what is typed (any case), else when one of its words does ("ames" for
// "Robin Ames"). Answers { value, choices: [{ label, value }], note }.
export function completeFrom(options, text, { many = false } = {}) {
  const t = String(text ?? '')
  let cut = 0
  if (many) for (let i = t.length - 1; i >= 0; i -= 1) if (SEP.test(t[i])) { cut = i + 1; break }
  const head = t.slice(0, cut)
  const part = many ? t.slice(cut) : t.trim()
  const low = part.toLowerCase()
  const names = [...new Set((options || []).map((o) => String(o ?? '').trim()).filter(Boolean))]
  let matches = names.filter((n) => n.toLowerCase().startsWith(low))
  let fromStart = true
  if (!matches.length && low) {
    matches = names.filter((n) => n.toLowerCase().split(/[\s,._@-]+/).some((w) => w.startsWith(low)))
    fromStart = false
  }
  matches.sort((a, b) => a.localeCompare(b))
  if (!matches.length) return { note: part ? `Nothing here starts with “${part}”.` : 'Nothing to finish here.' }
  if (matches.length === 1) return { value: head + matches[0] }
  let value
  if (fromStart) {
    let common = matches[0]
    for (const m of matches.slice(1)) {
      let i = 0
      while (i < common.length && i < m.length && common[i].toLowerCase() === m[i].toLowerCase()) i += 1
      common = common.slice(0, i)
    }
    if (common.length > part.length) value = head + common
  }
  return { value, choices: matches.map((m) => ({ label: m, value: head + m })) }
}

// A folder's path: ``read(dir)`` gives the folder's listing as the server
// does ({ ok, entries } or { ok: false, error }). Folders end in "/", so the
// next Tab goes on inside.
export async function completePath(text, here, home, read) {
  const parts = completeParts(text, here, home)
  if (!parts) return {}
  let got
  try {
    got = await read(parts.dir)
  } catch (err) {
    got = { ok: false, error: err.message }
  }
  if (!got?.ok) return { note: `${parts.dir}: ${got?.error || 'it could not be read.'}`, error: true }
  const names = (got.entries || []).filter((x) => x.kind === 'folder' || x.kind === 'link').map((x) => x.name)
  const { matches, common } = completeWith(names, parts.part)
  if (!matches.length) {
    return { note: parts.part ? `No folder in ${parts.dir} starts with “${parts.part}”.` : `No folders in ${parts.dir}.` }
  }
  if (matches.length === 1) return { value: `${parts.prefix}${matches[0]}/` }
  return {
    value: common.length > parts.part.length ? `${parts.prefix}${common}` : undefined,
    choices: matches.map((m) => ({ label: m, value: `${parts.prefix}${m}/` })),
  }
}

// Whether a key press is a Tab to finish with: Tab alone, something typed,
// the caret at its end (else Tab moves on, as usual).
export function isFinishingTab(e) {
  if (e.key !== 'Tab' || e.shiftKey || e.altKey || e.ctrlKey || e.metaKey) return false
  const el = e.currentTarget || e.target
  const v = String(el?.value ?? '')
  return Boolean(v.trim()) && el.selectionStart === v.length && el.selectionEnd === v.length
}
