// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// Search on every page (fix 54): Ctrl-K (Cmd-K on a Mac) or the box in the
// header. Finds a job by its number or name, a person, a lab, a node, or a
// place in the menu. The server answers only with what the caller may see
// (GET /api/search): a student finds their own jobs, a PI their labs', staff
// everyone's. Each result opens the page that already shows it.
import { useEffect, useMemo, useRef, useState } from 'react'
import { useWords } from '@/hooks/useWords'
import { useNavigate } from 'react-router-dom'
import { Search as SearchIcon, Loader2 } from 'lucide-react'
import { cn } from '@/lib/utils'
import { places } from '@/lib/nav'
import { followPlace } from '@/hooks/useMenu'
import { currentUser, isStaff } from '@/lib/session'
import { jobLink } from '@/lib/jobs'
import { isFinishingTab } from '@/lib/complete'

const MIN_SERVER = 2          // characters before the server is asked
const WAIT_MS = 250           // after the last key

const STATE_WORDS = {
  RUNNING: 'running', PENDING: 'waiting', COMPLETED: 'finished', FAILED: 'failed',
  TIMEOUT: 'hit its time limit', OUT_OF_MEMORY: 'ran out of memory', CANCELLED: 'cancelled',
  NODE_FAIL: 'node failed', PREEMPTED: 'preempted', REQUEUED: 'requeued', SUSPENDED: 'suspended',
}
export const stateWords = (s) => {
  const base = String(s || '').split(' ')[0]
  return STATE_WORDS[base] || base.toLowerCase().replace(/_/g, ' ')
}

const q = (o) => new URLSearchParams(Object.entries(o).filter(([, v]) => v != null && v !== '')).toString()

// Where each kind of result opens.
function linkOf(kind, r) {
  // A job, whatever its state: picked on the jobs page, its details on the
  // right (fix 56); one's own on My jobs.
  if (kind === 'job') return jobLink(r, { me: currentUser()?.username, mine: r.mine })
  if (kind === 'person') return `/edu/trajectory?${q({ user: r.user })}`
  if (kind === 'lab') return isStaff() ? `/diagnostics?${q({ tab: 'labs', lab: r.group })}` : '/lab?tab=members'
  if (kind === 'node') return `/nodes?${q({ node: r.node, cluster: r.site })}`
  return r.to
}

function describe(kind, r) {
  if (kind === 'job') {
    const bits = [r.site, stateWords(r.state)]
    if (r.user && !r.mine) bits.unshift(r.user)
    return { title: `${r.job_id}${r.job_name ? ` ${r.job_name}` : ''}`, sub: bits.filter(Boolean).join(' · '), tag: 'Job' }
  }
  if (kind === 'person') return { title: r.user, sub: '', tag: 'Person' }
  if (kind === 'lab') return { title: r.name, sub: r.name !== r.group ? r.group : '', tag: 'Lab' }
  if (kind === 'node') return { title: r.node, sub: [r.site, r.state].filter(Boolean).join(' · '), tag: 'Node' }
  return { title: r.label, sub: r.section + (r.parent ? ` › ${r.parent}` : ''), tag: 'Page' }
}

const TITLES = { job: 'Jobs', person: 'People', lab: 'Labs', node: 'Nodes', page: 'Pages' }

// Tab (1.81.1): the highlighted result's name put in the box, as a shell
// finishes a word (a job by its number).
function tabText(kind, r) {
  if (kind === 'job') return String(r.job_id ?? '')
  if (kind === 'person') return r.user || ''
  if (kind === 'lab') return r.name || ''
  if (kind === 'node') return r.node || ''
  return r.label || r.item?.label || ''
}

