// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// Staff's side of account requests (fix 102; nomad 1.42.0), on Labs: every
// lab's requests, open ones first, each account with who asked and when.
// When an account is made, it is marked made here (or not made, and why); the
// PI is emailed, several closed at once in one email. nomad makes no account:
// where it already sees one still asked for (its groups reading, a login, a
// job), it says so. GET /api/v1/lab/accounts/all, POST /api/v1/lab/accounts/close.
// Fix 108 (nomad 1.44.0): each request's number (REQ-0012), a search by number,
// NetID, name, lab or PI, and the report for a period, downloadable as one row
// per account. GET /all?q=, /report, /report.csv.
// nomad 1.77.0: Make it, beside an account still to make, where the hub's
// nomad.toml has that cluster's command ([console.labs.accounts.run]): it runs
// with the administrator's own Shell key, then closes the account as made.
// nomad 1.76.0: where people ask for their own account, the asks still
// waiting for their PI, read only (the PI decides; staff see the queue).
import { useRef, useState } from 'react'
import { useWords } from '@/hooks/useWords'
import { CheckCircle2, Download, Loader2, Search, UserPlus, X } from 'lucide-react'
import { forgetAnswers, useApi } from '@/hooks/useApi'
import { cn } from '@/lib/utils'
import { InfoTip } from '@/components/common/InfoTip'
import { READ_ONLY, viewingAs } from '@/lib/session'
import { whenOf } from '@/lib/labCheck'
import { RunPanel } from '@/components/RunPanel'
import { completeFrom } from '@/lib/complete'
import { TabChoices, useTabComplete } from '@/components/TabComplete'
import { canRun, resultWords } from '@/lib/staffRuns'
import { STATE_LABELS, figuresWords, monthWords, openNowWords, periodProblem, periods, refOf, reportQuery,
  speedWords, summaryOf } from '@/lib/labAccounts'

const HELP = 'A lab\'s PI asks on My lab for accounts for their students; nomad looks each one up in the campus ' +
  'directory before it is sent, and emails the request to nomad.toml\'s [console.labs.accounts] notify. Make the ' +
  'accounts as usual, then mark each one made here, or not made with why: the PI is emailed. Every request and ' +
  'every close is kept, with who and when.'

const key = (p) => `${p.netid}|${p.site}`

// One account still to make, as the Make it panel runs it (nomad 1.77.0).
function makeItem(req, p) {
  return { key: `${req.id}|${key(p)}`, label: `${refOf(req)}: ${p.netid}${p.name ? ` (${p.name})` : ''} on ${p.site}`,
           kind: 'make', site: p.site, fields: { netid: p.netid, group: req.lab, site: p.site }, path: 'request',
           body: { request: req.id, netid: p.netid, site: p.site }, who: req.by }
}

// What a run (or a batch) did, a line each: their rows have moved on.
function ranLines(done) {
  return done.map(({ item, result }) => `${item.label}: ${result.failed ? result.failed : resultWords(result, item.who)}`)
}

