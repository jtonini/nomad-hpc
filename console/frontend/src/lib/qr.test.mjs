// node --test src/lib/qr.test.mjs
// The corridor display's QR code (fix 99). Every symbol below was also read
// back by three independent decoders (zxing-cpp, OpenCV's and WeChat's) at
// each of the eight masks, versions 1 to 10, when this was written; the
// fingerprint pins the one for the Console's address.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { qrMatrix, qrPath, qrSize } from './qr.js'

const rows = (m) => m.map((r) => r.map((d) => (d ? 1 : 0)).join(''))

test('the size grows with the text, and stops at version 10', () => {
  assert.equal(qrMatrix('A').length, 21)                           // version 1
  assert.equal(qrMatrix('https://nomad.example.edu').length, 25)  // version 2
  assert.equal(qrMatrix('x'.repeat(62)).length, 33)                // version 4
  assert.equal(qrMatrix('x'.repeat(213)).length, 57)               // version 10
  assert.equal(qrMatrix('x'.repeat(214)), null)
})

test('finder patterns in three corners, timing between them', () => {
  const m = rows(qrMatrix('https://nomad.example.edu'))
  const n = m.length
  for (const [x, y] of [[0, 0], [n - 7, 0], [0, n - 7]]) {
    assert.equal(m[y].slice(x, x + 7), '1111111')
    assert.equal(m[y + 1].slice(x, x + 7), '1000001')
    assert.equal(m[y + 3].slice(x, x + 7), '1011101')
  }
  assert.equal(m[6].slice(8, n - 8), '10'.repeat(n).slice(0, n - 16))
})

test('the format bits say level M, and the mask asked for', () => {
  for (let mask = 0; mask < 8; mask++) {
    const m = qrMatrix('https://nomad.example.edu', mask)
    // the first copy, bit 0 up to bit 14, around the top-left finder
    const read = []
    for (let y = 0; y <= 8; y++) if (y !== 6) read.push([8, y])
    for (let x = 7; x >= 0; x--) if (x !== 6) read.push([x, 8])
    let bits = 0
    read.forEach(([x, y], i) => { if (m[y][x]) bits |= 1 << i })
    const data = (bits ^ 0x5412) >>> 10
    assert.equal(data >>> 3, 0, 'level M')
    assert.equal(data & 7, mask)
  }
})

test('the same address makes the same symbol', () => {
  const m = qrMatrix('https://nomad.example.edu')
  const h = createHash('sha256').update(rows(m).join('\n')).digest('hex')
  assert.equal(h, '89e7179e9d4007d19073996b3c2a9afb3f705c01a80b57e06ff40ee4a225d992')
})

test('drawn as one path, with the quiet zone', () => {
  const m = qrMatrix('A')
  assert.equal(qrSize(m), 29)
  const d = qrPath(m)
  assert.ok(d.startsWith('M4 4h7v1h-7z'))
  assert.equal(qrPath(null), '')
})
