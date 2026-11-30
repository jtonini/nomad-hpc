// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// Training the model from Data readiness (fix 110; nomad 1.45.0), in words.
// Fix 113 (nomad 1.46.0): cores left idle; the 95% ranges; overlap in words.
// Fix 131 (nomad 1.50.0): month by month, each of the last months held out in turn.
// Fix 132 (nomad 1.51.0): the card in plain words first (good enough to warn people or not;
// how often a warning would be right, against picking at random and against a simple rule);
// the figures under Details.

// A share as a percent: nomad's estimator gives 0.95 for 95% (it was shown "0.95%").
export function pctOf(v) {
  if (v == null || Number.isNaN(Number(v))) return null
  const n = Number(v)
  return Math.round((n <= 1 ? n * 100 : n) * 10) / 10
}

const fmt = (n) => Number(n).toLocaleString('en-US')
const hm = (iso) => (typeof iso === 'string' ? iso.slice(0, 16).replace('T', ' ') : '')

export function agoWords(iso, now = new Date()) {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  const m = Math.max(0, Math.floor((now - d) / 60000))
  if (m < 1) return 'just now'
  if (m < 60) return `${m} min ago`
  const h = Math.round(m / 60)
  return h < 48 ? `${h} h ago` : `${Math.round(h / 24)} days ago`
}

export const TARGETS = {
  failure: { title: 'Will a job fail?', did: 'failed' },
  waste: { title: 'Will a job leave most of its time unused?', did: 'left most of their time unused' },
  idle: { title: 'Will a job leave most of its cores idle?', did: 'left most of their cores idle' },
}

const ASKING = { failure: 'failing', waste: 'wasting their time', idle: 'leaving most of their cores idle' }

// Where a request stands, in a line.
export function stateWords(r, now = new Date()) {
  if (!r) return ''
  if (r.state === 'queued') return `Request ${r.id} is waiting for the worker (asked by ${r.asked_by}, ${agoWords(r.asked_at, now)}).`
  if (r.state === 'running') {
    return `Request ${r.id} is running on ${r.worker}: ${r.progress || 'taken'} (${agoWords(r.progress_at || r.claimed_at, now)}).`
  }
  if (r.state === 'done') return `Request ${r.id} done ${hm(r.finished_at)} on ${r.worker}.`
  if (r.state === 'failed') return `Request ${r.id} failed ${hm(r.finished_at)}: ${r.error || 'no reason given'}.`
  return `Request ${r.id} ${r.state} ${hm(r.finished_at)}.`
}

// What Train... will ask for, from [ml].
export function planWords(plan, trainer) {
  if (!plan) return ''
  const who = trainer || 'The worker'
  const what = plan.engine === 'tessera' ? 'TESSERA (and a logistic regression to compare)' : 'a logistic regression'
  const jobs = plan.max_jobs ? `the newest ${fmt(plan.max_jobs)} jobs that ended` : 'every job that ended'
  const targets = (plan.predicts || []).map((t) => ASKING[t] || t).join(' and ')
  return `${who} trains ${what} on ${jobs} in the last ${plan.jobs_days} days, to predict ${targets}. ` +
    `The newest ${Math.round(plan.holdout_share * 100)}% are kept from it and used to test it.` +
    (plan.compare ? ' Each model is also tried without partition and cluster (fix 112), which takes about twice as long.' : '') +
    (plan.thin ? ` At most ${plan.thin} of one person's jobs with the same request on the same day are used.` : '') +
    (plan.rolling ? ` Then each of the last ${plan.rolling} ${unitOf(plan.rolling_days || 7, plan.rolling)} is held out in ` +
      'turn, both models trained again on the jobs that ended before it.' : '') +
    (plan.people_folds ? ` And new people: ${plan.people_folds} groups of people, each tested on models that never saw ` +
      'its people.' : '') +
    (plan.rolling || plan.people_folds ? ' Each test trains both models again: it takes much longer.' : '')
}

