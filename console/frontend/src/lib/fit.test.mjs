import { test } from 'node:test'
import assert from 'node:assert/strict'
import { coreFit, memFit } from './fit.js'

test('cores kept busy, of those asked (fix 86)', () => {
  assert.equal(coreFit(null, 52), null)
  const c = coreFit(88.6, 52)                          // bchen's 87790: load 47 of 52
  assert.equal(c.text, '46 of 52')
  assert.equal(c.tone, null)
  assert.match(c.title, /About 46 of the 52 cores asked kept busy on average \(89%\)/)
  assert.equal(coreFit(30, 8).tone, 'low')
  assert.equal(coreFit(30, 8).text, '2.4 of 8')
  assert.match(coreFit(30, 8).title, /asking for fewer/)
  assert.equal(coreFit(40, 1).tone, null)              // one core: nothing to ask less of
  assert.equal(coreFit(40, 1).title.includes('1 core asked'), true)
  assert.equal(coreFit(77, null).text, '77%')
})

test('memory at its peak, of what was asked', () => {
  const m = memFit(31.05, 358400)                      // 87790: 31 GB of 350
  assert.equal(m.text, '31 of 350 GB')
  assert.equal(m.tone, 'low')
  assert.match(m.title, /At its peak it held 31 GB of the 350 GB asked \(9%\): asking for less/)
  assert.equal(memFit(3.5, 4096).tone, null)           // a little under: fine
  assert.equal(memFit(1.2, 4096).tone, null)           // a quarter of 4 GB: too little to matter
  assert.equal(memFit(3.9, 4096).tone, 'full')
  assert.match(memFit(3.9, 4096).title, /a little more would be safer/)
  assert.equal(memFit(2.25, 2048, 2).text, '2.3 of 2 GB')
  assert.match(memFit(1, 2048, 2).title, /asked per node/)
  assert.equal(memFit(0, 4096), null)                  // not measured
  assert.equal(memFit(null, 4096), null)
  assert.equal(memFit(2, null), null)
})

