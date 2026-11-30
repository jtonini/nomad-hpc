// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// Where it starts soonest (fix 80): the partitions fastest first. Those you
// may use come first: those Slurm would start now, then by when it would
// start them, then "later" (Slurm can't say when), then those it couldn't be
// asked about; those you may not use come last, in the same order. Ties:
// nomad's pick first, then the shorter usual wait, then the site's order
// (the order nomad gives them in). No JSX here: node --test reads it as it is.

const at = (s) => {
  if (!s) return null
  const t = Date.parse(s)
  return Number.isNaN(t) ? null : t
}

// 0 now, 1 a time Slurm gave, 2 later, 3 nothing known
export function startGroup(r) {
  if (r?.error) return 3
  if (r?.soon) return 0
  if (at(r?.start) == null) return 3
  return r.later ? 2 : 1
}

export function fastestFirst(rows) {
  return (rows || []).map((r, i) => [r, i]).sort(([a, i], [b, j]) => {
    const allowed = (a.allowed ? 0 : 1) - (b.allowed ? 0 : 1)
    if (allowed) return allowed
    const ga = startGroup(a)
    const gb = startGroup(b)
    if (ga !== gb) return ga - gb
    if (ga === 1 || ga === 2) {
      const d = at(a.start) - at(b.start)
      if (d) return d
    }
    const pick = (a.recommended ? 0 : 1) - (b.recommended ? 0 : 1)
    if (pick) return pick
    const wa = a.usual_wait_s
    const wb = b.usual_wait_s
    if ((wa == null) !== (wb == null)) return wa == null ? 1 : -1
    if (wa != null && wa !== wb) return wa - wb
    return i - j
  }).map(([r]) => r)
}