const auc = (v) => (v == null ? '–' : Number(v).toFixed(2))
const span = (r) => (Array.isArray(r) && r.length === 2 ? ` (${auc(r[0])}–${auc(r[1])})` : '')
const signed = (v) => (Math.abs(Number(v)) < 0.005 ? '0.00' : `${v >= 0 ? '+' : '−'}${Math.abs(Number(v)).toFixed(2)}`)
const pc = (v) => `${Math.round(Number(v) * 100)}%`

// Fix 127: each card says first what the ranking would have meant for these jobs, then
// where it comes from, then how TESSERA compares with a basic model; the sizes and
// parts last, smaller.
const LIKELY = {
  failure: 'most likely to fail',
  waste: 'most likely to leave most of their time unused',
  idle: 'most likely to leave most of their cores idle',
}

// Which way two AUCs differ: by the paired range of the difference when there is one
// (fix 113: it spans 0, or it doesn't), else by 0.02 either way.
function sideOf(a, b, range) {
  if (Array.isArray(range) && range.length === 2) return range[0] > 0 ? 1 : range[1] < 0 ? -1 : 0
  const d = a - b
  return d >= 0.02 ? 1 : d <= -0.02 ? -1 : 0
}

const times = (x) => (x >= 3 ? `${Math.round(x)} times` : `${x.toFixed(1)} times`)

// What the ranking would have meant for the newest jobs, which neither model learned
// from: of the tenth ranked most likely, how many did it, against all of them; that
// tenth's share of all the jobs that did it, and of the ones that didn't. Two lines,
// or null without the figures.
export function meaningWords(t, target) {
  const model = t?.top_tenth?.tessera != null ? 'tessera' : 'baseline'
  const top = t?.top_tenth?.[model]
  const rate = t?.rate_holdout
  if (top == null || rate == null || rate <= 0 || rate >= 1) return null
  const who = model === 'tessera' ? 'TESSERA' : 'the basic model'
  const did = TARGETS[target]?.did || 'did'
  const lift = top / rate
  const caught = Math.min(1, (top * 0.1) / rate)
  const others = Math.min(1, (0.1 * (1 - top)) / (1 - rate))
  const first = `Had NØMAÐ flagged the tenth of the newest jobs ${who} ranked ${LIKELY[target] || 'most likely'}, ` +
    `${pc(top)} of them ${did}, against ${pc(rate)} of all the newest jobs` +
    (lift >= 1.5 ? `: ${times(lift)} as often.` : '.')
  let then
  if (lift >= 3) {
    then = `That tenth held about ${pc(caught)} of the jobs that ${did}, and about ${pc(others)} of the ones that ` +
      `didn't: a warning for one job in ten would have reached ${caught >= 0.5 ? 'most' : 'a good share'} of them, ` +
      'and bothered few of the rest.'
  } else if (lift >= 1.5) {
    then = `That tenth held about ${pc(caught)} of the jobs that ${did}: the ranking points to them, but a warning ` +
      'for one job in ten would have missed most.'
  } else if (lift < 0.9) {
    then = `The jobs it ranked first ${did} less often than the rest: here its ranking points the wrong way.`
  } else if (rate >= 0.3) {
    then = `So many of the newest jobs ${did} (${pc(rate)}) that ranking single jobs adds little.`
  } else {
    then = 'The ranking does little better than picking jobs at random.'
  }
  return { first, then }
}

