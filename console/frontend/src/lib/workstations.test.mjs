import { test } from 'node:test'
import assert from 'node:assert/strict'
import { machineLine } from './workstations.js'

test('a workstation online: who is on it, cores busy, memory in use', () => {
  const ws = { status: 'online', age_hours: 0.1, users_logged_in: 2, cpu_count: 16, cpu_idle_pct: 62.5,
               memory_used_mb: 41 * 1024, memory_total_mb: 64 * 1024 }
  assert.equal(machineLine(ws), '2 logged in · 6 of 16 cores busy · 41 of 64 GB memory in use')
})

test('no one on it, and small memory with one decimal', () => {
  const ws = { status: 'online', age_hours: 0, users_logged_in: 0, cpu_count: 4, cpu_idle_pct: 99,
               memory_used_mb: 3.4 * 1024, memory_total_mb: 16 * 1024 }
  assert.equal(machineLine(ws), 'no one logged in · 0 of 4 cores busy · 3.4 of 16 GB memory in use')
})

test('nothing for a machine off, late, or without figures', () => {
  assert.equal(machineLine({ status: 'offline', users_logged_in: 1 }), '')
  assert.equal(machineLine({ status: 'online', age_hours: 5, users_logged_in: 1 }), '')
  assert.equal(machineLine({ status: 'online', age_hours: 0 }), '')
})
