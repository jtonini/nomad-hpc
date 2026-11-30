// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// The site's words in a sentence (fix 152, lib/words.js): <Username />,
// <Username start />, <Username many />, <Staff start />. From nomad.toml's
// [console.branding] username_word and staff; "username" and "Research
// Computing staff" by default.
import { useWords } from '@/hooks/useWords'
import { cap, plural } from '@/lib/words'

export function Username({ start = false, many = false }) {
  const w = useWords()
  const word = many ? plural(w.username) : w.username
  return start ? cap(word) : word
}

export function Staff({ start = false }) {
  const w = useWords()
  return start ? cap(w.staff) : w.staff
}