// Where what the models know comes from (fix 112; nomad 1.45.1, [ml.train] compare):
// each model without partition and cluster, and the logistic regression with them
// alone. Read only when the logistic regression is clearly better than chance; then
// how much of its gain over chance (0.5) each part accounts for.
export function placeWords(t) {
  const w = t?.without_place?.auc
  const alone = t?.place_alone?.auc?.baseline
  if (!w && alone == null) return ''
  const full = t?.auc?.baseline
  const ft = t?.auc?.tessera
  const without = [w?.tessera != null && `TESSERA ${auc(w.tessera)}`,
    w?.baseline != null && `the basic model ${auc(w.baseline)}`].filter(Boolean).join(', ')
  if (full == null || full < 0.6) {
    return [without && `Without partition and cluster: ${without}.`,
      alone != null && `Partition and cluster alone: ${auc(alone)}.`].filter(Boolean).join(' ')
  }
  const share = (v) => (v == null ? 0 : (v - 0.5) / (full - 0.5))
  const byPlace = alone != null && share(alone) >= 0.8
  const byAsked = w?.baseline != null && share(w.baseline) >= 0.8
  const best = Math.max(w?.tessera ?? 0, w?.baseline ?? 0)
  const held = ft != null && w?.tessera != null && w.tessera >= ft - 0.01
  if (byPlace && byAsked) {
    return `What a job asked for (cores, GPUs, memory, time) and where it ran (partition and cluster) each tell ` +
      `most of it on their own: ${auc(w.baseline)} and ${auc(alone)}, as they go together.` +
      (held ? ` Without partition and cluster TESSERA still ranks them at ${auc(w.tessera)}` +
        (w.baseline != null && w.tessera > w.baseline + 0.02 ? `, where the basic model drops to ${auc(w.baseline)}.` : '.')
        : '')
  }
  if (byPlace) {
    return `Where a job ran tells most of it: its partition and cluster alone rank the jobs at ${auc(alone)}. ` +
      (without ? `Without them, ${without}` + (best < 0.65 ? ', not much better than chance.' : '.') : '') +
      ' So it goes with the partitions the jobs ran in, more than with what each job asked for.'
  }
  if (byAsked) {
    return `What a job asked for (cores, GPUs, memory, time) tells most of it: without partition and cluster, ` +
      `${without}; partition and cluster alone, ${auc(alone)}.` + (held ? ' TESSERA does as well without them.' : '')
  }
  return `Neither part tells most of it alone: without partition and cluster, ${without || '–'}; partition and ` +
    `cluster alone, ${auc(alone)}.`
}

// TESSERA against a basic model on the same jobs, by the paired range of the difference.
export function compareWords(t) {
  const a = t?.auc || {}
  const r = t?.interval || {}
  if (a.tessera == null) return a.baseline == null ? 'Not measurable: the newest jobs had one outcome only.'
    : `The basic model ranks them at AUC ${auc(a.baseline)}${span(r.baseline)}.`
  if (a.baseline == null) return `TESSERA ranks them at AUC ${auc(a.tessera)}${span(r.tessera)}.`
  const T = `${auc(a.tessera)}${span(r.tessera)}`
  const B = `${auc(a.baseline)}${span(r.baseline)}`
  const range = Array.isArray(r.difference) ? r.difference : null
  const diff = range ? ` The difference, ${signed(range[0])} to ${signed(range[1])},` : ''
  const side = sideOf(a.tessera, a.baseline, range)
  const gap = Math.abs(a.tessera - a.baseline)
  const how = gap < 0.05 ? 'a little better' : 'better'
  const vs = 'Against a basic model (a logistic regression trained on the same jobs): '
  if (side > 0) return `${vs}TESSERA ranks them ${how}, AUC ${T} against ${B}.` + (diff ? `${diff} is clear of zero.` : '')
  if (side < 0) return `${vs}the basic model ranks them ${how} here, AUC ${B} against TESSERA's ${T}.` +
    (diff ? `${diff} is clear of zero.` : '')
  return `${vs}they rank them about as well, AUC ${T} and ${B}.` + (diff ? `${diff} spans zero.` : '')
}

