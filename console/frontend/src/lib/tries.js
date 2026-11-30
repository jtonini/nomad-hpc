// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
//
// Whether licensed programs run on the lab machines (fix 141, nomad 1.59.0's
// nomad licenses tries): a tiny job with each install of each program, on each
// lab machine, twice a day. One group is a program's install: the machines it
// runs on, and those it doesn't with why.

// A machine as the pages name it: its short name.
export function shortName(machine) {
  return String(machine || '').split('.')[0]
}

// "runs on 18 of 19"
export function runsWords(group) {
  const runs = (group.runs || []).length
  const all = runs + (group.not || []).length
  return all ? `runs on ${runs} of ${all}` : 'not tried yet'
}

// The machines it doesn't run on, grouped by why, the most first:
// [{verb, reason, machines: [short names], since}].
export function reasonsOf(group) {
  const by = new Map()
  for (const n of group.not || []) {
    const key = `${n.result}\u0000${n.reason || ''}`
    if (!by.has(key)) {
      by.set(key, { verb: n.result === 'nostart' ? "doesn't start on" : "doesn't run on",
                    reason: n.reason || n.result, machines: [], since: null })
    }
    const g = by.get(key)
    g.machines.push(shortName(n.machine))
    if (n.since && (!g.since || n.since < g.since)) g.since = n.since
  }
  return [...by.values()]
    .map((g) => ({ ...g, machines: g.machines.sort() }))
    .sort((a, b) => b.machines.length - a.machines.length || a.reason.localeCompare(b.reason))
}

// Everything runs where it was tried.
export function allRun(groups) {
  return (groups || []).every((g) => !(g.not || []).length)
}
