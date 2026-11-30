// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// SHA-256 fed piece by piece (fix 135): a file's fingerprint worked out as
// its pieces are read and sent, so a file of 2 GB is never all in memory.
// The browser's own (crypto.subtle.digest) takes it all at once, and only
// over https. No JSX here.

const K = new Uint32Array([
  0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
  0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
  0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
  0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
  0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
  0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
  0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
  0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
])

export class Sha256 {
  constructor() {
    this.h = new Uint32Array([0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
      0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19])
    this.w = new Uint32Array(64)
    this.block = new Uint8Array(64)
    this.held = 0                               // bytes of a block waiting for the rest of it
    this.length = 0                             // bytes fed, in all
  }

  _blocks(bytes, at, n) {
    // n blocks of 64 bytes from bytes[at]
    const { w, h } = this
    let [a0, b0, c0, d0, e0, f0, g0, h0] = h
    for (let blk = 0; blk < n; blk += 1) {
      const p = at + blk * 64
      for (let i = 0; i < 16; i += 1) {
        const j = p + i * 4
        w[i] = (bytes[j] << 24) | (bytes[j + 1] << 16) | (bytes[j + 2] << 8) | bytes[j + 3]
      }
      for (let i = 16; i < 64; i += 1) {
        const x = w[i - 15]
        const y = w[i - 2]
        const s0 = ((x >>> 7) | (x << 25)) ^ ((x >>> 18) | (x << 14)) ^ (x >>> 3)
        const s1 = ((y >>> 17) | (y << 15)) ^ ((y >>> 19) | (y << 13)) ^ (y >>> 10)
        w[i] = (w[i - 16] + s0 + w[i - 7] + s1) | 0
      }
      let a = a0; let b = b0; let c = c0; let d = d0; let e = e0; let f = f0; let g = g0; let hh = h0
      for (let i = 0; i < 64; i += 1) {
        const S1 = ((e >>> 6) | (e << 26)) ^ ((e >>> 11) | (e << 21)) ^ ((e >>> 25) | (e << 7))
        const ch = (e & f) ^ (~e & g)
        const t1 = (hh + S1 + ch + K[i] + w[i]) | 0
        const S0 = ((a >>> 2) | (a << 30)) ^ ((a >>> 13) | (a << 19)) ^ ((a >>> 22) | (a << 10))
        const maj = (a & b) ^ (a & c) ^ (b & c)
        const t2 = (S0 + maj) | 0
        hh = g; g = f; f = e; e = (d + t1) | 0
        d = c; c = b; b = a; a = (t1 + t2) | 0
      }
      a0 = (a0 + a) | 0; b0 = (b0 + b) | 0; c0 = (c0 + c) | 0; d0 = (d0 + d) | 0
      e0 = (e0 + e) | 0; f0 = (f0 + f) | 0; g0 = (g0 + g) | 0; h0 = (h0 + hh) | 0
    }
    h[0] = a0; h[1] = b0; h[2] = c0; h[3] = d0; h[4] = e0; h[5] = f0; h[6] = g0; h[7] = h0
  }

  update(data) {
    const bytes = data instanceof Uint8Array ? data : new Uint8Array(data)
    this.length += bytes.length
    let at = 0
    if (this.held) {
      const take = Math.min(64 - this.held, bytes.length)
      this.block.set(bytes.subarray(0, take), this.held)
      this.held += take
      at = take
      if (this.held < 64) return this
      this._blocks(this.block, 0, 1)
      this.held = 0
    }
    const whole = Math.floor((bytes.length - at) / 64)
    if (whole) this._blocks(bytes, at, whole)
    at += whole * 64
    if (at < bytes.length) {
      this.block.set(bytes.subarray(at), 0)
      this.held = bytes.length - at
    }
    return this
  }

  // Another one with what this one has been fed (to go on two ways).
  clone() {
    const c = new Sha256()
    c.h.set(this.h)
    c.block.set(this.block)
    c.held = this.held
    c.length = this.length
    return c
  }

  hex() {
    const bits = this.length * 8
    const tail = new Uint8Array(((this.held + 9 + 63) >> 6) << 6)
    tail.set(this.block.subarray(0, this.held))
    tail[this.held] = 0x80
    const hi = Math.floor(bits / 0x100000000)
    const lo = bits >>> 0
    const n = tail.length
    tail[n - 8] = hi >>> 24; tail[n - 7] = hi >>> 16; tail[n - 6] = hi >>> 8; tail[n - 5] = hi
    tail[n - 4] = lo >>> 24; tail[n - 3] = lo >>> 16; tail[n - 2] = lo >>> 8; tail[n - 1] = lo
    const keep = new Uint32Array(this.h)
    this._blocks(tail, 0, n / 64)
    const out = Array.from(this.h, (x) => (x >>> 0).toString(16).padStart(8, '0')).join('')
    this.h.set(keep)                            // hex() leaves it as it was: more may still be fed
    return out
  }
}

export const sha256Hex = (data) => new Sha256().update(data).hex()
export const textBytes = (s) => new TextEncoder().encode(s)
