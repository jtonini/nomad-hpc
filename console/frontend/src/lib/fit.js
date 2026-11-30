// How much of what a job asked for it used (fix 86): the cores it kept busy
// on average and the most memory it held at once, each against what it
// asked for, from Slurm's accounting once the job ended. Pure, so tested.

const one = (x) => (x < 10 ? Math.round(x * 10) / 10 : Math.round(x))

// Cores kept busy, of those asked: CPU time over what the cores could have
// done while it ran (nomad's avg_cpu_percent). Null when not measured.
export function coreFit(pct, cpus) {
  if (pct == null || !Number.isFinite(Number(pct))) return null
  const p = Number(pct)
  const n = Number(cpus) > 0 ? Number(cpus) : null
  if (!n) return { text: `${Math.round(p)}%`, tone: null, title: `${Math.round(p)}% of what its cores could have done` }
  const busy = one((p / 100) * n)
  const low = n >= 2 && p < 50
  return {
    text: `${busy} of ${n}`,
    tone: low ? 'low' : null,
    title: `About ${busy} of the ${n} ${n === 1 ? 'core' : 'cores'} asked kept busy on average (${Math.round(p)}%)`
      + (low ? ': asking for fewer would leave the rest to others' : ''),
  }
}

// Memory at its peak, of what it asked (per node: what Slurm asks and
// measures). Null when either isn't known (a peak of 0 is "not measured").
// A job that ran several tasks at once (fix 88; nomad's max_tasks: since
// 1.32.2 steps run side by side added up, before the most one step ran):
// Slurm keeps the peak of its largest task, not of all of them together, so
// the peak is said a task and not set against what was asked (an 8-task job
// of 1.5 GB a task, 16 GB asked, isn't 9% used). nomad's own score leaves
// such a job's memory unscored too.
export function memFit(peakGb, reqMb, nodes, tasks) {
  const peak = Number(peakGb)
  const asked = Number(reqMb) / 1024
  if (!(peak > 0) || !(asked > 0)) return null
  const per = Number(nodes) > 1 ? ' per node' : ''
  const n = Number(tasks)
  if (n > 1) {
    // One task runs on one node: its own peak near what a node asked is near
    // the limit whatever the others held.
    const full = peak / asked >= 0.95
    return {
      text: `${one(peak)} GB a task`,
      tone: full ? 'full' : null,
      share: null,
      said: true,                        // in words in a job's details, though not coloured
      title: `Its largest task held ${one(peak)} GB at its peak. It ran ${n} tasks at once, and Slurm keeps the peak of `
        + `the largest, not of all of them together, so it can't be set against the ${one(asked)} GB asked${per}`
        + (full ? `. That one task alone held near all a node asked, so a little more would be safer` : ''),
    }
  }
  const share = peak / asked
  const tone = share >= 0.95 ? 'full' : share < 0.25 && asked - peak >= 4 ? 'low' : null
  return {
    text: `${one(peak)} of ${one(asked)} GB`,
    tone,
    share,
    title: `At its peak it held ${one(peak)} GB of the ${one(asked)} GB asked${per} (${Math.round(share * 100)}%)`
      + (tone === 'low' ? ': asking for less lets a job start sooner and leaves the rest to others'
        : tone === 'full' ? ': near all it asked for, so a little more would be safer' : ''),
  }
}

// The text colour of a tone.
export const TONE = { low: 'text-amber-400', full: 'text-red-400' }

// What a running job uses now (fix 87): nomad 1.32's job_live, read by sstat
// at its site, against what it asked. Cores: busy since nomad's last reading,
// else on average since it started. Memory: the most it has held so far.
// Amber only once it has run half an hour (a job just started hasn't found
// its stride); red whenever near all it asked. Null when not measured.
// Memory (fix 88, nomad 1.32.2): Slurm's peak is its largest task's, so a
// job of many tasks at once (MPI, or steps side by side) is shown by what
// they held together at nomad's readings; red when near what was asked;
// amber only when even their own peaks added up (never less than the job's
// peak) are under a quarter of what one node asked. A job on several nodes:
// all of them together, how Slurm spread its tasks not being known.
export const SETTLED_S = 1800

// Tasks running at once (fix 88): its running steps' tasks (nomad's job_live
// tasks), its script's shell (the batch step, or salloc's interactive one)
// left out while steps it started run.
export function tasksAtOnce(live) {
  const n = Number(live?.tasks)
  if (!(n > 0)) return null
  const steps = String(live?.steps || '').split(',').filter(Boolean)
  const shells = steps.filter((x) => x === 'batch' || x === 'interactive').length
  return steps.length > shells ? n - shells : n
}