function Request({ req, onDone, runs, onRan }) {
  const waiting = req.people.filter((p) => p.state === 'asked')
  const [running, setRunning] = useState(null)
  const [chosen, setChosen] = useState(() => new Set(waiting.map(key)))
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [said, setSaid] = useState(null)
  const viewing = Boolean(viewingAs())
  const toggle = (p) => setChosen((was) => {
    const next = new Set(was)
    if (next.has(key(p))) next.delete(key(p)); else next.add(key(p))
    return next
  })
  const close = async (state) => {
    setBusy(true)
    setError(null)
    try {
      const items = waiting.filter((p) => chosen.has(key(p))).map((p) => ({ netid: p.netid, site: p.site }))
      const res = await fetch('/api/v1/lab/accounts/close', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ request: req.id, items, state, note: note || null }) })
      const data = await res.json().catch(() => ({}))
      if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `HTTP ${res.status}`)
      setSaid(data.email === 'sent' ? `${req.by} was emailed.` : `Kept; the email to ${req.by}: ${data.email}.`)
      setNote('')
      forgetAnswers()
      await onDone()
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }
  const n = waiting.filter((p) => chosen.has(key(p))).length
  // Several at once (a PI often asks for a few): one password for all of them.
  const batch = waiting.filter((p) => chosen.has(key(p)) && canRun(runs, p.site, 'make')).map((p) => makeItem(req, p))
  return (
    <li className="border-t border-border/50 py-2 space-y-1">
      <div className="flex flex-wrap items-baseline gap-x-2">
        <span className="font-mono font-medium">{refOf(req)}</span>
        <span>{req.lab}, asked by <span className="font-mono">{req.by}</span> {whenOf(req.at)}</span>
        <span className="text-muted-foreground">{summaryOf(req)}</span>
      </div>
      {req.note && <p className="text-muted-foreground">Their note: {req.note}</p>}
      <ul>
        {req.people.map((p) => (
          <li key={key(p)} className="flex flex-wrap items-baseline gap-x-3 py-0.5">
            <span className="w-5">
              {p.state === 'asked' && (
                <input type="checkbox" checked={chosen.has(key(p))} disabled={busy || viewing}
                       aria-label={`${p.netid} on ${p.site}`} onChange={() => toggle(p)} />
              )}
            </span>
            <span className="font-mono sm:w-24">{p.netid}</span>
            <span className="sm:w-44">{p.name}</span>
            <span className="sm:w-20">{p.site}</span>
            <span className={cn(p.state === 'made' ? 'text-emerald-400' : p.state === 'not_made' ? 'text-amber-300'
              : 'text-muted-foreground')}>
              {STATE_LABELS[p.state] || p.state}
              {p.closed_by && ` (${p.closed_by}, ${whenOf(p.closed_at)})`}
              {p.closed_note && `: ${p.closed_note}`}
              {p.seen && <span className="ml-1 text-emerald-400/80">· nomad sees an account there now</span>}
            </span>
            {p.state === 'asked' && canRun(runs, p.site, 'make') && !running && (
              <button type="button" disabled={busy || viewing} onClick={() => setRunning(key(p))}
                      title={viewing ? READ_ONLY : `Run ${p.site}'s command for it`}
                      className="text-brand-400 hover:underline disabled:opacity-50">Make it…</button>
            )}
            {running === key(p) && (
              <div className="basis-full">
                <RunPanel runs={runs} items={[makeItem(req, p)]}
                          onDone={async (done) => { onRan?.(ranLines(done)); await onDone() }}
                          onCancel={() => setRunning(null)} />
              </div>
            )}
          </li>
        ))}
      </ul>
      {waiting.length > 0 && (
        <div className="flex flex-wrap items-center gap-2">
          <input type="text" value={note} maxLength={600} disabled={busy || viewing} aria-label="A note for the PI"
                 placeholder="A note for the PI (needed for not made)" onChange={(e) => setNote(e.target.value)}
                 className="w-full max-w-sm rounded-md border border-border bg-background px-2 py-0.5" />
          <button type="button" disabled={busy || viewing || !n} onClick={() => close('made')}
                  title={viewing ? READ_ONLY : undefined}
                  className="rounded-md bg-brand-600 px-2.5 py-0.5 font-medium text-white hover:bg-brand-700 disabled:opacity-50">
            Made{n > 1 ? ` (${n})` : ''}
          </button>
          <button type="button" disabled={busy || viewing || !n || !note.trim()} onClick={() => close('not_made')}
                  title={viewing ? READ_ONLY : !note.trim() ? 'Say why, in the note' : undefined}
                  className="rounded-md border border-amber-500/50 px-2.5 py-0.5 text-amber-300 hover:bg-amber-500/10 disabled:opacity-50">
            Not made{n > 1 ? ` (${n})` : ''}
          </button>
          {batch.length > 1 && !running && (
            <button type="button" disabled={busy || viewing} onClick={() => setRunning('batch')}
                    title={viewing ? READ_ONLY : 'Run the clusters\' commands for the ones ticked: one password for all'}
                    className="text-brand-400 hover:underline disabled:opacity-50">Make them ({batch.length})…</button>
          )}
          {busy && <Loader2 className="h-3.5 w-3.5 animate-spin text-muted-foreground" />}
        </div>
      )}
      {running === 'batch' && (
        <RunPanel runs={runs} items={batch} onDone={async (done) => { onRan?.(ranLines(done)); await onDone() }}
                  onCancel={() => setRunning(null)} />
      )}
      {said && <p className="text-muted-foreground">{said}</p>}
      {error && <p className="text-destructive">{error}</p>}
    </li>
  )
}

