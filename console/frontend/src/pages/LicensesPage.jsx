// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
//
// Admin > Licenses (fix 137, nomad 1.56.0): when each license of the
// center's software ends, as nomad last read it on the machine that has it
// (GET /api/licenses, staff only): to renew first, then those nomad can't
// read, the later ones, those with no end, and those not being renewed.
// Nothing here changes a license or a setting: licenses are listed in each
// machine's nomad.toml (nomad licenses add), reminders are the hub's
// (nomad licenses timer). And (fix 141, nomad 1.59.0) whether licensed
// programs run on the lab machines: a tiny job with each install, on each lab
// machine, twice a day (nomad licenses tries).
import { KeyRound, Loader2, AlertTriangle, Mail, CheckCircle2 } from 'lucide-react'
import { useApi } from '@/hooks/useApi'
import { cn } from '@/lib/utils'
import { KIND_WORDS, badge, daysList, endDay, grouped, whenRead } from '@/lib/licenses'
import { reasonsOf, runsWords, shortName } from '@/lib/tries'

const TONE = {
  bad: 'border-red-500/50 bg-red-500/10 text-red-700 dark:text-red-300',
  warn: 'border-amber-500/50 bg-amber-500/10 text-amber-700 dark:text-amber-300',
  calm: 'border-border bg-muted/30 text-foreground',
}

function Badge({ row }) {
  const b = badge(row)
  return (
    <div className={cn('flex min-w-[6.5rem] flex-col items-center justify-center rounded-md border px-3 py-2 text-center', TONE[b.tone])}>
      <span className="text-2xl font-semibold leading-tight">{b.big}</span>
      {b.small && <span className="text-xs">{b.small}</span>}
    </div>
  )
}

function Row({ r }) {
  const end = endDay(r.ends)
  return (
    <li className="flex flex-wrap items-start gap-4 rounded-lg border border-border bg-card p-4">
      <div className="min-w-0 flex-1 space-y-1">
        <p className="font-medium">
          {r.name}{' '}
          {/* a certificate may be another machine's, read from this one */}
          <span className="font-normal text-muted-foreground">{r.kind === 'cert' ? `read from ${r.site}` : `on ${r.site}`}</span>
        </p>
        {r.about && <p className="text-sm text-muted-foreground">{r.about}</p>}
        <p className="text-sm">
          {r.days == null
            ? (r.never ? 'No end date.' : 'When it ends is not known yet.')
            : r.days < 0 ? `Ended ${end}.` : r.days === 0 ? `Ends today, ${end}.` : `Ends ${end}.`}
          {r.detail && r.kind !== 'date' ? <span className="text-muted-foreground"> As read: {r.detail}.</span> : null}
        </p>
        {r.problem && (
          <p className="flex items-start gap-1.5 text-sm text-amber-700 dark:text-amber-300">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
            <span>
              Can't read it{r.problem_since ? ` since ${whenRead(r.problem_since)}` : ''}: {r.problem}.
              {r.ends ? ' The end above is the last one read.' : ''}
            </span>
          </p>
        )}
        {!r.problem && r.stale && (
          <p className="flex items-start gap-1.5 text-sm text-amber-700 dark:text-amber-300">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
            <span>Not read since {whenRead(r.read_at)}: is nomad collecting on {r.site}?</span>
          </p>
        )}
        <p className="text-xs text-muted-foreground">
          Read {r.read_at ? whenRead(r.read_at) : 'never'} from {KIND_WORDS[r.kind] || r.kind}
          {r.source && r.kind !== 'date' ? <> (<span className="break-all font-mono">{r.source}</span>)</> : null}
          {r.reminded ? ` · reminded ${whenRead(r.reminded)}` : ''}
        </p>
      </div>
      <Badge row={r} />
    </li>
  )
}

function Tries({ tries, unreached }) {
  if (!tries?.length && !unreached?.length) return null
  return (
    <section aria-labelledby="lic-tries" className="space-y-2">
      <h2 id="lic-tries" className="text-lg font-semibold">Whether programs run on the lab machines</h2>
      <p className="text-sm text-muted-foreground">
        A license can be in force and still not cover a machine (a license made machine by machine). So nomad
        tries a tiny job with each install of each program on each lab machine, twice a day. Each lab's people
        see their own machines on their lab's page; the daily license email says each change.
      </p>
      <ul className="space-y-2">
        {(tries || []).map((g) => {
          const reasons = reasonsOf(g)
          return (
            <li key={`${g.site}:${g.install}`} className="rounded-lg border border-border bg-card p-4 text-sm">
              <p className="flex flex-wrap items-baseline gap-x-2">
                {reasons.length
                  ? <AlertTriangle className="h-4 w-4 shrink-0 self-center text-amber-600 dark:text-amber-300" aria-hidden="true" />
                  : <CheckCircle2 className="h-4 w-4 shrink-0 self-center text-emerald-600 dark:text-emerald-400" aria-hidden="true" />}
                <span className="font-medium">{g.label}</span>
                <span>{runsWords(g)}{reasons.length ? '' : ': every machine tried'}</span>
                <span className="text-xs text-muted-foreground">
                  {g.site ? `${g.site} · ` : ''}<span className="break-all font-mono">{g.install}</span>
                </span>
              </p>
              {reasons.length > 0 && (
                <ul className="mt-1.5 space-y-1 pl-6">
                  {reasons.map((r) => (
                    <li key={`${r.verb}:${r.reason}`}>
                      {r.verb[0].toUpperCase() + r.verb.slice(1)} {r.machines.length}:{' '}
                      <span className="font-mono">{r.machines.join(', ')}</span>. Why: {r.reason}
                      {r.since ? <span className="text-muted-foreground"> (since {whenRead(r.since)})</span> : null}.
                    </li>
                  ))}
                </ul>
              )}
              {g.tried_at && <p className="mt-1 text-xs text-muted-foreground">Tried {whenRead(g.tried_at)}</p>}
            </li>
          )
        })}
      </ul>
      {unreached?.length > 0 && (
        <p className="text-sm text-muted-foreground">
          Not reached at the last try (their last results are above):{' '}
          {unreached.map((h) => `${shortName(h.machine)}${h.since ? ` (since ${whenRead(h.since)})` : ''}`).join(', ')}.
        </p>
      )}
    </section>
  )
}

