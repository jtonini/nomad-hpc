// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// The site's own words (fix 152): what a username is called ("username" by
// default; "NetID" where a university says that) and who looks after the
// Console ("Research Computing staff" by default, or [support] team + "staff"),
// from nomad.toml's [console.branding] username_word and staff, through
// /api/branding. Nothing of one institution here. No JSX: node --test reads it.

export const DEFAULT_WORDS = Object.freeze({ username: 'username', staff: 'Research Computing staff' })
const MAX = 40
let site = { ...DEFAULT_WORDS }
const listeners = new Set()

function clean(value) {
  return typeof value === 'string' ? value.replace(/\s+/g, ' ').trim().slice(0, MAX) : ''
}

// The site's words, from /api/branding's "words"; anything missing keeps its default.
export function setSiteWords(given) {
  const next = {
    username: clean(given?.username) || DEFAULT_WORDS.username,
    staff: clean(given?.staff) || DEFAULT_WORDS.staff,
  }
  if (next.username === site.username && next.staff === site.staff) return
  site = next
  listeners.forEach((tell) => tell())
}

export function words() {
  return site
}

export function onWords(tell) {
  listeners.add(tell)
  return () => listeners.delete(tell)
}

// At the start of a sentence: "username" -> "Username"; "NetID" stays "NetID".
export function cap(text) {
  return text ? text[0].toUpperCase() + text.slice(1) : text
}

// More than one: "usernames", "NetIDs".
export function plural(text) {
  return /s$/i.test(text) ? text : `${text}s`
}
