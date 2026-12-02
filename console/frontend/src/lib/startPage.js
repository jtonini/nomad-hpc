// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// Where the Console's own address (/) takes a person (nomad 1.68.4): Home,
// their own work, for everyone but staff; staff's is the site's choice,
// nomad.toml's [console] staff_start: "overview" (the clusters, the default)
// or "home" (their own work, as everyone else). It comes from /api/branding.
// No JSX: node --test reads it.

let staffStart = null                 // null: /api/branding hasn't answered yet

export function setSiteStart(value) {
  staffStart = value === 'home' ? '/home' : '/dashboard'
}

export function startKnown() {
  return staffStart !== null
}

export function startPath(staff, site = staffStart) {
  return staff ? (site || '/dashboard') : '/home'
}
