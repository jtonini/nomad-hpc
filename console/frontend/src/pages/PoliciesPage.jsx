// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
//
// Help > Policies (fix 129, with nomad 1.48.3): research computing's policy
// documents, as [[console.policies]] in nomad.toml lists them, for everyone
// signed in: each to read here (under its card, the one open kept in the
// address) or to save, or a link to where it lives. Staff also see where each
// file is, why one doesn't show, and how to add one. HTML is shown in a frame
// that runs nothing and follows no link.
import { useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Download, ExternalLink, Loader2, ScrollText } from 'lucide-react'
import { useApi } from '@/hooks/useApi'
import { holdInPlace, useWide } from '@/hooks/useWide'
import { kindWords, updatedWords, viewerOf } from '@/lib/policies'
import { cn } from '@/lib/utils'

async function failure(res) {
  const d = await res.json().catch(() => ({}))
  return new Error(typeof d.detail === 'string' ? d.detail : `Not shown (HTTP ${res.status}).`)
}

function Reader({ policy }) {
  const how = viewerOf(policy.kind)
  const wide = useWide()
  const [shown, setShown] = useState(null)          // { url } for a PDF, { text } otherwise
  const [problem, setProblem] = useState(null)
  useEffect(() => {
    let alive = true
    let url = null
    setShown(null)
    setProblem(null)
    fetch(`/api/policies/${encodeURIComponent(policy.id)}`)
      .then(async (res) => {
        if (!res.ok) throw await failure(res)
        if (how === 'pdf') {
          const blob = new Blob([await res.arrayBuffer()], { type: 'application/pdf' })
          url = URL.createObjectURL(blob)
          return { url }
        }
        return { text: await res.text() }
      })
      .then((got) => { if (alive) setShown(got) })
      .catch((e) => { if (alive) setProblem(e.message) })
    return () => { alive = false; if (url) URL.revokeObjectURL(url) }
  }, [policy.id, how])

  if (problem) return <p className="text-sm text-destructive">{problem}</p>
  if (!shown) {
    return <p className="inline-flex items-center gap-2 text-sm text-muted-foreground">
      <Loader2 className="h-4 w-4 animate-spin" /> Opening {policy.title}
    </p>
  }
  if (how === 'pdf' && !wide) {
    // A phone's browser shows a PDF on its own page, not inside another.
    return (
      <a href={shown.url} target="_blank" rel="noopener"
         className="inline-flex items-center gap-1.5 rounded-md border border-border px-3 py-1.5 text-sm hover:bg-accent">
        <ExternalLink className="h-4 w-4" /> Open the PDF
      </a>
    )
  }
  if (how === 'pdf') {
    return <iframe title={policy.title} src={shown.url} className="block h-[80vh] min-h-[480px] w-full rounded-md border border-border bg-white" />
  }
  if (how === 'html') {
    // sandbox="": the document can't run anything or follow its links here.
    return <iframe title={policy.title} sandbox="" srcDoc={shown.text}
                   className="block h-[80vh] min-h-[480px] w-full rounded-md border border-border bg-white" />
  }
  return (
    <pre className="max-h-[80vh] overflow-auto whitespace-pre-wrap break-words rounded-md border border-border bg-muted/30 p-4 font-sans text-sm leading-relaxed">
      {shown.text}
    </pre>
  )
}

