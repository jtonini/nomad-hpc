// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// My jobs now, live (fix 97): /api/home/live's answers -- each cluster's
// queue asked as you, through its gate -- put over what the hub last read,
// cluster by cluster. A cluster that didn't answer keeps what nomad read.
// No JSX here: node --test reads it.
import { RUNNING } from './jobs.js'
import { noAccount } from './accounts.js'

export const SHOWN = 25          // rows on Home, as the server's own list

// A Slurm time ("1-02:03:04", "02:03:04", "03:04") as seconds; null when not one ("UNLIMITED").
export function slurmSeconds(s) {
  const m = /^(?:(\d+)-)?(?:(\d+):)?(\d+):(\d+)$/.exec(String(s || '').trim())
  if (!m) return null
  const [, d, h, mi, se] = m
  return ((Number(d || 0) * 24 + Number(h || 0)) * 60 + Number(mi)) * 60 + Number(se)
}

const pad = (n) => String(n).padStart(2, '0')
// A local time as the hub writes them ("2026-11-10T21:05:00").
export function localIso(ms) {
  const d = new Date(ms)
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`
}

// The GPUs a job asked for, from squeue's %b (per node: "gres/gpu:1", "gres/gpu:a40:2", "gres/gpu"; "N/A").
export function gpusOf(gres, nodes = 1) {
  const s = String(gres || '')
  const m = /gpu(?::[A-Za-z][\w.-]*)?[:=](\d+)/.exec(s)
  const per = m ? Number(m[1]) : /(^|[/:,])gpu($|,)/.test(s) ? 1 : 0
  return per * Math.max(1, Number(nodes) || 1)
}

function fromLive(l, site, now, row) {
  const state = String(l.state || '').split(' ')[0]
  const running = RUNNING.has(state)
  const used = slurmSeconds(l.time)
  const limit = slurmSeconds(l.limit)
  const r = { ...(row || {}), site, job_id: row?.job_id ?? l.job, job_name: row?.job_name || l.name || null,
              state, running, now_live: true }
  // Started since nomad's reading: when, from how long it has run.
  if (running && used != null && !(row?.start_time && RUNNING.has(row.state))) r.start_time = localIso(now.getTime() - used * 1000)
  if (!running) {
    const why = String(l.where || '').replace(/^\((.*)\)$/, '$1')
    r.pending_reason = why || row?.pending_reason || null
  }
  if (limit != null && !row?.req_time_seconds) r.req_time_seconds = limit
  // Where it runs and what it asked for (fix 140; gates from nomad 1.58.1): the cluster's answer is the newer
  if (l.partition) r.partition = l.partition
  const where = String(l.where || '')
  if (running && where && !where.startsWith('(')) r.node_list = where
  if (!row?.req_cpus && /^\d+$/.test(String(l.cpus || ''))) r.req_cpus = Number(l.cpus)
  if (!row?.req_gpus && l.gres != null) { const g = gpusOf(l.gres, l.nodes); if (g) r.req_gpus = g }
  return r
}

const when = (j) => {
  const t = j.running ? j.start_time : j.submit_time
  const d = t ? new Date(String(t).replace(' ', 'T')).getTime() : NaN
  return Number.isNaN(d) ? Infinity : d          // new to nomad: the newest
}

// jobs: /api/home's "now"; live: /api/home/live's answer (or nothing yet).
// {jobs: all of them, shown: the first SHOWN, counts, ended (gone from a
// cluster's queue since nomad's reading), live: clusters that answered,
// failed: {cluster: why}}. Running first, the newest first.
export function mergeLive(jobs, live, now = new Date()) {
  const sites = live?.available ? (live.sites || {}) : {}
  const answered = Object.keys(sites).filter((n) => sites[n]?.ok).sort()
  const failed = {}
  for (const [n, s] of Object.entries(sites)) if (!s?.ok) failed[n] = s?.error || 'no answer'
  const queues = new Map(answered.map((n) => [n, new Map((sites[n].jobs || []).map((l) => [String(l.job), l]))]))
  const out = []
  const kept = new Set()
  let ended = 0
  for (const j of jobs || []) {
    const queue = queues.get(j.site)
    if (!queue) { out.push(j); continue }
    const l = queue.get(String(j.job_id))
    if (!l) { ended += 1; continue }
    kept.add(`${j.site}\u0000${l.job}`)
    out.push(fromLive(l, j.site, now, j))
  }
  for (const n of answered) {
    for (const l of sites[n].jobs || []) if (!kept.has(`${n}\u0000${l.job}`)) out.push(fromLive(l, n, now, null))
  }
  const running = (j) => (j.running != null ? Boolean(j.running) : RUNNING.has(j.state))
  out.sort((a, b) => {
    if (running(a) !== running(b)) return running(b) - running(a)
    const ta = when(a)
    const tb = when(b)
    return ta === tb ? 0 : tb > ta ? 1 : -1
  })
  const counts = { running: out.filter(running).length, waiting: out.filter((j) => !running(j)).length }
  return { jobs: out, shown: out.slice(0, SHOWN), counts, ended, live: answered, failed }
}

const list = (xs) => (xs.length < 2 ? xs.join('') : `${xs.slice(0, -1).join(', ')} and ${xs[xs.length - 1]}`)

// The lines under the list: which clusters answered now, which didn't, what ended since.
export function liveNotes(m) {
  const out = []
  if (m.live.length) out.push(`Asked of ${list(m.live)} just now.`)
  // A cluster where you have no account (fix 133) isn't one that didn't answer: My clusters says it.
  const failed = Object.keys(m.failed).filter((n) => !noAccount(m.failed[n])).sort()
  if (failed.length) out.push(`${list(failed)} didn't answer now: ${failed.length === 1 ? 'its jobs are' : 'their jobs are'} as nomad last read ${failed.length === 1 ? 'it' : 'them'}.`)
  if (m.ended) out.push(`${m.ended} job${m.ended === 1 ? '' : 's'} ended since nomad's last reading: ${m.ended === 1 ? 'it shows' : 'they show'} under Ended lately within a few minutes.`)
  return out
}
