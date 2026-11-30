// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// PIs' names in the emails (fix 147): the words on staff's Labs for what
// GET /api/v1/lab/check/names gives (each lab's PIs, their names and how the
// lab check's emails and the account request letters greet them).

// Those without a name first (they are what to fill in), then by NetID.
export function sortPis(pis) {
  return [...(pis || [])].sort((a, b) => (Boolean(a.name) - Boolean(b.name)) || a.netid.localeCompare(b.netid))
}

// One line: how many have a name, and how the rest are greeted.
export function summaryWords(pis, unnamed = 'Dear colleague,') {
  const n = (pis || []).length
  if (!n) return null
  const named = pis.filter((p) => p.name).length
  if (named === n) return n === 1 ? 'The PI has a name.' : n === 2 ? 'Both PIs have a name.' : `All ${n} PIs have a name.`
  const rest = n - named
  return `${named} of ${n} PIs have a name; the emails greet ${rest === 1 ? 'the other one' : `the other ${rest}`} ` +
    `"${unnamed}".`
}

// Where a name comes from, when it isn't written in nomad.toml.
export function fromWords(p) {
  return p?.name && p.from === 'account' ? 'from their account' : null
}

// What a change did, from POST /api/v1/lab/check/name's answer.
export function savedWords(netid, res) {
  if (!res?.changes?.length) return `${netid}: nothing to change, nomad.toml already says so.`
  return `${netid}: the emails now say "${res.greeting}".` +
    (res.backup ? ` A copy of nomad.toml from before: ${res.backup}` : '')
}
