// Sizes and times for the storage pages (fix 49).

// Bytes as nomad says them: powers of 1000 (TB, as df -H), or, binary,
// powers of 1024 (TiB, as du -h and xfs_quota -h).
export function fmtSize(n, binary = false) {
  if (n == null) return '—'
  const step = binary ? 1024 : 1000
  const units = binary ? ['B', 'KiB', 'MiB', 'GiB', 'TiB', 'PiB'] : ['B', 'KB', 'MB', 'GB', 'TB', 'PB']
  let v = Number(n)
  for (let i = 0; i < units.length; i++) {
    if (Math.abs(v) < step || i === units.length - 1) {
      return i < 2 ? `${Math.round(v)} ${units[i]}` : `${v.toFixed(1)} ${units[i]}`
    }
    v /= step
  }
  return '—'
}

export function fmtChange(n, binary = false) {
  if (n == null) return '—'
  if (n === 0) return 'no change'
  return `${n > 0 ? '+' : '−'}${fmtSize(Math.abs(n), binary)}`
}

// A size as people write it: MB, GB, TB in powers of 1000; MiB, GiB, TiB in
// powers of 1024; a bare letter (500M, 20G, 1T) in the units the page shows
// (binary: powers of 1024, as du -h and xfs_quota -h). null when it isn't one.
const UNITS = { '': 1, B: 1 }
'KMGTP'.split('').forEach((p, i) => {
  UNITS[`${p}IB`] = 1024 ** (i + 1)
  UNITS[`${p}B`] = 1000 ** (i + 1)
})
export function parseSize(text, binary = false) {
  const m = String(text ?? '').trim().match(/^(\d+(?:\.\d*)?|\.\d+)\s*([A-Za-z]*)$/)
  if (!m) return null
  const u = m[2].toUpperCase()
  const unit = /^[KMGTP]$/.test(u) ? UNITS[u + (binary ? 'IB' : 'B')] : UNITS[u]
  return unit == null ? null : Number(m[1]) * unit
}

// "21 Oct 2026, 12:17" and "21 Oct 2026", in the browser's own way.
export function fmtWhen(t) {
  if (!t) return '—'
  const d = new Date(String(t).replace(' ', 'T'))
  if (Number.isNaN(d.getTime())) return String(t)
  return d.toLocaleString(undefined, { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' })
}
export function fmtDay(t) {
  if (!t) return '—'
  const d = new Date(String(t).replace(' ', 'T'))
  if (Number.isNaN(d.getTime())) return String(t).slice(0, 10)
  return d.toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' })
}
