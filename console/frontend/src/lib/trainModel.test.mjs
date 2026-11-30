import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  TARGETS, agoWords, compareWords, fewWords, meaningWords, partsWords, peopleWords, pctOf, placeWords, planWords, rollingWords,
  runWords, shiftWords, similarityWords, sizeWords, spreadWords, share, stateWords, testRows, in10, plainWords,
  verdictWords, warnFigures,
} from './trainModel.js'

test('the estimate as a percent, whichever way nomad gives it (fix 110)', () => {
  assert.equal(pctOf(0.95), 95)
  assert.equal(pctOf(0.873), 87.3)
  assert.equal(pctOf(87.3), 87.3)
  assert.equal(pctOf(null), null)
})

test('where a request stands', () => {
  const now = new Date('2026-11-12T15:00:00')
  assert.equal(agoWords('2026-11-12T14:58:00', now), '2 min ago')
  assert.equal(stateWords({ id: 3, state: 'queued', asked_by: 'adam', asked_at: '2026-11-12T14:00:00' }, now),
    'Request 3 is waiting for the worker (asked by adam, 1 h ago).')
  assert.equal(stateWords({ id: 3, state: 'running', worker: 'gpuws1', progress: 'failure: TESSERA on 50000 jobs (cuda)',
    progress_at: '2026-11-12T14:59:30' }, now), 'Request 3 is running on gpuws1: failure: TESSERA on 50000 jobs (cuda) (just now).')
  assert.equal(stateWords({ id: 3, state: 'failed', finished_at: '2026-11-12T14:00:00', error: 'no GPU' }),
    'Request 3 failed 2026-11-12 14:00: no GPU.')
})

test('what Train... asks for, and when the last one ran', () => {
  const plan = { engine: 'tessera', predicts: ['failure', 'waste'], jobs_days: 365, max_jobs: 50000, holdout_share: 0.2 }
  assert.equal(planWords(plan, 'gpuws1'), 'gpuws1 trains TESSERA (and a logistic regression to compare) on the ' +
    'newest 50,000 jobs that ended in the last 365 days, to predict failing and wasting their time. The newest 20% are ' +
    'kept from it and used to test it.')
  assert.match(planWords({ ...plan, max_jobs: 0, engine: 'baseline' }, ''), /^The worker trains a logistic regression on every job/)
  assert.match(planWords({ engine: 'tessera', predicts: ['failure', 'idle'], jobs_days: 365, max_jobs: 50000,
    holdout_share: 0.2 }, 'gpuws1'), /to predict failing and leaving most of their cores idle\./)
  assert.equal(sizeWords({ skipped: 'too few jobs' }), 'too few jobs')
  assert.equal(runWords({ id: 4, worker: 'gpuws1', asked_by: 'adam', finished_at: '2026-11-12T14:20:00',
    summary: { engine: 'tessera', device: 'cuda', seconds: 300 }, plan: { jobs_days: 365 } }),
  "Last result, request 4 (2026-11-12 14:20): TESSERA on gpuws1's GPU, 5 min; asked by adam. " +
  'Jobs that ended in the 365 days before it.')
})

// Fix 127: request 3 on hub1 (13 Nov), as the Console showed it.
const FAIL = { train: 40000, holdout: 10000, now: 28, rate_train: 0.05, rate_holdout: 0.06,
  auc: { tessera: 0.9, baseline: 0.87 },
  interval: { tessera: [0.89, 0.91], baseline: [0.86, 0.89], difference: [0.02, 0.04] },
  top_tenth: { tessera: 0.38, baseline: 0.32 },
  without_place: { auc: { tessera: 0.9, baseline: 0.81 }, interval: { difference: [0.07, 0.11] } },
  place_alone: { auc: { baseline: 0.81 } }, weights: { ae: 0.13, gnn: 0.53, lstm: 0.33 } }
const IDLE = { train: 25040, holdout: 3591, now: 28, rate_train: 0.316, rate_holdout: 0.59,
  auc: { tessera: 0.9, baseline: 0.92 },
  interval: { tessera: [0.89, 0.91], baseline: [0.91, 0.93], difference: [-0.04, -0.01] },
  top_tenth: { tessera: 0.83, baseline: 0.68 },
  without_place: { auc: { tessera: 0.58, baseline: 0.6 }, interval: { difference: [-0.05, 0.01] } },
  place_alone: { auc: { baseline: 0.92 } } }