export function liveFit(live, j) {
  if (!live || !live.measured) return null
  const cpus = Number(j?.req_cpus) > 0 ? Number(j.req_cpus) : null
  const settled = Number(live.elapsed_s) >= SETTLED_S
  let cores = null
  const busy = live.busy_now ?? live.busy_avg
  if (busy != null && cpus) {
    const b = one(Number(busy))
    const low = settled && cpus >= 2 && busy / cpus < 0.5
    const since = live.busy_now != null ? "since nomad's last reading" : 'on average since it started'
    cores = {
      text: `${b} of ${cpus}`,
      tone: low ? 'low' : null,
      title: `${b} of the ${cpus} cores asked busy ${since}`
        + (live.busy_now != null && live.busy_avg != null ? ` (${one(Number(live.busy_avg))} on average since it started)` : '')
        + (low ? ': fewer would do' : ''),
    }
  }
  let mem = null
  const asked = Number(j?.req_mem_mb) / 1024                    // a node's
  const nodes = Number(j?.req_nodes) > 1 ? Number(j.req_nodes) : Number(live.nodes) > 1 ? Number(live.nodes) : 1
  const all = asked * nodes
  const gb = (mb) => (Number(mb) > 0 ? Number(mb) / 1024 : 0)
  const k = tasksAtOnce(live) || 1
  // The most it held, as read: all its tasks together at nomad's readings
  // (nomad 1.32.2 keeps the most since it started), or now, or its largest
  // task's peak. Never more than its real peak (but for shared memory).
  const held = Math.max(gb(live.held_most_mb), gb(live.rss_now_mb), gb(live.peak_rss_mb))
  // Never less than its real peak, wherever Slurm put its tasks: their own
  // peaks added up (1.32.2), or, with one task at a time, what it held (a
  // site's older nomad). Unknown for many tasks on an older nomad: no amber.
  const bound = live.peaks_sum_mb != null ? Math.max(gb(live.peaks_sum_mb), held) : k > 1 ? null : held
  if (held > 0 && asked > 0) {
    const share = held / all
    // One task runs on one node: its peak near what a node asked is near the
    // limit, though the job's nodes together aren't (fix 88).
    const oneFull = share < 0.95 && gb(live.peak_rss_mb) / asked >= 0.95
    // No amber once a step has ended or come and gone unseen (nomad 1.32.2):
    // what it held after the last reading isn't known.
    const tone = share >= 0.95 || oneFull ? 'full'
      : settled && bound != null && !live.steps_unseen && bound / asked < 0.25 && asked - bound >= 4 ? 'low' : null
    const over = held > all * 1.02
    const where = nodes > 1 ? ` on its ${nodes} nodes together (${one(asked)} GB a node)` : ''
    const now = gb(live.rss_now_mb) > 0 ? `; ${one(gb(live.rss_now_mb))} GB now` : ''
    const added = live.peaks_sum_mb != null ? `: added up, at most ${one(bound)} GB` : ''
    const alone = oneFull ? `. Its largest task alone held ${one(gb(live.peak_rss_mb))} GB of the ${one(asked)} GB a node asked` : ''
    const said = over ? ": more than it asked for. Slurm counts memory its processes share once per process, so "
        + 'this can read more than it holds; a job that needs more than it asked is stopped'
      : tone === 'low' ? ": Slurm can't shrink a running job, but next time it could ask for less"
        : tone === 'full' ? ': near all it asked for; a job that needs more than it asked is stopped' : ''
    mem = {
      text: `${one(held)} of ${one(all)} GB`,
      tone,
      said: k > 1 || nodes > 1,
      title: (k > 1
        ? `Its ${k} tasks held together at most ${one(held)} GB of the ${one(all)} GB asked${where} at nomad's `
          + `readings (every few minutes: a peak between them isn't seen)${now}. Slurm keeps each task's own peak `
          + `(${one(gb(live.peak_rss_mb))} GB its largest), not theirs together${added}`
        : `It has held at most ${one(held)} GB of the ${one(all)} GB asked${where} so far `
          + `(${Math.round(share * 100)}%)${now}`)
        + alone + said,
    }
  }
  if (!cores && !mem) return null
  return { cores, mem, asOf: live.sampled_at }
}