// Find a request of any age: its number, a NetID, a name, a lab or a PI.
function FindBox({ example, onFind, finding, names }) {
  const w = useWords()
  const [text, setText] = useState(finding || '')
  // Tab (1.81.1) finishes a NetID, a name, a lab or a PI from the requests shown.
  const box = useRef(null)
  const tab = useTabComplete((t) => completeFrom(names, t), setText)
  const go = (e) => {
    e.preventDefault()
    onFind(text.trim() || null)
  }
  return (
    <form onSubmit={go} className="flex flex-wrap items-center gap-2" role="search">
      <input ref={box} type="search" value={text} maxLength={80} onChange={(e) => { setText(e.target.value); tab.clear() }}
             onKeyDown={tab.onKeyDown} autoComplete="off"
             aria-label="Find a request (Tab finishes a name)" placeholder={`Find: ${example}, a ${w.username}, a name, a lab or a PI`}
             className="w-full max-w-sm rounded-md border border-border bg-background px-2 py-1" />
      <button type="submit" disabled={!text.trim()}
              className="inline-flex items-center gap-1 rounded-md border border-border px-2.5 py-1 hover:bg-accent disabled:opacity-50">
        <Search className="h-3.5 w-3.5" />Find
      </button>
      {finding && (
        <button type="button" onClick={() => { setText(''); onFind(null) }}
                className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-muted-foreground hover:bg-accent">
          <X className="h-3.5 w-3.5" />Back to the list
        </button>
      )}
      <TabChoices tab={tab} input={box} />
    </form>
  )
}

async function download(query, fallback) {
  const res = await fetch(`/api/v1/lab/accounts/report.csv${query}`)
  if (!res.ok) {
    const data = await res.json().catch(() => ({}))
    throw new Error(typeof data.detail === 'string' ? data.detail : `HTTP ${res.status}`)
  }
  const name = /filename="([^"]+)"/.exec(res.headers.get('Content-Disposition') || '')?.[1] || fallback
  const url = URL.createObjectURL(await res.blob())
  const a = document.createElement('a')
  a.href = url
  a.download = name
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

