// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
//
// A QR code for the corridor display's Start here (fix 99): the Console's
// address, so a phone can open it from the hallway. Made here rather than
// with a package: the frontend is built from what package.json already has.
//
// ISO/IEC 18004 Model 2, byte mode, error correction level M (15% of the
// code can be lost and it still reads), versions 1 to 10: up to 213 bytes,
// far more than an address. qrMatrix(text) -> rows of booleans (true: dark),
// without the quiet zone (four light modules all round, the drawing's to
// leave); null when the text is too long.

// Level M, each version: [error-correction codewords per block, blocks of
// the shorter length, its data codewords, blocks one codeword longer].
const BLOCKS = [null,
  [10, 1, 16, 0], [16, 1, 28, 0], [26, 1, 44, 0], [18, 2, 32, 0], [24, 2, 43, 0],
  [16, 4, 27, 0], [18, 4, 31, 0], [22, 2, 38, 2], [22, 3, 36, 2], [26, 4, 43, 1]]
// Centres of the alignment patterns, each version (none in version 1).
const ALIGN = [null, [], [6, 18], [6, 22], [6, 26], [6, 30], [6, 34],
  [6, 22, 38], [6, 24, 42], [6, 26, 46], [6, 28, 50]]
const MAX_VERSION = 10
const LEVEL_M = 0            // the two format bits for level M

const bit = (x, i) => ((x >>> i) & 1) !== 0

function dataCodewords(v) {
  const [, short, n, long] = BLOCKS[v]
  return short * n + long * (n + 1)
}

// Multiplication in GF(2^8), modulo x^8 + x^4 + x^3 + x^2 + 1.
function mul(x, y) {
  let z = 0
  for (let i = 7; i >= 0; i--) {
    z = (z << 1) ^ ((z >>> 7) * 0x11d)
    z ^= ((y >>> i) & 1) * x
  }
  return z
}

// The Reed-Solomon generator polynomial of `degree`, highest term dropped.
function divisor(degree) {
  const out = new Array(degree).fill(0)
  out[degree - 1] = 1
  let root = 1
  for (let i = 0; i < degree; i++) {
    for (let j = 0; j < degree; j++) {
      out[j] = mul(out[j], root)
      if (j + 1 < degree) out[j] ^= out[j + 1]
    }
    root = mul(root, 0x02)
  }
  return out
}

function remainder(data, div) {
  const out = new Array(div.length).fill(0)
  for (const b of data) {
    const factor = b ^ out.shift()
    out.push(0)
    for (let i = 0; i < div.length; i++) out[i] ^= mul(div[i], factor)
  }
  return out
}

function utf8(text) {
  return Array.from(new TextEncoder().encode(String(text)))
}

// The version the bytes need, and the codewords to place (data and error
// correction, interleaved).
function codewords(bytes) {
  let v = 1
  for (; v <= MAX_VERSION; v++) {
    const countBits = v < 10 ? 8 : 16
    if (4 + countBits + bytes.length * 8 <= dataCodewords(v) * 8) break
  }
  if (v > MAX_VERSION) return null
  const capacity = dataCodewords(v) * 8
  const bits = []
  const put = (value, n) => { for (let i = n - 1; i >= 0; i--) bits.push(bit(value, i) ? 1 : 0) }
  put(0b0100, 4)                                   // byte mode
  put(bytes.length, v < 10 ? 8 : 16)
  for (const b of bytes) put(b, 8)
  put(0, Math.min(4, capacity - bits.length))      // terminator
  put(0, (8 - (bits.length % 8)) % 8)
  for (let pad = 0xec; bits.length < capacity; pad ^= 0xec ^ 0x11) put(pad, 8)
  const data = []
  for (let i = 0; i < bits.length; i += 8) data.push(bits.slice(i, i + 8).reduce((a, b) => (a << 1) | b, 0))

  const [ec, short, n, long] = BLOCKS[v]
  const div = divisor(ec)
  const blocks = []
  let at = 0
  for (let b = 0; b < short + long; b++) {
    const len = b < short ? n : n + 1
    const part = data.slice(at, at + len)
    at += len
    blocks.push({ data: part, ec: remainder(part, div) })
  }
  const out = []
  for (let i = 0; i <= n; i++) for (const b of blocks) if (i < b.data.length) out.push(b.data[i])
  for (let i = 0; i < ec; i++) for (const b of blocks) out.push(b.ec[i])
  return { v, words: out }
}

function blank(size) {
  return Array.from({ length: size }, () => new Array(size).fill(false))
}

function functionPatterns(v) {
  const size = 17 + 4 * v
  const dark = blank(size)
  const fixed = blank(size)
  const set = (x, y, d) => { dark[y][x] = d; fixed[y][x] = true }
  for (let i = 0; i < size; i++) {                 // timing
    set(6, i, i % 2 === 0)
    set(i, 6, i % 2 === 0)
  }
  for (const [cx, cy] of [[3, 3], [size - 4, 3], [3, size - 4]]) {   // finders and separators
    for (let dy = -4; dy <= 4; dy++) {
      for (let dx = -4; dx <= 4; dx++) {
        const x = cx + dx; const y = cy + dy
        if (x < 0 || y < 0 || x >= size || y >= size) continue
        const d = Math.max(Math.abs(dx), Math.abs(dy))
        set(x, y, d !== 2 && d !== 4)
      }
    }
  }
  const pos = ALIGN[v]
  const last = pos.length - 1
  for (let i = 0; i < pos.length; i++) {
    for (let j = 0; j < pos.length; j++) {
      if ((i === 0 && j === 0) || (i === 0 && j === last) || (i === last && j === 0)) continue
      for (let dy = -2; dy <= 2; dy++) {
        for (let dx = -2; dx <= 2; dx++) set(pos[i] + dx, pos[j] + dy, Math.max(Math.abs(dx), Math.abs(dy)) !== 1)
      }
    }
  }
  format(set, size, 0)                             // reserved; drawn for real once the mask is chosen
  if (v >= 7) {
    let rem = v
    for (let i = 0; i < 12; i++) rem = (rem << 1) ^ ((rem >>> 11) * 0x1f25)
    const bits = (v << 12) | rem
    for (let i = 0; i < 18; i++) {
      const a = size - 11 + (i % 3); const b = Math.floor(i / 3)
      set(a, b, bit(bits, i))
      set(b, a, bit(bits, i))
    }
  }
  return { size, dark, fixed }
}