function HowTo() {
  return (
    <div className="space-y-2 rounded-lg border border-border bg-card p-4 text-sm">
      <p className="font-medium">How a license is listed</p>
      <p className="text-muted-foreground">
        On the machine that has it, as the account nomad collects as: <code>nomad licenses find</code> shows
        what it seems to have, each as a <code>nomad licenses add</code> line; <code>--apply</code> writes it into
        that machine's nomad.toml and reads it once. A license that isn't being renewed:{' '}
        <code>nomad licenses renew NAME no --apply</code>. The hub's list follows within the hour.
      </p>
    </div>
  )
}

export function LicensesPage() {
  const { data, loading, error } = useApi('/licenses', { refreshInterval: 300000 })
  const rows = data?.licenses || []
  const groups = grouped(rows)
  const c = data?.counts || {}
  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-1">
        <div className="flex items-center gap-3">
          <KeyRound className="h-6 w-6 text-brand-500" aria-hidden="true" />
          <h1 className="text-2xl font-semibold tracking-tight">Licenses</h1>
        </div>
        <p className="text-sm text-muted-foreground">
          When each license of the center's software ends, as nomad last read it on the machine that has it.
          Nothing here changes a license.
        </p>
      </div>

      {loading && !data && (
        <p className="inline-flex items-center gap-2 text-sm text-muted-foreground">
          <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" /> Reading the licenses
        </p>
      )}
      {error && <p className="text-sm text-destructive">The licenses could not be read ({error}).</p>}
      {data && data.available === false && <p className="text-sm text-muted-foreground">{data.why}</p>}

      {data?.available && (
        <>
          <section aria-label="Reminders" className="flex flex-wrap items-start gap-3 rounded-lg border border-border bg-card p-4 text-sm">
            <Mail className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />
            <div className="min-w-0 flex-1 space-y-1">
              <p>
                {data.to?.length
                  ? <>Reminders go to {data.to.join(', ')} {daysList(data.remind_days)} days before each license ends, each once.</>
                  : <>Nobody is reminded yet: set <code>[licenses] to</code> (or <code>[support] email</code>) in the hub's nomad.toml.</>}
              </p>
              <p className="text-muted-foreground">
                {data.last_mail
                  ? <>Last sent {whenRead(data.last_mail.at)}: “{data.last_mail.subject}”.</>
                  : <>None sent yet. The hub sends them each morning once <code>nomad licenses timer --apply</code> is set up.</>}
              </p>
              {(data.problems || []).map((p) => <p key={p} className="text-amber-700 dark:text-amber-300">{p}</p>)}
            </div>
          </section>

          {rows.length > 0 && (
            <p className="text-sm">
              {rows.length} license{rows.length === 1 ? '' : 's'}: <span className="font-medium">{c.ended || 0} ended</span>,{' '}
              <span className="font-medium">{c.soon || 0} end{c.soon === 1 ? 's' : ''} within {data.soon_days} days</span>,{' '}
              <span className="font-medium">{c.problems || 0} can't be read</span>.
            </p>
          )}

          {groups.map((g) => (
            <section key={g.key} aria-labelledby={`lic-${g.key}`} className="space-y-2">
              <h2 id={`lic-${g.key}`} className="text-lg font-semibold">{g.title}</h2>
              {g.note && <p className="text-sm text-muted-foreground">{g.note.replace('{soon}', data.soon_days)}</p>}
              <ul className="space-y-2">
                {g.rows.map((r) => <Row key={`${r.site}:${r.name}`} r={r} />)}
              </ul>
            </section>
          ))}

          {!rows.length && <p className="text-sm text-muted-foreground">No licenses read yet.</p>}
          <Tries tries={data.tries} unreached={data.tries_unreached} />
          <HowTo />
        </>
      )}
    </div>
  )
}