function Counts({ title, rows, first }) {
  if (!rows?.length) return null
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[30rem] text-left">
        {title && <caption className="pb-1 text-left font-medium">{title}</caption>}
        <thead className="text-muted-foreground">
          <tr>
            <th scope="col" className="py-0.5 pr-3 font-normal">{first}</th>
            {['Requests', 'Accounts', 'Made', 'Not made', 'Withdrawn', 'Still to make', 'Median days'].map((h) => (
              <th key={h} scope="col" className="py-0.5 pr-3 text-right font-normal">{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.key} className="border-t border-border/50">
              <th scope="row" className="py-0.5 pr-3 font-normal whitespace-nowrap">
                {r.key}{r.pis?.length ? <span className="text-muted-foreground"> ({r.pis.join(', ')})</span> : null}
              </th>
              {[r.requests, r.accounts, r.made, r.not_made, r.withdrawn, r.open].map((v, i) => (
                <td key={i} className="py-0.5 pr-3 text-right tabular-nums">{v}</td>
              ))}
              <td className="py-0.5 pr-3 text-right tabular-nums">{r.days_to_make ? r.days_to_make.median : '–'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

// The report for a period: what was asked for and what became of it, by
// cluster, lab and month, and how soon accounts were made; downloadable.
function Report({ sites }) {
  const choices = periods()
  const [period, setPeriod] = useState({ since: choices[0].since, until: choices[0].until })
  const [site, setSite] = useState('')
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(null)
  const problem = periodProblem(period.since, period.until)
  const query = reportQuery({ ...period, site })
  const { data, error, loading } = useApi(problem ? null : `/v1/lab/accounts/report${query}`)
  const get = async () => {
    setBusy(true)
    setFailed(null)
    try {
      await download(query, 'account-requests.csv')
    } catch (e) {
      setFailed(e.message)
    } finally {
      setBusy(false)
    }
  }
  const t = data?.totals
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        {choices.map((c) => (
          <button key={c.key} type="button" onClick={() => setPeriod({ since: c.since, until: c.until })}
                  aria-pressed={period.since === c.since && period.until === c.until}
                  className={cn('rounded-md border px-2 py-0.5',
                    period.since === c.since && period.until === c.until
                      ? 'border-brand-500 bg-brand-500/10' : 'border-border hover:bg-accent')}>
            {c.label}
          </button>
        ))}
        <label className="inline-flex items-center gap-1">From
          <input type="date" value={period.since} onChange={(e) => setPeriod({ ...period, since: e.target.value })}
                 className="rounded-md border border-border bg-background px-1.5 py-0.5" />
        </label>
        <label className="inline-flex items-center gap-1">to
          <input type="date" value={period.until} onChange={(e) => setPeriod({ ...period, until: e.target.value })}
                 className="rounded-md border border-border bg-background px-1.5 py-0.5" />
        </label>
        <label className="inline-flex items-center gap-1">on
          <select value={site} onChange={(e) => setSite(e.target.value)}
                  className="rounded-md border border-border bg-background px-1.5 py-0.5">
            <option value="">every cluster</option>
            {sites.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
        </label>
      </div>
      {problem && <p className="text-amber-300">{problem}</p>}
      {!problem && error && <p className="text-destructive">{error.replace(/^HTTP \d+: /, '')}</p>}
      {!problem && loading && !data && <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" />}
      {!problem && t && (
        <>
          <p>
            {t.requests
              ? <>{t.requests} {t.requests === 1 ? 'request' : 'requests'} from {t.labs} {t.labs === 1 ? 'lab' : 'labs'} ({t.pis} {t.pis === 1 ? 'PI' : 'PIs'}): {figuresWords(t)}. From asked to made: {speedWords(t.days_to_make)}{data.slowest && t.days_to_make?.made > 1 ? ` (${data.slowest.ref}, ${data.slowest.lab} on ${data.slowest.site})` : ''}.</>
              : 'No requests asked in this period.'}
          </p>
          <p className="text-muted-foreground">{openNowWords(data.open_now)}</p>
          <Counts title="By cluster" first="Cluster" rows={data.by_cluster.map((r) => ({ ...r, key: r.site }))} />
          {data.by_lab.length > 0 && (
            <details>
              <summary className="cursor-pointer text-muted-foreground">By lab ({data.by_lab.length})</summary>
              <Counts first="Lab (its PIs)" rows={data.by_lab.map((r) => ({ ...r, key: r.lab }))} />
            </details>
          )}
          {data.by_month.length > 1 && (
            <details>
              <summary className="cursor-pointer text-muted-foreground">By month asked ({data.by_month.length})</summary>
              <Counts first="Month" rows={data.by_month.map((r) => ({ ...r, key: monthWords(r.month) }))} />
            </details>
          )}
          <p className="text-muted-foreground">
            Days from asked to made run from the PI's request to the account marked made here, nights and weekends
            included. The usage report counts the same requests (its section 15), naming no one.
          </p>
        </>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" disabled={Boolean(problem) || busy} onClick={get}
                className="inline-flex items-center gap-1 rounded-md border border-border px-2.5 py-1 hover:bg-accent disabled:opacity-50">
          {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Download className="h-3.5 w-3.5" />}
          Download CSV, one row per account
        </button>
        <span className="text-muted-foreground">It names people: for Research Computing. Each download is in the audit log.</span>
      </div>
      {failed && <p className="text-destructive">{failed}</p>}
    </div>
  )
}

export function LabAccountsAdmin() {
  const [finding, setFinding] = useState(null)
  const [reporting, setReporting] = useState(false)       // the report is asked for only once opened
  const all = useApi('/v1/lab/accounts/all')
  const { data: runs } = useApi('/admin/runs')            // administrators only: no buttons for others
  const [ran, setRan] = useState(null)                     // what the last button did: its row has moved on
  const [every, setEvery] = useState(false)                // Make every account still to make
  const found = useApi(finding ? `/v1/lab/accounts/all?q=${encodeURIComponent(finding)}` : null)
  const { data, error, refetch } = all
  if (error || !data) return null              // an older nomad, or not staff: nothing to show
  const open = data.requests.filter((r) => r.open > 0)
  const everyone = open.flatMap((r) => r.people.filter((p) => p.state === 'asked' && canRun(runs, p.site, 'make'))
    .map((p) => makeItem(r, p)))
  const closed = data.requests.filter((r) => r.open === 0)
  const onDone = async () => { await refetch(); if (finding) await found.refetch() }
  return (
    <section className="rounded-lg border border-border bg-card p-4 sm:p-5 space-y-3 text-xs">
      <div className="flex flex-wrap items-center gap-2">
        <UserPlus className="h-5 w-5 text-brand-500" />
        <h2 className="text-lg font-semibold">Account requests</h2>
        <InfoTip label="What this is">{HELP}</InfoTip>
      </div>
      {!data.on ? (
        <p className="text-sm text-muted-foreground">
          Off. For PIs to ask for accounts on My lab, set <code>[directory]</code> in the hub's nomad.toml (where
          nomad looks people up; docs/lab-accounts.md).
        </p>
      ) : (
        <p className="text-sm text-muted-foreground">
          PIs ask on {data.sites.join(', ')}; new requests are emailed to {data.notify.join(', ') || 'no one (set notify)'}.
          {data.people_ask ? ' People ask for their own too, and their PI approves each first.' : ''}
          {data.reviewing ? ' The emails to PIs go for review for now ([console.labs.check] review_to).' : ''}
        </p>
      )}
      {(data.asks_waiting || []).length > 0 && (
        <details>
          <summary className="cursor-pointer text-muted-foreground">
            Asked for by people themselves, waiting for their PI ({data.asks_waiting.length})
          </summary>
          <ul className="mt-1">
            {data.asks_waiting.map((a) => (
              <li key={a.id} className="border-t border-border/50 py-1 break-words">
                <span className="font-mono">{refOf(a)}</span> · {a.name ? `${a.name} (${a.netid})` : a.netid} · {a.lab}
                {' '}· on {(a.sites || []).join(', ')} · asked {whenOf(a.at)}
              </li>
            ))}
          </ul>
          <p className="mt-1 text-muted-foreground">Their PI approves or not on My lab; approved, it comes here as a request.</p>
        </details>
      )}
      {(data.problems || []).map((p) => <p key={p} className="text-amber-300">{p}</p>)}
      {data.numbered && <FindBox example={data.example} finding={finding} onFind={setFinding}
                                 names={[...(data.requests || []), ...(data.asks_waiting || [])].flatMap((r) => [r.lab, r.by, r.pi,
                                   ...(r.pis || []), r.netid, r.name, ...(r.people || []).flatMap((x) => [x.netid, x.name])])} />}
      {finding ? (
        <div className="space-y-1">
          {found.error && <p className="text-destructive">{found.error.replace(/^HTTP \d+: /, '')}</p>}
          {!found.data && !found.error && <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" />}
          {found.data && (found.data.requests.length ? (
            <>
              <p className="text-muted-foreground">
                {found.data.requests.length === found.data.most
                  ? `The newest ${found.data.most} found by “${found.data.q}”: say more to find fewer.`
                  : `${found.data.requests.length} found by “${found.data.q}”, newest first.`}
              </p>
              <ul>{found.data.requests.map((r) => <Request key={r.id} req={r} onDone={onDone} runs={runs} onRan={setRan} />)}</ul>
            </>
          ) : <p className="text-muted-foreground">Nothing found by “{found.data.q}”.</p>)}
        </div>
      ) : (
        <>
          {ran?.length > 0 && (
            <div className="flex items-start gap-1.5 text-emerald-600 dark:text-emerald-400">
              <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0" />
              <ul className="space-y-0.5">{ran.map((line) => <li key={line}>{line}</li>)}</ul>
              <button type="button" onClick={() => setRan(null)} className="ml-auto text-muted-foreground hover:text-foreground">Hide</button>
            </div>
          )}
          {everyone.length > 1 && !every && !viewingAs() && (
            <button type="button" onClick={() => setEvery(true)} className="text-brand-400 hover:underline">
              Make every account still to make ({everyone.length})…
            </button>
          )}
          {every && (
            <RunPanel runs={runs} items={everyone}
                      onDone={async (done) => { setRan(ranLines(done)); await onDone() }}
                      onCancel={() => setEvery(false)} />
          )}
          {!open.length ? <p className="text-muted-foreground">No account still to make.</p> : (
            <ul>{open.map((r) => <Request key={r.id} req={r} onDone={onDone} runs={runs} onRan={setRan} />)}</ul>
          )}
          {closed.length > 0 && (
            <details>
              <summary className="cursor-pointer text-muted-foreground">Closed in the last 90 days ({closed.length})</summary>
              <ul className="mt-1">{closed.map((r) => <Request key={r.id} req={r} onDone={onDone} runs={runs} onRan={setRan} />)}</ul>
            </details>
          )}
        </>
      )}
      {data.numbered && (
        <details className="border-t border-border/50 pt-2" onToggle={(e) => setReporting(e.currentTarget.open)}>
          <summary className="cursor-pointer font-medium">Report</summary>
          {reporting && <div className="mt-2"><Report sites={data.sites || []} /></div>}
        </details>
      )}
    </section>
  )
}
