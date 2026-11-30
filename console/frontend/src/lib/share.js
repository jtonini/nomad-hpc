// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// A lab's share of each cluster (fix 83, nomad 1.30.0): what the page draws
// from /api/v1/lab/share, kept apart so it can be tested without a browser.

export const WHERE_LABEL = {
  own_condo: 'Its own condo',
  shared: 'Shared nodes',
  other_condos: "Other labs' condos",
}

// The parts of a bar of capacity (each in % of it, summing to 100 at most):
// the lab's, a partner lab's (on a condo two labs share), everyone else's,
// and what was left idle; where days of others' figures are left out (they
// rested on too few people: nomad 1.30.0), idle isn't given, and the rest of
// the bar is "not shown". Jobs recorded for more than the nodes' hours in
// service (on drained or unread nodes) are scaled to fit.
export function segments(row) {
  const cap = row?.capacity_core_hours || 0
  if (!cap) return []
  const lab = row.lab_core_hours || 0
  const partners = row.partners_core_hours || 0
  const others = Math.max(0, (row.others_core_hours || 0) - partners)
  const used = lab + partners + others
  const scale = used > cap ? cap / used : 1
  const parts = [
    { key: 'lab', pct: (100 * lab * scale) / cap },
    { key: 'partners', pct: (100 * partners * scale) / cap },
    { key: 'others', pct: (100 * others * scale) / cap },
  ]
  const restPct = Math.max(0, 100 - parts.reduce((a, s) => a + s.pct, 0))
  const rest = row.idle_pct == null && row.others_left_out_days ? 'rest' : 'idle'
  return [...parts, { key: rest, pct: restPct }].filter((s) => s.pct > 0.05)
}

// How the lab is named: "Your lab" to its PI, "The lab" to its research
// assistant and to staff.
export const whoOf = (lab) => (lab?.as === 'pi' ? 'Your lab' : 'The lab')

// The trend's points for the chart: a short date for each step.
export function trendPoints(trend) {
  return (trend || []).map((b) => {
    const d = new Date(b.from)
    // A day's worth: a step of several days (the last one may be shorter) as its average day.
    const per = b.days > 0 ? b.days : 1
    const v = (x) => (x == null ? null : x / per)
    return {
      label: Number.isNaN(d.getTime()) ? b.from : d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' }),
      lab: v(b.lab_core_hours || 0),
      others: v(b.others_core_hours),
      capacity: v(b.capacity_core_hours || 0),
      // with a condo of its own (fix 83): the lab on it and elsewhere, against what it could run
      labOwn: v(b.lab_own_core_hours ?? null),
      labElsewhere: b.lab_own_core_hours == null ? null : v(Math.max(0, (b.lab_core_hours || 0) - b.lab_own_core_hours)),
      ownCapacity: v(b.own_capacity_core_hours ?? null),
      leftOut: b.others_left_out_days || 0,
    }
  })
}

// The clusters worth a card: those the lab ran on in the window first (most
// core-hours first), then the rest by name.
export function clustersInOrder(clusters) {
  const ran = (c) => c?.total?.lab_core_hours || 0
  return [...(clusters || [])].sort((a, b) => (ran(b) - ran(a)) || String(a.label).localeCompare(String(b.label)))
}

// The clusters the lab used (ran or waited there), in order, and those it didn't (one line, fix 84).
export function splitClusters(clusters) {
  const used = []
  const unused = []
  for (const c of clustersInOrder(clusters)) {
    const ran = (c?.total?.lab_core_hours || 0) > 0 || (c?.waits?.lab?.jobs || 0) > 0
    ;(ran ? used : unused).push(c)
  }
  return { used, unused }
}
