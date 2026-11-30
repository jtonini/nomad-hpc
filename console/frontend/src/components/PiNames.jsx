// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// Staff's Labs (fix 147): each lab's PIs and how the emails greet them -- the
// lab check's and the account request letters' ("Dear Dr. Ames,"). An
// administrator adds, changes or takes out a name here, as `nomad lab check
// name` does: nomad.toml [console.labs.check.names], with a copy of the file
// from before. GET /api/v1/lab/check/names, POST /api/v1/lab/check/name.
import { Fragment, useState } from 'react'
import { Contact } from 'lucide-react'
import { forgetAnswers, useApi } from '@/hooks/useApi'
import { InfoTip } from '@/components/common/InfoTip'
import { READ_ONLY, viewingAs } from '@/lib/session'
import { fromWords, savedWords, sortPis, summaryWords } from '@/lib/piNames'

const HELP = 'The lab check\'s emails and the account request letters greet each PI by name ("Dear Dr. Ames,"): ' +
  'the name written here (nomad.toml [console.labs.check.names]), else the full name on their account, else ' +
  '"Dear colleague,". An administrator changes a name here; a copy of nomad.toml from before each change is kept ' +
  'beside it.'

function Change({ p, onSaved, onCancel }) {
  const [text, setText] = useState(p.written || p.name || '')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const send = async (body) => {
    setBusy(true)
    setError(null)
    try {
      const res = await fetch('/api/v1/lab/check/name', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ netid: p.netid, ...body }) })
      const data = await res.json().catch(() => ({}))
      if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `HTTP ${res.status}`)
      forgetAnswers()
      await onSaved(p.netid, data)
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }
  const id = `pi-name-${p.netid}`
  return (
    <div className="space-y-1 py-1.5">
      <div className="flex flex-wrap items-center gap-2">
        <label htmlFor={id} className="text-muted-foreground">{p.netid}'s name</label>
        <input id={id} type="text" value={text} maxLength={120} autoFocus disabled={busy}
               onChange={(e) => setText(e.target.value)}
               onKeyDown={(e) => { if (e.key === 'Enter' && text.trim()) send({ name: text }) }}
               placeholder="First Last, e.g. Robin Ames"
               className="w-full max-w-xs rounded-md border border-border bg-background px-2 py-0.5" />
        <button type="button" disabled={busy || !text.trim()} onClick={() => send({ name: text })}
                className="rounded-md bg-brand-600 px-2.5 py-0.5 font-medium text-white hover:bg-brand-700 disabled:opacity-50">
          Save
        </button>
        {p.written && (
          <button type="button" disabled={busy} onClick={() => send({ remove: true })}
                  className="rounded-md border border-border px-2.5 py-0.5 hover:bg-muted disabled:opacity-50">
            Take the name out
          </button>
        )}
        <button type="button" disabled={busy} onClick={onCancel} className="text-muted-foreground hover:text-foreground">
          Cancel
        </button>
      </div>
      <p className="text-muted-foreground">
        For a last name of more than one word, a bar between: Maria | de la Cruz.
      </p>
      {error && <p className="text-destructive">{error}</p>}
    </div>
  )
}

export function PiNames() {
  const { data, error, refetch } = useApi('/v1/lab/check/names')
  const [editing, setEditing] = useState(null)
  const [saved, setSaved] = useState(null)
  if (error || !data) return null                 // an older nomad, or not staff: nothing to show
  const pis = sortPis(data.pis)
  if (!pis.length) return null
  const missing = pis.filter((p) => !p.name).length
  const viewing = Boolean(viewingAs())
  const onSaved = async (netid, res) => {
    setEditing(null)
    setSaved(savedWords(netid, res))
    await refetch()
  }
  return (
    <section className="rounded-lg border border-border bg-card p-4 sm:p-5 space-y-3 text-xs">
      <div className="flex flex-wrap items-center gap-2">
        <Contact className="h-5 w-5 text-brand-500" />
        <h2 className="text-lg font-semibold">PIs' names in emails</h2>
        <InfoTip label="What this is">{HELP}</InfoTip>
      </div>
      <p className="text-sm text-muted-foreground">{summaryWords(pis, data.unnamed)}</p>
      {(data.problems || []).map((x) => <p key={x} className="text-amber-300">{x}</p>)}
      {saved && <p className="text-emerald-400" role="status">{saved}</p>}
      {data.why_not && <p className="text-muted-foreground">{data.why_not}</p>}
      <details open={missing > 0}>
        <summary className="cursor-pointer text-muted-foreground">Every PI ({pis.length})</summary>
        <div className="mt-2 overflow-x-auto">
          <table className="w-full">
            <thead className="text-muted-foreground"><tr>
              <th className="pb-1 pr-3 text-left font-normal">PI</th>
              <th className="pb-1 pr-3 text-left font-normal">Lab</th>
              <th className="pb-1 pr-3 text-left font-normal">Name</th>
              <th className="pb-1 pr-3 text-left font-normal">The emails say</th>
              <th className="pb-1 text-left font-normal"><span className="sr-only">Change</span></th>
            </tr></thead>
            <tbody>
              {pis.map((p) => (
                <Fragment key={p.netid}>
                  <tr className="border-t border-border/50">
                    <td className="py-1 pr-3 font-mono">{p.netid}</td>
                    <td className="py-1 pr-3">{p.labs.map((l) => l.name).join(', ')}</td>
                    <td className="py-1 pr-3">
                      {p.name || <span className="text-muted-foreground">none</span>}
                      {fromWords(p) && <span className="ml-1 text-muted-foreground">({fromWords(p)})</span>}
                    </td>
                    <td className="py-1 pr-3">{p.greeting}</td>
                    <td className="py-1">
                      {data.may_change && editing !== p.netid && (
                        <button type="button" disabled={viewing} title={viewing ? READ_ONLY : undefined}
                                onClick={() => { setSaved(null); setEditing(p.netid) }}
                                className="text-brand-400 hover:underline disabled:opacity-50">
                          {p.name ? 'Change' : 'Add a name'}
                        </button>
                      )}
                    </td>
                  </tr>
                  {editing === p.netid && (
                    <tr><td colSpan={5}><Change p={p} onSaved={onSaved} onCancel={() => setEditing(null)} /></td></tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </section>
  )
}
