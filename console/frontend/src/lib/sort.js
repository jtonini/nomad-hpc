// Sorting a table by any of its columns (fix 66). A column's value comes
// from its accessor; nothing known (null, undefined, NaN) always goes last,
// whichever way the column is sorted, so "most first" never opens on blanks.
// Text compares without case; ties keep their earlier order.
export function sortRows(rows, key, dir, accessors = {}) {
  const get = accessors[key] || ((r) => r?.[key])
  const blank = (v) => v == null || (typeof v === 'number' && Number.isNaN(v))
  const sign = dir === 'desc' ? -1 : 1
  return (rows || []).map((r, i) => [r, i]).sort(([a, i], [b, j]) => {
    const x = get(a)
    const y = get(b)
    if (blank(x) || blank(y)) return blank(x) === blank(y) ? i - j : blank(x) ? 1 : -1
    const c = typeof x === 'string' || typeof y === 'string'
      ? String(x).localeCompare(String(y), undefined, { sensitivity: 'base', numeric: true })
      : x - y
    return c ? sign * c : i - j
  }).map(([r]) => r)
}

// The next sort after a click on a column: the same column flips; another
// starts at its own first way (names A to Z, numbers most first).
export function nextSort(current, key, firstDir = 'desc') {
  if (current?.key === key) return { key, dir: current.dir === 'asc' ? 'desc' : 'asc' }
  return { key, dir: firstDir }
}
