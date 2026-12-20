// node --test src/lib/nodeJobs.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { QUEUE_NOTE, opensAs, queueFacts, rowKey } from './nodeJobs.js'

test('what opens below a row: their own whole, others\' running as the queue shows, others\' ended not at all', () => {
  assert.equal(opensAs({ job_id: '420773', user_name: 'grace' }), 'full')
  assert.equal(opensAs({ job_id: '420773', user_name: 'grace' }, { ended: true }), 'full')
  assert.equal(opensAs({ job_id: '420774', user_name: 'bob', other: true }), 'queue')
  assert.equal(opensAs({ other: true, req_cpus: 4 }), 'queue')              // a cluster whose queue hides names
  assert.equal(opensAs({ other: true, state: 'COMPLETED' }, { ended: true }), null)
  assert.equal(opensAs({}), null)
  assert.equal(opensAs(null), null)
})

test('a row keeps its key as the panel refreshes', () => {
  const j = { site: 'demo-cluster', job_id: '420773', submit_time: '2026-12-19T12:00:00' }
  assert.equal(rowKey(j, 0), 'run:demo-cluster:420773:2026-12-19T12:00:00')
  assert.equal(rowKey({ other: true }, 3, true), 'end::#3:')
  assert.notEqual(rowKey(j, 0), rowKey(j, 0, true))
})

test("someone else's running job, in the queue's words", () => {
  const now = new Date(2026, 11, 20, 6, 39)
  const j = { job_id: '420774', user_name: 'bob', job_name: 'md_prod_rep3', partition: 'grace', other: true,
              submit_time: '2026-12-19T12:50:00', start_time: '2026-12-19T13:14:00', req_time_seconds: 86400,
              req_cpus: 32, req_mem_mb: 61440, nodes: 1 }
  const f = Object.fromEntries(queueFacts(j, now))
  assert.equal(f.Partition, 'grace')
  assert.match(f.Started, /after 24 m in the queue/)
  assert.equal(f['Running for'], '17 h 25 m')
  assert.match(f['Time asked for'], /^24 h: it ends by .* at the latest$/)
  assert.equal(f['Asked for'], '32 cores · 60 GB')
  assert.deepEqual(Object.keys(f), ['Partition', 'Sent', 'Started', 'Running for', 'Time asked for', 'Asked for'])
  const spread = Object.fromEntries(queueFacts({ ...j, nodes: 4, req_gpus: 2 }, now))
  assert.equal(spread['Asked for'], '32 cores · 60 GB · 2 GPUs, on 4 nodes')
  assert.deepEqual(queueFacts({ other: true }, now), [])                    // nothing known: nothing said
  assert.match(QUEUE_NOTE, /only its owner's to see/)
})
