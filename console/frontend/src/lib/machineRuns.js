// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// Jobs on lab machines (fix 148, nomad 1.67.0): the words and checks of the
// Submit page's lab machine steps and of Home's list. No JSX here.

const MEM = /^(\d{1,7}(?:\.\d{1,3})?)([KMGTkmgt]?)$/
const UNITS = { '': 1024 ** 2, K: 1024, M: 1024 ** 2, G: 1024 ** 3, T: 1024 ** 4 }    // as Slurm: M by default
const TIME = /^(?:(\d{1,3})-)?(\d{1,4})(?::(\d{1,2}))?(?::(\d{1,2}))?$/

export function memBytes(text) {
  const m = MEM.exec(String(text ?? '').trim())
  return m ? Math.round(Number(m[1]) * UNITS[m[2].toUpperCase()]) : null
}

// Seconds, as Slurm reads a time: M, M:S, H:M:S, D-H, D-H:M, D-H:M:S.
export function timeSeconds(text) {
  const m = TIME.exec(String(text ?? '').trim())
  if (!m) return null
  const [, d, a, b, c] = m
  if (d !== undefined) return Number(d) * 86400 + Number(a) * 3600 + Number(b || 0) * 60 + Number(c || 0)
  if (b === undefined) return Number(a) * 60
  if (c === undefined) return Number(a) * 60 + Number(b)
  return Number(a) * 3600 + Number(b) * 60 + Number(c)
}

export const gb = (b) => (b == null ? '?' : b >= 1024 ** 3 ? `${(b / 1024 ** 3).toFixed(b >= 10 * 1024 ** 3 ? 0 : 1)} GB`
  : `${Math.round(b / 1024 ** 2)} MB`)

export function duration(s) {
  if (s == null) return ''
  if (s < 90) return `${Math.round(s)} s`
  if (s < 5400) return `${Math.round(s / 60)} min`
  if (s < 172800) return `${(s / 3600).toFixed(s < 36000 ? 1 : 0)} h`
  return `${(s / 86400).toFixed(1)} days`
}

// What the script's own #SBATCH lines ask for, as the first values here
// (cores, memory, time), each only where it says.
export function fromScript(text) {
  const out = {}
  for (const line of String(text || '').split('\n')) {
    const m = /^#SBATCH\s+(.*)$/.exec(line.trim())
    if (!m) continue
    const words = m[1].split(/\s+/)
    for (let i = 0; i < words.length; i++) {
      const [k, v0] = words[i].split('=')
      const v = v0 ?? words[i + 1]
      if (['--cpus-per-task', '-c'].includes(k) && /^\d+$/.test(v || '')) out.cpus = Number(v)
      else if (['--ntasks', '-n'].includes(k) && /^\d+$/.test(v || '') && !out.cpus) out.cpus = Number(v)
      else if (k === '--mem' && memBytes(v) != null) out.mem = v
      else if (['--time', '-t'].includes(k) && timeSeconds(v) != null) out.time = v
      else if (['--gpus', '-G', '--gpus-per-node', '--gpus-per-task'].includes(k) && /^(\w+:)?\d+$/.test(v || '')) out.gpus = Number(v.split(':').pop())
      else if (k === '--gres' && /^gpu(:[\w.-]+)?(:\d+)?$/.test(v || '')) out.gpus = /:\d+$/.test(v) ? Number(v.split(':').pop()) : 1
    }
  }
  return out
}

// The first values: the script's own where they fit what is free, else a small job.
export function firstValues(text, facts) {
  const said = fromScript(text)
  const free = Math.max(1, facts?.free_cpus ?? 1)
  const cpus = Math.min(said.cpus || Math.min(4, free), free)
  const fits = said.mem && memBytes(said.mem) <= (facts?.free_mem ?? Infinity)
  const gpus = facts?.gpus ? String(Math.min(said.gpus || 0, facts.free_gpus ?? 0)) : '0'
  return { cpus: String(cpus), mem: fits ? said.mem : `${Math.max(1, Math.min(4 * cpus, Math.floor((facts?.free_mem ?? 4 * 1024 ** 3) / 1024 ** 3)))}G`,
           time: said.time || '4:00:00', gpus }
}

