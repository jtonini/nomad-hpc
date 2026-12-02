// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// The site's settings the pages use, asked once from /api/branding (it answers
// before signing in): the size units (fix 136), the site's words (fix 152) and
// where staff start (nomad 1.68.4). The answer, a promise, once asked.
import { setSiteUnits } from '@/lib/units'
import { setSiteWords } from '@/lib/words'
import { setSiteStart } from '@/lib/startPage'

let asking = null

export function askSite() {
  if (asking) return asking
  if (typeof fetch === 'undefined') return Promise.resolve()
  asking = fetch('/api/branding').then((r) => (r.ok ? r.json() : null))
    .then((d) => { setSiteUnits(d?.size_units); setSiteWords(d?.words); setSiteStart(d?.staff_start) })
    .catch(() => { setSiteStart(null) /* the defaults, then */ })
  return asking
}
