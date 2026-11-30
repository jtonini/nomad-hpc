// node --test src/lib/nodeUse.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { coresLine, coresUse, memoryLine, memoryUse } from './nodeUse.js'
import { issueCounts, isFailedCard } from './issueCounts.js'

test('a node all allocated and nearly all busy (cn01)', () => {
  const n = { cpus_total: 52, cpu_alloc_percent: 100, cpu_load: 48.3, cpu_busy_percent: 93,
    memory_gb: 375, memory_alloc_percent: 93, memory_used_percent: 40 }
  const c = coresUse(n)
  assert.equal(c.alloc, 100)
  assert.equal(c.busy, 93)
  assert.equal(c.title, 'Cores: 100% allocated by Slurm; about 93% busy (load 48.3 on 52 cores)')
  const m = memoryUse(n)                                                   // Slurm's FreeMem only (fix 116)
  assert.equal(m.used, null)
  assert.equal(m.held, 40)
  assert.equal(m.title, 'Memory: 93% allocated by Slurm; about 40% held, the file cache counted (of 375 GB): not all of it in use')
  const own = memoryUse({ ...n, memory_from: 'programs', memory_used_percent: 3, memory_cache_percent: 79 })
  assert.equal(own.used, 3)
  assert.equal(own.held, null)
  assert.equal(own.title, 'Memory: 93% allocated by Slurm; about 3% in use by programs (of 375 GB); 79% more is file cache, given back when a job needs it')
})

test('an idle node after a long job: little in use, the rest cache (cn01, fix 116)', () => {
  const n = { memory_gb: 375, memory_alloc_percent: 0, memory_used_percent: 82, memory_from: 'free' }
  assert.deepEqual([memoryUse(n).used, memoryUse(n).held], [null, 82])
  const panel = { memory_total_mb: 384000, memory_alloc_mb: 0, memory_free_mb: 69000, memory_used_mb: 13000,
    memory_cache_mb: 300000 }
  assert.equal(memoryLine(panel), '0 GB allocated · 13 GB in use · 293 GB file cache')
})

test('no readings say so, and an older Console sends none', () => {
  assert.deepEqual(coresUse({ cpus_total: 8 }), { alloc: null, busy: null, title: 'Cores: no reading' })
  assert.equal(memoryUse({}).used, null)
  assert.equal(coresUse({ cpu_alloc_percent: 50 }).title, 'Cores: 50% allocated by Slurm')
})

test('the panel line: allocated, then in use', () => {
  const n = { cpus_total: 52, cpus_alloc: 52, cpu_load: 60.2, memory_total_mb: 384000,
    memory_alloc_mb: 358400, memory_free_mb: 330000 }
  assert.equal(coresLine(n), '52 allocated · about 52 busy')              // a load above the cores is all of them
  assert.equal(memoryLine(n), '350 GB allocated · 53 GB held, file cache counted')
  assert.equal(coresLine({ cpus_total: 4, cpu_alloc_percent: 25 }), '25% allocated')
  assert.equal(memoryLine({}), null)
})

test('how many jobs a recommendation rests on', () => {
  const cpu = { dimension_key: 'cpu', affected_jobs: 3, total_applicable: 3, completed_jobs: 3, failed_jobs: 3 }
  assert.deepEqual(issueCounts(cpu), { main: '3 of 3 jobs that completed', left: "3 that didn't finish aren't counted" })
  assert.equal(issueCounts({ ...cpu, failed_jobs: 1 }).left, "1 that didn't finish isn't counted")
  assert.deepEqual(issueCounts({ ...cpu, failed_jobs: 0 }), { main: '3 of 3 jobs', left: null })
  assert.deepEqual(issueCounts({ dimension_key: 'cpu', affected_jobs: 2, total_applicable: 5 }),
    { main: '2 of 5 jobs', left: null })                                    // nomad before 1.45.0
  assert.equal(issueCounts({ ...cpu, dimension_key: 'time' }).main, '3 of 3 jobs that completed or reached their time limit')
  assert.deepEqual(issueCounts({ dimension_key: 'io', affected_jobs: 1, total_applicable: 1, failed_jobs: 2 }),
    { main: '1 of 1 job', left: null })                                     // I/O is judged on every job
  const failed = { dimension_key: 'failed', affected_jobs: 3, total_applicable: 5, completed_jobs: 2, failed_jobs: 3 }
  assert.ok(isFailedCard(failed))
  assert.deepEqual(issueCounts(failed), { main: '3 of 5 jobs failed', left: '2 completed' })
  assert.deepEqual(issueCounts({ ...failed, total_applicable: 3, completed_jobs: 0 }), { main: '3 of 3 jobs failed', left: null })
})