export function PoliciesPage() {
  const { data, loading, error } = useApi('/policies')
  const [params, setParams] = useSearchParams()
  const open = params.get('open')
  const [saving, setSaving] = useState(null)
  const [problem, setProblem] = useState(null)
  const hold = useRef(null)
  const policies = data?.policies || []
  const staff = !!data?.staff

  // The card stays where it was clicked while its document opens below it.
  useEffect(() => {
    const h = hold.current
    if (h) { holdInPlace(h.el, h.top); hold.current = null }
  }, [open])

  const toggle = (id, e) => {
    hold.current = { el: e.currentTarget.closest('article'), top: e.currentTarget.closest('article').getBoundingClientRect().top }
    const next = new URLSearchParams(params)
    if (open === id) next.delete('open')
    else next.set('open', id)
    setParams(next, { replace: !!open })
  }

  const save = async (p) => {
    setSaving(p.id)
    setProblem(null)
    try {
      const res = await fetch(`/api/policies/${encodeURIComponent(p.id)}?download=true`)
      if (!res.ok) throw await failure(res)
      const blob = await res.blob()
      const name = (res.headers.get('Content-Disposition') || '').match(/filename="([^"]+)"/)?.[1] || p.id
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
    setSaving(null)
  }

  return (
    <div className="space-y-5">
      <div className="flex items-center gap-3">
        <ScrollText className="h-6 w-6 text-brand-500" />
        <h1 className="text-2xl font-semibold tracking-tight">Policies</h1>
      </div>
      <p className="-mt-2 max-w-3xl text-sm text-muted-foreground">
        Research computing’s policies: who may use the clusters and storage, and how. Read one here or save it.
      </p>

      {loading && <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />}
      {error && <p className="text-sm text-destructive">{String(error.message || error)}</p>}
      {data && !data.available && <p className="text-sm text-muted-foreground">{data.why}</p>}
      {data?.available && !policies.length && (
        <p className="text-sm text-muted-foreground">
          {staff ? 'No policy is listed yet.' : 'Research computing hasn’t put its policies here yet.'}
        </p>
      )}
      {staff && data?.available && (
        <div className="max-w-3xl rounded-md border border-border bg-muted/30 p-3 text-xs text-muted-foreground">
          <p>
            For staff: the list is <code>[[console.policies]]</code> in nomad.toml, read each time. On the
            Console’s machine, <code>nomad console policy "Usage policy" --file
            /etc/nomad/policies/usage.pdf --apply</code> adds one (a PDF, HTML, Markdown or text file the
            Console’s account can read, or <code>--url</code> for a link); <code>nomad console policies</code>{' '}
            checks them.
          </p>
          {(data.problems || []).length > 0 && (
            <ul className="mt-2 list-disc space-y-0.5 pl-5 text-amber-600 dark:text-amber-400">
              {data.problems.map((x) => <li key={x}>{x}</li>)}
            </ul>
          )}
        </div>
      )}
      {problem && <p className="text-sm text-destructive">{problem}</p>}

      <div className="max-w-5xl space-y-3">
        {policies.map((p) => {
          const isOpen = open === p.id
          const when = updatedWords(p)
          return (
            <article key={p.id} className={cn('scroll-mt-2 rounded-lg border bg-card p-4',
              isOpen ? 'border-brand-500/50' : 'border-border')}>
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0 space-y-0.5">
                  <h2 className="text-base font-medium">{p.title}</h2>
                  {p.about && <p className="text-sm text-muted-foreground">{p.about}</p>}
                  <p className="text-xs text-muted-foreground">
                    {[kindWords(p.kind), when].filter(Boolean).join(' · ')}
                  </p>
                  {staff && p.file && <p className="break-all font-mono text-[11px] text-muted-foreground">{p.file}</p>}
                  {staff && p.problem && (
                    <p className="text-xs text-amber-600 dark:text-amber-400">Not shown to others: {p.problem}</p>
                  )}
                </div>
                <div className="flex shrink-0 gap-2">
                  {p.kind === 'link' ? (
                    <a href={p.url} target="_blank" rel="noopener noreferrer"
                       className="inline-flex items-center gap-1.5 rounded-md border border-border px-3 py-1.5 text-sm hover:bg-accent">
                      <ExternalLink className="h-4 w-4" /> Open
                    </a>
                  ) : !p.problem && (
                    <>
                      <button type="button" onClick={(e) => toggle(p.id, e)} aria-expanded={isOpen}
                              className={cn('rounded-md border px-3 py-1.5 text-sm',
                                isOpen ? 'border-brand-500/60 bg-brand-500/10 font-medium' : 'border-border hover:bg-accent')}>
                        {isOpen ? 'Close' : 'Read'}
                      </button>
                      <button type="button" onClick={() => save(p)} disabled={saving === p.id}
                              className="inline-flex items-center gap-1.5 rounded-md border border-border px-3 py-1.5 text-sm hover:bg-accent disabled:opacity-50">
                        {saving === p.id ? <Loader2 className="h-4 w-4 animate-spin" /> : <Download className="h-4 w-4" />}
                        Save
                      </button>
                    </>
                  )}
                </div>
              </div>
              {isOpen && p.kind !== 'link' && !p.problem && <div className="mt-4"><Reader policy={p} /></div>}
            </article>
          )
        })}
      </div>
    </div>
  )
}
