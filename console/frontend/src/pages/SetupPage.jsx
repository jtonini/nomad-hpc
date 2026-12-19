// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// /setup#KEY (nomad 1.72.0): `nomad init --web`, a lab's setup in the
// browser. Shown by the small setup app on the lab's machine, before the
// Console exists; the same questions as the terminal's "my own lab", each on
// a screen of its own, starting from what nomad found by itself. Nothing is
// written before "Write it"; then the Console takes this address's place.
// In the demo (1.74.0) the same pages walk through it on the demo's made-up
// machines (nomad.setup.tryout): hello says demo, and nothing is written.
import { here } from '@/lib/base'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  ArrowLeft, ArrowRight, Check, CheckCircle2, CircleAlert, CircleDashed, Copy, FlaskConical,
  HardDrive, Loader2, Mail, Monitor, RotateCw, Server, Terminal, Users,
} from 'lucide-react'
import {
  STEPS, consoleAt, earlierLines, firstAnswers, fixLine, here as onThisAddress, keyFromHash, markOf,
  matchesFor, notReady, peopleOf, problems, signedIn, siteFor, toSend, toggled, words,
} from '@/lib/setup'

const STORE = 'nomad_setup_key'
const DONE = 'nomad_setup_done'
let taken = null                               // read once, before the address is cleaned

function theKey() {
  if (taken !== null) return taken
  taken = keyFromHash(window.location.hash)
  try {
    if (taken) sessionStorage.setItem(STORE, taken)
    else taken = sessionStorage.getItem(STORE) || ''
  } catch { /* a page that can't keep it asks for the link again on reload */ }
  if (window.location.hash) window.history.replaceState(null, '', here('/setup'))
  return taken
}