test('fix 127: what failing jobs ranked first would have meant', () => {
  const m = meaningWords(FAIL, 'failure')
  assert.equal(m.first, 'Had NØMAÐ flagged the tenth of the newest jobs TESSERA ranked most likely to fail, 38% of ' +
    'them failed, against 6% of all the newest jobs: 6 times as often.')
  assert.equal(m.then, "That tenth held about 63% of the jobs that failed, and about 7% of the ones that didn't: a " +
    'warning for one job in ten would have reached most of them, and bothered few of the rest.')
  assert.equal(placeWords(FAIL), 'What a job asked for (cores, GPUs, memory, time) and where it ran (partition and ' +
    'cluster) each tell most of it on their own: 0.81 and 0.81, as they go together. Without partition and cluster ' +
    'TESSERA still ranks them at 0.90, where the basic model drops to 0.81.')
  assert.equal(compareWords(FAIL), 'Against a basic model (a logistic regression trained on the same jobs): TESSERA ' +
    'ranks them a little better, AUC 0.90 (0.89–0.91) against 0.87 (0.86–0.89). The difference, +0.02 to +0.04, is ' +
    'clear of zero.')
  assert.equal(sizeWords(FAIL, 'failure'), 'Learned from 40,000 earlier jobs (5% failed); tested on the 10,000 newest ' +
    '(6%), which it had not seen. It also scored the 28 jobs running or waiting then.')
  assert.equal(shiftWords(FAIL, 'failure'), '')
  assert.equal(partsWords(FAIL.weights), 'GNN 53% (similar jobs), LSTM 33% (a sequence model), AE 13% (how unusual a job looks)')
})

