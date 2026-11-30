import { test } from 'node:test'
import assert from 'node:assert/strict'
import { firstValues, fromScript, gb, holds, machineWords, memBytes, problems, stateWords, timeSeconds, timeWords } from './machineRuns.js'

const FACTS = { ok: true, machine: 'labws01', cpus: 16, mem: 64 * 1024 ** 3, share: 50, may_cpus: 8,
  may_mem: 32 * 1024 ** 3, free_cpus: 6, free_mem: 24 * 1024 ** 3 }

test('memory and time as Slurm says them (fix 148)', () => {
  assert.equal(memBytes('8G'), 8 * 1024 ** 3)
  assert.equal(memBytes('500'), 500 * 1024 ** 2)
  assert.equal(memBytes('lots'), null)
  assert.deepEqual(['90', '5:30', '4:00:00', '2-3', '1-02:30'].map(timeSeconds),
    [5400, 330, 14400, 2 * 86400 + 3 * 3600, 86400 + 2 * 3600 + 30 * 60])
  assert.equal(gb(32 * 1024 ** 3), '32 GB')
  assert.equal(gb(1.5 * 1024 ** 3), '1.5 GB')
})

test("the script's own #SBATCH lines are the first values, where they fit", () => {
  const text = '#!/bin/bash\n#SBATCH --cpus-per-task=4\n#SBATCH --mem 12G\n#SBATCH -t 2:00:00\nrun\n'
  assert.deepEqual(fromScript(text), { cpus: 4, mem: '12G', time: '2:00:00' })
  assert.deepEqual(firstValues(text, FACTS), { cpus: '4', mem: '12G', time: '2:00:00', gpus: '0' })
  assert.deepEqual(firstValues('#!/bin/bash\n#SBATCH -c 12\n#SBATCH --mem=40G\n', FACTS),
    { cpus: '6', mem: '24G', time: '4:00:00', gpus: '0' })          // more than is free: what is
  assert.deepEqual(firstValues('#!/bin/bash\nrun\n', FACTS), { cpus: '4', mem: '16G', time: '4:00:00', gpus: '0' })
})

test('GPUs: as the script asks, at most those free (fix 148)', () => {
  assert.equal(fromScript('#SBATCH --gres=gpu:2\n').gpus, 2)
  assert.equal(fromScript('#SBATCH --gres=gpu:a6000:1\n').gpus, 1)
  assert.equal(fromScript('#SBATCH --gres=gpu\n').gpus, 1)
  assert.equal(fromScript('#SBATCH --gpus=3\n').gpus, 3)
  assert.equal(fromScript('#SBATCH -G 1\n').gpus, 1)
  const G = { ...FACTS, gpus: 2, free_gpus: 1, busy_gpus: 1, gpu_names: ['NVIDIA RTX A6000'] }
  assert.equal(firstValues('#!/bin/bash\n#SBATCH --gres=gpu:2\n', G).gpus, '1')
  assert.equal(problems({ cpus: '1', mem: '1G', time: '1:00:00', gpus: '2' }, G, 72).gpus, 'at most 1 free now')
  assert.equal(problems({ cpus: '1', mem: '1G', time: '1:00:00', gpus: '1' }, FACTS, 72).gpus, 'none here')
  assert.equal(machineWords(G).split('. ').pop(), 'GPUs, each to one job at a time: 2 (NVIDIA RTX A6000), 1 free now (1 with another program computing on it).')
  assert.equal(holds({ cpus: 4, mem: 8 * 1024 ** 3, gpus: 1 }), '4 · 8.0 GB · 1 GPU')
  assert.equal(holds({ cpus: 2, mem: 2 * 1024 ** 3 }), '2 · 2.0 GB')
})

test('what is wrong with the values', () => {
  assert.deepEqual(problems({ cpus: '4', mem: '8G', time: '4:00:00' }, FACTS, 72), {})
  const p = problems({ cpus: '7', mem: '30G', time: '4-00:00:00' }, FACTS, 72)
  assert.equal(p.cpus, 'at most 6 free now')
  assert.equal(p.mem, 'at most 24 GB free now')
  assert.equal(p.time, 'at most 72 hours here')
  assert.deepEqual(Object.keys(problems({ cpus: '0', mem: 'x', time: '30' }, FACTS, 72)).sort(), ['cpus', 'mem'])
})

test('the machine, and a job, in words', () => {
  assert.equal(machineWords(FACTS), "labws01 has 16 cores and 64 GB of memory. nomad's jobs may use 50% of it " +
    'together: 8 cores and 32 GB. Free now: 6 cores and 24 GB.')
  assert.equal(stateWords({ state: 'running' }), 'Running')
  assert.equal(stateWords({ state: 'ended', why: 'memory' }), 'Stopped: past its memory')
  assert.equal(stateWords({ state: 'ended', why: 'finished', exit: 0 }), 'Finished')
  assert.equal(stateWords({ state: 'ended', why: 'finished', exit: 2 }), 'Finished (exit 2)')
  const now = new Date('2026-11-24T12:00:00')
  assert.equal(timeWords({ state: 'running', started: '2026-11-24T11:00:00', limit: 4 * 3600 }, now), '60 min so far, 3.0 h left')
  assert.equal(timeWords({ state: 'ended', started: '2026-11-24T11:00:00', ended: '2026-11-24T11:00:30' }, now), 'ran 30 s')
})