export function sizeWords(t, target) {
  if (!t) return ''
  if (t.skipped) return t.skipped
  const did = TARGETS[target]?.did || 'did'
  const rt = t.rate_train != null ? ` (${pc(t.rate_train)} ${did})` : ''
  const rh = t.rate_holdout != null ? ` (${pc(t.rate_holdout)})` : ''
  return `Learned from ${fmt(t.train)} earlier jobs${rt}; tested on the ${fmt(t.holdout)} newest${rh}, which it ` +
    'had not seen.' + (t.now ? ` It also scored the ${fmt(t.now)} jobs running or waiting then.` : '')
}

// The newest jobs did it far more (or less) often than the earlier ones the models
// learned from: worth knowing for the cluster, and for the models.
export function shiftWords(t, target) {
  const a = t?.rate_train
  const b = t?.rate_holdout
  if (a == null || b == null || a <= 0) return ''
  if (Math.abs(b - a) < 0.1 && b / a < 1.5 && a / b < 1.5) return ''
  const did = TARGETS[target]?.did || 'did'
  return `The newest jobs ${did} ${b > a ? 'far more' : 'far less'} often than the earlier ones (${pc(b)} against ` +
    `${pc(a)}): the mix of jobs changed.`
}

export function runWords(r) {
  const s = r?.summary
  if (!s) return ''
  const how = s.engine === 'tessera' ? `TESSERA on ${r.worker}'s ${s.device === 'cuda' ? 'GPU' : 'CPU'}`
    : `a logistic regression on ${r.worker}`
  const mins = s.seconds != null ? `, ${s.seconds < 90 ? `${Math.round(s.seconds)} s` : `${Math.round(s.seconds / 60)} min`}` : ''
  const days = r.plan?.jobs_days ? ` Jobs that ended in the ${fmt(r.plan.jobs_days)} days before it.` : ''
  return `Last result, request ${r.id} (${hm(r.finished_at)}): ${how}${mins}; asked by ${r.asked_by}.${days}`
}

// TESSERA's parts, heaviest first, with what each looks at.
const PART = { gnn: 'similar jobs', lstm: 'a sequence model', ae: 'how unusual a job looks' }
export function partsWords(weights) {
  if (!weights) return ''
  return Object.entries(weights).sort((x, y) => y[1] - x[1])
    .map(([k, v]) => `${k.toUpperCase()} ${Math.round(v * 100)}%${PART[k] ? ` (${PART[k]})` : ''}`).join(', ')
}

// Nearly every held-out job one way: the AUC rests on the few the other way.
export function fewWords(t, target) {
  const r = t?.rate_holdout
  if (r == null || !t?.holdout) return ''
  const few = Math.round(Math.min(r, 1 - r) * t.holdout)
  if (r < 0.95 && r > 0.02) return ''
  const did = TARGETS[target]?.did || 'did'
  return r >= 0.95
    ? `Almost all of the held-out jobs ${did} (${Math.round(r * 100)}%); with about ${fmt(few)} that didn't, the AUCs say little.`
    : `Very few of the held-out jobs ${did} (about ${fmt(few)}); the AUCs say little.`
}

// How much of what they asked the jobs used (the time, or the cores: fix 113), and how
// many count at a few thresholds. Under 1%, with a decimal; under 0.1%, "0.1%".
export function share(v) {
  const n = Number(v)
  if (n >= 0.01) return `${Math.round(n * 100)}%`
  if (n >= 0.001) return `${(n * 100).toFixed(1)}%`
  return '0.1%'
}

export function spreadWords(spread, threshold) {
  const at = spread?.used_at
  if (!at) return ''
  const cores = spread.of === 'cores'
  const whose = cores ? 'completed jobs that asked for 2 cores or more' : 'completed jobs'
  const what = cores ? 'of their cores busy, on average' : 'of the time they asked for'
  const used = `Of the ${fmt(spread.jobs)} ${whose}, half ${cores ? 'kept under' : 'used under'} ${share(at['0.5'])} ` +
    `${what}; a quarter under ${share(at['0.25'])}; 9 in 10 under ${share(at['0.9'])}.`
  const w = spread.wasted_at || {}
  const ts = Object.keys(w).sort((a, b) => Number(a) - Number(b))
  const line = (k) => (Number(k) === 0.5 ? 'half' : `${Math.round(Number(k) * 100)}%`)
  const counted = ts.map((k) => `more than ${line(k)} ${cores ? 'unused' : 'unused'}, ${share(w[k])}` +
    `${Number(k) === Number(threshold) ? " (this run's line)" : ''}`).join('; ')
  const label = cores ? 'How many count as idle depends on the line drawn: of their cores'
    : 'How many count as wasted depends on the line drawn: of their time'
  return counted ? `${used} ${label}, ${counted}.` : used
}

