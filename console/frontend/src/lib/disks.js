// Disk sizes and fill colours, shared by the Nodes page (compute nodes' local
// disks) and Diagnostics (a workstation's own disks).

// In the units this person chose (fix 136, lib/units.js): TB, GB, MB in 1000s
// (the default, as disks are sold), or TiB, GiB, MiB in 1024s, as df -h.
import { binaryNow } from './units.js'

export const fmtBytes = (n, binary = binaryNow()) => {
  if (n == null) return '?'
  const k = binary ? 1024 : 1000
  const names = binary ? ['TiB', 'GiB', 'MiB'] : ['TB', 'GB', 'MB']
  for (const [u, s] of [[names[0], k ** 4], [names[1], k ** 3], [names[2], k ** 2]]) {
    if (Math.abs(n) >= s) return `${(n / s).toFixed(n / s >= 10 ? 0 : 1)} ${u}`
  }
  return `${n} B`
}

// Coloured at nomad's disk alert thresholds (80 and 95%); grey when the
// reading is old, so it isn't taken for the disk now, or says no percentage.
export const diskColour = (d, stale = d.stale) => (stale || d.used_percent == null ? 'bg-muted-foreground/40'
  : d.used_percent >= 95 ? 'bg-red-500' : d.used_percent >= 80 ? 'bg-amber-500' : 'bg-emerald-500/70')
