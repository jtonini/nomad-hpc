// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// /app#KEY (nomad 1.86.0): NØMAÐ's app, the start page its icon opens
// (nomad app, nomad shortcut). Served by the small app on this computer:
// the demo, made and shown here; setting up one's own lab (Linux and macOS;
// on Windows, how to do it on a lab machine); and this account's Console.
// The app stops by itself when this page has been closed for a while.
import { useCallback, useEffect, useState } from 'react'
import { CircleAlert, FlaskConical, Loader2, Monitor, Play, Power, Server, Square, Wrench } from 'lucide-react'
import { keyFromHash } from '@/lib/setup'
import { demoWords, setupWords, tunnel } from '@/lib/app'

const STORE = 'nomad_app_key'
let taken = null

function theKey() {
  if (taken !== null) return taken
  taken = keyFromHash(window.location.hash)
  try {
    if (taken) sessionStorage.setItem(STORE, taken)
    else taken = sessionStorage.getItem(STORE) || ''
  } catch { /* a page that can't keep it opens from the icon again */ }
  if (window.location.hash) window.history.replaceState(null, '', '/app')
  return taken
}

async function ask(path, { method = 'GET' } = {}) {
  const r = await fetch(`/api/app/${path}`, { method, headers: { 'X-Nomad-App': theKey() } })
  const d = await r.json().catch(() => ({}))
  if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : `HTTP ${r.status}`)
  return d
}

const button = 'inline-flex items-center justify-center gap-2 rounded-md px-4 py-2 text-sm font-medium disabled:opacity-50'
const primary = `${button} bg-brand-500 text-white hover:bg-brand-600`
const quiet = `${button} border border-border hover:bg-muted`

