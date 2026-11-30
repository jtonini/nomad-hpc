// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
//
// Each lab's term report (fix 126, with nomad 1.48.0): the report its PI gets
// by email on the first day of each term (`nomad usage-report labs`), built
// now from the hub's data: the term under way so far, or the last one. A PI
// opens the labs they lead; staff any lab's, and research computing's summary
// of every lab. The report is the email itself, shown in a frame that runs
// nothing and follows no link.
import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Download, FileText, Loader2 } from 'lucide-react'
import { useApi } from '@/hooks/useApi'
import { InfoTip } from '@/components/common/InfoTip'
import { cn } from '@/lib/utils'

const SUMMARY = 'summary'

async function failure(res) {
  const d = await res.json().catch(() => ({}))
  return new Error(typeof d.detail === 'string' ? d.detail : `Not shown (HTTP ${res.status}).`)
}

export function LabReportPage() {
  const { data, loading, error } = useApi('/lab-reports/labs')
  const [params, setParams] = useSearchParams()
  const labs = data?.labs || []
  const staff = !!data?.staff
  const terms = data?.terms || {}
  const term = params.get('term') === 'last' ? 'last' : 'current'
  const asked = params.get('lab')
  const lab = asked && (asked === SUMMARY ? staff : labs.some((l) => l.group === asked))
    ? asked : (staff ? SUMMARY : labs[0]?.group || '')
  const [page, setPage] = useState(null)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState(null)
  const [saving, setSaving] = useState(false)

  const set = (key, value) => {
    const next = new URLSearchParams(params)
    next.set(key, value)
    setParams(next, { replace: true })
  }
  const query = (format) => {
    const q = new URLSearchParams({ term, format })
    if (lab === SUMMARY) q.set('summary', 'true')
    else q.set('lab', lab)
    return q
  }

  useEffect(() => {
    if (!data?.available || !lab) return undefined
    let alive = true
    setBusy(true)
    setProblem(null)
    fetch(`/api/lab-reports/report?${query('html')}`)
      .then(async (res) => {
        if (!res.ok) throw await failure(res)
        return res.text()
      })
      .then((text) => { if (alive) setPage(text) })
      .catch((e) => { if (alive) { setPage(null); setProblem(e.message) } })
      .finally(() => { if (alive) setBusy(false) })
    return () => { alive = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data?.available, lab, term])

  const savePdf = async () => {
    setSaving(true)
    setProblem(null)
    try {
      const res = await fetch(`/api/lab-reports/report?${query('pdf')}`)
      if (!res.ok) throw await failure(res)
      const blob = await res.blob()
      const name = (res.headers.get('Content-Disposition') || '').match(/filename="([^"]+)"/)?.[1] || 'term-report.pdf'
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = name
      document.body.appendChild(a)
      a.click()
      a.remove()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
    } catch (e) {
      setProblem(e.message)
    }
    setSaving(false)
  }

  const choice = (which) => {
    const t = terms[which]
    if (!t) return which === 'current' ? 'This term' : 'Last term'
    return which === 'current' ? `${t.label} so far` : t.label
  }

  return (
    <div className="space-y-5">
      <div className="flex items-center gap-3">
        <FileText className="h-6 w-6 text-brand-500" />
        <h1 className="text-2xl font-semibold tracking-tight">{staff ? 'Term reports' : 'Term report'}</h1>
      </div>
      <p className="-mt-2 max-w-3xl text-sm text-muted-foreground">
        {staff
          ? "Each lab's report to its PI, as it is emailed on the first day of each term for the term that ended, and research computing's summary of every lab. Built now from the hub's data."
          : "What your lab used of the clusters and storage this term: the report emailed to you on the first day of each term, for the term that ended. Built now, so it shows the term so far too."}
        <InfoTip label="What the report counts">
          Core-hours and GPU-hours are each job's cores (or GPUs) times the hours it ran inside the term.
          CPU used is the share of the cores the jobs held that they kept busy; memory used, the share of the
          memory they asked for that they used at their peak, for the jobs that ended in the term. Members are
          the lab's as its groups list them now.
        </InfoTip>
      </p>

      {loading && <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />}
      {error && <p className="text-sm text-destructive">{String(error.message || error)}</p>}
      {data && !data.available && <p className="text-sm text-muted-foreground">{data.why}</p>}
      {data?.available && !labs.length && !staff && (
        <p className="text-sm text-muted-foreground">A lab's term report is for the PI who leads it.</p>
      )}

      {data?.available && (staff || labs.length > 0) && (
        <div className="flex flex-wrap items-end gap-3">
          <div className="space-y-1">
            <span className="block text-xs text-muted-foreground">Term</span>
            <div className="flex gap-1.5" role="group" aria-label="Which term">
              {['current', 'last'].map((w) => (
                <button key={w} type="button" onClick={() => set('term', w)} aria-pressed={term === w}
                        title={terms[w]?.span}
                        className={cn('rounded-full border px-3 py-1 text-sm transition-colors',
                          term === w ? 'border-brand-500/60 bg-brand-500/10 font-medium text-foreground'
                            : 'border-border text-muted-foreground hover:bg-accent hover:text-foreground')}>
                  {choice(w)}
                </button>
              ))}
            </div>
          </div>
          {(staff || labs.length > 1) && (
            <label className="space-y-1">
              <span className="block text-xs text-muted-foreground">{staff ? 'Report' : 'Lab'}</span>
              <select value={lab} onChange={(e) => set('lab', e.target.value)}
                      className="max-w-full rounded-md border border-border bg-background px-2 py-1.5 text-sm">
                {staff && <option value={SUMMARY}>Summary of every lab</option>}
                {labs.map((l) => (
                  <option key={l.group} value={l.group}>
                    {l.name}{l.leaders?.length ? ` (PI: ${l.leaders.join(', ')})` : ''}
                    {l.condo && !data.condo_owners ? ', gets the monthly condo report instead' : ''}
                  </option>
                ))}
              </select>
            </label>
          )}
          <button type="button" onClick={savePdf} disabled={saving || busy || !lab}
                  className="inline-flex items-center gap-1.5 rounded-md border border-border px-3 py-1.5 text-sm hover:bg-accent disabled:opacity-50">
            {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Download className="h-4 w-4" />} PDF
          </button>
          {busy && <span className="inline-flex items-center gap-1.5 text-sm text-muted-foreground">
            <Loader2 className="h-4 w-4 animate-spin" /> Building the report (a few seconds)
          </span>}
        </div>
      )}

      {problem && <p className="text-sm text-destructive">{problem}</p>}
      {/* sandbox="": the report can't run anything or follow its links here. */}
      {page && !problem && (
        <iframe title="Term report" sandbox="" srcDoc={page}
                className={cn('block h-[1400px] w-full max-w-4xl rounded-lg border border-border bg-white',
                  busy && 'opacity-60')} />
      )}
    </div>
  )
}
