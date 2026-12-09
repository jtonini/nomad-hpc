// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
//
// Admin > Shell's terminal (nomad 1.69.0): xterm.js on a WebSocket to the
// Console, which relays it to ssh on the hub. The connection's first message
// carries this session's token and the one-time ticket the password gave;
// then keys go one way and the machine's output the other. Closing the page
// ends the shell. Nothing typed is kept anywhere.
import { useEffect, useRef, useState } from 'react'
import { ClipboardPaste, Loader2, Square } from 'lucide-react'
import { cn } from '@/lib/utils'
import { PHONE_KEYS, arrowsFor, pasteText, swipeLines, timeLeft, withCtrl, wsUrl } from '@/lib/shell'
import { noteActivity, offset, TOKEN } from '@/lib/sessionKeeper'

const THEME = {
  background: '#0d1117', foreground: '#e6edf3', cursor: '#e6edf3', cursorAccent: '#0d1117',
  selectionBackground: '#264f78',
}
const FONT = 'ui-monospace, SFMono-Regular, Menlo, Consolas, "Liberation Mono", monospace'

// Scrolling with a finger (nomad 1.69.1): xterm.js scrolls with a mouse wheel,
// not on a phone. A swipe scrolls back through what the shell printed (with a
// little glide after a flick); in a full-screen program (less, top, an editor),
// which has no scrollback, it sends the arrow keys, as a wheel would. A tap
// stays a tap (the keyboard comes up). Returns what takes the listeners off.
function fingerScroll(el, term, send) {
  let lastY = null
  let lastT = 0
  let carry = 0
  let speed = 0
  let moved = false
  let frame = 0
  const full = () => term.buffer.active.type === 'alternate'
  const cell = () => {
    const screen = el.querySelector('.xterm-screen')
    return screen && term.rows ? screen.clientHeight / term.rows : 0
  }
  const move = (dy) => {
    const got = swipeLines(carry, dy, cell())
    carry = got.carry
    if (!got.lines) return
    if (full()) send(arrowsFor(got.lines, term.modes.applicationCursorKeysMode))
    else term.scrollLines(-got.lines)
  }
  const stopGlide = () => {
    if (frame) cancelAnimationFrame(frame)
    frame = 0
  }
  const start = (e) => {
    stopGlide()
    if (e.touches.length !== 1) { lastY = null; return }
    lastY = e.touches[0].clientY
    lastT = e.timeStamp
    carry = 0
    speed = 0
    moved = false
  }
  const during = (e) => {
    if (lastY === null || e.touches.length !== 1) return
    const y = e.touches[0].clientY
    const dy = y - lastY
    if (!moved && Math.abs(dy) < 6) return            // still a tap
    moved = true
    e.preventDefault()                                // the terminal scrolls, not the page
    const dt = Math.max(1, e.timeStamp - lastT)
    speed = 0.7 * (dy / dt) + 0.3 * speed
    lastY = y
    lastT = e.timeStamp
    move(dy)
  }
  const end = () => {
    lastY = null
    if (!moved || full() || Math.abs(speed) < 0.3) return
    let v = speed
    let before = performance.now()
    const glide = (t) => {
      const dt = Math.min(50, t - before)
      before = t
      v *= Math.pow(0.95, dt / 16)
      if (Math.abs(v) < 0.05) { frame = 0; return }
      move(v * dt)
      frame = requestAnimationFrame(glide)
    }
    frame = requestAnimationFrame(glide)
  }
  el.addEventListener('touchstart', start, { passive: true })
  el.addEventListener('touchmove', during, { passive: false })
  el.addEventListener('touchend', end, { passive: true })
  el.addEventListener('touchcancel', end, { passive: true })
  return () => {
    stopGlide()
    el.removeEventListener('touchstart', start)
    el.removeEventListener('touchmove', during)
    el.removeEventListener('touchend', end)
    el.removeEventListener('touchcancel', end)
  }
}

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
  const keysRef = useRef(null)
  const [phoneHeight, setPhoneHeight] = useState(null)
  // Paste (1.75.0): null, or the box's text when the clipboard can't be read.
  const [pasteBox, setPasteBox] = useState(null)

  // On a phone (1.69.1): the terminal fills what is left of the screen below
  // its header, with the row of keys under it, so the prompt is in view; and
  // again when the keyboard comes up or goes (the visible part changes).
  useEffect(() => {
    const small = window.matchMedia?.('(max-width: 767px)')
    if (!small) return undefined
    const vv = window.visualViewport
    const place = () => {
      if (!small.matches || !box.current) { setPhoneHeight(null); return }
      const top = box.current.getBoundingClientRect().top
      const bottom = vv ? vv.offsetTop + vv.height : window.innerHeight
      const keys = keysRef.current?.offsetHeight || 44
      setPhoneHeight(Math.max(160, Math.floor(bottom - top - keys - 16)))
    }
    if (small.matches && phase !== 'ended') box.current?.closest('section')?.scrollIntoView({ block: 'start' })
    const frame = requestAnimationFrame(place)
    const ro = typeof ResizeObserver !== 'undefined' && keysRef.current ? new ResizeObserver(place) : null
    if (ro) ro.observe(keysRef.current)
    vv?.addEventListener('resize', place)
    vv?.addEventListener('scroll', place)
    small.addEventListener?.('change', place)
    return () => {
      cancelAnimationFrame(frame)
      ro?.disconnect()
      vv?.removeEventListener('resize', place)
      vv?.removeEventListener('scroll', place)
      small.removeEventListener?.('change', place)
    }
  }, [phase])

  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 30000)
    return () => clearInterval(t)
  }, [])

  useEffect(() => {
    let gone = false
    let ws = null
    let term = null
    let ro = null
    let untouch = null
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
      untouch = fingerScroll(box.current, term, send)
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
      untouch?.()
      ro?.disconnect()
      try { ws?.close() } catch { /* closed */ }
      term?.dispose()
      termRef.current = null
    }
  }, [ticket])

  // What was copied, into the shell as if typed (xterm's paste: a shell that
  // asks for bracketed paste gets it, so pasted lines wait for Enter). The
  // clipboard when the browser lets the page read it (it may ask first);
  // else a box to paste into, which every phone can do.
  const pasteInto = (text) => {
    const sent = pasteText(text)
    if (sent) termRef.current?.paste(sent)
    setPasteBox(null)
    termRef.current?.focus()
  }
  const paste = async () => {
    try {
      const text = navigator.clipboard?.readText ? await navigator.clipboard.readText() : ''
      if (text) { pasteInto(text); return }
    } catch { /* not allowed here, or refused: the box */ }
    setPasteBox('')
  }

  const phoneKey = (k) => {
    if (k.paste) {
      paste()
      return
    }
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
      <div className="flex items-center gap-x-3 text-sm">
        <span className="font-medium">{session?.machine}</span>
        <span className="min-w-0 truncate font-mono text-xs text-muted-foreground">{session?.at}</span>
        {phase === 'ready' && (
          <button type="button" onClick={paste} title="Paste what you copied (or Ctrl-V / ⌘-V in the terminal)"
                  className="ml-auto hidden shrink-0 items-center gap-1 rounded-md border border-border px-2.5 py-1 text-xs hover:bg-accent md:inline-flex">
            <ClipboardPaste className="h-3 w-3" aria-hidden="true" />Paste
          </button>
        )}
        {phase !== 'ended' && (
          <button type="button" onClick={onEnd}
                  className={cn('inline-flex shrink-0 items-center gap-1 rounded-md border border-border px-2.5 py-1 text-xs hover:bg-accent',
                                phase === 'ready' ? 'ml-auto md:ml-0' : 'ml-auto')}>
            <Square className="h-3 w-3" aria-hidden="true" />End the shell
          </button>
        )}
      </div>
      {phase === 'connecting' && (
        <p className="inline-flex items-center gap-1 text-xs text-muted-foreground">
          <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />Connecting…
        </p>
      )}
      {phase === 'ready' && (
        <p className="text-xs text-muted-foreground">
          Ends in {timeLeft(endsIn)}, or after {session?.idle_minutes} min with nothing typed.
        </p>
      )}
      <div ref={box} role="application" aria-label="Terminal"
           className="nomad-shell h-[60vh] w-full overflow-hidden rounded-lg border border-border p-1 md:min-h-[18rem]"
           style={{ backgroundColor: THEME.background, ...(phoneHeight ? { height: phoneHeight } : {}) }} />
      {phase === 'ready' && pasteBox !== null && (
        <form className="space-y-2 rounded-lg border border-border bg-card p-3"
              onSubmit={(e) => { e.preventDefault(); pasteInto(pasteBox) }}>
          <label htmlFor="shell-paste" className="block text-xs text-muted-foreground">
            This browser doesn't let the page read what you copied: paste it here (press and hold, then Paste), then
            Send. It goes to the shell as if typed.
          </label>
          <textarea id="shell-paste" rows={3} autoFocus value={pasteBox} onChange={(e) => setPasteBox(e.target.value)}
                    autoCapitalize="off" autoCorrect="off" spellCheck={false}
                    className="w-full rounded-md border border-border bg-background p-2 font-mono text-sm" />
          <div className="flex gap-2">
            <button type="submit" disabled={!pasteBox}
                    className="rounded-md bg-brand-500 px-3 py-1.5 text-sm text-white disabled:opacity-50">Send to the shell</button>
            <button type="button" onClick={() => { setPasteBox(null); termRef.current?.focus() }}
                    className="rounded-md border border-border px-3 py-1.5 text-sm hover:bg-accent">Cancel</button>
          </div>
        </form>
      )}
      {phase === 'ready' && (
        <div ref={keysRef} className="flex gap-1 overflow-x-auto pb-1 md:hidden" aria-label="Keys a phone lacks">
          {PHONE_KEYS.map((k) => (
            <button key={k.label} type="button" aria-label={k.name} aria-pressed={k.ctrl ? ctrl : undefined}
                    onClick={() => phoneKey(k)}
                    className={cn('min-w-[2.25rem] shrink-0 rounded-md border border-border px-2 py-1.5 font-mono text-sm',
                                  k.ctrl && ctrl ? 'bg-brand-500 text-white' : 'bg-card')}>
              {k.label}
            </button>
          ))}
        </div>
      )}
    </section>
  )
}
