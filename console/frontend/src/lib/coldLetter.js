// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// Write to them (fix 138, nomad 1.57.0): what the box and the list say about
// the email to someone about their data unchanged for a year. No JSX.

const DAY = 86400000

// "2026-11-18T15:31:02" -> "18 Nov"
export function shortDay(iso) {
  const m = String(iso || '').match(/^(\d{4})-(\d{2})-(\d{2})/)
  if (!m) return ''
  return `${Number(m[3])} ${['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][Number(m[2]) - 1]}`
}

// On a row: "written 18 Nov by olive" / "written twice, last 18 Nov by olive" / "".
export function writtenWords(last) {
  if (!last?.at) return ''
  const times = last.count > 1 ? (last.count === 2 ? 'twice, last ' : `${last.count} times, last `) : ''
  return `written ${times}${shortDay(last.at)} by ${last.by}`
}

// The list's nudge: "no change 34 days after: write again" (null when not due).
export function againWords(again, now = new Date()) {
  if (!again?.at) return null
  const t = new Date(String(again.at).replace(' ', 'T'))
  const days = Number.isNaN(t.getTime()) ? null : Math.floor((now - t) / DAY)
  return `${days != null ? `still there ${days} days after` : 'still there since'} the last email: write again`
}

// The addresses typed: "a@x.edu, b@x.edu; c" -> ["a@x.edu", "b@x.edu", "c"]
export function splitAddresses(text) {
  return String(text || '').split(/[,;\n]/).map((s) => s.trim()).filter(Boolean)
}

// The answer, in a line: "Sent to kim@x.edu, copy pat@x.edu and hpc@x.edu. REQ-0001 is now contacted."
export function sentWords(out) {
  if (!out) return ''
  const list = (a) => (a.length <= 1 ? a.join('') : `${a.slice(0, -1).join(', ')} and ${a[a.length - 1]}`)
  const cases = out.cases || []
  return `Sent to ${list(out.to || [])}${out.cc?.length ? `, copy ${list(out.cc)}` : ''}.`
    + (cases.length ? ` ${list(cases)} ${cases.length === 1 ? 'is' : 'are'} now contacted.` : '')
}

// Only a member's storage line that speaks of unchanged data offers Write to them.
export const offersLetter = (item) => item?.kind === 'data' && /unchanged/.test(item?.says || '')