export default function AppPage() {
  const [hello, setHello] = useState(null)
  const [error, setError] = useState(theKey() ? null : 'Open NØMAÐ from its icon, or run  nomad app  in a terminal.')
  const [demo, setDemo] = useState({ state: 'off' })
  const [setup, setSetup] = useState({ state: 'off' })
  const [stopped, setStopped] = useState(false)

  useEffect(() => {
    if (!theKey()) return
    ask('hello').then((h) => { setHello(h); setDemo(h.demo); setSetup(h.setup) }).catch((e) => setError(e.message))
  }, [])

  // The app stays while this page is open (and stops by itself once it is closed).
  useEffect(() => {
    if (!hello || stopped) return undefined
    const t = setInterval(() => { ask('ping', { method: 'POST' }).catch(() => {}) }, 30000)
    return () => clearInterval(t)
  }, [hello, stopped])

  // Waiting for the demo, or the setup, to be ready.
  useEffect(() => {
    if (demo.state !== 'starting' && setup.state !== 'starting') return undefined
    const t = setTimeout(() => {
      if (demo.state === 'starting') ask('demo').then(setDemo).catch(() => {})
      if (setup.state === 'starting') ask('setup').then((s) => {
        setSetup(s)
        if (s.state === 'ready' && s.link) window.open(s.link, '_blank', 'noopener')
      }).catch(() => {})
    }, 2000)
    return () => clearTimeout(t)
  }, [demo, setup])

  const startDemo = useCallback(() => ask('demo', { method: 'POST' }).then(setDemo).catch((e) => setError(e.message)), [])
  const stopDemo = useCallback(() => ask('demo/stop', { method: 'POST' }).then(setDemo).catch(() => {}), [])
  const startSetup = useCallback(() => ask('setup', { method: 'POST' }).then((s) => {
    setSetup(s)
    if (s.state === 'ready' && s.link) window.open(s.link, '_blank', 'noopener')
  }).catch((e) => setError(e.message)), [])
  const stopAll = () => ask('stop', { method: 'POST' }).then(() => setStopped(true)).catch(() => setStopped(true))

  return (
    <main className="min-h-screen bg-background text-foreground">
      <div className="mx-auto max-w-2xl px-4 py-8 space-y-6">
        <header className="flex items-center gap-4">
          <Mark />
          <div className="space-y-1">
            <h1 className="nomad-type text-2xl tracking-[0.3em]">NØMAÐ</h1>
            <p className="text-sm text-muted-foreground">
              Clusters people can see{hello ? <>: on <b className="font-medium text-foreground">{hello.host}</b>, version {hello.version}</> : null}
            </p>
          </div>
        </header>

        {error ? (
          <Box><p className="flex gap-2 text-sm text-red-500" role="alert"><CircleAlert className="h-4 w-4 shrink-0 mt-0.5" />{error}</p></Box>
        ) : stopped ? (
          <Box><p className="text-sm">NØMAÐ has stopped, and the demo with it. Open it again from its icon.</p></Box>
        ) : !hello ? (
          <Box><Waiting>Opening…</Waiting></Box>
        ) : (
          <>
            <Box title="Try the demo" icon={FlaskConical}
                 note="A made-up cluster and lab, with people to sign in as: a student, a PI, the staff. All of it is pretend, and none of it leaves this computer.">
              {demoWords(demo) && (demo.state === 'starting'
                ? <Waiting>{demoWords(demo)}</Waiting>
                : <p className="text-sm">{demoWords(demo)}</p>)}
              {demo.state === 'stopped' && demo.said?.length > 0 && (
                <pre className="overflow-x-auto rounded bg-muted p-2 text-xs">{demo.said.join('\n')}</pre>
              )}
              <div className="flex flex-wrap gap-2">
                {demo.state === 'ready' ? (
                  <>
                    <a href={demo.url} target="_blank" rel="noopener noreferrer" className={primary}><Play className="h-4 w-4" />Open the demo</a>
                    <button type="button" className={quiet} onClick={stopDemo}><Square className="h-4 w-4" />Stop it</button>
                  </>
                ) : (
                  <button type="button" className={primary} onClick={startDemo} disabled={demo.state === 'starting'}>
                    <Play className="h-4 w-4" />{demo.state === 'stopped' ? 'Start it again' : 'Start the demo'}
                  </button>
                )}
              </div>
              {hello.demo.made && demo.state === 'off' && (
                <p className="text-xs text-muted-foreground">It is made afresh each time, in {hello.demo.where}.</p>
              )}
            </Box>

            <Box title="Set up my lab" icon={Wrench}
                 note="nomad finds the lab's machines and storage, asks a few questions in the browser, then watches them and starts your lab's Console.">
              {hello.setup.possible ? (
                <>
                  {setupWords(setup) && (setup.state === 'starting'
                    ? <Waiting>{setupWords(setup)}</Waiting>
                    : <p className="text-sm">{setupWords(setup)}</p>)}
                  {setup.state === 'stopped' && setup.said?.length > 0 && (
                    <pre className="overflow-x-auto rounded bg-muted p-2 text-xs whitespace-pre-wrap">{setup.said.join('\n')}</pre>
                  )}
                  <div className="flex flex-wrap gap-2">
                    {setup.state === 'ready' ? (
                      <a href={setup.link} target="_blank" rel="noopener noreferrer" className={primary}><Wrench className="h-4 w-4" />Open the setup</a>
                    ) : (
                      <button type="button" className={primary} onClick={startSetup} disabled={setup.state === 'starting'}>
                        <Wrench className="h-4 w-4" />Start the setup
                      </button>
                    )}
                  </div>
                  <p className="text-xs text-muted-foreground">On this computer, as {hello.user}. Nothing is written before you press <b>Write it</b>, on its last screen.</p>
                </>
              ) : (
                <div className="space-y-3 text-sm">
                  <p>A lab's machines are watched from Linux, so the setup runs on one of the lab's Linux machines. You answer its questions here, in this browser:</p>
                  <ol className="list-decimal space-y-2 pl-5">
                    <li>On the lab machine (in a terminal there, or through ssh), run <code className="rounded bg-muted px-1 font-mono text-xs">nomad init --web</code>. It prints a link.</li>
                    <li>Here, in PowerShell (Windows has ssh built in), bring that machine's page to this computer:
                      <span className="mt-1 block"><code className="rounded bg-muted px-1 font-mono text-xs">{tunnel(hello.user, 'labmachine')}</code></span>
                      with your account and the lab machine's name in place of the last part.</li>
                    <li>Open the link it printed, in this browser.</li>
                  </ol>
                  <p className="text-muted-foreground">Or in WSL, the Linux that comes with Windows: there, the setup runs as on any Linux machine.</p>
                </div>
              )}
            </Box>

            {hello.console.port ? (
              <Box title="My Console" icon={Server} note="This account's own Console, on this computer.">
                <div className="flex flex-wrap items-center gap-3">
                  <a href={`http://localhost:${hello.console.port}/`} target="_blank" rel="noopener noreferrer" className={hello.console.up ? primary : quiet}>
                    <Monitor className="h-4 w-4" />Open my Console
                  </a>
                  <span className="text-sm text-muted-foreground">
                    {hello.console.up ? `at http://localhost:${hello.console.port}` : `it isn't answering now (port ${hello.console.port})`}
                  </span>
                </div>
              </Box>
            ) : (
              <p className="text-sm text-muted-foreground">
                Your institution's Console, if it has one, is a web page of its own: its address is in the email that invited you.
              </p>
            )}

            <footer className="flex flex-wrap items-center justify-between gap-3 border-t border-border pt-4">
              <p className="text-xs text-muted-foreground">
                Keep this tab open while you use NØMAÐ: once it is closed, NØMAÐ stops by itself within {hello.idle_minutes} minutes, and the demo with it.
              </p>
              <button type="button" className={quiet} onClick={stopAll}><Power className="h-4 w-4" />Stop NØMAÐ</button>
            </footer>
          </>
        )}
      </div>
    </main>
  )
}

// NØMAÐ's mark, as its icon shows it (nomad/app/icons, from docs/assets/favicon.svg).
const Mark = () => (
  <svg viewBox="0 0 100 100" className="h-12 w-12 shrink-0" aria-hidden="true">
    <rect width="100" height="100" fill="#0d0d1a" rx="18" />
    <g stroke="#00BACF" strokeWidth="2.5" strokeLinecap="round">
      <line x1="50" y1="33" x2="50" y2="22" /><line x1="50" y1="22" x2="68" y2="22" />
      <line x1="50" y1="77" x2="50" y2="88" /><line x1="50" y1="88" x2="32" y2="88" />
    </g>
    <circle cx="68" cy="22" r="3.5" fill="#00BACF" /><circle cx="32" cy="88" r="3.5" fill="#00BACF" />
    <circle cx="50" cy="55" r="22" fill="none" stroke="#ffffff" strokeWidth="3" />
    <line x1="32" y1="40" x2="68" y2="70" stroke="#ffffff" strokeWidth="3" strokeLinecap="round" />
  </svg>
)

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
  <p className="flex items-center gap-2 text-sm text-muted-foreground" role="status"><Loader2 className="h-4 w-4 animate-spin" />{children}</p>
)