export function SearchButton({ onOpen }) {
  const mac = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform || '')
  return (
    <button type="button" onClick={onOpen}
      className={cn('flex items-center gap-2 rounded-md border border-border text-sm text-muted-foreground',
        'hover:bg-accent hover:text-accent-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-500',
        'p-2.5 lg:w-72 lg:px-3 lg:py-1.5')}
      aria-label="Search for a job, a person, a lab, a node or a page" aria-keyshortcuts={mac ? 'Meta+K' : 'Control+K'}>
      <SearchIcon className="h-4 w-4 shrink-0" aria-hidden="true" />
      <span className="hidden truncate lg:inline">Search jobs, people, pages</span>
      <kbd className="ml-auto hidden whitespace-nowrap rounded border border-border px-1.5 font-sans text-[12px] lg:inline">{mac ? '⌘K' : 'Ctrl K'}</kbd>
    </button>
  )
}

export function SearchDialog({ open, onClose, sections }) {
  const w = useWords()
  const navigate = useNavigate()
  const [text, setText] = useState('')
  const [answer, setAnswer] = useState(null)       // { q, groups }
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)
  const [at, setAt] = useState(0)
  const input = useRef(null)
  const opener = useRef(null)

  useEffect(() => {
    if (!open) return
    opener.current = document.activeElement
    setText(''); setAnswer(null); setAt(0); setFailed(false)
    requestAnimationFrame(() => input.current?.focus())
    return () => { opener.current?.focus?.() }
  }, [open])

  const typed = text.trim()
  useEffect(() => {
    if (!open || typed.length < MIN_SERVER) { setBusy(false); return }
    let live = true
    const stop = new AbortController()       // typing on: the older question is dropped
    setBusy(true)
    const t = setTimeout(() => {
      fetch(`/api/search?${q({ q: typed })}`, { signal: stop.signal })
        .then((r) => (r.ok ? r.json() : Promise.reject(r.status)))
        .then((d) => { if (live) { setAnswer(d); setFailed(false) } })
        .catch(() => { if (live) setFailed(true) })
        .finally(() => { if (live) setBusy(false) })
    }, WAIT_MS)
    return () => { live = false; clearTimeout(t); stop.abort() }
  }, [typed, open])

  // The menu's places, matched here; the rest from the server's answer to
  // what is typed now (an older answer is not shown).
  const groups = useMemo(() => {
    const out = []
    const needle = typed.toLowerCase()
    if (answer && answer.q === typed) {
      for (const g of answer.groups || []) {
        if (g.items?.length) out.push({ kind: g.kind, items: g.items })
      }
    }
    const pageHits = needle
      ? places(sections).filter((p) => `${p.label} ${p.section} ${p.parent || ''} ${p.words || ''}`.toLowerCase().includes(needle))
      : places(sections).filter((p) => !p.item.hidden).slice(0, 6)
    if (pageHits.length) out.push({ kind: 'page', items: pageHits.slice(0, 8) })
    return out
  }, [answer, typed, sections])
  const flat = useMemo(() => groups.flatMap((g) => g.items.map((r) => ({ kind: g.kind, r }))), [groups])
  useEffect(() => { setAt(0) }, [typed, answer])
  // The highlighted result stays in sight as the arrows move it.
  useEffect(() => {
    if (open) document.getElementById(`search-hit-${at}`)?.scrollIntoView({ block: 'nearest' })
  }, [at, open])

  if (!open) return null

  const go = (hit) => {
    if (!hit) return
    onClose()
    if (hit.kind === 'page') followPlace(hit.r.item.label, hit.r.to)
    navigate(linkOf(hit.kind, hit.r))
  }
  const onKey = (e) => {
    if (e.key === 'Escape') { e.preventDefault(); onClose() }
    else if (e.key === 'ArrowDown') { e.preventDefault(); setAt((i) => Math.max(0, Math.min(flat.length - 1, i + 1))) }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setAt((i) => Math.max(0, i - 1)) }
    else if (e.key === 'Enter') { e.preventDefault(); go(flat[at]) }
    else if (flat[at] && isFinishingTab(e)) {
      const t = tabText(flat[at].kind, flat[at].r)
      if (t && t !== text) { e.preventDefault(); setText(t) }
    }
  }
  // The dialog keeps the focus: Tab goes between the box and Esc.
  const trap = (e) => {
    if (e.key === 'Escape' && e.target !== input.current) { e.preventDefault(); onClose(); return }
    if (e.key !== 'Tab') return
    const close = e.currentTarget.querySelector('button')
    const first = input.current
    if (!e.shiftKey && document.activeElement === close) { e.preventDefault(); first?.focus() }
    else if (e.shiftKey && document.activeElement === first) { e.preventDefault(); close?.focus() }
  }

  let n = -1
  return (
    <div className="fixed inset-0 z-[200] flex items-start justify-center bg-black/50 px-3 pt-16 sm:pt-24"
         onMouseDown={(e) => { if (e.target === e.currentTarget) onClose() }}>
      <div role="dialog" aria-modal="true" aria-label="Search" onKeyDown={trap}
           className="flex max-h-[75vh] w-full max-w-2xl flex-col overflow-hidden rounded-xl border border-border bg-card shadow-2xl">
        <div className="flex items-center gap-3 border-b border-border px-4 py-3">
          {busy ? <Loader2 className="h-5 w-5 shrink-0 animate-spin text-muted-foreground" aria-hidden="true" />
                : <SearchIcon className="h-5 w-5 shrink-0 text-muted-foreground" aria-hidden="true" />}
          <input ref={input} value={text} onChange={(e) => setText(e.target.value)} onKeyDown={onKey} maxLength={64}
            role="combobox" aria-expanded={flat.length > 0} aria-controls="search-results" aria-autocomplete="list"
            aria-activedescendant={flat.length ? `search-hit-${at}` : undefined}
            aria-label="Search for a job number or name, a person, a lab, a node or a page"
            placeholder={`A job number or name, a ${w.username}, a lab, a node, a page`}
            className="min-w-0 flex-1 bg-transparent text-base outline-none placeholder:text-muted-foreground" />
          <button type="button" onClick={onClose}
            className="rounded border border-border px-1.5 text-[12px] text-muted-foreground hover:text-foreground">Esc</button>
        </div>
        <ul id="search-results" role="listbox" aria-label="Results" className="flex-1 overflow-y-auto py-2">
          {groups.map((g) => (
            <li key={g.kind} role="presentation">
              <ul role="group" aria-labelledby={`search-group-${g.kind}`}>
                <li role="presentation" id={`search-group-${g.kind}`}
                    className="px-4 pb-1 pt-2 text-[12px] font-semibold uppercase tracking-widest text-muted-foreground">
                  {TITLES[g.kind]}
                </li>
                {g.items.map((r) => {
                  n += 1
                  const i = n
                  const d = describe(g.kind, r)
                  return (
                    <li key={`${g.kind}:${i}`} id={`search-hit-${i}`} role="option" aria-selected={i === at}
                        onMouseEnter={() => setAt(i)} onClick={() => go({ kind: g.kind, r })}
                        className={cn('flex cursor-pointer items-center gap-3 px-4 py-2.5',
                          i === at ? 'bg-accent text-accent-foreground' : '')}>
                      <span className="min-w-0 truncate text-sm font-medium">{d.title}</span>
                      {d.sub && <span className="min-w-0 truncate text-sm text-muted-foreground">{d.sub}</span>}
                      <span className="ml-auto shrink-0 text-xs text-muted-foreground">{d.tag}</span>
                    </li>
                  )
                })}
              </ul>
            </li>
          ))}
          {!groups.length && (
            <li role="presentation" className="px-4 py-6 text-center text-sm text-muted-foreground">
              {failed ? 'Search is not answering just now; try again in a moment.'
                : busy ? 'Looking…' : 'Nothing found.'}
            </li>
          )}
        </ul>
        <p className="border-t border-border bg-muted/30 px-4 py-2 text-xs text-muted-foreground">
          ↑ ↓ to move · Tab to fill in its name · Enter to open · Only what you may see: your own jobs; a PI also their labs'; staff everyone's.
          {answer?.notes?.length ? ` ${answer.notes.join(' ')}` : ''}
        </p>
      </div>
    </div>
  )
}

// Ctrl-K / Cmd-K opens it from anywhere.
export function useSearchShortcut(setOpen) {
  useEffect(() => {
    const onKey = (e) => {
      if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        setOpen(true)
      }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [setOpen])
}
