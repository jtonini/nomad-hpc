// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
//
// Settings → Advice shown (admins). How many people opened their own pages
// and were shown advice, week by week (app/models/advice.py). Counts only:
// the record names people, the page never does. It is what will tell, a
// year on, whether the advice changed what people's next jobs asked for.
import { Loader2 } from 'lucide-react'
import { useApi } from '@/hooks/useApi'

const PAGES = [['my_activity', "How I'm doing"], ['recommendations', 'What would help'],
               ['explain', 'A job of theirs']]
const DIMS = { cpu: 'CPU', memory: 'Memory', time: 'Time limit', io: 'I/O', gpu: 'GPU' }
const dimName = (d) => DIMS[d] || (d.startsWith('verdict:') ? 'Where to run' : d)

export function AdviceShownPage() {
  const { data, loading, error } = useApi('/edu/advice-shown?days=365')
  if (loading) {
    return <div className="flex items-center justify-center h-40 text-muted-foreground"><Loader2 className="h-4 w-4 animate-spin" /></div>
  }
  if (error || !data) {
    return <p className="text-sm text-destructive">Could not load the record{error ? ` (${error})` : ''}.</p>
  }
  const weeks = [...(data.weeks || [])].reverse()
  const dims = [...new Set(weeks.flatMap((w) => Object.keys(w.advice || {})))].sort()
  return (
    <div className="rounded-lg border border-border bg-card p-6 space-y-3">
      <h3 className="text-sm font-medium">Advice shown</h3>
      <p className="text-sm text-muted-foreground">
        When someone opens their own How I'm doing or What would help, or one of their own jobs
        under My jobs, the Console notes, once a day, which advice it showed them. Set against what
        their next jobs asked for, that says whether the advice helps (nomad impact). The
        record stays in the Console's own database on this host; this page shows counts only.
        {data.recorded_since ? ` Recorded since ${data.recorded_since}.` : ' Nothing recorded yet.'}
      </p>
      <p className="text-sm">
        <span className="font-semibold">{(data.people_shown_advice || 0).toLocaleString()}</span>
        <span className="text-muted-foreground"> people shown advice in the last {data.days} days</span>
      </p>
      {weeks.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead>
              <tr className="text-left text-muted-foreground border-b border-border">
                <th className="py-1.5 pr-3 font-medium">Week of</th>
                {PAGES.map(([id, label]) => <th key={id} className="py-1.5 pr-3 font-medium text-right">{label}</th>)}
                {dims.map((d) => <th key={d} className="py-1.5 pr-3 font-medium text-right">{dimName(d)}</th>)}
              </tr>
            </thead>
            <tbody>
              {weeks.map((w) => (
                <tr key={w.week} className="border-b border-border/50 tabular-nums">
                  <td className="py-1.5 pr-3">{w.week}</td>
                  {PAGES.map(([id]) => <td key={id} className="py-1.5 pr-3 text-right">{w.viewed?.[id] ?? '—'}</td>)}
                  {dims.map((d) => <td key={d} className="py-1.5 pr-3 text-right">{w.advice?.[d]?.people ?? '—'}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
          <p className="mt-2 text-[11px] text-muted-foreground">
            Pages: people who opened them that week. Dimensions: people shown advice on it.
          </p>
        </div>
      )}
    </div>
  )
}