test('what a running job uses now (fix 87)', async () => {
  const { liveFit } = await import('./fit.js')
  const j = { req_cpus: 52, req_mem_mb: 358400, req_nodes: 1 }
  const live = { measured: 1, busy_now: 46.2, busy_avg: 45.8, peak_rss_mb: 31799.7, rss_now_mb: 29812, elapsed_s: 15000,
    sampled_at: '2026-11-06T17:30:00' }
  const f = liveFit(live, j)
  assert.equal(f.cores.text, '46 of 52')
  assert.match(f.cores.title, /46 of the 52 cores asked busy since nomad's last reading \(46 on average since it started\)/)
  assert.equal(f.mem.text, '31 of 350 GB')
  assert.equal(f.mem.tone, 'low')
  assert.match(f.mem.title, /held at most 31 GB of the 350 GB asked so far \(9%\); 29 GB now/)
  assert.match(f.mem.title, /Slurm can't shrink a running job/)
  assert.equal(f.asOf, '2026-11-06T17:30:00')
  // just started: not judged yet, but near the limit is said at once
  assert.equal(liveFit({ ...live, elapsed_s: 600 }, j).mem.tone, null)
  assert.equal(liveFit({ ...live, elapsed_s: 600, peak_rss_mb: 345000 }, j).mem.tone, 'full')
  // the first reading: on average since it started
  const first = liveFit({ ...live, busy_now: null }, j)
  assert.match(first.cores.title, /on average since it started/)
  assert.equal(liveFit({ ...live, busy_now: 10, elapsed_s: 4000 }, j).cores.tone, 'low')
  assert.equal(liveFit({ ...live, measured: 0 }, j), null)
  assert.equal(liveFit(null, j), null)
  assert.equal(liveFit({ measured: 1, busy_now: null, busy_avg: null, peak_rss_mb: null }, j), null)
})

test('many tasks: a task\'s peak is not the job\'s (fix 88)', async () => {
  const { liveFit, tasksAtOnce } = await import('./fit.js')
  // an ended 8-task job, 1.5 GB a task, 16 GB asked: not "9% used"
  const m = memFit(1.5, 16384, 1, 8)
  assert.equal(m.text, '1.5 GB a task')
  assert.equal(m.tone, null)
  assert.equal(m.said, true)                           // said in words in its details
  assert.match(m.title, /Its largest task held 1.5 GB at its peak. It ran 8 tasks at once/)
  assert.match(m.title, /can't be set against the 16 GB asked$/)
  assert.match(memFit(1.5, 16384, 2, 8).title, /asked per node$/)
  // one task (on one node) near what a node asked: red, whatever the others held
  assert.equal(memFit(97, 102400, 2, 2).tone, 'full')
  assert.match(memFit(97, 102400, 2, 2).title, /That one task alone held near all a node asked/)
  assert.equal(memFit(31.05, 358400, 1, 1).text, '31 of 350 GB')          // one task: as before
  assert.equal(memFit(31.05, 358400, 1, null).tone, 'low')                 // not known: as before

  // tasks at once: the batch step's shell left out beside steps it started
  assert.equal(tasksAtOnce({ tasks: 1, steps: 'batch' }), 1)
  assert.equal(tasksAtOnce({ tasks: 2, steps: '0,batch' }), 1)             // srun ./prog
  assert.equal(tasksAtOnce({ tasks: 41, steps: '0,batch' }), 40)
  assert.equal(tasksAtOnce({ tasks: 21, steps: '0,1,10,11,12,13,14,15,16,17,18,19,2,3,4,5,6,7,8,9,batch' }), 20)
  assert.equal(tasksAtOnce({ tasks: 2, steps: '0,interactive' }), 1)      // salloc's shell
  assert.equal(tasksAtOnce({}), null)

  // running, 40 tasks at once, 100 GB asked: they held 77 together; one task 2.2
  const j = { req_cpus: 40, req_mem_mb: 102400, req_nodes: 1 }
  const live = { measured: 1, busy_now: 39, busy_avg: 38, tasks: 41, steps: '0,batch', nodes: 1, peak_rss_mb: 2253,
    rss_now_mb: 77926, held_most_mb: 79000, peaks_sum_mb: 90214, elapsed_s: 7200, sampled_at: '2026-11-06T22:00:00' }
  const f = liveFit(live, j)
  assert.equal(f.mem.text, '77 of 100 GB')
  assert.equal(f.mem.tone, null)
  assert.equal(f.mem.said, true)
  assert.match(f.mem.title, /Its 40 tasks held together at most 77 GB of the 100 GB asked at nomad's readings/)
  assert.match(f.mem.title, /76 GB now. Slurm keeps each task's own peak \(2.2 GB its largest\), not theirs together: added up, at most 88 GB$/)
  // near what it asked, at a reading: red at once
  assert.equal(liveFit({ ...live, held_most_mb: 98000, elapsed_s: 600 }, j).mem.tone, 'full')
  // far under even with their peaks added up: amber, once settled
  const small = { ...live, rss_now_mb: 8000, held_most_mb: 9000, peaks_sum_mb: 12000 }
  assert.equal(liveFit(small, j).mem.tone, 'low')
  assert.equal(liveFit({ ...small, elapsed_s: 600 }, j).mem.tone, null)
  // held little, but their peaks added up could be near: no amber (it might need it)
  assert.equal(liveFit({ ...small, peaks_sum_mb: 60000 }, j).mem.tone, null)
  // a step ended (or came and went) between readings: what it held after isn't known, so no amber
  assert.equal(liveFit({ ...small, steps_unseen: 1 }, j).mem.tone, null)
  // an earlier, bigger step has ended: what it held then is kept, so no amber
  const after = liveFit({ ...live, steps: '1,batch', peak_rss_mb: 300, rss_now_mb: 12000 }, j)
  assert.equal(after.mem.text, '77 of 100 GB')
  assert.equal(after.mem.tone, null)
  // twenty one-task steps side by side, each 6 GB at its peak at another time: not "120 of 100"
  const pack = liveFit({ ...live, tasks: 21, steps: '0,1,10,11,12,13,14,15,16,17,18,19,2,3,4,5,6,7,8,9,batch',
    peak_rss_mb: 6144, rss_now_mb: 61440, held_most_mb: 61440, peaks_sum_mb: 122880 }, j)
  assert.equal(pack.mem.text, '60 of 100 GB')
  assert.equal(pack.mem.tone, null)
  // on two nodes, tasks spread unevenly: the job's figures against both nodes' request
  const two = liveFit({ ...live, nodes: 2, tasks: 60, steps: '0', held_most_mb: 92160, rss_now_mb: 92160,
    peaks_sum_mb: 98304, peak_rss_mb: 1638 }, { req_cpus: 60, req_mem_mb: 204800, req_nodes: 2 })
  assert.equal(two.mem.text, '90 of 400 GB')
  assert.equal(two.mem.tone, null)                      // 96 GB added up isn't under a quarter of one node's 200
  assert.match(two.mem.title, /on its 2 nodes together \(200 GB a node\)/)
  // one program on two nodes' request, 97 GB of a node's 100: red, though 97 of 200 together
  const wide = liveFit({ measured: 1, busy_avg: 4, tasks: 1, steps: 'batch', nodes: 2, peak_rss_mb: 99328,
    rss_now_mb: 99000, held_most_mb: 99328, peaks_sum_mb: 99328, elapsed_s: 7200 }, { req_cpus: 8, req_mem_mb: 102400, req_nodes: 2 })
  assert.equal(wide.mem.text, '97 of 200 GB')
  assert.equal(wide.mem.tone, 'full')
  assert.match(wide.mem.title, /Its largest task alone held 97 GB of the 100 GB a node asked: near all it asked for/)
  // shared memory counted once per process: more than it asked, said so
  assert.match(liveFit({ ...live, held_most_mb: 133120 }, j).mem.title, /more than it asked for. Slurm counts memory its processes share/)
  // one task at a time (1.32.2): what it held, as before
  const one = liveFit({ measured: 1, busy_avg: 45, tasks: 1, steps: 'batch', nodes: 1, peak_rss_mb: 31800,
    rss_now_mb: 30000, held_most_mb: 30500, peaks_sum_mb: 31800, elapsed_s: 15000 },
  { req_cpus: 52, req_mem_mb: 358400, req_nodes: 1 })
  assert.equal(one.mem.text, '31 of 350 GB')
  assert.equal(one.mem.tone, 'low')
  assert.equal(one.mem.said, false)
  assert.match(one.mem.title, /It has held at most 31 GB of the 350 GB asked so far \(9%\); 29 GB now: Slurm can't shrink/)
  // a site's older nomad: one task at a time as fix 87; many tasks, no amber (their sum isn't known)
  const old1 = liveFit({ measured: 1, busy_avg: 45, tasks: 1, steps: 'batch', peak_rss_mb: 31799.7, rss_now_mb: 29812,
    elapsed_s: 15000 }, { req_cpus: 52, req_mem_mb: 358400, req_nodes: 1 })
  assert.equal(old1.mem.tone, 'low')
  const oldMany = liveFit({ measured: 1, busy_avg: 38, tasks: 41, steps: '0,batch', peak_rss_mb: 2048,
    rss_now_mb: 8000, elapsed_s: 15000 }, j)
  assert.equal(oldMany.mem.text, '7.8 of 100 GB')
  assert.equal(oldMany.mem.tone, null)
  assert.doesNotMatch(oldMany.mem.title, /added up/)
})
