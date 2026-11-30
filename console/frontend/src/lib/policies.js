// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// Help > Policies (fix 129): how a policy document is named on its card.

const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September',
  'October', 'November', 'December']

// "2026-09-01" -> "1 September 2026" (the date as written: no time zone).
export function dayWords(iso) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(iso || ''))
  if (!m) return ''
  const month = MONTHS[Number(m[2]) - 1]
  return month ? `${Number(m[3])} ${month} ${m[1]}` : ''
}

export function updatedWords(p) {
  const d = dayWords(p?.updated)
  return d ? `Updated ${d}` : (p?.kind === 'link' ? 'On another site' : '')
}

const KINDS = { pdf: 'PDF', html: 'Web page', markdown: 'Text', text: 'Text', link: 'Link' }
export function kindWords(kind) {
  return KINDS[kind] || ''
}

// What Read shows the document in.
export function viewerOf(kind) {
  if (kind === 'pdf') return 'pdf'
  if (kind === 'html') return 'html'
  if (kind === 'markdown' || kind === 'text') return 'text'
  return null
}
