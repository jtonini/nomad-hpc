// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
//
// /display (fix 99): the corridor display, full screen, outside the
// Console's menu and sign-in. The hallway's screen opens it with the
// display's own key after # in its address (/display#key=...): read once,
// kept in this browser, taken out of the address, and sent only as the
// X-Display-Key header, so no server log ever holds it. Without a key it is
// an administrator's preview, signed in as usual. It reads /api/display
// every pulse_seconds, and loads itself again every few hours, so a screen
// left on for weeks picks up a new Console.
import { here } from '@/lib/base'
import { useEffect, useRef, useState } from 'react'
import { DisplayScreen } from '@/components/display/DisplayScreen'
import { keyFrom } from '@/lib/display'
import { moreQuery } from '@/lib/displayMore'

const KEPT = 'nomad_display_key'
const RELOAD_HOURS = 6

function storedKey() {
  const fromAddress = keyFrom(window.location.hash)
  try {
    if (fromAddress) localStorage.setItem(KEPT, fromAddress)
    return fromAddress || localStorage.getItem(KEPT) || ''
  } catch {
    return fromAddress
  }
}

function useFit() {
  const [scale, setScale] = useState(1)
  useEffect(() => {
    const fit = () => setScale(Math.min(window.innerWidth / 1920, window.innerHeight / 1080))
    fit()
    window.addEventListener('resize', fit)
    return () => window.removeEventListener('resize', fit)
  }, [])
  return scale
}

function Message({ title, children }) {
  return (
    <div style={{ position: 'fixed', inset: 0, background: '#0b0b10', color: '#f4f4f8', display: 'flex',
                  alignItems: 'center', justifyContent: 'center', padding: 48, fontFamily: 'Inter, system-ui, sans-serif' }}>
      <div role="alert" style={{ maxWidth: 900, display: 'flex', flexDirection: 'column', gap: 16 }}>
        <h1 style={{ margin: 0, fontSize: 32, fontWeight: 500 }}>{title}</h1>
        <div style={{ fontSize: 20, lineHeight: 1.5, color: '#c9c9d6' }}>{children}</div>
      </div>
    </div>
  )
}

export default function DisplayPage() {
  const [key] = useState(storedKey)
  const [data, setData] = useState(null)
  const [problem, setProblem] = useState(null)
  const [fresh, setFresh] = useState(true)
  const pulse = useRef(60)
  const scale = useFit()

  useEffect(() => {
    // The key is out of the address once read: a passer-by sees /display.
    if (window.location.hash) window.history.replaceState(null, '', window.location.pathname)
    document.title = 'NØMAÐ · Corridor display'
  }, [])

  useEffect(() => {
    let stop = false
    let timer
    const read = async () => {
      // X-Nomad-Session: this page decides what a refusal means (no sign-in page in a hallway).
      const headers = { 'X-Nomad-Session': '1', ...(key ? { 'X-Display-Key': key } : {}) }
      try {
        const res = await fetch('/api/display', { headers })
        if (stop) return
        if (res.ok) {
          const d = await res.json()
          if (stop) return
          setData(d)
          setProblem(null)
          setFresh(true)
          pulse.current = d?.settings?.pulse_seconds || 60
        } else {
          let detail = ''
          try { detail = (await res.json())?.detail || '' } catch { /* not JSON */ }
          setProblem({ status: res.status, detail })
          setFresh(false)
        }
      } catch {
        if (!stop) { setFresh(false); setProblem((p) => p || { status: 0, detail: '' }) }
      }
      if (!stop) timer = setTimeout(read, pulse.current * 1000)
    }
    read()
    const reload = setTimeout(() => window.location.reload(), RELOAD_HOURS * 3600 * 1000)
    return () => { stop = true; clearTimeout(timer); clearTimeout(reload) }
  }, [key])

  // Refused: say so in words for whoever sees the screen, and keep asking (a
  // corrected nomad.toml needs no one to touch the screen).
  if (problem && (problem.status === 401 || problem.status === 403)) {
    if (key) {
      return (
        <Message title="This screen's key isn't accepted">
          The display is off, or its key has changed. An administrator turns it on and sets the key in nomad.toml,
          under [console.display]; this screen tries again every minute.
        </Message>
      )
    }
    return (
      <Message title="The corridor display">
        {problem.status === 403
          ? 'Only administrators can preview the display in the Console.'
          : <>Open this page with the display's key, or <a href={here('/')} style={{ color: '#a5b4fc' }}>sign in to the Console</a> as
            an administrator to preview it.</>}
      </Message>
    )
  }
  if (!data) {
    if (problem) {
      return (
        <Message title="The display can't read the clusters just now">
          {problem.detail || 'The Console did not answer.'} This screen tries again every minute.
        </Message>
      )
    }
    return <div style={{ position: 'fixed', inset: 0, background: '#0b0b10' }} aria-busy="true" />
  }
  const preview = !key
  // Touched (fix 103): asked the way the page reads, with the screen's key.
  const fetchMore = async (params) => {
    const res = await fetch(moreQuery(params), { headers: { 'X-Nomad-Session': '1', ...(key ? { 'X-Display-Key': key } : {}) } })
    if (!res.ok) throw new Error(`HTTP ${res.status}`)
    return res.json()
  }
  return (
    <div style={{ position: 'fixed', inset: 0, background: '#0b0b10', overflow: 'hidden' }}>
      {preview && (
        <p style={{ position: 'absolute', top: 0, left: 0, right: 0, margin: 0, zIndex: 2, padding: '4px 12px',
                    font: '13px Inter, system-ui, sans-serif', color: '#0b0b10', background: '#c7d2fe', textAlign: 'center' }}>
          Preview, signed in as an administrator. The screen itself opens this page with the display's key.
        </p>
      )}
      <div style={{ position: 'absolute', left: '50%', top: '50%', width: 1920, height: 1080,
                    transform: `translate(-50%, -50%) scale(${scale})`, transformOrigin: 'center' }}>
        <DisplayScreen data={data} preview={preview} fresh={fresh} kiosk={!preview} fetchMore={fetchMore} />
      </div>
    </div>
  )
}
