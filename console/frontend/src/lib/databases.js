// nomad's own databases (fix 143): how the databases card says sizes and time.

export function fmtBytes(n) {
  if (n == null) return '—'
  const a = Math.abs(n)
  // fix 144: TB past 1,000 GB (hpc0's disk said "112548.26 GB")
  const s = a >= 1e12 ? `${(a / 1e12).toFixed(2)} TB` : a >= 1e9 ? `${(a / 1e9).toFixed(2)} GB`
    : a >= 1e5 ? `${(a / 1e6).toFixed(1)} MB` : `${Math.round(a / 1e3)} kB`
  return n < 0 ? `−${s}` : s
}

export function fullIn(days) {
  if (days == null) return '—'
  if (days > 730) return `${Math.round(days / 365)} years`
  return `${days} days`
}
