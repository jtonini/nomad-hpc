// node --test src/lib/display.test.mjs
// The corridor display's words and numbers (fix 99).
import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  nodeLook, waitWords, ago, countsText, gridLabel, coresText, jobsText, tour, keyFrom, hostOf,
  hourWords, timeWords, spanWords, niceTop, weekChart, betterCards, betterTitle, partitionRows, squares,
  gpuShapes, gpuWords, gpuSummary, nodeWords, gpuMarks, markColour, COLOURS, coreDots, listWords, laptopsWorth,
  atWorkWords, nodeKinds, kindWords, gpuModels, runWords, scriptLines, fitRows, marks, specWords,
} from './display.js'

test('nodes: idle an outline, busier lighter, out of service dashed', () => {
  assert.equal(nodeLook(0).edge, `2px solid ${COLOURS.outline}`)
  assert.equal(nodeLook(4).fill, '#c4e8de')
  assert.deepEqual(nodeLook('out'), { fill: 'transparent', edge: `2px dashed ${COLOURS.outline}`, out: true })
  assert.equal(nodeLook(3, true).fill, COLOURS.card)              // not reporting: no level shown
})

test('waits and ages in words', () => {
  assert.equal(waitWords(null), '—')
  assert.equal(waitWords(0.4), 'under a minute')
  assert.equal(waitWords(4.2), '4 min')
  assert.equal(waitWords(80), '1 h 20 min')
  assert.equal(waitWords(60 * 30), '30 h')
  assert.equal(waitWords(60 * 24 * 3), '3 days')
  assert.equal(ago(300), '5 h ago')
})

test('a cluster in words', () => {
  const s = { name: 'hpc1', nodes: { total: 6, busy: 3, idle: 1, out: 2 }, cores: { in_use: 1008, in_service: 1440 },
              gpus: { count: 0 }, queue: { running: 41, pending: 17 } }
  assert.equal(countsText(s.nodes), '3 busy · 1 idle · 2 out of service')
  assert.equal(gridLabel(s), 'hpc1: 6 nodes, 3 busy · 1 idle · 2 out of service')
  assert.equal(coresText(s), '1,008 of 1,440 cores')
  assert.equal(coresText({ ...s, gpus: { count: 48, in_use: 22 } }), '1,008 of 1,440 cores · 22 of 48 GPUs')
  assert.equal(jobsText(s), '41 running · 17 waiting')
  assert.equal(jobsText({ queue: { running: 1, pending: 0 } }), '1 running')
  assert.equal(gridLabel({ ...s, stale: true, age_minutes: 300 }), 'hpc1: 6 nodes, not reporting since 5 h ago')
})

test('the tour leaves out what has nothing to show yet', () => {
  const data = { settings: { scenes: ['now', 'week', 'better', 'start'] }, better: { ready: false },
                 week: { finished: 12, hours: [] } }
  assert.deepEqual(tour(data), ['now', 'week', 'start'])
  assert.deepEqual(tour(data, true), ['now', 'week', 'better', 'start'])
  assert.deepEqual(tour({ ...data, week: { finished: null, hours: [{ cores: null }] } }), ['now', 'start'])
  assert.deepEqual(tour({ ...data, better: { ready: true } }), ['now', 'week', 'better', 'start'])
})

test('the key comes from the address after #', () => {
  assert.equal(keyFrom('#key=abc%2Bdef'), 'abc+def')
  assert.equal(keyFrom('#x=1&key=zz'), 'zz')
  assert.equal(keyFrom(''), '')
  assert.equal(hostOf('https://nomad.example.edu/display'), 'nomad.example.edu')
})

test('times as people say them', () => {
  assert.equal(hourWords('2026-11-10T14:00'), 'Tuesday 2 PM')
  assert.equal(hourWords('2026-11-08T00:00'), 'Sunday midnight')
  assert.equal(timeWords('2026-11-10T21:05:31.2'), '9:05 PM')
  assert.equal(spanWords('2026-11-04T10:00:00', '2026-11-11T10:00:00'), 'Wednesday 4 to Wednesday 11 November')
  assert.equal(spanWords('2026-10-29T10:00:00', '2026-11-05T10:00:00'), 'Thursday 29 October to Thursday 5 November')
})

test('the week chart: a round scale, gaps left open', () => {
  assert.equal(niceTop(1702), 2000)
  assert.equal(niceTop(130), 200)
  assert.equal(niceTop(0), 10)
  const hours = [{ hour: '2026-11-10T11:00', cores: 100 }, { hour: '2026-11-10T12:00', cores: 200 },
                 { hour: '2026-11-10T13:00', cores: null }, { hour: '2026-11-10T14:00', cores: 50 }]
  const c = weekChart(hours, { x0: 0, x1: 300, y0: 200, y1: 0 })
  assert.equal(c.top, 200)
  assert.equal(c.line, 'M0.0,100.0 L100.0,0.0 M300.0,150.0')
  assert.deepEqual(c.days, [{ name: 'Tue', x: 100 }])
  assert.deepEqual(c.at(hours[1]), { x: 100, y: 0 })
  assert.equal(c.at(hours[2]), null)
})

