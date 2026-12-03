// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
//
// Admin > Shell's terminal (nomad 1.69.0): xterm.js on a WebSocket to the
// Console, which relays it to ssh on the hub. The connection's first message
// carries this session's token and the one-time ticket the password gave;
// then keys go one way and the machine's output the other. Closing the page
// ends the shell. Nothing typed is kept anywhere.
import { useEffect, useRef, useState } from 'react'
import { Loader2, Square } from 'lucide-react'
import { cn } from '@/lib/utils'
import { PHONE_KEYS, timeLeft, withCtrl, wsUrl } from '@/lib/shell'
import { noteActivity, offset, TOKEN } from '@/lib/sessionKeeper'

const THEME = {
  background: '#0d1117', foreground: '#e6edf3', cursor: '#e6edf3', cursorAccent: '#0d1117',
  selectionBackground: '#264f78',
}
const FONT = 'ui-monospace, SFMono-Regular, Menlo, Consolas, "Liberation Mono", monospace'

export function ShellTerminal({ ticket, session, onEnded, onEnd }) {
  const box = useRef(null)
  const sendRef = useRef(() => {})
  const ctrlRef = useRef(false)
  const termRef = useRef(null)
  const endedRef = useRef(onEnded)
  endedRef.current = onEnded
  const [phase, setPhase] = useState('connecting')     // connecting | ready | ended
  const [ctrl, setCtrl] = useState(false)
  const [now, setNow] = useState(Date.now())

  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 30000)
    return () => clearInterval(t)
  }, [])

  useEffect(() => {
    let gone = false
    let ws = null
    let term = null
    let ro = null
    let over = false
    const encoder = new TextEncoder()
    const finish = (text) => {
      if (gone || over) return
      over = true
      setPhase('ended')
      endedRef.current?.(text)
    }
    ;(async () => {
      const [{ Terminal }, { FitAddon }] = await Promise.all([
        import('@xterm/xterm'), import('@xterm/addon-fit'), import('@xterm/xterm/css/xterm.css'),
      ])
      if (gone || !box.current) return
      const narrow = window.matchMedia?.('(max-width: 640px)').matches
      term = new Terminal({
        theme: THEME, fontFamily: FONT, fontSize: narrow ? 12 : 13, cursorBlink: true,
        scrollback: 5000, convertEol: false, allowProposedApi: false,
      })
      termRef.current = term
      const fit = new FitAddon()
      term.loadAddon(fit)
      term.open(box.current)
      try { fit.fit() } catch { /* sized below */ }
      ws = new WebSocket(wsUrl(window.location))
      ws.binaryType = 'arraybuffer'
      const send = (text) => {
        if (!ws || ws.readyState !== WebSocket.OPEN) return
        noteActivity()
        ws.send(encoder.encode(text))
      }
      sendRef.current = send
      ws.onopen = () => {
        let token = ''
        try { token = localStorage.getItem(TOKEN) || '' } catch { /* none: refused */ }
        ws.send(JSON.stringify({ token, ticket }))
      }
      ws.onmessage = (ev) => {
        if (typeof ev.data === 'string') {
          let msg = null
          try { msg = JSON.parse(ev.data) } catch { return }
          if (msg?.ready) {
            setPhase('ready')
            ws.send(JSON.stringify({ resize: [term.cols, term.rows] }))
            term.focus()
          } else if (msg?.end) {
            term.write(`\r\n\x1b[2m[${msg.text || 'The shell ended.'}]\x1b[0m\r\n`)
            finish(msg.text || 'The shell ended.')
          }
          return
        }
        term.write(new Uint8Array(ev.data))
      }
      ws.onclose = () => finish(null)
      ws.onerror = () => {
        term.write('\r\n\x1b[2m[The connection to the Console failed. If this keeps happening, the web server in ' +
                   'front of the Console may not pass terminals on: see the Shell page in the guide.]\x1b[0m\r\n')
      }
      term.onData((data) => {
        if (ctrlRef.current) {
          ctrlRef.current = false
          setCtrl(false)
          send(withCtrl(data))
          return
        }
        send(data)
      })
      term.onResize(({ cols, rows }) => {
        if (ws?.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ resize: [cols, rows] }))
      })
      ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(() => { try { fit.fit() } catch { /* gone */ } }) : null
      ro?.observe(box.current)
    })()
    return () => {
      gone = true
      ro?.disconnect()
      try { ws?.close() } catch { /* closed */ }
      term?.dispose()
      termRef.current = null
    }
  }, [ticket])

  const phoneKey = (k) => {
    if (k.ctrl) {
      ctrlRef.current = !ctrlRef.current
      setCtrl(ctrlRef.current)
    } else {
      sendRef.current(k.send)
    }
    termRef.current?.focus()
  }

  const endsIn = session?.ends_at ? session.ends_at * 1000 - offset() - now : NaN
  return (
    <section aria-label={`Shell on ${session?.machine || 'a machine'}`} className="space-y-2">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm">
        <span className="font-medium">{session?.machine}</span>
        <span className="font-mono text-xs text-muted-foreground">{session?.at}</span>
        {phase === 'connecting' && (
          <span className="inline-flex items-center gap-1 text-xs text-muted-foreground">
            <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />Connecting…
          </span>
        )}
        {phase === 'ready' && (
          <span className="text-xs text-muted-foreground">
            Ends in {timeLeft(endsIn)}, or after {session?.idle_minutes} min with nothing typed.
          </span>
        )}
        {phase !== 'ended' && (
          <button type="button" onClick={onEnd}
                  className="ml-auto inline-flex items-center gap-1 rounded-md border border-border px-2.5 py-1 text-xs hover:bg-accent">
            <Square className="h-3 w-3" aria-hidden="true" />End the shell
          </button>
        )}
      </div>
      <div ref={box} role="application" aria-label="Terminal"
           className="h-[60vh] min-h-[18rem] w-full overflow-hidden rounded-lg border border-border p-1"
           style={{ backgroundColor: THEME.background }} />
      {phase === 'ready' && (
        <div className="flex flex-wrap gap-1 md:hidden" aria-label="Keys a phone lacks">
          {PHONE_KEYS.map((k) => (
            <button key={k.label} type="button" aria-label={k.name} aria-pressed={k.ctrl ? ctrl : undefined}
                    onClick={() => phoneKey(k)}
                    className={cn('min-w-[2.5rem] rounded-md border border-border px-2 py-1.5 font-mono text-sm',
                                  k.ctrl && ctrl ? 'bg-brand-500 text-white' : 'bg-card')}>
              {k.label}
            </button>
          ))}
        </div>
      )}
    </section>
  )
}
