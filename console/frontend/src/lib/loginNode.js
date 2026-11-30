// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// A person's own heavy use of a login node, as nomad 1.38 tells it
// (/api/edu/me's login_node: {days, findings, more}), put in words for My
// activity and Home (fix 95). No JSX here: node --test reads it as it is.

const DAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

// A local time as nomad gives it ("2026-11-09T14:10") as a Date; null when it isn't one.
export function parse(iso) {
  const m = /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})/.exec(String(iso || ''))
  if (!m) return null
  const [y, mo, d, h, mi] = m.slice(1).map(Number)
  return new Date(y, mo - 1, d, h, mi)
}

// How long: "45 min", "1 h 20 min", "3 h".
export function span(minutes) {
  const n = Math.max(0, Math.round(Number(minutes) || 0))
  if (n < 60) return `${n} min`
  const h = Math.floor(n / 60)
  const m = n % 60
  return m ? `${h} h ${m} min` : `${h} h`
}

// When it began, for a person: "today 14:10", "yesterday 9:05", "Mon 9 Nov 14:10".
export function when(iso, now = new Date()) {
  const t = parse(iso)
  if (!t) return String(iso || '')
  const clock = `${t.getHours()}:${String(t.getMinutes()).padStart(2, '0')}`
  const day = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime()
  const diff = Math.round((day(now) - day(t)) / 86400000)
  if (diff === 0) return `today ${clock}`
  if (diff === 1) return `yesterday ${clock}`
  return `${DAYS[t.getDay()]} ${t.getDate()} ${MONTHS[t.getMonth()]} ${clock}`
}

// How much it used: "1.6 cores", "20 GB", "4.2 cores, 40 GB"; "" when neither was measured.
export function size(f) {
  const parts = []
  if (f?.cores) parts.push(`${f.cores} core${f.cores === 1 ? '' : 's'}`)
  if (f?.memory_gb) parts.push(`${f.memory_gb} GB`)
  return parts.join(', ')
}

// The line under a finding's title: what, where, when, how long, how much.
export function line(f, now = new Date()) {
  const what = f?.program || 'your programs'
  const s = size(f)
  return `${what} on ${f?.site || 'a login node'}, ${when(f?.started, now)}, for ${span(f?.minutes)}`
    + (s ? ` (${s})` : '') + (f?.ongoing ? ', still going at the last reading' : '')
}

// A finding's "better way" lines, each marked as a command to copy or a sentence.
export function steps(f) {
  return (Array.isArray(f?.better) ? f.better : []).map((text) => ({
    text, command: /^(srun|sbatch|salloc)\s/.test(String(text)),
  }))
}

// The findings to mention on Home: those that ended within `days` (7), newest first.
export function recent(summary, now = new Date(), days = 7) {
  const found = Array.isArray(summary?.findings) ? summary.findings : []
  const since = now.getTime() - days * 86400000
  return found.filter((f) => {
    const t = parse(f.last_seen)
    return t && t.getTime() >= since
  })
}

// Whether there is anything to show at all.
export function hasFindings(summary) {
  return Array.isArray(summary?.findings) && summary.findings.length > 0
}