export function similarityWords(summary, t) {
  const how = summary?.tessera?.similarity
  const backend = t?.similarity
  if (!how && !backend) return ''
  return [how && `${how} similarity`, backend].filter(Boolean).join(', ')
}

// A fairer test (fix 131; nomad 1.50.0): period by period ([ml.train] rolling: each of the
// last periods, weeks by default, held out in turn, the models trained on what ended before
// it) and new people (people_folds: each group's newest jobs tested on models that never saw
// its people). In a sentence: in how many tests TESSERA ranked better, about as well, or worse
// than the basic model, by each test's paired range; and the mean AUCs.
const unitOf = (days, n) => (days === 7 ? `week${n === 1 ? '' : 's'}` : `period${n === 1 ? '' : 's'} of ${days} days`)

function overWords(over, total, unit) {
  if (!over || !over.tests) return ''
  const c = over.clear || {}
  const n = over.tests
  const of = `${n} ${unit(n)}`
  const t = over.auc?.tessera
  const b = over.auc?.baseline
  const skipped = total - n
  const tail = skipped > 0 ? `; ${skipped} could not be measured.` : '.'
  if (t == null) return `The basic model ranked them at AUC ${auc(b)} on average, over ${of}${tail}`
  const parts = [c.above && `better in ${c.above}`, c.spans && `about as well in ${c.spans}`,
    c.below && `worse in ${c.below}`].filter(Boolean)
  if (!parts.length) return `TESSERA ranked them at AUC ${auc(t)} on average, the basic model at ${auc(b)}, over ${of}${tail}`
  parts[0] += ` of ${of}`
  return `Against the basic model, TESSERA ranked them ${parts.join(', ')} (AUC ${auc(t)} against ${auc(b)} on ` +
    `average)${tail}`
}

function steadyWords(over) {
  const c = over?.clear
  if (!c || !(over.tests >= 3)) return over?.tests >= 2 ? 'Not the same in every test.' : ''
  return c.above === over.tests || c.below === over.tests || c.spans === over.tests
    ? 'The same in every test.' : 'Not the same in every test.'
}

function testsWords(block, list, first, unit) {
  if (!block?.[list]?.length) return null
  const total = block[list].length
  const without = block.over_without_place && overWords(block.over_without_place, total, unit)
  return {
    first: `${first} ${overWords(block.over, total, unit) || 'None could be measured.'}`,
    without: without ? `Without partition and cluster: ${without.charAt(0).toLowerCase()}${without.slice(1)}` : '',
    then: steadyWords(block.over),
  }
}

export function rollingWords(t) {
  const r = t?.rolling
  const days = r?.days || 7
  const unit = (n) => unitOf(days, n)
  return testsWords(r, 'periods', `Each of the last ${r?.periods?.length} ${unit(r?.periods?.length)} was held out in ` +
    'turn, the models trained on the jobs that ended before it.', unit)
}

export function peopleWords(t) {
  const g = t?.people
  const unit = (n) => `group${n === 1 ? '' : 's'}`
  return testsWords(g, 'groups', `New people: everyone was dealt into ${g?.groups?.length} groups, and each group's ` +
    "newest jobs were ranked by models trained on everyone else's earlier jobs, never on its own people's.", unit)
}

