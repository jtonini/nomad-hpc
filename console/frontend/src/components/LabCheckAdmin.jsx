// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// Staff's side of the lab membership check (fix 89; nomad 1.33.0), on Labs:
// this term's check a lab at a time (asked, answered, sent in, emails), and
// what the PIs' answers leave staff to do, a cluster at a time. A group change
// is done once nomad's groups reading shows it; anything else is marked done
// here, with a note. GET /api/v1/lab/check/todo, POST /api/v1/lab/check/done.
import { Fragment, useState } from 'react'
import { ClipboardCheck, Loader2 } from 'lucide-react'
import { forgetAnswers, useApi } from '@/hooks/useApi'
import { cn } from '@/lib/utils'
import { InfoTip } from '@/components/common/InfoTip'
import { READ_ONLY, viewingAs } from '@/lib/session'
import { fmtSize } from '@/lib/storage'
import { KIND_LABELS, bySite, whenOf } from '@/lib/labCheck'
import { LabCheckCard } from '@/components/LabCheck'

const HELP = 'Each term (nomad.toml [console.labs.check] opens), each lab\'s PI is asked on My lab who is ' +
  'still in the lab: each member of its group, and each person who used its condo without being in its group. ' +
  'Their answers are listed here as what to do, a cluster at a time. nomad changes no group, account or file: ' +
  'a group change is done once its groups reading shows it, and the rest is marked done here.'

// One lab's answers, opened from the table; an administrator's answers there
// bring the table and the to-do up to date too (onAnswered).
function LabAnswers({ group, onAnswered }) {
  const { data, loading, error, refetch } = useApi(`/v1/lab/check?group=${encodeURIComponent(group)}`)
  if (loading && !data) return <Loader2 className="h-3.5 w-3.5 animate-spin text-muted-foreground" />
  if (error) return <p className="text-destructive">{error}</p>
  const v = data?.labs?.[0]
  return v ? <LabCheckCard v={v} onChanged={refetch} onAnswered={onAnswered} />
    : <p className="text-muted-foreground">Nothing to ask about now.</p>
}

function Item({ i, onDone }) {
  const [open, setOpen] = useState(false)
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const viewing = Boolean(viewingAs())
  const mark = async () => {
    setBusy(true)
    setError(null)
    try {
      const res = await fetch('/api/v1/lab/check/done', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ round: i.round, lab: i.lab, netid: i.netid || '', kind: i.kind, site: i.site || '', note }) })
      const data = await res.json().catch(() => ({}))
      if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `HTTP ${res.status}`)
      forgetAnswers()
      await onDone()
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <li className="border-t border-border/50 py-1.5">
      <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
        <span className={cn('rounded border px-1.5 py-0.5 text-[10px] uppercase tracking-wide',
          i.kind === 'remove' ? 'border-amber-500/60 text-amber-300'
            : i.kind === 'add' ? 'border-emerald-500/60 text-emerald-300' : 'border-border text-muted-foreground')}>
          {KIND_LABELS[i.kind] || i.kind}
        </span>
        <span>{i.what}</span>
        <span className="text-muted-foreground">({i.lab}, term of {i.round}{i.by ? `, said by ${i.by}` : ''})</span>
        {!open && (
          <button type="button" disabled={viewing} title={viewing ? READ_ONLY : undefined} onClick={() => setOpen(true)}
                  className="ml-auto text-brand-400 hover:underline disabled:opacity-50">Mark done…</button>
        )}
      </div>
      {i.note && <p className="text-muted-foreground">PI's note: {i.note}</p>}
      {i.kind === 'data' && (
        <p className="text-muted-foreground">
          {i.where?.length ? i.where.map((w) => `${w.server}:${w.path} ${fmtSize(w.used_bytes)}`).join('; ')
            : 'Where their data is: not read (storage use isn\'t collected for them).'}
        </p>
      )}
      {open && (
        <div className="mt-1 flex flex-wrap items-center gap-2">
          <input type="text" value={note} maxLength={300} onChange={(e) => setNote(e.target.value)} autoFocus
                 placeholder="What was done (or why not)" disabled={busy}
                 className="w-full max-w-md rounded-md border border-border bg-background px-2 py-0.5" />
          <button type="button" disabled={busy || !note.trim()} onClick={mark}
                  className="rounded-md bg-brand-600 px-2.5 py-0.5 font-medium text-white hover:bg-brand-700 disabled:opacity-50">
            Mark done
          </button>
          <button type="button" disabled={busy} onClick={() => setOpen(false)} className="text-muted-foreground hover:text-foreground">
            Cancel
          </button>
        </div>
      )}
      {error && <p className="text-destructive">{error}</p>}
    </li>
  )
}

