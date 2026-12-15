// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// Me > My accounts (nomad 1.76.0): your account on each cluster, and, where
// people ask for their own ([console.labs.accounts] people_ask), a way to ask:
// you name your PI's lab, and your PI approves it on My lab before anything
// goes to Research Computing. What a PI asked for you shows here too, and
// what became of each. GET /api/v1/lab/accounts/mine, /labs; POST /ask,
// /ask/withdraw.
import { useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { CheckCircle2, IdCard, Loader2 } from 'lucide-react'
import { forgetAnswers, useApi } from '@/hooks/useApi'
import { useTeam } from '@/hooks/useMenu'
import { cn } from '@/lib/utils'
import { READ_ONLY, viewingAs } from '@/lib/session'
import { whenOf } from '@/lib/labCheck'
import { ASK_LABELS, canAskOn, labsMatching, refOf, standing } from '@/lib/labAccounts'
import { completeFrom } from '@/lib/complete'
import { TabChoices, useTabComplete } from '@/components/TabComplete'

async function post(path, body) {
  const res = await fetch(`/api/v1/lab/accounts/${path}`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `HTTP ${res.status}`)
  return data
}

const SHOWN = 8           // labs listed at once; typing finds the others

const WHERE = {
  have: { text: 'you have an account', tone: 'text-emerald-600 dark:text-emerald-400' },
  making: { text: 'Research Computing is making it', tone: 'text-muted-foreground' },
  waiting: { text: 'asked for: waiting for your PI', tone: 'text-amber-700 dark:text-amber-300' },
  none: { text: 'no account yet', tone: 'text-muted-foreground' },
}

function Clusters({ mine }) {
  const rows = standing(mine)
  if (!rows.length) return null
  return (
    <section aria-labelledby="clusters" className="rounded-lg border border-border bg-card p-4 space-y-2">
      <h2 id="clusters" className="text-sm font-semibold">On each cluster</h2>
      <ul className="space-y-1 text-sm">
        {rows.map((r) => (
          <li key={r.site}>
            <span className="font-medium">{r.site}</span>{' '}
            <span className={WHERE[r.state].tone}>{WHERE[r.state].text}</span>
            {r.ref && <span className="font-mono text-xs text-muted-foreground"> · {r.ref}</span>}
          </li>
        ))}
      </ul>
      <p className="text-xs text-muted-foreground">
        nomad knows of an account once you have logged in or run a job there: a new one shows as yours after that.
        {mine.welcome && <> How to start: <a href={mine.welcome} className="text-brand-400 hover:underline" target="_blank" rel="noreferrer">{mine.welcome}</a>.</>}
      </p>
    </section>
  )
}

function AskForm({ sites, onSent }) {
  const { data, loading, error: labsError } = useApi('/v1/lab/accounts/labs')
  const team = useTeam()
  const [text, setText] = useState('')
  const [lab, setLab] = useState(null)
  const [chosen, setChosen] = useState(sites.length === 1 ? [...sites] : [])
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const labs = data?.labs || []
  const found = labsMatching(labs, text)
  const picked = labs.find((l) => l.key === lab)
  // Tab (1.81.1) finishes a lab's or a PI's name; one lab left, it is picked.
  const labBox = useRef(null)
  const labTab = useTabComplete((t) => {
    const r = completeFrom(labs.flatMap((l) => [l.label, ...(l.pis || [])]), t)
    // a lab's name and its PI's both fit: one lab, so it is the one
    const names = r.choices ? r.choices.map((c) => c.value) : r.value != null ? [r.value] : []
    const hit = labs.filter((l) => names.some((n) => n === l.label || (l.pis || []).includes(n)))
    return hit.length === 1 ? { value: hit[0].label } : r
  }, (v) => {
    setText(v)
    const hit = labs.filter((l) => l.label === v || (l.pis || []).includes(v))
    if (hit.length === 1) setLab(hit[0].key)
  })
  const toggle = (s) => setChosen((was) => (was.includes(s) ? was.filter((x) => x !== s) : [...was, s].sort()))
  const send = async () => {
    setBusy(true)
    setError(null)
    try {
      const got = await post('ask', { lab, sites: chosen, note: note.trim() || null })
      forgetAnswers()
      onSent(got)
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <section aria-labelledby="ask" className="rounded-lg border border-brand-500/40 bg-brand-500/5 p-4 space-y-3 text-sm">
      <h2 id="ask" className="text-base font-semibold">Ask for an account</h2>
      <p className="text-muted-foreground">
        Every account belongs to a lab, and its PI says yes. Name your PI's lab: they are emailed, and nothing goes to
        Research Computing until they approve it. You are emailed at each step.
      </p>
      <div className="space-y-1.5">
        <label htmlFor="lab-find" className="font-medium">Whose lab are you in?</label>
        <input id="lab-find" ref={labBox} type="search" value={text} disabled={busy} autoComplete="off"
               placeholder="Type your PI's name, or the lab's (Tab finishes it)"
               onChange={(e) => { setText(e.target.value); labTab.clear() }} onKeyDown={labTab.onKeyDown}
               className="w-full rounded-md border border-border bg-background px-2 py-1.5 text-base sm:text-sm" />
        <TabChoices tab={labTab} input={labBox} />
        {loading && !data && <p className="text-muted-foreground">Loading the labs…</p>}
        {labsError && <p className="text-destructive">The labs can't be listed just now: {String(labsError.message || labsError)}</p>}
        {data && (
          <fieldset className="space-y-1">
            <legend className="sr-only">The labs</legend>
            {found.slice(0, SHOWN).map((l) => (
              <label key={l.key} className={cn('flex items-baseline gap-2 rounded-md px-2 py-1',
                lab === l.key ? 'bg-accent' : 'hover:bg-accent/50')}>
                <input type="radio" name="lab" checked={lab === l.key} disabled={busy} onChange={() => setLab(l.key)} />
                <span>
                  <span className="font-medium">{l.label}</span>
                  {l.pis?.length > 0 && !l.label.startsWith(l.pis[0]) && (
                    <span className="text-muted-foreground"> · {l.pis.join(', ')}</span>
                  )}
                </span>
              </label>
            ))}
            {found.length > SHOWN && (
              <p className="text-xs text-muted-foreground">{found.length - SHOWN} more: type more of the name to find yours.</p>
            )}
            {!found.length && (
              <p className="text-muted-foreground">
                No lab by that name.{' '}
                <Link to="/help?about=account" className="text-brand-400 hover:underline">Ask {team}</Link> if yours isn't listed.
              </p>
            )}
          </fieldset>
        )}
      </div>
      <fieldset className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <legend className="mr-1 inline font-medium">On</legend>
        {sites.map((s) => (
          <label key={s} className="inline-flex items-center gap-1">
            <input type="checkbox" checked={chosen.includes(s)} disabled={busy} onChange={() => toggle(s)} /> {s}
          </label>
        ))}
      </fieldset>
      <div className="space-y-1">
        <label htmlFor="ask-note" className="font-medium">A note for your PI <span className="font-normal text-muted-foreground">(optional)</span></label>
        <textarea id="ask-note" rows={2} value={note} maxLength={600} disabled={busy}
                  placeholder="What you'll work on, and until when"
                  onChange={(e) => setNote(e.target.value)}
                  className="w-full rounded-md border border-border bg-background px-2 py-1 text-base sm:text-sm" />
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" disabled={busy || !lab || !chosen.length} onClick={send}
                className="rounded-md bg-brand-600 px-3 py-1.5 font-medium text-white hover:bg-brand-700 disabled:opacity-50">
          {picked ? `Ask ${picked.pis?.length === 1 ? picked.pis[0] : 'the lab\'s PI'} to approve it` : 'Ask your PI to approve it'}
        </button>
        {busy && <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" />}
        {!lab && <span className="text-muted-foreground">Pick your lab first.</span>}
        {lab && !chosen.length && <span className="text-muted-foreground">Pick the clusters.</span>}
      </div>
      {error && <p className="text-destructive">{error}</p>}
    </section>
  )
}

function Asked({ mine, may, onChanged }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const asks = mine.asks || []
  const reqs = mine.requests || []
  // An approved ask is the PI's request with its number: its accounts under it.
  const byId = Object.fromEntries(reqs.map((r) => [r.id, r]))
  const theirs = new Set(asks.map((a) => a.id))
  const others = reqs.filter((r) => !theirs.has(r.id))
  if (!asks.length && !others.length) return null
  const withdraw = async (a) => {
    setBusy(true)
    setError(null)
    try {
      await post('ask/withdraw', { ask: a.id })
      forgetAnswers()
      onChanged()
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <section aria-labelledby="asked" className="rounded-lg border border-border bg-card p-4 space-y-2 text-sm">
      <h2 id="asked" className="text-sm font-semibold">Asked for</h2>
      <ul className="divide-y divide-border/60">
        {asks.map((a) => {
          const req = a.state === 'approved' ? byId[a.id] : null
          return (
            <li key={`a${a.id}`} className="py-2 space-y-0.5">
              <p>
                <span className="font-mono">{refOf(a)}</span> · on {(a.sites || []).join(', ')} · {a.lab_label} · asked {whenOf(a.at)}
              </p>
              <p className={cn(a.state === 'declined' ? 'text-orange-700 dark:text-orange-400'
                : a.state === 'waiting' ? 'text-amber-700 dark:text-amber-300' : 'text-muted-foreground')}>
                {ASK_LABELS[a.state] || a.state}{a.decided_at && a.state !== 'waiting' ? ` ${whenOf(a.decided_at)}` : ''}
                {a.decided_note && a.state === 'declined' ? `: ${a.decided_note}` : ''}
                {a.state === 'waiting' && may && (
                  <button type="button" disabled={busy} onClick={() => withdraw(a)}
                          className="ml-2 text-brand-400 hover:underline disabled:opacity-50">withdraw</button>
                )}
              </p>
              {req && req.accounts.map((x) => (
                <p key={x.site} className={cn(x.state === 'made' ? 'text-emerald-600 dark:text-emerald-400' : 'text-muted-foreground')}>
                  {x.site}: {x.state === 'asked' ? 'Research Computing is making it' : x.said}
                  {x.closed_at && ` ${whenOf(x.closed_at)}`}{x.closed_note && x.state === 'not_made' ? `: ${x.closed_note}` : ''}
                </p>
              ))}
              {a.note && <p className="text-xs text-muted-foreground">Your note: {a.note}</p>}
            </li>
          )
        })}
        {others.map((r) => (
          <li key={`r${r.id}`} className="py-2 space-y-0.5">
            <p><span className="font-mono">{refOf(r)}</span> · asked for you by your PI ({r.lab_label}) · {whenOf(r.at)}</p>
            {r.accounts.map((x) => (
              <p key={x.site} className={cn(x.state === 'made' ? 'text-emerald-600 dark:text-emerald-400' : 'text-muted-foreground')}>
                {x.site}: {x.state === 'asked' ? 'Research Computing is making it' : x.said}
                {x.closed_at && ` ${whenOf(x.closed_at)}`}{x.closed_note && x.state === 'not_made' ? `: ${x.closed_note}` : ''}
              </p>
            ))}
          </li>
        ))}
      </ul>
      {error && <p className="text-destructive">{error}</p>}
    </section>
  )
}

export function MyAccountsPage() {
  const { data: mine, loading, refetch } = useApi('/v1/lab/accounts/mine')
  const team = useTeam()
  const [sent, setSent] = useState(null)
  const viewing = Boolean(viewingAs())
  const free = canAskOn(mine)
  return (
    <div className="space-y-6">
      <div className="flex items-center gap-3">
        <IdCard className="h-6 w-6 text-brand-500" aria-hidden="true" />
        <h1 className="text-2xl font-semibold tracking-tight">My accounts</h1>
      </div>
      {loading && !mine && <p className="text-sm text-muted-foreground">Loading…</p>}
      {mine && !mine.on && (
        <div className="rounded-lg border border-border bg-card p-6 text-sm text-muted-foreground">
          Accounts aren't asked for in the Console here.{' '}
          <Link to="/help?about=account" className="font-medium text-brand-400 hover:underline">Ask {team}</Link> for one.
        </div>
      )}
      {mine?.on && (
        <>
          <Clusters mine={mine} />
          {sent && (
            <p className="flex items-start gap-1.5 text-sm text-emerald-600 dark:text-emerald-400">
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
              <span>
                Sent to {sent.ask.lab_label} as {refOf(sent.ask)}. Your PI is emailed; you'll be emailed when they decide.
                {sent.email === 'demo' && <span className="text-muted-foreground"> (The demo sends no email: sign in as the PI to see it.)</span>}
                {sent.email !== 'sent' && sent.email !== 'demo' && <span className="text-amber-700 dark:text-amber-300"> (The email to your PI wasn't sent: they see it on My lab in the Console.)</span>}
              </span>
            </p>
          )}
          {mine.ask && free.length > 0 && !viewing && (
            <AskForm key={free.join(',')} sites={free} onSent={(got) => { setSent(got); refetch() }} />
          )}
          {mine.ask && free.length > 0 && viewing && <p className="text-sm text-muted-foreground">{READ_ONLY}</p>}
          {!mine.ask && free.length > 0 && (
            <p className="text-sm text-muted-foreground">
              Here your PI asks for your account, on their My lab page: tell them which clusters. What they ask for shows below.
            </p>
          )}
          <Asked mine={mine} may={!viewing} onChanged={refetch} />
        </>
      )}
    </div>
  )
}