test('getting better, honestly', () => {
  const better = { ready: true, compared: ['cores_used_pct', 'memory_used_pct', 'failed_pct'], improved: 2,
                   before: { cores_used_pct: 55, memory_used_pct: 40, failed_pct: 14 },
                   after: { cores_used_pct: 64, memory_used_pct: 39.6, failed_pct: 10 } }
  const cards = betterCards(better)
  assert.deepEqual(cards.map((c) => c.change), ['+9 points', 'no change', '−4 points'])
  assert.deepEqual(cards.map((c) => c.better), [true, false, true])
  assert.equal(betterTitle(better), 'Getting better')
  assert.equal(betterTitle({ ...better, improved: 1 }), 'How jobs have changed')
  assert.deepEqual(betterCards({ ready: false }), [])
})

test('an opened cluster names partitions, never a lab', () => {
  const rows = partitionRows({ partitions: [
    { name: 'basic', cores: 288, in_use: 212, waiting: 3, wait_minutes: 2 },
    { name: 'gpunodes', cores: 192, in_use: 118, waiting: 4, wait_minutes: 75 },
    { name: null, kind: 'labs', labs: 6, cores: 384, in_use: 232, waiting: 1, wait_minutes: null },
    { name: null, kind: 'other', partitions: 2, cores: 96, in_use: 0, waiting: 0, wait_minutes: null }] })
  assert.deepEqual(rows.map((r) => r.name), ['basic', 'gpunodes', 'Lab nodes (6 labs)', 'Other partitions (2)'])
  assert.deepEqual(rows.map((r) => r.wait), ['2 min', '1 h 15 min', '—', '—'])
  assert.deepEqual(rows.map((r) => r.long), [false, true, false, false])
})

test('node squares fit the card', () => {
  assert.deepEqual(squares(30, 496, 140), { size: 40, gap: 8 })
  assert.equal(squares(120, 496, 140).size, 18)
})

test('GPU nodes: a mark for each GPU, its shape the model (fix 105)', () => {
  const hpc1 = { name: 'hpc1', nodes: { total: 4, busy: 2, idle: 2, levels: [0, 3, 4, 0],
    gpus: [null, ['Tesla A100', 2], ['Tesla A100', 2], null] } }
  const hpc0 = { name: 'hpc0', nodes: { total: 3, busy: 1, idle: 2, levels: ['out', 1, 0],
    gpus: [['L40S', 4], null, [null, 8]] } }
  const shapes = gpuShapes([hpc1, hpc0])
  assert.deepEqual([...shapes], [['Tesla A100', 'circle'], ['L40S', 'triangle'], ['', 'diamond']])
  assert.equal(gpuWords(['A100', 1]), '1 A100 GPU')
  assert.equal(gpuWords([null, 8]), '8 GPUs')
  assert.equal(gpuSummary(hpc1), '2 of them with GPUs: 2 with Tesla A100s')
  assert.equal(gpuSummary(hpc0), '2 of them with GPUs: 1 with L40Ss, 1 with GPUs')
  assert.equal(gpuSummary({ nodes: { gpus: [[null, 2]] } }), '1 of them with GPUs')
  assert.equal(gpuSummary({ nodes: {} }), '')
  assert.equal(gridLabel(hpc1), 'hpc1: 4 nodes, 2 busy · 2 idle; 2 of them with GPUs: 2 with Tesla A100s')
  assert.equal(nodeWords(hpc1, 1), 'Node 2 of 4, with 2 Tesla A100 GPUs: running jobs')
  assert.equal(nodeWords(hpc0, 0), 'Node 1 of 3, with 4 L40S GPUs: out of service')
  assert.equal(nodeWords(hpc1, 0), 'Node 1 of 4: idle')
  assert.deepEqual(gpuMarks(2, 73), { n: 2, mark: 12, gap: 3, more: null, pad: 7 })
  assert.equal(gpuMarks(4, 73).n, 4)
  assert.equal(gpuMarks(8, 73).n, 1)
  assert.equal(gpuMarks(8, 73).more, 8)
  assert.deepEqual(gpuMarks(4, 40), { n: 1, mark: 10, gap: 2, more: null, pad: 5 })   // Now's squares: the shape only
  assert.deepEqual([gpuMarks(4, 50).n, gpuMarks(4, 50).more], [1, 4])                 // four won't fit: one and the number
  assert.deepEqual(gpuMarks(4, 18), { n: 1, mark: 8, gap: 2, more: null, pad: 0 })   // small: one mark, centred
  assert.equal(gpuMarks(0, 73), null)
  assert.equal(markColour(3), COLOURS.plate)
  assert.equal(markColour(1), COLOURS.accentSoft)
  assert.equal(markColour('out'), COLOURS.accentSoft)
  assert.equal(markColour(4, true), COLOURS.accentSoft)
})