// What is wrong with the values, field by field (empty: nothing).
export function problems(v, facts, mostHours) {
  const out = {}
  const cpus = Number(v.cpus)
  if (!/^\d{1,4}$/.test(String(v.cpus || '')) || cpus < 1) out.cpus = 'a whole number, at least 1'
  else if (facts && cpus > facts.free_cpus) out.cpus = `at most ${facts.free_cpus} free now`
  const mem = memBytes(v.mem)
  if (mem == null) out.mem = 'a size like 8G or 500M'
  else if (mem < 16 * 1024 ** 2) out.mem = 'at least 16M'
  else if (facts && mem > facts.free_mem) out.mem = `at most ${gb(facts.free_mem)} free now`
  const secs = timeSeconds(v.time)
  if (secs == null) out.time = 'a time like 4:00:00 or 1-00:00:00'
  else if (secs < 60) out.time = 'at least a minute'
  else if (mostHours && secs > mostHours * 3600) out.time = `at most ${mostHours} hours here`
  const gpus = String(v.gpus ?? '0').trim() || '0'
  if (!/^\d{1,2}$/.test(gpus)) out.gpus = 'a whole number, 0 or more'
  else if (facts && Number(gpus) > (facts.free_gpus ?? 0)) out.gpus = facts.gpus ? `at most ${facts.free_gpus ?? 0} free now` : 'none here'
  return out
}

// One sentence on what the machine has and what nomad's jobs may hold of it.
export function machineWords(f) {
  if (!f?.ok) return ''
  const said = `${f.machine} has ${f.cpus} cores and ${gb(f.mem)} of memory. nomad's jobs may use ${f.share}% of it ` +
    `together: ${f.may_cpus} cores and ${gb(f.may_mem)}. Free now: ${f.free_cpus} cores and ${gb(f.free_mem)}.`
  if (!f.gpus) return said
  const names = (f.gpu_names || []).join(', ')
  return `${said} GPUs, each to one job at a time: ${f.gpus}${names ? ` (${names})` : ''}, ${f.free_gpus} free now` +
    (f.busy_gpus ? ` (${f.busy_gpus} with another program computing on ${f.busy_gpus === 1 ? 'it' : 'them'})` : '') + '.'
}

export const running = (r) => r?.state === 'running' || r?.state === 'starting'

// A job's state in a few words: "Running", or how it ended.
export function stateWords(r) {
  if (running(r)) return r.state === 'starting' ? 'Starting' : 'Running'
  const why = { finished: r.exit === 0 ? 'Finished' : `Finished (exit ${r.exit})`, time: 'Stopped: past its time',
                memory: 'Stopped: past its memory', stopped: 'Stopped', lost: 'Ended unseen', failed: "Couldn't start" }
  return why[r?.why] || 'Ended'
}

// How long it has run, and how long it may still run.
export function timeWords(r, now = new Date()) {
  const started = r?.started ? new Date(r.started) : null
  if (!started || Number.isNaN(started.getTime())) return ''
  const end = r.ended ? new Date(r.ended) : now
  const ran = Math.max(0, (end - started) / 1000)
  if (!running(r)) return `ran ${duration(ran)}`
  const left = r.limit != null ? Math.max(0, r.limit - ran) : null
  return `${duration(ran)} so far${left != null ? `, ${duration(left)} left` : ''}`
}

export const fileName = (p) => String(p || '').split('/').pop()

// What a job holds: cores, memory, and its GPUs if any.
export const holds = (r) => `${r.cpus} · ${gb(r.mem)}${r.gpus ? ` · ${r.gpus} GPU${r.gpus === 1 ? '' : 's'}` : ''}`
