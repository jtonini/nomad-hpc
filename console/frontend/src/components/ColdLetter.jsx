// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// Write to them (fix 138, nomad 1.57.0): the email to someone about their
// data unchanged for a year, opened ready to read and change, sent only when
// staff press Send. To them; a copy to their faculty sponsor (the PI of each
// lab they are in, unless they lead one) and to Research Computing; replies to
// whoever sends it and to Research Computing. Their cases move to "contacted".
// GET/POST /api/diagnostics/cold-data/letter (operators and administrators).
import { useEffect, useRef, useState } from 'react'
import { Loader2, Mail, X } from 'lucide-react'
import { forgetAnswers } from '@/hooks/useApi'
import { cn } from '@/lib/utils'
import { READ_ONLY, isStaff, viewingAs } from '@/lib/session'
import { sentWords, shortDay } from '@/lib/coldLetter'

const field = 'w-full rounded-md border border-border bg-background px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-brand-500'

async function answer(res) {
  const d = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(typeof d.detail === 'string' ? d.detail : `HTTP ${res.status}`)
  return d
}

function LetterBox({ person, onClose, onSent }) {
  const [draft, setDraft] = useState(null)
  const [failed, setFailed] = useState(null)
  const [to, setTo] = useState('')
  const [cc, setCc] = useState('')
  const [subject, setSubject] = useState('')
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState(null)
  const viewing = Boolean(viewingAs())
  const box = useRef(null)
  const closeRef = useRef(onClose)
  closeRef.current = onClose

  useEffect(() => {
    let alive = true
    fetch(`/api/diagnostics/cold-data/letter?person=${encodeURIComponent(person)}`)
      .then(answer)
      .then((d) => {
        if (!alive) return
        setDraft(d)
        setTo(d.to.join(', '))
        setCc(d.cc.join(', '))
        setSubject(d.subject)
        setText(d.text)
      })
      .catch((e) => { if (alive) setFailed(e.message) })
    return () => { alive = false }
  }, [person])

  // Escape closes it; the focus comes back where it was.
  useEffect(() => {
    const opener = document.activeElement
    box.current?.focus()
    const keys = (e) => { if (e.key === 'Escape') { e.preventDefault(); closeRef.current() } }
    document.addEventListener('keydown', keys)
    return () => {
      document.removeEventListener('keydown', keys)
      if (opener && document.contains(opener)) opener.focus?.()
    }
  }, [])

  const send = async (e) => {
    e.preventDefault()
    setBusy(true)
    setFailed(null)
    try {
      const out = await answer(await fetch('/api/diagnostics/cold-data/letter', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ person, to, cc, subject, text }),
      }))
      setDone(out)
      forgetAnswers()
      onSent?.(out)
    } catch (err) {
      setFailed(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="fixed inset-0 z-[200] flex items-start justify-center overflow-y-auto bg-black/50 px-3 py-8 sm:py-12"
         onMouseDown={(e) => { if (e.target === e.currentTarget && !busy) { e.preventDefault(); onClose() } }}>
      <form role="dialog" aria-modal="true" aria-label={`Write to ${person}`} onSubmit={send} ref={box} tabIndex={-1}
            className="w-full max-w-2xl space-y-3 rounded-xl border border-border bg-card p-5 text-sm shadow-2xl focus:outline-none">
        <div className="flex items-center gap-2">
          <Mail className="h-5 w-5 text-brand-500" aria-hidden="true" />
          <h2 className="text-base font-semibold">Write to <span className="font-mono">{person}</span> about their data</h2>
          <button type="button" onClick={onClose} aria-label="Close" className="ml-auto rounded-md p-1 hover:bg-accent">
            <X className="h-4 w-4" />
          </button>
        </div>

        {!draft && !failed && (
          <p className="inline-flex items-center gap-2 text-muted-foreground">
            <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" /> Writing it from what nomad knows
          </p>
        )}

        {done ? (
          <div className="space-y-3">
            <p className="text-emerald-700 dark:text-emerald-300">{sentWords(done)}</p>
            <p className="text-muted-foreground">Replies go to {(done.reply_to || []).join(' and ')}.</p>
            <div className="flex justify-end">
              <button type="button" onClick={onClose} className="rounded-md border border-border px-3 py-1.5 hover:bg-accent">Close</button>
            </div>
          </div>
        ) : draft && (
          <>
            {draft.letters?.length > 0 && (
              <p className="text-muted-foreground">
                Written to before: {draft.letters.map((x) => `${shortDay(x.at)} by ${x.by} ("${x.subject}")`).join('; ')}.
              </p>
            )}
            {(draft.problems || []).map((p) => <p key={p} className="text-amber-700 dark:text-amber-300">{p}.</p>)}
            <label className="block space-y-1">
              <span className="text-xs font-medium text-muted-foreground">To</span>
              <input value={to} onChange={(e) => setTo(e.target.value)} className={field} maxLength={2000} required />
            </label>
            <label className="block space-y-1">
              <span className="text-xs font-medium text-muted-foreground">
                Copy {draft.faculty ? '(they lead a lab: no sponsor) ' : draft.sponsors?.length ? '(their faculty sponsor, and Research Computing) ' : '(Research Computing) '}
              </span>
              <input value={cc} onChange={(e) => setCc(e.target.value)} className={field} maxLength={4000} />
            </label>
            <label className="block space-y-1">
              <span className="text-xs font-medium text-muted-foreground">Subject</span>
              <input value={subject} onChange={(e) => setSubject(e.target.value)} className={field} maxLength={200} required />
            </label>
            <label className="block space-y-1">
              <span className="text-xs font-medium text-muted-foreground">Message</span>
              <textarea value={text} onChange={(e) => setText(e.target.value)} rows={16} maxLength={20000} required
                        className={cn(field, 'font-sans leading-relaxed')} />
            </label>
            <p className="text-xs text-muted-foreground">
              From {draft.from || 'nomad\'s sender'}. Replies go to {(draft.reply_to || []).join(' and ') || 'the sender'}.
              Sending keeps it with their cases, which move to "contacted".
            </p>
            {failed && <p className="text-destructive">{failed}</p>}
            <div className="flex justify-end gap-2">
              <button type="button" onClick={onClose} disabled={busy} className="rounded-md border border-border px-3 py-1.5 hover:bg-accent">Cancel</button>
              <button type="submit" disabled={busy || viewing || !to.trim() || !subject.trim() || !text.trim()}
                      title={viewing ? READ_ONLY : undefined}
                      className="inline-flex items-center gap-1.5 rounded-md bg-brand-600 px-3 py-1.5 font-medium text-white hover:bg-brand-700 disabled:opacity-50">
                {busy && <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />} Send
              </button>
            </div>
          </>
        )}
        {!draft && failed && (
          <div className="space-y-3">
            <p className="text-destructive">{failed}</p>
            <div className="flex justify-end">
              <button type="button" onClick={onClose} className="rounded-md border border-border px-3 py-1.5 hover:bg-accent">Close</button>
            </div>
          </div>
        )}
      </form>
    </div>
  )
}

// The button: staff only, not while viewing as someone.
export function WriteToThem({ person, onSent, className, label = 'Write to them' }) {
  const [open, setOpen] = useState(false)
  if (!isStaff() || viewingAs()) return null
  return (
    <>
      <button type="button" onClick={() => setOpen(true)}
              className={cn('inline-flex items-center gap-1 rounded-md border border-border px-2.5 py-1 hover:bg-accent', className)}>
        <Mail className="h-3.5 w-3.5" aria-hidden="true" /> {label}
      </button>
      {open && <LetterBox person={person} onClose={() => setOpen(false)} onSent={onSent} />}
    </>
  )
}
