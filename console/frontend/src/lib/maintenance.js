// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// Declared maintenance, said on the pages (fix 93, nomad 1.37.0): the
// windows /api/maintenance answers ({site, status: now|grace|coming, start,
// until, ends, held_until, reason, by?}), and how each is put in words. No
// JSX here: node --test reads it as it is.

const DAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
export const HUB = 'hub'

// A local time as nomad keeps it ("2026-11-12T18:00:00") for a person: "Thu 12 Nov 18:00"; "18:00"
// when that is today (now: the same form, or a Date).
export function when(iso, now) {
  const m = /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})/.exec(String(iso || ''))
  if (!m) return String(iso || '')
  const [y, mo, d, h, mi] = m.slice(1).map(Number)
  const day = new Date(y, mo - 1, d)
  const n = now instanceof Date ? now : null
  const today = n ? n.getFullYear() === y && n.getMonth() === mo - 1 && n.getDate() === d
    : String(now || '').slice(0, 10) === `${m[1]}-${m[2]}-${m[3]}`
  const clock = `${String(h).padStart(2, '0')}:${String(mi).padStart(2, '0')}`
  return today ? clock : `${DAYS[day.getDay()]} ${d} ${MONTHS[mo - 1]} ${clock}`
}

// The windows by site, the one that matters now for each: running, else just over (alerts still held).
export function bySite(windows) {
  const out = {}
  for (const w of Array.isArray(windows) ? windows : []) {
    if (!w || !w.site || (w.status !== 'now' && w.status !== 'grace')) continue
    if (!out[w.site] || w.status === 'now') out[w.site] = w
  }
  return out
}

// How a site is named in a sentence: the hub is this Console's own machine.
export function siteName(site) {
  return site === HUB ? 'This Console (the hub)' : site
}

// A site's window in a few words, beside its name: "in maintenance until Thu 12 Nov 18:00 (OS patches)".
export function tagText(w, now) {
  if (!w) return ''
  const why = w.reason ? ` (${w.reason})` : ''
  if (w.status === 'grace') return `maintenance ended ${when(w.ends, now)}: coming back${why}`
  if (w.status === 'coming') return `maintenance from ${when(w.start, now)} until ${when(w.until, now)}${why}`
  return `in maintenance until ${when(w.until, now)}${why}`
}

// The line at the top of every page for one window.
export function bannerLine(w, now) {
  const name = siteName(w.site)
  const why = w.reason ? `: ${w.reason}` : ''
  if (w.status === 'coming') {
    return `${name}: maintenance from ${when(w.start, now)} until ${when(w.until, now)}${why}`
  }
  if (w.status === 'grace') return `${name}: its maintenance ended ${when(w.ends, now)}, and it is coming back${why}`
  return `${name} is in maintenance until ${when(w.until, now)}${why}`
}

// The windows a banner says: running and just over first, then coming, each site once per kind.
export function bannerWindows(windows) {
  const order = { now: 0, grace: 1, coming: 2 }
  return (Array.isArray(windows) ? windows : [])
    .filter((w) => w && w.site && w.status in order)
    .sort((a, b) => order[a.status] - order[b.status] || String(a.start).localeCompare(String(b.start))
      || String(a.site).localeCompare(String(b.site)))
}
