// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// A name for a new file that isn't taken (fix 81): water.sh is there, so
// water-2.sh (then -3 ...); run.sh, run-2.sh; a name with no ending gets
// the number at its end. Only the last ending counts (a.tar.gz: a.tar-2.gz).
// No JSX here: node --test reads it as it is.

export function freeName(name, taken) {
  if (!name || !taken || !taken.has(name)) return name
  const dot = name.lastIndexOf('.')
  const [stem, ending] = dot > 0 ? [name.slice(0, dot), name.slice(dot)] : [name, '']
  for (let i = 2; i < 1000; i += 1) {
    const n = `${stem}-${i}${ending}`
    if (!taken.has(n)) return n
  }
  return name
}
