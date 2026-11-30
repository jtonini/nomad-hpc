// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// The Sites page's rows, and the old database switcher (fix 94). No JSX
// here: node --test reads it as it is.

// How a site's last sync reads on its row: 'ok' (within the hour, no error),
// 'late' (within a day), 'down' (longer, never, or an error), or
// 'maintenance' when it is not ok and the site is in a declared window or
// the hour after it (nomad maintenance, 1.37): then grey, not red. A site
// that syncs fine during its window stays green: that is still true.
export function syncState(site, window) {
  const h = site?.hours_since_success
  if (h != null && h <= 1 && !site?.error) return 'ok'
  if (window && (window.status === 'now' || window.status === 'grace')) return 'maintenance'
  if (h != null && h <= 24) return 'late'
  return 'down'
}

// The next window coming for each site (the soonest), from /api/maintenance:
// a row says it before it starts.
export function comingBySite(windows) {
  const out = {}
  for (const w of Array.isArray(windows) ? windows : []) {
    if (!w || !w.site || w.status !== 'coming') continue
    if (!out[w.site] || String(w.start) < String(out[w.site].start)) out[w.site] = w
  }
  return out
}

// Whether the Console has another database to switch to (/api/clusters/
// available: "local" and the clusters added on the old Clusters page). With
// none, the header's picker and the Sites page's link to that page are not
// shown: the hub's sync replaced them. One switched to already is always a
// reason to show the picker, to switch back.
export function otherSources(available, active) {
  const others = (Array.isArray(available) ? available : []).filter((c) => c && c.id && c.id !== 'local')
  return others.length > 0 || Boolean(active && active.id && active.id !== 'local')
}
