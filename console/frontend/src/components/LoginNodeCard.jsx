// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// On the login nodes (fix 95, nomad 1.38): what a login node's monitoring
// caught of this person's own work lately, and the better way, without
// blame. My activity shows it in full; Home mentions the last week's.
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Check, Copy, Terminal } from 'lucide-react'
import { InfoTip } from '@/components/common/InfoTip'
import { hasFindings, line, recent, steps } from '@/lib/loginNode'

function CopyButton({ text }) {
  const [copied, setCopied] = useState(false)
  const onCopy = () => {
    try {
      navigator.clipboard.writeText(text)
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    } catch {
      // no clipboard here (an older browser, a page not over https): the text is there to select
    }
  }
  return (
    <button type="button" onClick={onCopy}
            className="inline-flex items-center gap-1 text-[10px] text-muted-foreground transition-colors hover:text-foreground">
      {copied ? <Check className="h-3 w-3 text-emerald-400" /> : <Copy className="h-3 w-3" />}
      {copied ? 'Copied' : 'Copy'}
    </button>
  )
}

const HELP = (
  'The login node is the machine everyone logs in to, to edit files and send jobs to the cluster. '
  + 'NØMAÐ notes when a program of yours keeps it busy for a while, holds a lot of its memory, or moves a lot '
  + 'of data through it, and shows it here, to you, with a better way. Copying data in and out (scp, sftp, '
  + 'rsync) is what a login node is for and is never listed.'
)

function Finding({ f, now }) {
  const [open, setOpen] = useState(false)
  return (
    <li className="space-y-2 py-3 first:pt-0 last:pb-0">
      <div>
        <p className="text-sm font-medium text-foreground">{f.title}</p>
        <p className="text-sm text-muted-foreground">{line(f, now)}</p>
        {f.also?.length > 0 && (
          <p className="text-xs text-muted-foreground">Also running then: {f.also.join(', ')}</p>
        )}
        {f.command && f.command !== f.program && (
          <p className="mt-1 break-all font-mono text-xs text-muted-foreground">{f.command}</p>
        )}
      </div>
      <button type="button" onClick={() => setOpen(!open)} aria-expanded={open}
              className="text-xs font-medium text-brand-400 hover:underline">
        {open ? 'Hide' : 'Why it matters, and what to do instead'}
      </button>
      {open && (
        <div className="space-y-2 text-sm">
          <p className="text-muted-foreground">{f.why}</p>
          {steps(f).map((s, i) => (s.command ? (
            <div key={i} className="rounded-md border border-border bg-muted/30">
              <div className="flex items-center justify-between border-b border-border px-3 py-1">
                <span className="text-[10px] uppercase tracking-wide text-muted-foreground">Command</span>
                <CopyButton text={s.text} />
              </div>
              <pre className="overflow-x-auto whitespace-pre px-3 py-2 font-mono text-xs text-foreground/90">{s.text}</pre>
            </div>
          ) : (
            <p key={i} className="text-muted-foreground">
              {s.text.includes('Submit a job') ? (
                <>
                  {s.text.split('Submit a job')[0]}
                  <Link to="/submit" className="font-medium text-brand-400 hover:underline">Submit a job</Link>
                  {s.text.split('Submit a job').slice(1).join('Submit a job')}
                </>
              ) : s.text}
            </p>
          )))}
        </div>
      )}
    </li>
  )
}

// My activity: every finding of the last days, newest first.
export function LoginNodeCard({ data }) {
  if (!hasFindings(data)) return null
  const now = new Date()
  return (
    <section id="login-node" aria-labelledby="login-node-title"
             className="rounded-lg border border-border bg-card p-4">
      <h2 id="login-node-title" className="mb-3 flex items-center gap-2 text-sm font-medium">
        <Terminal className="h-4 w-4 text-amber-400" aria-hidden="true" />
        On the login nodes
        <span className="font-normal text-muted-foreground">· last {data.days} days</span>
        <InfoTip label="What this is">{HELP}</InfoTip>
      </h2>
      <ul className="divide-y divide-border">
        {data.findings.map((f, i) => <Finding key={`${f.site}:${f.started}:${f.program}:${i}`} f={f} now={now} />)}
      </ul>
      {data.more > 0 && (
        <p className="mt-2 text-xs text-muted-foreground">and {data.more} more in the same days</p>
      )}
    </section>
  )
}

// Home: a line when something was caught in the last week.
export function LoginNodeNotice({ data }) {
  const now = new Date()
  const lately = recent(data, now)
  if (!lately.length) return null
  const f = lately[0]
  return (
    <section className="flex flex-col gap-1 rounded-lg border border-border bg-card p-4 text-sm sm:flex-row sm:items-center sm:gap-4">
      <p className="flex flex-1 items-start gap-2 text-muted-foreground">
        <Terminal className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" aria-hidden="true" />
        <span>
        <span className="font-medium text-foreground">On the login nodes: </span>
        {line(f, now)}
        {lately.length > 1 ? `, and ${lately.length - 1} more this week` : ''}.
        </span>
      </p>
      <Link to="/me#login-node" className="shrink-0 font-medium text-brand-400 hover:underline">
        What to do instead
      </Link>
    </section>
  )
}
