// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// The site's settings the pages use, asked once from /api/branding (it answers
// before signing in): the size units (fix 136) and the site's words (fix 152).
import { setSiteUnits } from '@/lib/units'
import { setSiteWords } from '@/lib/words'

let asked = false

export function askSite() {
  if (asked || typeof fetch === 'undefined') return
  asked = true
  fetch('/api/branding').then((r) => (r.ok ? r.json() : null))
    .then((d) => { setSiteUnits(d?.size_units); setSiteWords(d?.words) })
    .catch(() => { /* the defaults, then */ })
}