test('fix 127: cores left idle: common, where a job ran, and a changed mix', () => {
  const m = meaningWords(IDLE, 'idle')
  assert.equal(m.first, 'Had NØMAÐ flagged the tenth of the newest jobs TESSERA ranked most likely to leave most of ' +
    'their cores idle, 83% of them left most of their cores idle, against 59% of all the newest jobs.')
  assert.equal(m.then, 'So many of the newest jobs left most of their cores idle (59%) that ranking single jobs adds ' +
    'little.')
  assert.equal(placeWords(IDLE), 'Where a job ran tells most of it: its partition and cluster alone rank the jobs at ' +
    '0.92. Without them, TESSERA 0.58, the basic model 0.60, not much better than chance. So it goes with the ' +
    'partitions the jobs ran in, more than with what each job asked for.')
  assert.match(compareWords(IDLE), /the basic model ranks them a little better here, AUC 0\.92 \(0\.91–0\.93\) against TESSERA's 0\.90/)
  assert.equal(shiftWords(IDLE, 'idle'), 'The newest jobs left most of their cores idle far more often than the earlier ' +
    'ones (59% against 32%): the mix of jobs changed.')
  const sp = { of: 'cores', jobs: 28631, used_at: { 0.25: 0.42, 0.5: 0.74, 0.9: 0.9 },
    wasted_at: { 0.5: 0.35, 0.6: 0.23, 0.75: 0.02, 0.9: 0.01 } }
  assert.equal(spreadWords(sp, 0.5), 'Of the 28,631 completed jobs that asked for 2 cores or more, half kept under 74% ' +
    'of their cores busy, on average; a quarter under 42%; 9 in 10 under 90%. How many count as idle depends on the ' +
    "line drawn: of their cores, more than half unused, 35% (this run's line); more than 60% unused, 23%; more than " +
    '75% unused, 2%; more than 90% unused, 1%.')
})

test('fix 127: weaker rankings, and no figures', () => {
  const mid = meaningWords({ rate_holdout: 0.1, top_tenth: { tessera: 0.2 } }, 'failure')
  assert.match(mid.first, /: 2\.0 times as often\.$/)
  assert.match(mid.then, /^That tenth held about 20% of the jobs that failed: the ranking points to them, but a warning/)
  assert.equal(meaningWords({ rate_holdout: 0.1, top_tenth: { tessera: 0.12 } }, 'failure').then,
    'The ranking does little better than picking jobs at random.')
  assert.equal(meaningWords({ rate_holdout: 0.1 }, 'failure'), null)
  // the basic model only (engine = baseline): the card says 'the basic model' throughout (fix 147)
  assert.match(meaningWords({ rate_holdout: 0.1, top_tenth: { tessera: null, baseline: 0.4 } }, 'failure').first,
    /the basic model ranked most likely to fail/)
  assert.equal(compareWords({ auc: { tessera: null, baseline: 0.8 } }), 'The basic model ranks them at AUC 0.80.')
  assert.match(compareWords({ auc: { tessera: 0.88, baseline: 0.87 }, interval: { difference: [-0.004, 0.021] } }),
    /they rank them about as well, AUC 0\.88 and 0\.87\. The difference, 0\.00 to \+0\.02, spans zero\.$/)
  assert.match(compareWords({ auc: { tessera: 0.9, baseline: 0.81 }, interval: { difference: [0.07, 0.1] } }),
    /TESSERA ranks them better, AUC 0\.90 against 0\.81\./)
  // no ranges (nomad 1.45): by 0.02 as before
  assert.match(compareWords({ auc: { tessera: 0.6, baseline: 0.57 } }), /TESSERA ranks them a little better/)
  // a model near chance: the parts aren't read
  assert.equal(placeWords({ auc: { baseline: 0.54 }, without_place: { auc: { baseline: 0.53 } }, place_alone: { auc: { baseline: 0.52 } } }),
    'Without partition and cluster: the basic model 0.53. Partition and cluster alone: 0.52.')
  assert.match(placeWords({ auc: { baseline: 0.8 }, without_place: { auc: { baseline: 0.79 } }, place_alone: { auc: { baseline: 0.6 } } }),
    /^What a job asked for \(cores, GPUs, memory, time\) tells most of it/)
  assert.equal(placeWords({ auc: { baseline: 0.8 } }), '')
})

test('a target nearly all one way says its AUCs say little', () => {
  assert.match(fewWords({ rate_holdout: 0.99, holdout: 8710 }, 'waste'), /Almost all .* left most of their time unused \(99%\); with about 87 that didn't/)
  assert.match(fewWords({ rate_holdout: 0.01, holdout: 1000 }, 'failure'), /Very few .* failed \(about 10\)/)
  assert.equal(fewWords({ rate_holdout: 0.06, holdout: 10000 }, 'failure'), '')
  assert.match(fewWords({ rate_holdout: 0.97, holdout: 3000 }, 'idle'), /left most of their cores idle \(97%\)/)
})

test('the spread of used time, and shares under 1%', () => {
  const sp = { jobs: 36568, used_at: { 0.1: 0.01, 0.25: 0.03, 0.5: 0.08, 0.75: 0.2, 0.9: 0.37 },
    wasted_at: { 0.5: 0.995, 0.6: 0.99, 0.75: 0.93, 0.9: 0.62 } }
  assert.match(spreadWords(sp, 0.6), /^Of the 36,568 completed jobs, half used under 8% of the time they asked for; /)
  assert.match(spreadWords(sp, 0.6), /more than 60% unused, 99% \(this run's line\)/)
  assert.equal(spreadWords(null, 0.6), '')
  assert.equal(similarityWords({ tessera: { similarity: 'euclidean' } }, { similarity: 'sparse' }), 'euclidean similarity, sparse')
  assert.equal(similarityWords({}, { similarity: 'sparse' }), 'sparse')
  assert.equal(TARGETS.idle.title, 'Will a job leave most of its cores idle?')
  assert.equal(share(0.06), '6%')
  assert.equal(share(0.006), '0.6%')
  assert.equal(share(0.0004), '0.1%')
  assert.match(spreadWords({ jobs: 45273, used_at: { 0.1: 0.0002, 0.25: 0.0004, 0.5: 0.006, 0.9: 0.11 }, wasted_at: {} }, 0.6),
    /half used under 0\.6% of the time they asked for; a quarter under 0\.1%; 9 in 10 under 11%\.$/)
})

test('week by week and new people (fix 131): in how many tests, and each test in a row', () => {
  const one = (k, test, rate, ta, ba, d, w) => ({ ...k, train: 1000, test, rate_test: rate,
    auc: { tessera: ta, baseline: ba }, interval: { difference: d }, ...(w ? { without_place: w } : {}) })
  const t = {
    rolling: {
      days: 7,
      periods: [
        one({ start: '2026-10-26' }, 3210, 0.06, 0.9, 0.86, [0.01, 0.07],
          { auc: { tessera: 0.9, baseline: 0.8 }, interval: { difference: [0.06, 0.14] } }),
        one({ start: '2026-11-02' }, 4100, 0.05, 0.88, 0.87, [-0.01, 0.03]),
        { start: '2026-11-09', train: 9000, test: 3900, rate_test: 0, skipped: 'its jobs had one outcome only: nothing to rank' },
      ],
      over: { tests: 2, auc: { tessera: 0.89, baseline: 0.865 }, clear: { above: 1, below: 0, spans: 1 } },
      over_without_place: { tests: 1, auc: { tessera: 0.9, baseline: 0.8 }, clear: { above: 1, below: 0, spans: 0 } },
    },
    people: {
      groups: [1, 2, 3].map((g) => one({ group: g }, 500, 0.1, 0.7, 0.75, [-0.1, -0.01])),
      over: { tests: 3, auc: { tessera: 0.7, baseline: 0.75 }, clear: { above: 0, below: 3, spans: 0 } },
    },
  }
  const w = rollingWords(t)
  assert.equal(w.first, 'Each of the last 3 weeks was held out in turn, the models trained on the jobs that ended ' +
    'before it. Against the basic model, TESSERA ranked them better in 1 of 2 weeks, about as well in 1 (AUC 0.89 ' +
    'against 0.86 on average); 1 could not be measured.')
  assert.equal(w.without, 'Without partition and cluster: against the basic model, TESSERA ranked them better in 1 of ' +
    '1 week (AUC 0.90 against 0.80 on average); 2 could not be measured.')
  assert.equal(w.then, 'Not the same in every test.')
  const p = peopleWords(t)
  assert.equal(p.first, "New people: everyone was dealt into 3 groups, and each group's newest jobs were ranked by " +
    "models trained on everyone else's earlier jobs, never on its own people's. Against the basic model, TESSERA " +
    'ranked them worse in 3 of 3 groups (AUC 0.70 against 0.75 on average).')
  assert.equal(p.then, 'The same in every test.')
  const rows = testRows(t.rolling.periods)
  assert.deepEqual(rows[0], { key: 'from 2026-10-26', tested: '3,210', rate: '6%', skipped: '', tessera: '0.90',
    baseline: '0.86', difference: '+0.01 to +0.07', without: '0.90 / 0.80 (+0.06 to +0.14)' })
  assert.equal(rows[1].without, '')
  assert.equal(rows[2].skipped, 'its jobs had one outcome only: nothing to rank')
  assert.equal(testRows(t.people.groups)[0].key, 'group 1')
  assert.equal(rollingWords({}), null)
  assert.equal(peopleWords({ people: { groups: [] } }), null)
  assert.ok(rollingWords({ rolling: { days: 14, periods: [one({ start: 'x' }, 1, 0.1, 0.5, 0.5, null)],
    over: null } }).first.startsWith('Each of the last 1 period of 14 days was held out'))
  const plan = { engine: 'tessera', predicts: ['failure'], jobs_days: 365, max_jobs: 50000, holdout_share: 0.2,
    thin: 3, rolling: 6, rolling_days: 7, people_folds: 5 }
  assert.ok(planWords(plan, 'gpuws1').endsWith("At most 3 of one person's jobs with the same request on the same " +
    'day are used. Then each of the last 6 weeks is held out in turn, both models trained again on the jobs that ' +
    'ended before it. And new people: 5 groups of people, each tested on models that never saw its people. Each test ' +
    'trains both models again: it takes much longer.'))
})

test('the card in plain words (fix 132): the answer, a warning\'s worth, the simple rule', () => {
  assert.equal(in10(0.38), 'about 4 in 10')
  assert.equal(in10(0.38, true), 'about 4 times in 10')
  assert.equal(in10(0.12, true), 'about 1 time in 10')
  assert.equal(in10(0.03, true), 'less than once in 10')
  assert.equal(in10(0.97), 'nearly always')
  const plan = { warn_right: 0.8, warn_caught: 0.5 }
  // request 4, as nomad 1.51.0 gives it
  const t = {
    train: 7015, holdout: 1754, rate_holdout: 0.226, auc: { tessera: 0.59, baseline: 0.55 },
    top_tenth: { tessera: 0.38, baseline: 0.22 },
    tenth: { tessera: { right: 0.38, caught: 0.17 }, baseline: { right: 0.22, caught: 0.1 } },
    without_place: { auc: { tessera: 0.54, baseline: 0.54 } }, place_alone: { auc: { baseline: 0.53 } },
    rule: { auc: 0.73, flagged: 560, of: 1754, right: 0.63, caught: 0.64,
      models: { tessera: { right: 0.41, caught: 0.41 }, baseline: { right: 0.3, caught: 0.3 } } },
    rolling: { days: 30, periods: [{}, {}, {}, {}, {}, {}],
      over: { tests: 6, auc: { tessera: 0.64, baseline: 0.6 }, clear: { above: 5, below: 0, spans: 1 },
        tenth: { tessera: { right: 0.42, caught: 0.2 } }, rule: { right: 0.6, caught: 0.6 } } },
    people: { groups: [0.26, 0.34, 0.11, 0.36, 0.14].map((r) => ({ rate_test: r })),
      over: { tests: 5, auc: { tessera: 0.52, baseline: 0.54 }, clear: { above: 1, below: 1, spans: 3 },
        tenth: { tessera: { right: 0.28 } }, rule: { right: 0.55 } } },
  }
  assert.deepEqual(verdictWords(t, 'failure', plan), { good: false, text: 'Not reliable enough to warn people.',
    why: 'To warn people, a warning should be right at least 8 times in 10 and catch at least half of the jobs that failed.' })
  const w = plainWords(t, 'failure')
  assert.equal(w.warns, 'If TESSERA warns that a job will fail, it is right about 4 times in 10; picking jobs at random, ' +
    'about 2 in 10. Warning about one job in ten, it would have caught about 2 in 10 of the jobs that failed.')
  assert.equal(w.rule, "A simple rule, warning whenever the person's last job failed, is right about 6 times in 10 and " +
    'catches about 6 in 10 of them: it does better than TESSERA warning about as many jobs (about 4 times in 10).')
  assert.equal(w.months, 'Tested month by month (each of the last 6 months on its own): TESSERA was right about 4 ' +
    'times in 10 when warning; the simple rule about 6 in 10. Against a basic statistical model, TESSERA ranked the ' +
    'jobs better in 5 of 6.')
  assert.equal(w.people, 'For people it had never seen, it was right about 3 times in 10 when warning; picking at ' +
    'random, about 2 in 10; the simple rule, about 6 in 10.')
  assert.equal(w.relies, undefined)                     // the basic model under 0.6: nothing to say of it
  // good enough, when one is
  assert.equal(verdictWords({ ...t, rule: { ...t.rule, right: 0.85, caught: 0.6 } }, 'failure', plan).text,
    'Good enough to warn people (the simple rule).')
  // an older run (no "tenth"): from the top tenth; idle pointing the wrong way
  const idle = { rate_holdout: 0.29, top_tenth: { tessera: 0.13, baseline: 0.19 }, auc: { tessera: 0.55, baseline: 0.61 } }
  assert.equal(warnFigures(idle).main.right, 0.13)
  assert.equal(plainWords(idle, 'idle').warns, 'If TESSERA warns that a job will leave most of its cores idle, it is ' +
    'right about 1 time in 10: less often than picking jobs at random (about 3 in 10). Here it points the wrong way.')
  assert.ok(meaningWords(idle, 'idle').then.endsWith('here its ranking points the wrong way.'))
  // where it comes from, when the basic model knows something
  assert.equal(plainWords({ ...t, auc: { tessera: 0.9, baseline: 0.92 }, place_alone: { auc: { baseline: 0.92 } },
    without_place: { auc: { baseline: 0.6 } } }, 'failure').relies,
  'Most of what it knows is where a job runs (which cluster and partition), not what the job asks for.')
  assert.equal(verdictWords({ skipped: 'x' }, 'failure', plan), null)
})