// The tests, one row each: which (from when, or which group), how many tested, how often they did
// it, each model's AUC, and the difference's range (with everything, and without partition and
// cluster when measured).
export function testRows(list) {
  return (list || []).map((m) => {
    const d = m.interval?.difference
    const w = m.without_place
    const wd = w?.interval?.difference
    return {
      key: m.start ? `from ${m.start}` : `group ${m.group}`,
      tested: fmt(m.test ?? 0),
      rate: m.rate_test == null ? '–' : pc(m.rate_test),
      skipped: m.skipped || '',
      tessera: auc(m.auc?.tessera),
      baseline: auc(m.auc?.baseline),
      difference: Array.isArray(d) ? `${signed(d[0])} to ${signed(d[1])}` : '–',
      without: w ? `${auc(w.auc?.tessera)} / ${auc(w.auc?.baseline)}` +
        (Array.isArray(wd) ? ` (${signed(wd[0])} to ${signed(wd[1])})` : '') : '',
    }
  })
}

// ---- Fix 132: the card in plain words -------------------------------------------------------

const WILL = {
  failure: 'will fail',
  waste: 'will leave most of its time unused',
  idle: 'will leave most of its cores idle',
}
const LAST = {
  failure: 'failed',
  waste: 'left most of its time unused',
  idle: 'left most of its cores idle',
}

// A share as "about N in 10" (0.38 -> "about 4 in 10"); ``times``: "about 4 times in 10".
export function in10(v, times = false) {
  if (v == null || Number.isNaN(Number(v))) return null
  const n = Math.round(Number(v) * 10)
  const unit = times ? (n === 1 ? ' time' : ' times') : ''
  if (n <= 0) return times ? 'less than once in 10' : 'less than 1 in 10'
  if (n >= 10) return 'nearly always'
  return `about ${n}${unit} in 10`
}

// How often a warning would be right, and how many it would catch: TESSERA's (else the basic
// model's), from nomad 1.51.0's figures, else from the top tenth of older runs.
export function warnFigures(t) {
  const rate = t?.rate_holdout
  const pick = (m) => {
    const f = t?.tenth?.[m]
    if (f?.right != null) return { right: f.right, caught: f.caught }
    const top = t?.top_tenth?.[m]
    if (top == null) return null
    return { right: top, caught: rate > 0 ? Math.min(1, (top * 0.1) / rate) : null }
  }
  const tes = pick('tessera')
  const base = pick('baseline')
  return { rate, tessera: tes, baseline: base, who: tes ? 'TESSERA' : 'the basic model', main: tes || base }
}

const meets = (f, plan) => f && f.right != null && f.right >= (plan?.warn_right ?? 0.8) &&
  (f.caught ?? 0) >= (plan?.warn_caught ?? 0.5)

const barWords = (plan, did) => {
  const r = Math.round((plan?.warn_right ?? 0.8) * 10)
  const c = plan?.warn_caught ?? 0.5
  return `right at least ${r} times in 10 and catch at least ${c === 0.5 ? 'half' : `${Math.round(c * 100)}%`} of ` +
    `the jobs that ${did}`
}

// The answer first: good enough to warn people, or not (by [ml.train] warn_right and warn_caught).
export function verdictWords(t, target, plan) {
  const f = warnFigures(t)
  if (!f.main) return null
  const rule = t?.rule
  const good = [['TESSERA', f.tessera], ['the basic model', f.baseline], ['the simple rule', rule]]
    .filter(([, x]) => meets(x, plan)).map(([n]) => n)
  if (good.length) return { good: true, text: `Good enough to warn people (${good.join(', ')}).` }
  return {
    good: false,
    text: 'Not reliable enough to warn people.',
    why: `To warn people, a warning should be ${barWords(plan, TARGETS[target]?.did || 'did it')}.`,
  }
}

