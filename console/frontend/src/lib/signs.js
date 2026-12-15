// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// The menu's signs (nomad 1.82.0), in words: the counts /api/home/signs
// gives, the caller's own, said in two or three words beside a menu item.
// `you`: something waits for this person (amber); otherwise only news (grey).
// Nothing to say, no sign: the usual state is quiet (the page rules).

const n = (v) => (Number.isFinite(v) && v > 0 ? v : 0)

const WORDS = {
  // Home: their jobs now.
  jobs: (c) => (n(c.running) ? { text: `${c.running} running`, you: false }
    : n(c.waiting) ? { text: `${c.waiting} waiting`, you: false } : null),
  // My storage: a backup of theirs late, or with a problem.
  storage: (c) => (n(c.late) ? { text: 'backup late', you: true }
    : n(c.problems) ? { text: 'backup problem', you: true } : null),
  // My accounts: their asks still open.
  accounts: (c) => (n(c.open) ? { text: `${c.open} asked`, you: false } : null),
  // Members: their lab's people's own asks, for the PI to approve.
  approve: (c) => (n(c.waiting) ? { text: `${c.waiting} to approve`, you: true } : null),
  // Ask: an answer to read; for staff, requests waiting for an answer.
  help: (c) => (n(c.answered) ? { text: c.answered === 1 ? '1 answer' : `${c.answered} answers`, you: true }
    : n(c.waiting) ? { text: `${c.waiting} waiting`, you: true } : null),
  // Staff: critical alerts now; policy-watch findings in the latest sweep; licences ending soon.
  alerts: (c) => (n(c.critical) ? { text: `${c.critical} critical`, you: true } : null),
  watch: (c) => (n(c.now) ? { text: `${c.now} now`, you: true } : null),
  licenses: (c) => (n(c.soon) ? { text: `${c.soon} ending`, you: true } : null),
}

// The sign for a menu item's key, from the answer's signs: { text, you } or null.
export function signOf(key, signs) {
  const c = key && signs ? signs[key] : null
  if (!c || typeof c !== 'object' || !WORDS[key]) return null
  return WORDS[key](c)
}

// What a sign says to a screen reader, after the item's name.
export const signLabel = (s) => (s ? `, ${s.text}` : '')
