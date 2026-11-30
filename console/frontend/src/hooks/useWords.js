// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// The site's words (fix 152, lib/words.js): { username, staff }, from
// nomad.toml's [console.branding], asked once for every page.
import { useEffect, useState } from 'react'
import { onWords, words } from '@/lib/words'
import { askSite } from '@/hooks/siteSettings'

export function useWords() {
  const [now, setNow] = useState(words)
  useEffect(() => {
    askSite()
    const off = onWords(() => setNow(words()))
    setNow(words())
    return off
  }, [])
  return now
}
