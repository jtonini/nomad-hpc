// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// Sizes of disk space and files, one standard across the Console (fix 136).
// TB, GB, MB count in 1000s: as disks are sold, and as Macs and phones count.
// TiB, GiB, MiB count in 1024s: as du -h, df -h and zfs list count on the
// clusters (they print just "T" and "G"). The same space measures about 7%
// less in GiB than in GB, and 10% less in TiB than in TB. The site's default
// is nomad.toml's [console] size_units, "decimal" (TB, the default) or
// "binary" (TiB); a person's switch on the storage pages holds on every page,
// in this browser. Memory isn't counted here: it is said as Slurm counts it
// (1G = 1024M), as people type it after --mem. No JSX here.
import { fmtSize } from './storage.js'

const KEY = 'nomad_size_units'
let site = 'decimal'
const told = new Set()

function read() {
  try { return localStorage.getItem(KEY) } catch { return null }
}

// The site's default, from /api/branding (nomad.toml's [console] size_units).
export function setSiteUnits(value) {
  if ((value === 'binary' || value === 'decimal') && value !== site) {
    site = value
    tell()
  }
}

// Whether sizes are said in 1024s for this person now.
export function binaryNow() {
  const mine = read()
  if (mine === 'binary') return true
  if (mine === 'decimal') return false
  return site === 'binary'
}

export function chooseBinary(binary) {
  try { localStorage.setItem(KEY, binary ? 'binary' : 'decimal') } catch { /* this page only, then */ }
  tell()
}

function tell() { for (const f of told) f() }
export function onUnits(f) {
  told.add(f)
  return () => told.delete(f)
}

// "4.5 TiB is 4.9 TB": the same space on the other ruler, and why they differ.
export function otherRuler(bytes, binary) {
  if (bytes == null || !(bytes >= 1000)) return null
  return {
    shown: fmtSize(bytes, binary),
    other: fmtSize(bytes, !binary),
    why: binary
      ? 'TiB counts in 1024s, as du -h and df -h do on the clusters; TB counts in 1000s, as disks are sold.'
      : 'TB counts in 1000s, as disks are sold; du -h and df -h on the clusters count in 1024s (TiB), so they show less.',
  }
}

// A limit said roughly: "about 2 GB" for 2048 MB (2.1 GB), the round figure it was meant as.
export function aboutSize(bytes, binary = binaryNow()) {
  const exact = fmtSize(bytes, binary)
  const m = exact.match(/^([\d.]+) (\S+)$/)
  if (!m) return exact
  const v = Number(m[1])
  const round = Math.round(v)
  return round >= 1 && Math.abs(v - round) / round <= 0.1 && v !== round ? `about ${round} ${m[2]}` : exact
}

// For tests: forget the site's default and this browser's choice.
export function resetUnits() {
  site = 'decimal'
  try { localStorage.removeItem(KEY) } catch { /* none here */ }
}