export function LabCheckAdmin() {
  const { data, error, refetch } = useApi('/v1/lab/check/todo')
  const [opened, setOpened] = useState(null)
  if (error) return null                   // an older nomad, or not staff: nothing to show
  if (!data) return null
  const st = data.status || {}
  const todo = data.todo || { items: [], done: [] }
  return (
    <section className="rounded-lg border border-border bg-card p-4 sm:p-5 space-y-3 text-xs">
      <div className="flex flex-wrap items-center gap-2">
        <ClipboardCheck className="h-5 w-5 text-brand-500" />
        <h2 className="text-lg font-semibold">Lab membership check</h2>
        <InfoTip label="What this is">{HELP}</InfoTip>
      </div>
      {!st.on ? (
        <p className="text-sm text-muted-foreground">
          Off. To ask each lab's PI each term who is still in their lab, set <code>opens</code> in
          the hub's nomad.toml <code>[console.labs.check]</code> (docs/lab-check.md).
        </p>
      ) : (
        <>
          <p className="text-sm text-muted-foreground">
            This term's check opened {st.round?.opened}; labs that haven't answered by {st.round?.closes} are
            listed to do; the next opens {st.round?.next_opens}.
            {st.review_to?.length ? ` Emails go to ${st.review_to.join(', ')} for review for now.` : ''}
          </p>
          {(st.problems || []).map((p) => <p key={p} className="text-amber-300">{p}</p>)}
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead className="text-muted-foreground"><tr>
                <th className="pb-1 pr-3 text-left font-normal">Lab</th>
                <th className="pb-1 pr-3 text-left font-normal">PI</th>
                <th className="pb-1 pr-3 text-right font-normal">Members</th>
                <th className="pb-1 pr-3 text-right font-normal">Condo users</th>
                <th className="pb-1 pr-3 text-right font-normal">Answered</th>
                <th className="pb-1 text-left font-normal">Emails</th>
              </tr></thead>
              <tbody>
                {(st.labs || []).map((l) => (
                  <Fragment key={l.lab}>
                    <tr className="border-t border-border/50">
                      <td className="py-1 pr-3">
                        <button type="button" onClick={() => setOpened(opened === l.lab ? null : l.lab)}
                                className="text-left hover:underline" aria-expanded={opened === l.lab}>
                          {l.name}{l.name !== l.lab && <span className="ml-1 font-mono text-muted-foreground">{l.lab}</span>}
                        </button>
                      </td>
                      <td className="py-1 pr-3 font-mono">{l.leaders.join(', ')}</td>
                      <td className="py-1 pr-3 text-right tabular-nums">{l.members}</td>
                      <td className="py-1 pr-3 text-right tabular-nums">{l.claims}</td>
                      <td className="py-1 pr-3 text-right tabular-nums">
                        {l.submitted ? <span className="text-emerald-400">sent in {whenOf(l.submitted)}</span>
                          : `${l.answered} of ${l.asked}`}
                      </td>
                      <td className="py-1 text-muted-foreground">
                        {l.mail.length ? l.mail.map((m) => `${m.kind} ${whenOf(m.at)}${m.review ? ' (review)' : ''}`).join(', ') : 'none yet'}
                      </td>
                    </tr>
                    {opened === l.lab && (
                      <tr><td colSpan={6} className="py-1.5"><LabAnswers group={l.lab} onAnswered={refetch} /></td></tr>
                    )}
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
      <div className="space-y-2">
        <h3 className="text-sm font-medium">To do</h3>
        {!todo.items.length ? <p className="text-muted-foreground">Nothing to do.</p> : bySite(todo.items).map(([site, items]) => (
          <div key={site || 'everywhere'}>
            <p className="font-medium">{site || 'Everywhere'}</p>
            <ul>{items.map((i) => <Item key={`${i.round}|${i.lab}|${i.netid}|${i.kind}|${i.site}`} i={i} onDone={refetch} />)}</ul>
          </div>
        ))}
        {todo.done?.length > 0 && (
          <details>
            <summary className="cursor-pointer text-muted-foreground">Done in the last 30 days ({todo.done.length})</summary>
            <ul className="mt-1">
              {todo.done.map((i) => (
                <li key={`${i.round}|${i.lab}|${i.netid}|${i.kind}|${i.site}`} className="border-t border-border/50 py-1">
                  {i.what}: {i.done.note} <span className="text-muted-foreground">({i.done.by}, {whenOf(i.done.at)})</span>
                </li>
              ))}
            </ul>
          </details>
        )}
      </div>
    </section>
  )
}
