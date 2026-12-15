// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// A workstation's line under its name in a list (1.83.0): how it was at its
// latest reading, so the list says more than "online" -- who is on it, its
// cores busy, its memory in use. Nothing for a machine off, or not read lately.

const gb = (mb) => {
  const g = mb / 1024
  return g >= 10 ? Math.round(g) : Math.round(g * 10) / 10
}

export function machineLine(ws, lateHours = 2) {
  if (!ws || ws.status === 'offline') return ''
  if (ws.age_hours != null && ws.age_hours > lateHours) return ''
  const bits = []
  const on = ws.users_logged_in
  if (on != null) bits.push(on === 0 ? 'no one logged in' : `${on} logged in`)
  if (ws.cpu_count && ws.cpu_idle_pct != null) {
    const busy = Math.max(0, Math.min(ws.cpu_count, Math.round(ws.cpu_count * (100 - ws.cpu_idle_pct) / 100)))
    bits.push(`${busy} of ${ws.cpu_count} cores busy`)
  }
  if (ws.memory_total_mb && ws.memory_used_mb != null) {
    bits.push(`${gb(ws.memory_used_mb)} of ${gb(ws.memory_total_mb)} GB memory in use`)
  }
  return bits.join(' · ')
}