test('what it is: the cores as dots, a few more at work lighting a few more (1.84.0)', () => {
  const a = coreDots(384, 200, 960, 470)
  assert.equal(a.per, 1); assert.equal(a.n, 384); assert.equal(a.lit, 200); assert.equal(a.on.size, 200)
  assert.ok(a.cols * Math.floor(470 / a.pitch) >= 384 && a.cols * a.pitch <= 960 && a.rows * a.pitch <= 470)
  const b = coreDots(384, 210, 960, 470)
  for (const i of a.on) assert.ok(b.on.has(i))
  const big = coreDots(9000, 4500, 960, 470)
  assert.equal(big.per, 3); assert.equal(big.n, 3000); assert.equal(big.lit, 1500)
  assert.ok(big.cols * big.pitch <= 960 && big.rows * big.pitch <= 470)
  assert.equal(coreDots(0, 0, 960, 470).n, 0)
})

test('what it is: in words', () => {
  assert.equal(listWords(['simulate molecules', 'read genomes', 'train AI models']),
    'simulate molecules, read genomes and train AI models')
  assert.equal(listWords(['read genomes']), 'read genomes')
  assert.equal(laptopsWorth(384), 'about 50')
  assert.equal(laptopsWorth(96), '12')
  assert.equal(laptopsWorth(8), null)
  assert.equal(laptopsWorth(5000), 'about 650')
  assert.equal(atWorkWords({ cores: 384, in_use: 213, running: 27, clusters: 1 }),
    'Right now: 213 of 384 cores at work, on 27 jobs.')
  assert.equal(atWorkWords({ cores: 4000, in_use: 0, running: 0, clusters: 3 }), 'Right now: 0 of 4,000 cores at work.')
  assert.equal(atWorkWords({}), 'No cluster is reporting right now.')
  assert.deepEqual(tour({ now: {}, week: {}, better: {} }), ['intro', 'now', 'start'])
})

test('the parts, touched: the kinds of nodes, the GPUs, a typical job (1.84.0)', () => {
  const data = { now: { sites: [
    { stale: false, nodes: { kinds: [{ nodes: 6, cores: 32, memory_gb: 128, gpus: 0, gpu_model: '' },
                                     { nodes: 2, cores: 32, memory_gb: 256, gpus: 4, gpu_model: 'A100 40GB' }] } },
    { stale: false, nodes: { kinds: [{ nodes: 3, cores: 32, memory_gb: 128, gpus: 0, gpu_model: '' }] } },
    { stale: true, nodes: { kinds: [{ nodes: 50, cores: 8, memory_gb: 16, gpus: 0, gpu_model: '' }] } },
  ] } }
  const k = nodeKinds(data)
  assert.deepEqual(k.map((x) => x.nodes), [9, 2])
  assert.equal(kindWords(k[0]), '9 nodes: 32 cores, 128 GB of memory each')
  assert.equal(kindWords(k[1]), '2 nodes: 32 cores, 256 GB of memory and 4 GPUs (A100 40GB) each')
  assert.deepEqual(gpuModels(data), [['A100 40GB', 8]])
  assert.equal(runWords(171), 'about 3 hours')
  assert.equal(runWords(40), '40 minutes')
  assert.equal(runWords(70), 'about an hour')
  assert.deepEqual(scriptLines({ cores: 8, minutes: 171 }).slice(1, 4),
    ['#SBATCH --cpus-per-task=8', '#SBATCH --mem=32G', '#SBATCH --time=05:00:00'])
  assert.deepEqual(tour({ now: {}, week: { finished: 3 }, better: { ready: true } }), ['intro', 'now', 'week', 'start'])
})

test('the parts fit whatever the clusters hold (1.84.1)', () => {
  const kinds = Array.from({ length: 11 }, (_, i) => ({ nodes: 12 - i, busy: i % 3, out: i === 4 ? 1 : 0, cores: 12 + i }))
  const rows = fitRows(kinds, 6)
  assert.equal(rows.length, 6)
  assert.equal(rows[5].more, 6)
  assert.equal(rows[5].nodes, 7 + 6 + 5 + 4 + 3 + 2)
  assert.equal(rows.slice(0, 5).reduce((n, r) => n + r.nodes, 0) + rows[5].nodes, kinds.reduce((n, k) => n + k.nodes, 0))
  assert.equal(fitRows(kinds.slice(0, 3), 6).length, 3)
  const gpus = fitRows([['a', 36], ['b', 28], ['c', 24], ['d', 15], ['e', 2], ['f', 1]].map(([m, n]) => ({ model: m, nodes: n })), 5)
  assert.equal(gpus[4].more, 2); assert.equal(gpus[4].nodes, 3)
  assert.deepEqual(marks(12, 900), { per: 1, shown: 12, pitch: 44 })
  const m = marks(200, 900)
  assert.equal(m.per, 5); assert.equal(m.shown, 40); assert.equal(m.pitch, 22)
  assert.equal(specWords({ cores: 52, memory_gb: 376, gpus: 4, gpu_model: 'RTX 2080 Ti' }), '52 cores · 376 GB · 4 GPUs (RTX 2080 Ti)')
  assert.equal(specWords({ cores: 12, memory_gb: 0, gpus: 0 }), '12 cores')
})