// The plain sentences: a warning's worth, the simple rule, month by month, new people, and
// what it relies on. Each null when there is nothing to say.
export function plainWords(t, target) {
  const f = warnFigures(t)
  const did = TARGETS[target]?.did || 'did it'
  const out = {}
  if (f.main?.right != null && f.rate != null) {
    const wrong = f.main.right < f.rate * 0.9
    out.warns = wrong
      ? `If ${f.who} warns that a job ${WILL[target] || 'will do it'}, it is right ${in10(f.main.right, true)}: less ` +
        `often than picking jobs at random (${in10(f.rate)}). Here it points the wrong way.`
      : `If ${f.who} warns that a job ${WILL[target] || 'will do it'}, it is right ${in10(f.main.right, true)}; picking ` +
        `jobs at random, ${in10(f.rate)}.` +
        (f.main.caught != null ? ` Warning about one job in ten, it would have caught ${in10(f.main.caught)} of ` +
          `the jobs that ${did}.` : '')
  }
  const r = t?.rule
  if (r?.right != null) {
    const same = r.models?.tessera || r.models?.baseline
    const cmp = same?.right != null
      ? (r.right > same.right + 0.05 ? 'does better' : r.right < same.right - 0.05 ? 'does worse' : 'does about as well')
      : null
    out.rule = `A simple rule, warning whenever the person's last job ${LAST[target] || 'did it'}, is right ` +
      `${in10(r.right, true)} and catches ${in10(r.caught)} of them` +
      (cmp ? `: it ${cmp} than ${f.who} warning about as many jobs (${in10(same.right, true)}).` : '.')
  }
  const roll = t?.rolling
  const ro = roll?.over
  if (ro?.tests) {
    const days = roll.days || 7
    const unit = days === 30 ? 'month' : days === 7 ? 'week' : `period of ${days} days`
    const n = ro.tests
    const tes = ro.tenth?.tessera?.right ?? ro.tenth?.baseline?.right
    const parts = []
    if (tes != null) parts.push(`${f.who} was right ${in10(tes, true)} when warning`)
    if (ro.rule?.right != null) parts.push(`the simple rule ${in10(ro.rule.right)}`)
    const c = ro.clear || {}
    const vs = ro.auc?.tessera != null && (c.above || c.below || c.spans)
      ? ` Against a basic statistical model, TESSERA ranked the jobs better in ${c.above || 0} of ${n}` +
        (c.below ? `, worse in ${c.below}` : '') + '.'
      : ''
    out.months = `Tested ${unit} by ${unit} (each of the last ${n} ${unit === 'month' || unit === 'week' ? `${unit}s` : 'periods'} ` +
      `on its own)${parts.length ? `: ${parts.join('; ')}.` : '.'}${vs}`
  }
  const pg = t?.people
  const po = pg?.over
  if (po?.tests) {
    const rates = (pg.groups || []).map((g) => g.rate_test).filter((x) => x != null)
    const rate = rates.length ? rates.reduce((a, b) => a + b, 0) / rates.length : null
    const tes = po.tenth?.tessera?.right ?? po.tenth?.baseline?.right
    out.people = `For people it had never seen` +
      (tes != null ? `, it was right ${in10(tes, true)} when warning` : '') +
      (rate != null ? `; picking at random, ${in10(rate)}` : '') +
      (po.rule?.right != null ? `; the simple rule, ${in10(po.rule.right)}` : '') + '.'
  }
  const full = t?.auc?.baseline
  const alone = t?.place_alone?.auc?.baseline
  const w = t?.without_place?.auc?.baseline
  if (full != null && full >= 0.6) {
    const share = (v) => (v == null ? 0 : (v - 0.5) / (full - 0.5))
    if (share(alone) >= 0.8 && share(w) < 0.8) out.relies = 'Most of what it knows is where a job runs (which cluster and partition), not what the job asks for.'
    else if (share(w) >= 0.8 && share(alone) < 0.8) out.relies = 'Most of what it knows is what a job asks for (cores, memory, time), not where it runs.'
  }
  return out
}
