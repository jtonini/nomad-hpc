// node --test src/lib/liveJobs.test.mjs
// My jobs now, live (fix 97): the clusters' answers over what nomad last read.
import { asked, nodesOf } from './jobs.js'
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { slurmSeconds, localIso, mergeLive, liveNotes, SHOWN, gpusOf } from './liveJobs.js'

const NOW = new Date(2026, 10, 10, 21, 30, 0)

test('Slurm times', () => {
  assert.equal(slurmSeconds('03:04'), 184)
  assert.equal(slurmSeconds('1:02:03'), 3723)
  assert.equal(slurmSeconds('1-02:03:04'), 93784)
  assert.equal(slurmSeconds('UNLIMITED'), null)
  assert.equal(slurmSeconds(''), null)
  assert.equal(localIso(NOW.getTime()), '2026-11-10T21:30:00')
})

const synced = [
  { site: 'hpc1', job_id: '101', job_name: 'fit', state: 'PENDING', running: false, submit_time: '2026-11-10T21:00:00', req_cpus: 4, req_time_seconds: 14400 },
  { site: 'hpc1', job_id: '99', job_name: 'old', state: 'RUNNING', running: true, start_time: '2026-11-10T20:00:00' },
  { site: 'hpc3', job_id: '7', job_name: 'md', state: 'RUNNING', running: true, start_time: '2026-11-10T18:00:00' },
]

test('a cluster that answered: its queue as it is now', () => {
  const live = { available: true, sites: {
    hpc1: { ok: true, as_of: '2026-11-10T21:30:00', jobs: [
      { job: '101', name: 'fit', state: 'RUNNING', time: '10:00', limit: '4:00:00', nodes: '1', where: 'n07' },
      { job: '103_[1-5]', name: 'sweep', state: 'PENDING', time: '0:00', limit: '1:00:00', nodes: '1', where: '(Priority)' }] },
    hpc3: { ok: false, error: 'no answer in 25 s' } } }
  const m = mergeLive(synced, live, NOW)
  // 101 started since nomad's reading: running, for ten minutes, with what nomad knew of it
  const j101 = m.jobs.find((j) => j.job_id === '101')
  assert.equal(j101.running, true)
  assert.equal(j101.start_time, '2026-11-10T21:20:00')
  assert.equal(j101.req_cpus, 4)
  assert.equal(j101.now_live, true)
  // 99 is no longer in hpc1's queue: it ended since
  assert.equal(m.jobs.some((j) => j.job_id === '99'), false)
  assert.equal(m.ended, 1)
  // a new one, waiting, why in words the page already has
  const j103 = m.jobs.find((j) => j.job_id === '103_[1-5]')
  assert.equal(j103.running, false)
  assert.equal(j103.pending_reason, 'Priority')
  assert.equal(j103.req_time_seconds, 3600)
  // hpc3 didn't answer: its job as nomad read it
  assert.deepEqual(m.jobs.find((j) => j.site === 'hpc3'), synced[2])
  assert.deepEqual(m.counts, { running: 2, waiting: 1 })
  assert.deepEqual(m.jobs.map((j) => j.job_id), ['101', '7', '103_[1-5]'])
  assert.deepEqual(liveNotes(m), [
    'Asked of hpc1 just now.',
    "hpc3 didn't answer now: its jobs are as nomad last read it.",
    "1 job ended since nomad's last reading: it shows under Ended lately within a few minutes."])
})

test('nothing live: what nomad last read, unchanged', () => {
  for (const live of [undefined, { available: false, why: 'read only' }, { available: true, sites: {} }]) {
    const m = mergeLive(synced, live, NOW)
    assert.deepEqual(m.jobs.map((j) => j.job_id).sort(), ['101', '7', '99'])
    assert.equal(m.ended, 0)
    assert.deepEqual(liveNotes(m), [])
  }
})

test('many: the newest SHOWN shown, all counted', () => {
  const jobs = Array.from({ length: 40 }, (_, i) => ({ job: String(500 + i), name: 'a', state: 'RUNNING', time: `${i}:00`, limit: '1:00:00', where: 'n01' }))
  const m = mergeLive([], { available: true, sites: { hpc1: { ok: true, jobs } } }, NOW)
  assert.equal(m.shown.length, SHOWN)
  assert.deepEqual(m.counts, { running: 40, waiting: 0 })
  assert.equal(m.shown[0].job_id, '500')        // the one that started last
  assert.deepEqual(liveNotes({ ...m, live: ['hpc0', 'hpc1', 'hpc3'] }).slice(0, 1), ['Asked of hpc0, hpc1 and hpc3 just now.'])
})

test('fix 140: where a job runs and what it asked for, from the gate (nomad 1.58.1)', () => {
  const now = new Date('2026-11-20T04:14:00')
  const live = { available: true, sites: { hpc1: { ok: true, jobs: [
    { job: '93034_6', name: 'dd_sdm', state: 'RUNNING', time: '3:00', limit: '12:00:00', nodes: '1', where: 'cn55',
      partition: 'condos', cpus: '8', gres: 'gres/gpu:a40:2' },
    { job: '93034_14', name: 'dd_sdm', state: 'PENDING', time: '0:00', limit: '12:00:00', nodes: '2', where: '(Priority)',
      partition: 'condos,sci', cpus: '16', gres: 'N/A' },
    { job: '77', name: 'old gate', state: 'RUNNING', time: '1:00', limit: '1:00:00', nodes: '1', where: 'cn02',
      partition: '', cpus: '', gres: '' },
  ] } } }
  const m = mergeLive([{ site: 'hpc1', job_id: '77', state: 'RUNNING', partition: 'sci', req_cpus: 4, node_list: 'cn01' }], live, now)
  const by = Object.fromEntries(m.jobs.map((j) => [j.job_id, j]))
  assert.equal(by['93034_6'].partition, 'condos')
  assert.equal(nodesOf(by['93034_6']), 'cn55')
  assert.equal(by['93034_6'].req_cpus, 8)
  assert.equal(by['93034_6'].req_gpus, 2)
  assert.equal(asked(by['93034_6']), '8 cores · 2 GPUs')
  assert.equal(nodesOf(by['93034_14']), '')                 // waiting: no node yet
  assert.equal(by['93034_14'].partition, 'condos,sci')
  assert.equal(by['93034_14'].req_gpus, undefined)
  // an older gate says none of it: what nomad read stays, the node from the cluster's answer
  assert.equal(by['77'].partition, 'sci')
  assert.equal(by['77'].req_cpus, 4)
  assert.equal(nodesOf(by['77']), 'cn02')
})

test('fix 140: GPUs from squeue\'s gres', () => {
  assert.equal(gpusOf('gres/gpu:1'), 1)
  assert.equal(gpusOf('gres/gpu:a100:4'), 4)
  assert.equal(gpusOf('gres:gpu:2', 2), 4)
  assert.equal(gpusOf('gres/gpu'), 1)
  assert.equal(gpusOf('N/A'), 0)
  assert.equal(gpusOf(''), 0)
})