async function ask(path, { method = 'GET', body } = {}) {
  const r = await fetch(`/api/setup/${path}`, {
    method,
    headers: { 'X-Nomad-Setup': theKey(), 'X-Nomad-Session': '1',
               ...(body ? { 'Content-Type': 'application/json' } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  })
  const d = await r.json().catch(() => ({}))
  if (!r.ok) {
    const e = new Error(typeof d.detail === 'string' ? d.detail : `HTTP ${r.status}`)
    e.status = r.status
    throw e
  }
  return d
}

const input = 'w-full mt-1 rounded-md border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-brand-500'
const button = 'inline-flex items-center justify-center gap-2 rounded-md px-4 py-2 text-sm font-medium disabled:opacity-50'
const primary = `${button} bg-brand-500 text-white hover:bg-brand-600`
const quiet = `${button} border border-border hover:bg-muted`

export default function SetupPage() {
  const [hello, setHello] = useState(null)
  const [error, setError] = useState(theKey() ? null : 'This address has no setup key in it: open the whole link `nomad init --web` printed.')
  const [step, setStep] = useState(0)
  const [look, setLook] = useState(null)
  const [answers, setAnswers] = useState(null)
  const [written, setWritten] = useState(null)

  useEffect(() => {
    if (!theKey()) return
    ask('hello').then((h) => {
      setHello(h)
      if (h.written) { setWritten(h.written); setStep(STEPS.length - 1) }
    }).catch((e) => {
      // Set up already, and the Console in the setup's place (or at its own
      // address, 1.85.0): go to it.
      let done = ''
      try { done = sessionStorage.getItem(DONE) || '' } catch { /* no storage */ }
      if (done) window.location.replace(done === '1' || !done.startsWith('http://') ? '/' : `${done}/`)
      else if (e.status === 404) setError('No setup runs here now: this address is the Console. Its own page is at /.')
      else setError(e.message)
    })
  }, [])

  const set = useCallback((patch) => setAnswers((a) => ({ ...a, ...patch })), [])
  const id = STEPS[step].id
  const stop = answers ? problems(id, answers) : []

  const go = (n) => { setStep(n); window.scrollTo({ top: 0 }) }

  return (
    <main className="min-h-screen bg-background text-foreground">
      <div className="mx-auto max-w-2xl px-4 py-8 space-y-6">
        <header className="space-y-1">
          <h1 className="nomad-type text-2xl tracking-[0.3em]">NØMAÐ</h1>
          <p className="text-sm text-muted-foreground">
            Setting it up for {hello?.demo ? 'a' : 'your'} lab{hello ? <>, on <b className="font-medium text-foreground">{hello.host}</b> as <b className="font-medium text-foreground">{hello.user}</b></> : null}
          </p>
        </header>
        {hello?.demo && (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-brand-500/40 bg-brand-500/5 px-4 py-3 text-sm">
            <span><b className="font-medium">A walk-through, in the demo:</b> the Grace Lab's PI sets nomad up on the lab's made-up machines. Nothing is written, started or sent.</span>
            <a href={here('/login')} className="shrink-0 text-brand-600 dark:text-brand-400 underline">Back to the demo's people</a>
          </div>
        )}
        <StepBar step={step} />
        {error ? (
          <Box><p className="flex gap-2 text-sm text-red-500" role="alert"><CircleAlert className="h-4 w-4 shrink-0 mt-0.5" />{error}</p></Box>
        ) : !hello ? (
          <Box><Waiting>Opening the setup…</Waiting></Box>
        ) : (
          <>
            {id === 'start' && <Start hello={hello} onLab={() => go(1)} />}
            {id === 'look' && (
              <Look look={look} setLook={setLook}
                    onReady={(l) => { if (!answers) setAnswers(firstAnswers(l, hello)) }} />
            )}
            {id === 'lab' && answers && <Lab look={look} a={answers} set={set} />}
            {id === 'machines' && answers && <Machines look={look} setLook={setLook} a={answers} set={set} hello={hello} />}
            {id === 'storage' && answers && <Storage look={look} setLook={setLook} a={answers} set={set} />}
            {id === 'condo' && answers && <Condo look={look} a={answers} set={set} />}
            {id === 'alerts' && answers && <Alerts a={answers} set={set} />}
            {id === 'review' && answers && (
              <Review look={look} a={answers} hello={hello} onWritten={(w) => {
                if (!w.demo) try { sessionStorage.setItem(DONE, consoleAt(window.location.origin, w.port)) } catch { /* no storage */ }
                setWritten(w)
                go(step + 1)
              }} />
            )}
            {id === 'done' && written && (written.demo
              ? <DemoDone written={written} again={() => { setWritten(null); setLook(null); setAnswers(null); go(0) }} />
              : <Done written={written} />)}
            {stop.length > 0 && (
              <ul className="space-y-1 text-sm text-amber-600 dark:text-amber-400" role="alert">
                {stop.map((p) => <li key={p}>{p}</li>)}
              </ul>
            )}
            {id !== 'start' && id !== 'done' && (
              <nav className="flex items-center justify-between gap-3">
                <button type="button" className={quiet} onClick={() => go(step - 1)} disabled={id === 'look'}>
                  <ArrowLeft className="h-4 w-4" /> Back
                </button>
                {id !== 'review' && (
                  <button type="button" className={primary} onClick={() => go(step + 1)}
                          disabled={stop.length > 0 || !answers || (id === 'look' && look?.state !== 'done' && look?.state !== 'failed')}>
                    Next <ArrowRight className="h-4 w-4" />
                  </button>
                )}
              </nav>
            )}
          </>
        )}
        <p className="text-xs text-muted-foreground">
          {hello?.demo
            ? <>The demo: nothing is written, started or sent, whatever is chosen here.</>
            : <>Nothing is written before <b>Write it</b>, on the last screen. This page works on this machine only, for an hour.</>}
        </p>
      </div>
    </main>
  )
}

function StepBar({ step }) {
  const shown = STEPS.slice(1, -1)             // Start and Done aren't steps to count
  const at = Math.min(Math.max(step - 1, 0), shown.length - 1)
  return (
    <div aria-label="Progress">
      <p className="text-xs text-muted-foreground md:hidden">
        {step === 0 ? 'Before starting' : step === STEPS.length - 1 ? 'Done' : `Step ${at + 1} of ${shown.length}: ${shown[at].label}`}
      </p>
      <ol className="hidden md:flex items-center gap-1">
        {shown.map((s, i) => {
          const state = step === STEPS.length - 1 || i < at ? 'done' : step > 0 && i === at ? 'now' : 'next'
          return (
            <li key={s.id} className="flex-1">
              <div className={`h-1.5 rounded-full ${state === 'done' ? 'bg-brand-500' : state === 'now' ? 'bg-brand-500/60' : 'bg-muted'}`} />
              <span className={`mt-1 block text-[12px] ${state === 'now' ? 'text-foreground font-medium' : 'text-muted-foreground'}`}>{s.label}</span>
            </li>
          )
        })}
      </ol>
    </div>
  )
}

const Box = ({ children, title, icon: Icon, note }) => (
  <section className="rounded-lg border border-border bg-card p-5 space-y-4">
    {title && (
      <div className="space-y-1">
        <h2 className="flex items-center gap-2 font-semibold">{Icon && <Icon className="h-4 w-4 text-brand-500" aria-hidden="true" />}{title}</h2>
        {note && <p className="text-sm text-muted-foreground">{note}</p>}
      </div>
    )}
    {children}
  </section>
)

const Waiting = ({ children }) => (
  <p className="flex items-center gap-2 text-sm text-muted-foreground"><Loader2 className="h-4 w-4 animate-spin" />{children}</p>
)

function CopyLine({ text }) {
  const [copied, setCopied] = useState(false)
  return (
    <span className="inline-flex max-w-full items-center gap-1 rounded bg-muted px-2 py-0.5 font-mono text-xs">
      <span className="truncate">{text}</span>
      <button type="button" title="Copy" aria-label={`Copy: ${text}`} className="shrink-0 text-muted-foreground hover:text-foreground"
              onClick={() => navigator.clipboard?.writeText(text).then(() => { setCopied(true); setTimeout(() => setCopied(false), 1500) })}>
        {copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
      </button>
    </span>
  )
}

function Mark({ m }) {
  const mark = markOf(m)
  if (mark === 'ok') return <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-500" aria-label="signs in" />
  if (mark === 'fix') return <CircleAlert className="h-4 w-4 shrink-0 text-amber-500" aria-label="needs a step" />
  return <CircleDashed className="h-4 w-4 shrink-0 text-muted-foreground" aria-label="not read" />
}

// ── Start ────────────────────────────────────────────────────────────
function Start({ hello, onLab }) {
  const [other, setOther] = useState(null)
  const Card = ({ icon: Icon, title, text, onClick, mine }) => (
    <button type="button" onClick={onClick}
            className={`w-full rounded-lg border p-4 text-left transition hover:border-brand-500 ${mine ? 'border-brand-500/60 bg-brand-500/5' : 'border-border bg-card'}`}>
      <span className="flex items-center gap-2 font-semibold"><Icon className="h-4 w-4 text-brand-500" />{title}</span>
      <span className="mt-1 block text-sm text-muted-foreground">{text}</span>
    </button>
  )
  return (
    <div className="space-y-4">
      <Box title="What are you setting up?" note={hello.demo
        ? `In the demo you are ${hello.user}, the Grace Lab's PI, on ${hello.host}, one of the lab's workstations. NØMAÐ would run there, as ${hello.user}, without root.`
        : `NØMAÐ will run here, on ${hello.host}, as ${hello.user}. Leave this machine on: readings stop while it is off.`}>
        <div className="grid gap-3">
          <Card icon={Users} mine title="My own lab" onClick={onLab}
                text="The lab's machines and storage, a node of its own on a cluster, and the Console for the lab: from this machine, as you, without root." />
          <Card icon={Server} title="A cluster, or a computing center's machines" onClick={() => setOther('cluster')}
                text="Slurm, interactive servers, workstation groups, a hub." />
          <Card icon={FlaskConical} title="Just try it first" onClick={() => setOther('demo')}
                text="The Console with made-up people and machines, on this computer." />
        </div>
        {other === 'cluster' && (
          <p className="text-sm">For now, a cluster is set up in the terminal: stop this one (Ctrl-C), then <CopyLine text="nomad init" /> and choose 1.</p>
        )}
        {other === 'demo' && (hello.demo
          ? <p className="text-sm">You are in it: <a href={here('/login')} className="underline">the demo's people</a> show the Console as each of them sees it.</p>
          : <p className="text-sm">Stop this one (Ctrl-C), then <CopyLine text="nomad demo" /> makes it and opens the Console on it.</p>)}
        {hello.exists && !hello.earlier && (
          <p className="text-sm text-amber-600 dark:text-amber-400">There is a nomad.toml here already ({hello.config_file}): writing keeps it beside the new one.</p>
        )}
      </Box>
      {earlierLines(hello.earlier, hello.config_file).length > 0 && (
        <Box title="Already here" icon={RotateCw} note="Nothing changes before Write it, on the last screen.">
          <ul className="space-y-1 text-sm">
            {earlierLines(hello.earlier, hello.config_file).map((line) => (
              <li key={line} className="flex gap-2"><span aria-hidden="true" className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-muted-foreground" />{line}</li>
            ))}
          </ul>
        </Box>
      )}
    </div>
  )
}

// ── A look around ────────────────────────────────────────────────────
function Look({ look, setLook, onReady }) {
  const started = useRef(false)
  useEffect(() => {
    if (look?.state === 'done' || look?.state === 'failed') { onReady(look); return undefined }
    let gone = false
    let timer
    const poll = () => ask('look').then((l) => {
      if (gone) return
      setLook(l)
      if (l.state === 'done' || l.state === 'failed') onReady(l)
      else timer = setTimeout(poll, 800)
    }).catch(() => { if (!gone) timer = setTimeout(poll, 1500) })
    if (!started.current) {
      started.current = true
      ask('look', { method: 'POST' }).then(poll).catch(poll)
    } else poll()
    return () => { gone = true; clearTimeout(timer) }
  }, [look?.state]) // eslint-disable-line react-hooks/exhaustive-deps

  if (!look || look.state === 'looking' || look.state === 'idle') {
    return (
      <Box title="A look around" icon={Monitor} note="Read only: this machine, and the machines your ssh settings name, tried with your key alone. Nothing is typed, asked or changed.">
        <Waiting>{look?.progress?.at(-1) || 'Looking at this machine…'}</Waiting>
      </Box>
    )
  }
  if (look.state === 'failed') {
    return <Box title="A look around" icon={Monitor}><p className="text-sm">It didn't work ({look.error}): the next screens ask instead.</p></Box>
  }
  const h = look.here
  const ws = signedIn(look, 'workstation')
  const st = signedIn(look, 'storage')
  const lg = signedIn(look, 'login')
  const fix = notReady(look)
  const Line = ({ icon: Icon, children }) => (
    <li className="flex gap-2 text-sm"><Icon className="h-4 w-4 shrink-0 mt-0.5 text-brand-500" aria-hidden="true" /><span>{children}</span></li>
  )
  return (
    <Box title="What NØMAÐ found" icon={Monitor} note="The next screens start from these: change anything there.">
      <ul className="space-y-2">
        <Line icon={Monitor}>This machine: {h.cores} cores, {Math.round(h.memory_gb)} GB{h.gpus ? `, ${h.gpus} GPU${h.gpus > 1 ? 's' : ''}` : ''}{h.os ? `, ${h.os}` : ''}.</Line>
        <Line icon={Monitor}>{ws.length ? `${ws.length} Linux machine${ws.length > 1 ? 's' : ''} your key signs in to: ${ws.map((m) => m.name).join(', ')}.` : 'No other Linux machine signs in with your key yet.'}</Line>
        <Line icon={HardDrive}>{st.length ? `Storage: ${st.map((m) => m.name).join(', ')}.` : 'No storage server signs in with your key yet.'}{look.attached?.length ? ` Attached here: ${look.attached.join(', ')}.` : ''}</Line>
        {lg.length > 0 && <Line icon={Server}>A cluster where you have a Slurm account: {lg.map((m) => m.name).join(', ')}.</Line>}
        <Line icon={Mail}>{h.mail?.host ? 'A mail server runs here: alerts can go through it.' : 'No mail server here: alerts show in the Console, unless you name one.'}</Line>
        {fix.length > 0 && <Line icon={CircleAlert}>{fix.length} more need a step first, or aren't read yet: on the next screens.</Line>}
      </ul>
    </Box>
  )
}

// ── The lab ──────────────────────────────────────────────────────────
function Lab({ look, a, set }) {
  const groups = look?.here?.groups || []
  const people = peopleOf(look, a)
  return (
    <Box title="The lab" icon={Users}>
      <label className="block text-sm">The lab's name, as people should see it
        <input className={input} value={a.name} onChange={(e) => set({ name: e.target.value })} placeholder="Smith Lab" autoFocus />
      </label>
      <label className="block text-sm">Your username on the lab's machines (you lead the lab)
        <input className={input} value={a.pi} onChange={(e) => set({ pi: e.target.value.trim() })} />
      </label>
      <fieldset className="space-y-2">
        <legend className="text-sm">Who is in the lab</legend>
        {groups.map(([g, ms]) => (
          <label key={g} className="flex items-start gap-2 rounded-md border border-border p-2 text-sm">
            <input type="radio" name="group" className="mt-1" checked={a.group === g} onChange={() => set({ group: g })} />
            <span><b className="font-medium">{g}</b> <span className="text-muted-foreground">({ms.length} {ms.length === 1 ? 'person' : 'people'}): {ms.join(', ')}</span></span>
          </label>
        ))}
        <label className="flex items-start gap-2 rounded-md border border-border p-2 text-sm">
          <input type="radio" name="group" className="mt-1" checked={!a.group} onChange={() => set({ group: '' })} />
          <span className="flex-1">{groups.length ? "None of these: I'll type their usernames" : 'Their usernames on the lab\'s machines'}
            {!a.group && <input className={input} value={a.typed} onChange={(e) => set({ typed: e.target.value })} placeholder="kim lee jdoe" />}
          </span>
        </label>
      </fieldset>
      <p className="text-sm text-muted-foreground">{people.length ? `Each gets an invitation to set their own password: ${people.join(', ')}.` : 'Only you, for now: more people later, in the Console.'}</p>
    </Box>
  )
}

// ── Machines ─────────────────────────────────────────────────────────
function Retry({ m, onDone, kind }) {
  const [busy, setBusy] = useState(false)
  return (
    <button type="button" className="inline-flex items-center gap-1 text-xs text-brand-600 dark:text-brand-400 hover:underline disabled:opacity-50" disabled={busy}
            onClick={() => { setBusy(true); ask('try', { method: 'POST', body: { name: m.name, user: m.user || '' } }).then(onDone).finally(() => setBusy(false)) }}>
      {busy ? <Loader2 className="h-3 w-3 animate-spin" /> : <RotateCw className="h-3 w-3" />} {kind === 'add' ? 'Try it' : 'Try again'}
    </button>
  )
}

function useTried(setLook) {
  return (got) => setLook((l) => ({ ...l, machines: [...(l?.machines || []).filter((x) => x.name !== got.name), got] }))
}

function Machines({ look, setLook, a, set, hello }) {
  const tried = useTried(setLook)
  const [typed, setTyped] = useState('')
  const ws = signedIn(look, 'workstation')
  const others = notReady(look).filter((m) => m.kind !== 'storage' && m.kind !== 'login')
  const add = () => {
    for (const n of words(typed)) {
      ask('try', { method: 'POST', body: { name: n } }).then((got) => {
        tried(got)
        if (got.state === 'signs_in' && got.kind === 'workstation') set({ machines: toggled(a.machines, n, true) })
      }).catch(() => {})
    }
    setTyped('')
  }
  return (
    <Box title="The lab's other machines" icon={Monitor}
         note={`This machine (${hello.host}) is one of them already. Nothing is installed on the others: they are read over ssh every 5 minutes.`}>
      {ws.length === 0 && <p className="text-sm text-muted-foreground">No other Linux machine signs in with your key yet.</p>}
      <ul className="space-y-2">
        {ws.map((m) => (
          <li key={m.name}>
            <label className="flex items-start gap-2 text-sm">
              <input type="checkbox" className="mt-1" checked={a.machines.includes(m.name)} onChange={(e) => set({ machines: toggled(a.machines, m.name, e.target.checked) })} />
              <span><b className="font-medium">{m.name}</b> <span className="text-muted-foreground">{m.words}</span></span>
            </label>
          </li>
        ))}
      </ul>
      {others.length > 0 && (
        <div className="space-y-2 border-t border-border pt-3">
          <p className="text-sm text-muted-foreground">Not read yet: after the line beside one, in a terminal on this machine, try it again.</p>
          <ul className="space-y-2">
            {others.map((m) => (
              <li key={m.name} className="flex flex-wrap items-center gap-2 text-sm">
                <Mark m={m} /><b className="font-medium">{m.name}</b>
                <span className="text-muted-foreground">{fixLine(m) ? m.words.split(':')[0] : m.words}</span>
                {fixLine(m) && <CopyLine text={fixLine(m)} />}
                {markOf(m) === 'fix' && <Retry m={m} onDone={(got) => { tried(got); if (got.state === 'signs_in' && got.kind === 'workstation') set({ machines: toggled(a.machines, got.name, true) }) }} />}
              </li>
            ))}
          </ul>
        </div>
      )}
      <div className="flex gap-2 border-t border-border pt-3">
        <input className={input} value={typed} onChange={(e) => setTyped(e.target.value)} placeholder="Another machine, by the name this one reaches it" onKeyDown={(e) => { if (e.key === 'Enter') add() }} />
        <button type="button" className={`${quiet} mt-1 shrink-0`} onClick={add} disabled={!words(typed).length}>Try it</button>
      </div>
    </Box>
  )
}

// ── Storage ──────────────────────────────────────────────────────────
const KIND = { zfs: 'ZFS: its pools\' health and space', synology: 'Synology: its volumes\' space', qnap: 'QNAP: its volumes\' space', nfs: 'a Linux file server: the space of what it serves', nas: 'its folders\' space' }

function Storage({ look, setLook, a, set }) {
  const tried = useTried(setLook)
  const [typed, setTyped] = useState('')
  const [asked, setAsked] = useState([])         // names typed here and tried
  const servers = signedIn(look, 'storage')
  const attached = [...new Set([...(look?.attached || []), ...a.attached])]
  const useServer = (m, on) => set({
    nas: toggled(a.nas, m.name, on),
    nas_kinds: on && m.nas ? { ...a.nas_kinds, [m.name]: m.nas } : a.nas_kinds,
  })
  const add = () => {
    for (const n of words(typed)) {
      ask('try', { method: 'POST', body: { name: n } }).then((got) => {
        tried(got)
        setAsked((x) => toggled(x, n, true))
        if (got.state === 'signs_in' && got.kind === 'storage') useServer(got, true)
      }).catch(() => {})
    }
    setTyped('')
  }
  const failed = (look?.machines || []).filter((m) => asked.includes(m.name) && !(m.state === 'signs_in' && m.kind === 'storage'))
  return (
    <Box title="The lab's storage" icon={HardDrive}>
      <div className="space-y-2">
        <p className="text-sm text-muted-foreground">Storage servers, read over ssh:</p>
        {servers.length === 0 && <p className="text-sm text-muted-foreground">None signs in with your key yet.</p>}
        {servers.map((m) => (
          <label key={m.name} className="flex items-start gap-2 text-sm">
            <input type="checkbox" className="mt-1" checked={a.nas.includes(m.name)} onChange={(e) => useServer(m, e.target.checked)} />
            <span><b className="font-medium">{m.name}</b> <span className="text-muted-foreground">{KIND[m.nas?.[0]] || m.words}</span></span>
          </label>
        ))}
        <div className="flex gap-2">
          <input className={input} value={typed} onChange={(e) => setTyped(e.target.value)} placeholder="Another storage server, by name" onKeyDown={(e) => { if (e.key === 'Enter') add() }} />
          <button type="button" className={`${quiet} mt-1 shrink-0`} onClick={add} disabled={!words(typed).length}>Try it</button>
        </div>
        {failed.map((m) => (
          <p key={m.name} className="flex flex-wrap items-center gap-2 text-sm">
            <Mark m={m} /><b className="font-medium">{m.name}</b>
            <span className="text-muted-foreground">{m.state === 'signs_in' ? `${m.words}: not a storage server` : fixLine(m) ? m.words.split(':')[0] : m.words}</span>
            {fixLine(m) && <CopyLine text={fixLine(m)} />}
            {markOf(m) === 'fix' && <Retry m={m} onDone={(got) => { tried(got); if (got.state === 'signs_in' && got.kind === 'storage') useServer(got, true) }} />}
          </p>
        ))}
      </div>
      <div className="space-y-2 border-t border-border pt-3">
        <p className="text-sm text-muted-foreground">Storage attached to this machine, read here directly (how full, and alerts when it fills):</p>
        {attached.length === 0 && <p className="text-sm text-muted-foreground">None found (filesystems of 20 GB or more, not the system's).</p>}
        {attached.map((p) => (
          <label key={p} className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={a.attached.includes(p)} onChange={(e) => set({ attached: toggled(a.attached, p, e.target.checked) })} />
            <span className="font-mono text-xs">{p}</span>
          </label>
        ))}
      </div>
    </Box>
  )
}

// ── A condo ──────────────────────────────────────────────────────────
function Condo({ look, a, set }) {
  const [check, setCheck] = useState(null)
  const [busy, setBusy] = useState(false)
  const offered = matchesFor(look, a.condo_host)
  const site = siteFor(look, a.condo_host)
  const chosen = (u) => a.usernames.some((r) => r[0] === u)
  const run = () => {
    setBusy(true)
    setCheck(null)
    ask('condo-check', { method: 'POST', body: { host: a.condo_host.trim(), account: a.condo_account.trim(), partition: a.condo_partition.trim() } })
      .then((d) => setCheck(d.lines)).catch((e) => setCheck([e.message])).finally(() => setBusy(false))
  }
  return (
    <Box title="A node of the lab's own on a cluster (a condo)" icon={Server}>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={a.condo} onChange={(e) => set({ condo: e.target.checked })} />
        The lab has one
      </label>
      {a.condo && (
        <div className="space-y-3">
          <label className="block text-sm">The cluster's login node, as you sign in to it (USER@HOST)
            <input className={input} value={a.condo_host} onChange={(e) => set({ condo_host: e.target.value, usernames: [] })} placeholder="pat@login.cluster.example.edu" />
          </label>
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="block text-sm">The lab's Slurm account there
              <input className={input} value={a.condo_account} onChange={(e) => set({ condo_account: e.target.value })} placeholder="if you know it" />
            </label>
            <label className="block text-sm">The condo's partition
              <input className={input} value={a.condo_partition} onChange={(e) => set({ condo_partition: e.target.value })} placeholder="if you know it" />
            </label>
          </div>
          <div className="space-y-2">
            <button type="button" className={quiet} onClick={run} disabled={busy || !a.condo_host.trim()}>
              {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Terminal className="h-4 w-4" />} Check what my account sees there
            </button>
            <p className="text-xs text-muted-foreground">Read only: it changes nothing on the cluster and says numbers, never anyone's name. It can take a minute.</p>
            {check && <pre className="max-h-80 overflow-auto whitespace-pre-wrap rounded-md bg-muted p-3 text-xs">{check.join('\n')}</pre>}
          </div>
          {offered.length > 0 && (
            <fieldset className="space-y-2 border-t border-border pt-3">
              <legend className="text-sm">The same full name under another username there. The same people?</legend>
              {offered.map(([u, , there]) => (
                <label key={u} className="flex items-center gap-2 text-sm">
                  <input type="checkbox" checked={chosen(u)}
                         onChange={(e) => set({ usernames: e.target.checked ? [...a.usernames, [u, site, there]] : a.usernames.filter((r) => r[0] !== u) })} />
                  <span><b className="font-medium">{u}</b> here is <b className="font-medium">{there}</b> there</span>
                </label>
              ))}
              <p className="text-xs text-muted-foreground">Once the condo is one of the lab's sites, each is one person in the Console ([usernames]).</p>
            </fieldset>
          )}
        </div>
      )}
    </Box>
  )
}

// ── Alerts ───────────────────────────────────────────────────────────
function Alerts({ a, set }) {
  const [sent, setSent] = useState(null)
  const [busy, setBusy] = useState(false)
  const local = ['localhost', '127.0.0.1'].includes(a.mail_host.trim())
  const test = () => {
    setBusy(true)
    setSent(null)
    ask('test-mail', { method: 'POST', body: { to: a.email.trim(), host: a.mail_host.trim(), port: a.mail_port || (local ? 25 : 587), starttls: a.mail_starttls || (local ? 'off' : 'required'), from: a.mail_from.trim() || a.email.trim() } })
      .then((d) => setSent(d.sent ? 'Sent: look in your inbox.' : `Not sent: ${d.why}`)).catch((e) => setSent(e.message)).finally(() => setBusy(false))
  }
  return (
    <Box title="Alerts" icon={Mail} note="The Console shows every alert. By email too, through a mail server this machine may send through.">
      <label className="block text-sm">Your email address (empty: the Console only)
        <input className={input} type="email" value={a.email} onChange={(e) => set({ email: e.target.value })} placeholder="pat@example.edu" />
      </label>
      {a.email.trim() && (
        <div className="space-y-3">
          <div className="grid gap-3 sm:grid-cols-[1fr_6rem]">
            <label className="block text-sm">The mail server
              <input className={input} value={a.mail_host} onChange={(e) => set({ mail_host: e.target.value })} placeholder="smtp.example.edu" />
            </label>
            <label className="block text-sm">Its port
              <input className={input} inputMode="numeric" value={a.mail_port} onChange={(e) => set({ mail_port: e.target.value.replace(/\D/g, '') })} placeholder={local ? '25' : '587'} />
            </label>
          </div>
          <label className="block text-sm">The address alerts come from
            <input className={input} value={a.mail_from} onChange={(e) => set({ mail_from: e.target.value })} placeholder={a.email} />
          </label>
          <button type="button" className={quiet} onClick={test} disabled={busy || !a.mail_host.trim()}>
            {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Mail className="h-4 w-4" />} Send a test email
          </button>
          {sent && <p className="text-sm" role="status">{sent}</p>}
        </div>
      )}
    </Box>
  )
}

// ── Review ───────────────────────────────────────────────────────────
function Review({ look, a, hello, onWritten }) {
  const [preview, setPreview] = useState(null)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const sent = useMemo(() => toSend(a), [a])
  useEffect(() => {
    ask('preview', { method: 'POST', body: { answers: sent } }).then(setPreview).catch((e) => setError(e.message))
  }, [sent])
  const write = () => {
    setBusy(true)
    setError(null)
    ask('write', { method: 'POST', body: { answers: sent } }).then(onWritten).catch((e) => { setError(e.message); setBusy(false) })
  }
  const people = peopleOf(look, a)
  return (
    <Box title="Review" icon={CheckCircle2} note="What will be set up. Back changes anything.">
      {error && <p className="text-sm text-red-500" role="alert">{error}</p>}
      {!preview && !error && <Waiting>Putting it together…</Waiting>}
      {preview && (
        <>
          <ul className="space-y-1 text-sm">
            {preview.said.map((l) => <li key={l} className="flex gap-2"><Check className="h-4 w-4 shrink-0 mt-0.5 text-emerald-500" />{l}</li>)}
            <li className="flex gap-2"><Check className="h-4 w-4 shrink-0 mt-0.5 text-emerald-500" />Readings every 5 minutes, from your crontab</li>
            <li className="flex gap-2"><Check className="h-4 w-4 shrink-0 mt-0.5 text-emerald-500" />{!hello.console_port || hello.console_port === hello.port
              ? <>The Console, on this same address, from now on and whenever {hello.host} starts</>
              : <>The Console, again on its own port ({hello.console_port}), with the new settings, from now on and whenever {hello.host} starts</>}</li>
            {hello.earlier?.db && <li className="flex gap-2"><Check className="h-4 w-4 shrink-0 mt-0.5 text-emerald-500" />The readings so far ({hello.earlier.db}): kept, and read on</li>}
            <li className="flex gap-2"><Check className="h-4 w-4 shrink-0 mt-0.5 text-emerald-500" />{hello.earlier ? 'Invitations, for those with no Console password yet: ' : 'Invitations: '}you{people.length ? `, ${people.join(', ')}` : ''}</li>
            {sent.email && <li className="flex gap-2"><Check className="h-4 w-4 shrink-0 mt-0.5 text-emerald-500" />Alerts by email to {sent.email}{sent.mail_host ? `, through ${sent.mail_host}` : ': no mail server named, the Console only'}</li>}
          </ul>
          <details className="text-sm">
            <summary className="cursor-pointer text-muted-foreground">The settings file ({hello.config_file})</summary>
            <pre className="mt-2 max-h-96 overflow-auto rounded-md bg-muted p-3 text-xs">{preview.text}</pre>
          </details>
          <button type="button" className={`${primary} w-full`} onClick={write} disabled={busy}>
            {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : null} {hello.demo ? 'Finish (the demo writes nothing)' : 'Write it and start'}
          </button>
        </>
      )}
    </Box>
  )
}

// ── Done, in the demo: what a real setup would have done ─────────────
function DemoDone({ written, again }) {
  const tick = (children) => <li className="flex gap-2"><Check className="h-4 w-4 shrink-0 mt-0.5 text-emerald-500" /><span>{children}</span></li>
  return (
    <div className="space-y-4">
      <Box title="That's the setup" icon={CheckCircle2} note="In a real one, on the lab's machine, nomad would now have done this. In the demo, none of it happened.">
        <ul className="space-y-1 text-sm">
          {tick(<>Written the settings: <span className="font-mono text-xs">{written.config_file}</span></>)}
          {tick(<>Added to the crontab, for readings every 5 minutes: <CopyLine text={written.cron.line} /></>)}
          {tick(<>Started the Console on this same address, and made invitations for {written.people.join(', ')}</>)}
          {written.condo_check && tick(<>Left one thing to run, for the condo: <CopyLine text={written.condo_check} /></>)}
        </ul>
        <details className="text-sm" open>
          <summary className="cursor-pointer text-muted-foreground">The settings file it would write</summary>
          <pre className="mt-2 max-h-96 overflow-auto rounded-md bg-muted p-3 text-xs">{written.text}</pre>
        </details>
        {written.usernames?.length > 0 && (
          <div className="text-sm space-y-1">
            <p>And, once the condo is one of the lab's sites, the people with another username there:</p>
            <pre className="rounded-md bg-muted p-3 text-xs">{['[usernames]', ...written.usernames].join('\n')}</pre>
          </div>
        )}
        <div className="flex flex-wrap gap-3">
          <a href={here('/login')} className={primary}>Back to the demo's people</a>
          <button type="button" className={quiet} onClick={again}>Start again</button>
        </div>
      </Box>
    </div>
  )
}

// ── Done ─────────────────────────────────────────────────────────────
function Done({ written }) {
  const [up, setUp] = useState(false)
  const [waited, setWaited] = useState(0)
  // The Console's address: this one, or its own port when the setup ran beside it (1.85.0).
  const at = consoleAt(window.location.origin, written.port)
  const same = at === window.location.origin.replace(/\/+$/, '')
  useEffect(() => {
    if (up) return undefined
    let gone = false
    const t = setTimeout(() => {
      // Beside it: the Console there answers once the setup here is gone and it has started again.
      const check = same
        ? fetch('/api/health', { cache: 'no-store', headers: { 'X-Nomad-Session': '1' } }).then((r) => r.ok)
        : fetch('/api/setup/hello', { cache: 'no-store', headers: { 'X-Nomad-Setup': theKey() } })
          .then(() => false, () => new Promise((ok) => setTimeout(ok, 3000))
            .then(() => fetch(`${at}/api/health`, { cache: 'no-store', mode: 'no-cors' })).then(() => true))
      check.then((ok) => { if (!gone) { if (ok) setUp(true); else setWaited((w) => w + 1) } })
        .catch(() => { if (!gone) setWaited((w) => w + 1) })
    }, 1500)
    return () => { gone = true; clearTimeout(t) }
  }, [up, waited, same, at])
  const mine = written.links.find((l) => l.role === 'admin')
  const others = written.links.filter((l) => l.role !== 'admin')
  const known = (written.known || []).filter((u) => u !== written.pi)
  const piKnown = !mine && (written.known || []).includes(written.pi)
  return (
    <div className="space-y-4">
      <Box title="Set up" icon={CheckCircle2}>
        <ul className="space-y-1 text-sm">
          <li className="flex gap-2"><Check className="h-4 w-4 shrink-0 mt-0.5 text-emerald-500" />Written: <span className="font-mono text-xs">{written.config_file}</span></li>
          {written.backup && <li className="flex gap-2"><Check className="h-4 w-4 shrink-0 mt-0.5 text-emerald-500" />The one before kept: <span className="font-mono text-xs">{written.backup}</span></li>}
          {written.cron.ok ? (
            <li className="flex gap-2"><Check className="h-4 w-4 shrink-0 mt-0.5 text-emerald-500" />{written.cron.said.charAt(0).toUpperCase() + written.cron.said.slice(1)}</li>
          ) : (
            <li className="flex gap-2"><CircleAlert className="h-4 w-4 shrink-0 mt-0.5 text-amber-500" />
              <span>{written.cron.said}: add this line yourself (crontab -e), for readings every 5 minutes <CopyLine text={written.cron.line} /></span></li>
          )}
          <li className="flex gap-2">{up ? <Check className="h-4 w-4 shrink-0 mt-0.5 text-emerald-500" /> : <Loader2 className="h-4 w-4 shrink-0 mt-0.5 animate-spin" />}
            {up ? (same ? 'The Console is running, on this same address.' : <>The Console is running, at its own address: <span className="font-mono text-xs">{at}</span></>)
              : waited > 40 ? 'The Console hasn\'t answered yet: see the terminal where nomad init --web ran.'
                : same ? 'Starting the Console…' : 'Starting the Console again, with the new settings…'}</li>
        </ul>
        {up && mine && (
          <a href={onThisAddress(mine.link, at)} className={`${primary} w-full`}>Set my password and sign in</a>
        )}
        {up && piKnown && (
          <a href={`${at}/login`} className={`${primary} w-full`}>Sign in, with your password</a>
        )}
      </Box>
      {known.length > 0 && (
        <p className="text-sm text-muted-foreground">Sign in as before, each with their own password: {known.join(', ')}.</p>
      )}
      {others.length > 0 && (
        <Box title="Invitations" icon={Users} note="Each link lets one person set their own Console password, once, within a week. Send each to its person however you like.">
          <p className="text-sm text-muted-foreground">Each opens it from their own computer, through ssh: their line first, in a terminal, then the link.</p>
          <ul className="space-y-3">
            {others.map((l) => (
              <li key={l.username} className="space-y-1 text-sm">
                <b className="font-medium">{l.username}</b>
                <div className="flex flex-wrap gap-2"><CopyLine text={l.tunnel} /><CopyLine text={l.link} /></div>
              </li>
            ))}
          </ul>
        </Box>
      )}
      {(written.condo_check || written.usernames?.length > 0 || written.problems?.length > 0) && (
        <Box title="Next" icon={Terminal}>
          {written.condo_check && <p className="text-sm">The condo: see which way its data can reach the lab, in a terminal here: <CopyLine text={written.condo_check} /></p>}
          {written.usernames?.length > 0 && (
            <div className="text-sm space-y-1">
              <p>Once the condo is one of the lab's sites, add to nomad.toml:</p>
              <pre className="rounded-md bg-muted p-3 text-xs">{['[usernames]', ...written.usernames].join('\n')}</pre>
            </div>
          )}
          {written.problems?.map((p) => <p key={p} className="text-sm text-amber-600 dark:text-amber-400">{p}</p>)}
        </Box>
      )}
    </div>
  )
}