function format(set, size, mask) {
  const data = (LEVEL_M << 3) | mask
  let rem = data
  for (let i = 0; i < 10; i++) rem = (rem << 1) ^ ((rem >>> 9) * 0x537)
  const bits = ((data << 10) | rem) ^ 0x5412
  for (let i = 0; i <= 5; i++) set(8, i, bit(bits, i))
  set(8, 7, bit(bits, 6))
  set(8, 8, bit(bits, 7))
  set(7, 8, bit(bits, 8))
  for (let i = 9; i < 15; i++) set(14 - i, 8, bit(bits, i))
  for (let i = 0; i < 8; i++) set(size - 1 - i, 8, bit(bits, i))
  for (let i = 8; i < 15; i++) set(8, size - 15 + i, bit(bits, i))
  set(8, size - 8, true)                           // the dark module
}

const MASKS = [
  (x, y) => (x + y) % 2 === 0,
  (x, y) => y % 2 === 0,
  (x) => x % 3 === 0,
  (x, y) => (x + y) % 3 === 0,
  (x, y) => (Math.floor(x / 3) + Math.floor(y / 2)) % 2 === 0,
  (x, y) => ((x * y) % 2) + ((x * y) % 3) === 0,
  (x, y) => (((x * y) % 2) + ((x * y) % 3)) % 2 === 0,
  (x, y) => (((x + y) % 2) + ((x * y) % 3)) % 2 === 0,
]

// The standard's penalty for a finished symbol: long runs, 2x2 blocks,
// finder-like patterns, and dark far from half. The lowest is drawn.
function penalty(m) {
  const size = m.length
  let p = 0
  const lines = []
  for (let i = 0; i < size; i++) {
    lines.push(m[i])
    lines.push(m.map((row) => row[i]))
  }
  const finderA = [1, 0, 1, 1, 1, 0, 1, 0, 0, 0, 0]
  const finderB = [0, 0, 0, 0, 1, 0, 1, 1, 1, 0, 1]
  for (const line of lines) {
    let run = 1
    for (let i = 1; i <= size; i++) {
      if (i < size && line[i] === line[i - 1]) run++
      else {
        if (run >= 5) p += 3 + (run - 5)
        run = 1
      }
    }
    const padded = [0, 0, 0, 0, ...line.map((d) => (d ? 1 : 0)), 0, 0, 0, 0]
    for (let i = 0; i + 11 <= padded.length; i++) {
      for (const f of [finderA, finderB]) {
        let same = true
        for (let k = 0; k < 11 && same; k++) same = padded[i + k] === f[k]
        if (same) p += 40
      }
    }
  }
  let dark = 0
  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      if (m[y][x]) dark++
      if (x + 1 < size && y + 1 < size) {
        const c = m[y][x]
        if (m[y][x + 1] === c && m[y + 1][x] === c && m[y + 1][x + 1] === c) p += 3
      }
    }
  }
  p += Math.floor(Math.abs((dark * 100) / (size * size) - 50) / 5) * 10
  return p
}

// mask: one of the eight, for the tests; else the one the penalty prefers.
export function qrMatrix(text, mask = null) {
  const made = codewords(utf8(text))
  if (!made) return null
  const { v, words } = made
  const { size, dark, fixed } = functionPatterns(v)
  // The codewords, two columns at a time from the right, up then down,
  // around the function patterns; the remainder bits stay light.
  const place = blank(size)
  const isData = blank(size)
  let i = 0
  for (let right = size - 1; right >= 1; right -= 2) {
    if (right === 6) right = 5
    for (let vert = 0; vert < size; vert++) {
      for (let j = 0; j < 2; j++) {
        const x = right - j
        const up = ((right + 1) & 2) === 0
        const y = up ? size - 1 - vert : vert
        if (fixed[y][x]) continue
        isData[y][x] = true
        if (i < words.length * 8) {
          place[y][x] = bit(words[i >>> 3], 7 - (i & 7))
          i++
        }
      }
    }
  }
  let best = null
  for (let k = 0; k < MASKS.length; k++) {
    if (mask !== null && k !== mask) continue
    const m = dark.map((row, y) => row.map((d, x) => (isData[y][x] ? place[y][x] !== MASKS[k](x, y) : d)))
    format((x, y, d) => { m[y][x] = d }, size, k)
    const score = penalty(m)
    if (!best || score < best.score) best = { m, score }
  }
  return best.m
}

// One SVG path of the dark modules, a module a unit, with the quiet zone:
// draw it in a viewBox of `0 0 n n` with n = qrSize(matrix).
export function qrPath(matrix) {
  if (!matrix) return ''
  const parts = []
  matrix.forEach((row, y) => {
    let x = 0
    while (x < row.length) {
      if (!row[x]) { x++; continue }
      let end = x
      while (end < row.length && row[end]) end++
      parts.push(`M${x + 4} ${y + 4}h${end - x}v1h${x - end}z`)
      x = end
    }
  })
  return parts.join('')
}

export const qrSize = (matrix) => (matrix ? matrix.length + 8 : 0)
