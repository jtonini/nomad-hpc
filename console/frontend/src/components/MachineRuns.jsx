// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// Jobs on lab machines (fix 148, nomad 1.67.0): the person's jobs on one lab
// machine, on the Submit page (the end of each one's output, and Stop), and
// their jobs on lab machines started from here lately, on Home. Each asked
// of the machine's nomad-gate as the person (POST /api/submit/ask; Home:
// GET /api/submit/machine-runs, the machines with a job of theirs only).
import { Fragment, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { ChevronDown, ChevronRight, Loader2, Monitor, RefreshCw } from 'lucide-react'
import { useApi } from '@/hooks/useApi'
import { cn } from '@/lib/utils'
import { askGate } from '@/lib/gate'
import { Chip } from '@/components/JobsNow'
import { InfoTip } from '@/components/common/InfoTip'
import { fileName, gb, holds, running, stateWords, timeWords } from '@/lib/machineRuns'

const tone = (r) => (running(r) ? 'run' : ['time', 'memory', 'lost', 'failed'].includes(r.why) ? 'bad'
  : r.why === 'finished' && r.exit !== 0 ? 'bad' : 'ok')

function Output({ site, run }) {
  const [a, setA] = useState(null)
  useEffect(() => {
    let gone = false
    askGate({ site, op: 'run', run }).then((x) => { if (!gone) setA(x) })
    return () => { gone = true }
  }, [site, run])
  if (!a) return <p className="flex items-center gap-2 text-xs text-muted-foreground"><Loader2 className="h-3.5 w-3.5 animate-spin" /> Reading it…</p>
  if (!a.ok) return <p className="text-xs text-red-400">{a.error}</p>
  return (
    <div className="space-y-1 text-xs">
      <p className="text-muted-foreground">
        {a.output ? <>Its output: <span className="font-mono">{a.output}</span></> : null}
        {a.cpu_s != null ? ` · processor time ${Math.round(a.cpu_s)} s` : ''}
        {a.peak_mem ? ` · memory at most ${gb(a.peak_mem)}` : ''}
        {a.why_words && !running(a) ? ` · ${a.why_words}` : ''}
      </p>
      {a.output_error ? <p className="text-red-400">{a.output_error}</p> : (
        <pre className="max-h-72 overflow-auto rounded-md bg-muted/40 p-2">{a.tail || '(nothing written yet)'}</pre>
      )}
    </div>
  )
}

// The person's jobs on one lab machine, newest first: the end of each one's output, and Stop.
export function MachineRunsThere({ site, tick, onChanged }) {
  const [a, setA] = useState(null)
  const [busy, setBusy] = useState(false)
  const [opened, setOpened] = useState(null)
  const [said, setSaid] = useState(null)
  const live = useRef(true)
  useEffect(() => { live.current = true; return () => { live.current = false } }, [])
  const load = () => {
    setBusy(true)
    askGate({ site, op: 'runs' }).then((x) => { if (live.current) { setA(x); setBusy(false) } })
  }
  useEffect(load, [site, tick])              // eslint-disable-line react-hooks/exhaustive-deps
  const stop = async (run) => {
    if (!window.confirm(`Stop job ${run} on ${site}?`)) return
    setSaid({ run, busy: true })
    const x = await askGate({ site, op: 'stop', run })
    if (!live.current) return
    setSaid({ run, ...x })
    load()
    onChanged?.()
  }
  const runs = a?.runs || []
  return (
    <section className="space-y-3" aria-labelledby="machine-runs">
      <div className="flex flex-wrap items-baseline gap-3">
        <h2 id="machine-runs" className="text-lg font-semibold">My jobs on {site}</h2>
        <button type="button" onClick={load} disabled={busy}
                className="flex items-center gap-1 text-sm text-brand-400 hover:underline disabled:opacity-50">
          <RefreshCw className={cn('h-3.5 w-3.5', busy && 'animate-spin')} aria-hidden="true" /> Ask again
        </button>
      </div>
      {said && !said.busy && (said.ok ? <p className="text-sm text-muted-foreground">Job {said.run} {said.state === 'ended' ? 'stopped' : 'is being stopped'}.</p>
        : <p className="text-sm text-red-400">Job {said.run} wasn&apos;t stopped: {said.error}</p>)}
      {busy && !a ? <p className="flex items-center gap-2 text-sm text-muted-foreground"><Loader2 className="h-4 w-4 animate-spin" /> Asking {site}…</p>
        : a && !a.ok ? <p className="text-sm text-red-400">{a.error}</p> : !runs.length ? (
          <p className="rounded-lg border border-border bg-card p-4 text-sm text-muted-foreground">No job of yours on {site} in the last 30 days.</p>
        ) : (
          // relative: the screen-reader words in the table stay within its scrolling (not the page's width)
          <div className="relative overflow-x-auto rounded-lg border border-border">
            {/* On a phone (fix 157): the job, its state and Stop, with its time
                and what it holds under its number, so that the list and a
                job's output opened under it fit the screen. */}
            <table className="w-full text-sm sm:min-w-[640px]">
              <thead className="bg-muted/40 text-left text-xs text-muted-foreground">
                <tr>
                  <th className="px-3 py-2 font-medium">Job</th><th className="px-3 py-2 font-medium">State</th>
                  <th className="hidden px-3 py-2 font-medium sm:table-cell">Time</th><th className="hidden px-3 py-2 font-medium sm:table-cell">Cores, memory, GPUs</th>
                  <th className="px-3 py-2"><span className="sr-only">Stop</span></th>
                </tr>
              </thead>
              <tbody>
                {runs.map((r) => (
                  <Fragment key={r.run}>
                    <tr className="cursor-pointer border-t border-border align-top hover:bg-muted/30"
                        onClick={(e) => { if (!e.target.closest('button[data-stop]')) setOpened((o) => (o === r.run ? null : r.run)) }}>
                      <td className="px-3 py-2 max-sm:[overflow-wrap:anywhere]">
                        <button type="button" aria-expanded={opened === r.run} className="flex items-center gap-1 text-left">
                          {opened === r.run ? <ChevronDown className="h-3.5 w-3.5 shrink-0" aria-hidden="true" /> : <ChevronRight className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />}
                          <span className="shrink-0 font-mono font-medium">{r.run}</span>
                          <span className="min-w-0 text-muted-foreground">{r.test ? "nomad's test job" : fileName(r.script)}</span>
                          <span className="sr-only">: the end of its output</span>
                        </button>
                        <div className="text-xs text-muted-foreground sm:hidden">
                          {[timeWords(r), r.cpus != null && `${r.cpus} ${Number(r.cpus) === 1 ? 'core' : 'cores'}`, r.mem != null && gb(r.mem),
                            r.gpus && `${r.gpus} GPU${r.gpus === 1 ? '' : 's'}`].filter(Boolean).join(' · ')}
                        </div>
                      </td>
                      <td className="px-3 py-2"><Chip tone={tone(r)}>{stateWords(r)}</Chip></td>
                      <td className="hidden px-3 py-2 text-muted-foreground sm:table-cell">{timeWords(r)}</td>
                      <td className="hidden px-3 py-2 text-muted-foreground sm:table-cell">{holds(r)}</td>
                      <td className="px-3 py-2 text-right">
                        {running(r) && (
                          <button type="button" data-stop onClick={() => stop(r.run)} disabled={said?.busy}
                                  className="rounded-md border border-border px-2 py-1 text-xs hover:bg-accent disabled:opacity-50">Stop</button>
                        )}
                      </td>
                    </tr>
                    {opened === r.run && (
                      <tr className="border-t border-border bg-muted/10">
                        {/* On a phone, as wide as the list and no wider: long lines of output scroll in their own box (fix 157). */}
                        <td colSpan={5} className="px-3 py-2"><div className="max-sm:w-0 max-sm:min-w-full"><Output site={site} run={r.run} /></div></td>
                      </tr>
                    )}
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>
        )}
    </section>
  )
}

// Home: the person's jobs on lab machines started from here lately (nothing when there are none).
export function MachineJobsNow() {
  const { data } = useApi('/submit/machine-runs', { refreshInterval: 60000 })
  const runs = data?.runs || []
  const unread = data?.unread || []
  if (!runs.length && !unread.length) return null
  return (
    <section aria-labelledby="on-machines" className="space-y-3">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <h2 id="on-machines" className="text-lg font-semibold">On lab machines</h2>
        <InfoTip label="What these are">
          Jobs you started on a lab machine from Submit a job in the last week, as each machine says now
          (asked as you, every minute while this page is open). Each runs at the lowest priority on the cores
          it was given, so whoever sits at the machine comes first.
        </InfoTip>
      </div>
      {runs.length > 0 && (
        <ul className="divide-y divide-border rounded-lg border border-border">
          {runs.map((r) => (
            <li key={`${r.machine}:${r.run}`} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2.5 text-sm">
              <Monitor className="h-4 w-4 text-muted-foreground" aria-hidden="true" />
              <span className="font-mono font-medium">{r.run}</span>
              <span className="text-muted-foreground">{r.test ? "nomad's test job" : fileName(r.script)}</span>
              <span className="text-muted-foreground">on {r.machine} · {r.cpus} cores{r.gpus ? ` · ${r.gpus} GPU${r.gpus === 1 ? '' : 's'}` : ''} · {timeWords(r)}</span>
              <span className="ml-auto flex items-center gap-3">
                <Chip tone={tone(r)}>{stateWords(r)}</Chip>
                <Link to={`/submit?site=${encodeURIComponent(r.machine)}`} className="text-brand-400 hover:underline">
                  Open
                </Link>
              </span>
            </li>
          ))}
        </ul>
      )}
      {unread.map((u) => (
        <p key={u.machine} className="text-xs text-muted-foreground">{u.machine} didn&apos;t answer just now: {u.error}</p>
      ))}
    </section>
  )
}
