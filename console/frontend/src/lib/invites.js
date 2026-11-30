// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// Inviting someone to set their own Console password (fix 151). The link
// carries its token after a "#": a browser never sends that part to the
// server, so it reaches the Console only when the page posts it.
// No JSX: node --test reads it.

export const inviteLink = (origin, token) => `${String(origin || '').replace(/\/+$/, '')}/welcome#${token}`

// The token in a page's address ("#abc"), or '' when there isn't one.
export const tokenFromHash = (hash) => {
  const t = String(hash || '').replace(/^#/, '').trim()
  return /^[A-Za-z0-9_-]{16,}$/.test(t) ? t : ''
}

// "until Mon 7 Dec, 09:00", from the server's local ISO time.
export function untilWords(iso) {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  const day = d.toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' })
  const time = d.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })
  return `until ${day}, ${time}`
}

// What to tell the person setting their password, or '' when it may be sent.
export function passwordProblem(password, again, min = 12) {
  if (!password) return ''
  if (password.length < min) return `At least ${min} characters (${password.length} so far).`
  if (again && again !== password) return "The two don't match."
  return ''
}

// The message an administrator copies, with the link in it.
export function inviteMessage(name, link, until) {
  return `${name}: this link lets you set your password for the NØMAÐ Console. It works once, ${until}.\n${link}`
}
