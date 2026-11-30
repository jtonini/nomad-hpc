// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// Licenses (fix 137, nomad 1.56.0): what the Licenses page and Home's line
// say of each license, from GET /api/licenses. No JSX.

export const KIND_WORDS = {
  posit: "Posit's license-manager",
  flexlm: 'a FlexLM license file',
  gurobi: 'a Gurobi license file',
  cert: 'a web certificate',
  command: 'a command',
  date: 'a date typed in',
}

// Each license in one group, the most pressing first.
export const GROUPS = [
  { key: 'renew', title: 'To renew', note: 'Ended, or ends within {soon} days.' },
  { key: 'unread', title: "Can't be read", note: "nomad couldn't read when these end: the reason is under each." },
  { key: 'later', title: 'Later', note: '' },
  { key: 'never', title: 'No end date', note: 'Perpetual licenses, listed so they are known.' },
  { key: 'stopped', title: 'Not being renewed', note: 'Listed, never reminded (renew = false in its entry).' },
]

export function groupOf(r) {
  if (!r.renew || r.state === 'not renewing') return 'stopped'
  if (r.state === 'ended' || r.state === 'soon') return 'renew'
  if (r.problem || r.stale || r.state === 'unknown') return 'unread'
  if (r.state === 'no end') return 'never'
  return 'later'
}

export function grouped(rows) {
  const out = Object.fromEntries(GROUPS.map((g) => [g.key, []]))
  for (const r of rows || []) out[groupOf(r)].push(r)
  return GROUPS.map((g) => ({ ...g, rows: out[g.key] })).filter((g) => g.rows.length)
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const two = (n) => String(n).padStart(2, '0')

// "18 Nov 14:00" (this year), "18 Nov 2025" (another), from nomad's local ISO time
export function whenRead(iso, now = new Date()) {
  const m = String(iso || '').match(/^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2}))?/)
  if (!m) return ''
  const [, y, mo, d, hh, mm] = m
  const day = `${Number(d)} ${MONTHS[Number(mo) - 1]}`
  if (Number(y) !== now.getFullYear()) return `${day} ${y}`
  return hh != null ? `${day} ${hh}:${mm}` : day
}

// "Mon 23 Nov 2026" from "2026-11-23T08:00"
export function endDay(iso) {
  const m = String(iso || '').match(/^(\d{4})-(\d{2})-(\d{2})/)
  if (!m) return ''
  const d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]))
  return `${['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'][d.getDay()]} ${Number(m[3])} ${MONTHS[Number(m[2]) - 1]} ${m[1]}`
}

// The badge: { big, small, tone } -- "5" "days left", "Ended" "360 days ago", "No end", "Not known"
export function badge(r) {
  if (r.days == null) return r.never ? { big: 'No end', small: '', tone: 'calm' } : { big: '?', small: 'not known', tone: 'warn' }
  const tone = !r.renew ? 'calm' : r.days < 0 || r.days <= 7 ? 'bad' : r.days <= 30 ? 'warn' : 'calm'
  if (r.days < 0) return { big: 'Ended', small: `${-r.days} day${r.days === -1 ? '' : 's'} ago`, tone }
  if (r.days === 0) return { big: 'Today', small: 'ends today', tone }
  return { big: String(r.days), small: `day${r.days === 1 ? '' : 's'} left`, tone }
}

// "Posit Workbench (interactive1) ends in 5 days": the line Home shows staff, and how many more.
export function homeLine(data) {
  const rows = data?.licenses || []
  const urgent = rows.filter((r) => groupOf(r) === 'renew')
  const unread = rows.filter((r) => groupOf(r) === 'unread')
  const first = urgent[0] || unread[0]
  if (!first) return null
  const who = `${first.name} (${first.site})`
  let text
  if (groupOf(first) === 'renew') {
    text = first.days < 0 ? `${who} ended ${-first.days} day${first.days === -1 ? '' : 's'} ago`
      : first.days === 0 ? `${who} ends today`
        : `${who} ends in ${first.days} day${first.days === 1 ? '' : 's'}`
  } else {
    text = `nomad can't read when ${who} ends`
  }
  return { text, more: urgent.length + unread.length - 1, tone: badge(first).tone }
}

// "60, 30, 14, 7 and 1"
export function daysList(days) {
  const d = (days || []).map(String)
  if (d.length <= 1) return d.join('')
  return `${d.slice(0, -1).join(', ')} and ${d[d.length - 1]}`
}
