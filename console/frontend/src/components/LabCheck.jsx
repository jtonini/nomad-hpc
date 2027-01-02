// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// The lab membership check (fix 89; nomad 1.33.0): each term, a lab's PI
// says who is still in it. On My lab, each member of its group (still in
// my lab, has left with what to do with their data, not in my lab) and each
// person who used its condo without being in its group (in my lab, or a
// guest). The answers go to staff as its to-do; nothing changes by itself.
// GET /api/v1/lab/check?group=, POST /api/v1/lab/check/answer and /submit.
import { useEffect, useState } from 'react'
import { CheckCircle2, ClipboardCheck, Loader2 } from 'lucide-react'
import { forgetAnswers, useApi } from '@/hooks/useApi'
import { cn } from '@/lib/utils'
import { InfoTip } from '@/components/common/InfoTip'
import { plainDay } from '@/lib/myStorage'
import { READ_ONLY, viewingAs } from '@/lib/session'
import { MEMBER_CHOICES, CLAIM_CHOICES, DATA_CHOICES, lastJobOf, quietOnes, saidOf, unanswered, whenOf } from '@/lib/labCheck'
import { HandOver } from '@/components/StorageUse'

const HELP = 'Each term Research Computing asks each lab\'s PI who is still in the lab, so that access to ' +
  'the clusters, the lab\'s condo and its storage stays right. Your answers are kept as you give them and go to ' +
  'Research Computing, who make the changes they call for: nothing changes by itself.'

function Choice({ on, children, onClick, disabled, title, tone }) {
  return (
    <button type="button" onClick={onClick} disabled={disabled} title={title} aria-pressed={on}
            className={cn('rounded-md border px-2 py-0.5 text-[12px] transition-colors disabled:opacity-50',
              on ? (tone === 'warn' ? 'border-amber-500 bg-amber-500/15 text-amber-300'
                : 'border-brand-500 bg-brand-500/15 text-foreground')
                : 'border-border text-muted-foreground hover:text-foreground hover:border-brand-500')}>
      {children}
    </button>
  )
}

// Why the buttons don't answer: viewing as someone, or not the lab's PI.
const NOT_YOURS = "Only the lab's PI, or an administrator, answers."

function Row({ q, may, why, busy, onAnswer, pending, setPending }) {
  // "Has left" waits for what to do with their data before it is kept: until
  // then the card counts the question as unanswered (pending), whatever was
  // kept before.
  const leaving = pending || q.answer === 'left'
  const [note, setNote] = useState(q.note || '')
  useEffect(() => { setNote(q.note || '') }, [q.note])
  // 1.99.0: someone who has left: their data in shared places, saved to the lab's NAS, then set aside
  const [handing, setHanding] = useState(false)
  const choices = q.kind === 'member' ? MEMBER_CHOICES : CLAIM_CHOICES
  const acts = q.answer && q.answer !== 'here' && q.answer !== 'guest'
  const where = q.kind === 'member'
    ? (q.sites?.length ? `in the group on ${q.sites.join(', ')}` : '')
    : `used ${(q.used || []).map((u) => `${u.partitions.join(', ')} on ${u.site}`).join('; ')}`
  const job = lastJobOf(q)               // fix 90: so a PI can tell who someone is by when they last ran
  return (
    <tr className="border-t border-border/50 align-top">
      <td className="w-24 py-1.5 pr-3 font-mono sm:w-28">
        {q.netid}
        {/* where it is, under the NetID on a phone (fix 89) */}
        <div className="font-sans text-[12px] text-muted-foreground sm:hidden">{where}{job && <div>{job}</div>}</div>
      </td>
      <td className="hidden w-56 py-1.5 pr-3 text-muted-foreground sm:table-cell">
        {where}
        {job && <div className={cn('text-[12px]', q.quiet && 'text-amber-300/80')}>{job}</div>}
      </td>
      <td className="py-1.5 space-y-1">
        <div className="flex flex-wrap gap-1">
          {choices.map((c) => (
            <Choice key={c.key} on={c.key === 'left' ? leaving : q.answer === c.key && !leaving}
                    tone={c.tone} disabled={!may || busy}
                    title={!may ? why : c.help}
                    onClick={() => {
                      if (c.key === 'left') { if (q.answer !== 'left') setPending(q.netid, true); return }
                      setPending(q.netid, false)
                      onAnswer(q, c.key, null, note)
                    }}>
              {c.label}
            </Choice>
          ))}
        </div>
        {leaving && (
          <div className="flex flex-wrap items-center gap-1">
            <span className="text-[12px] text-muted-foreground">Their data:</span>
            {DATA_CHOICES.map((d) => (
              <Choice key={d.key} on={q.answer === 'left' && q.data === d.key} disabled={!may || busy}
                      title={!may ? why : d.help} onClick={() => onAnswer(q, 'left', d.key, note)}>
                {d.label}
              </Choice>
            ))}
          </div>
        )}
        {acts && may && (
          <input type="text" value={note} maxLength={300} placeholder="A note for Research Computing (optional)"
                 onChange={(e) => setNote(e.target.value)} disabled={busy}
                 onBlur={() => { if ((note || '') !== (q.note || '')) onAnswer(q, q.answer, q.data, note) }}
                 className="w-full max-w-sm rounded-md border border-border bg-background px-2 py-0.5 text-[12px]" />
        )}
        {pending && <p className="text-[12px] text-amber-300">Not kept yet: say what to do with their data.</p>}
        {q.last_term && !q.answer && (
          <p className="text-[12px] text-muted-foreground">Last term: {saidOf(q.last_term.answer, q.last_term.data)}</p>
        )}
        {q.kind === 'member' && q.answer === 'left' && may && (
          <div>
            <button type="button" aria-expanded={handing} onClick={() => setHanding(!handing)}
                    className="text-[12px] text-brand-400 hover:underline">
              {handing ? 'Close their data' : 'Their data: save it to your NAS, then set it aside…'}
            </button>
            {handing && <div className="mt-1 rounded-md border border-border bg-muted/20 p-2"><HandOver person={q.netid} /></div>}
          </div>
        )}
      </td>
    </tr>
  )
}

export function LabCheckCard({ v, onChanged, onAnswered }) {
  const [qs, setQs] = useState(v.questions)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [sent, setSent] = useState(v.submitted)
  // "Has left" clicked, its data not said yet: not kept, so not answered.
  const [pending, setPendingSet] = useState(() => new Set())
  const setPending = (n, on) => setPendingSet((was) => {
    const next = new Set(was)
    if (on) next.add(n); else next.delete(n)
    return next
  })
  useEffect(() => { setQs(v.questions); setSent(v.submitted); setPendingSet(new Set()) }, [v])
  const viewing = Boolean(viewingAs())
  const may = Boolean(v.may_answer) && !viewing
  const why = viewing ? READ_ONLY : NOT_YOURS
  const members = qs.filter((q) => q.kind === 'member')
  const claims = qs.filter((q) => q.kind === 'claim')
  const left = unanswered(qs) + qs.filter((q) => pending.has(q.netid) && q.answer).length
  // fix 90: those with no job in a year, marked as left at once (with their data).
  const quiet = quietOnes(qs, pending)
  const [bulk, setBulk] = useState(false)

  const post = async (path, body) => {
    const res = await fetch(`/api/v1/lab/check/${path}`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
    const data = await res.json().catch(() => ({}))
    if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `HTTP ${res.status}`)
    return data
  }
  const answer = async (q, ans, data, note) => {
    setBusy(true)
    setError(null)
    try {
      const got = await post('answer', { group: v.lab, netid: q.netid, answer: ans, data, note: note || null })
      const a = got.answer
      setQs((all) => all.map((x) => (x.netid === q.netid
        ? { ...x, answer: a.answer, data: a.data, note: a.note, by: a.by, at: a.at } : x)))
      setPending(q.netid, false)
      forgetAnswers()
      if (onAnswered) onAnswered()
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }
  const markQuiet = async (data) => {
    setBusy(true)
    setError(null)
    try {
      const names = quiet.map((q) => q.netid)
      const got = await post('answers', { group: v.lab, netids: names, answer: 'left', data })
      const by = Object.fromEntries((got.answers || []).map((a) => [a.netid, a]))
      setQs((all) => all.map((x) => (by[x.netid]
        ? { ...x, answer: by[x.netid].answer, data: by[x.netid].data, note: by[x.netid].note,
            by: by[x.netid].by, at: by[x.netid].at } : x)))
      setBulk(false)
      forgetAnswers()
      if (onAnswered) onAnswered()
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }
  const restHere = async () => {
    for (const q of members.filter((x) => !x.answer && !pending.has(x.netid))) {
      // one at a time: each is kept, and stops at the first refusal
      // eslint-disable-next-line no-await-in-loop
      await answer(q, 'here', null, null)
    }
  }
  const submit = async () => {
    setBusy(true)
    setError(null)
    try {
      const got = await post('submit', { group: v.lab })
      setSent({ by: got.submitted.by, at: got.submitted.at })
      forgetAnswers()
      if (onChanged) onChanged()
      if (onAnswered) onAnswered()
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="rounded-md border border-brand-500/40 bg-brand-500/5 px-3 py-2.5 text-xs space-y-2">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <span className="inline-flex items-center gap-1.5 text-sm font-medium">
          <ClipboardCheck className="h-4 w-4 text-brand-400" />
          Who is in {v.name === v.lab ? 'your lab' : v.name} this term
          <InfoTip label="Why we ask">{HELP}</InfoTip>
        </span>
        <span className="text-muted-foreground">
          {sent ? (
            <span className="inline-flex items-center gap-1 text-emerald-400">
              <CheckCircle2 className="h-3.5 w-3.5" /> Sent in {whenOf(sent.at)} by {sent.by}
            </span>
          ) : `${qs.length - left} of ${qs.length} answered · please answer by ${plainDay(v.closes)}`}
        </span>
      </div>
      {v.as === 'admin' && (
        <p className="text-amber-300">You are answering as an administrator, for its PI ({v.leaders.join(', ')}): your answers are kept as yours.</p>
      )}
      {members.length > 0 && (
        <div className="overflow-x-auto">
          <p className="font-medium">In {v.lab} now</p>
          <table className="w-full"><tbody>
            {members.map((q) => <Row key={q.netid} q={q} may={may} why={why} busy={busy} onAnswer={answer}
                                     pending={pending.has(q.netid)} setPending={setPending} />)}
          </tbody></table>
        </div>
      )}
      {claims.length > 0 && (
        <div className="overflow-x-auto">
          <p className="font-medium">
            Used {v.condos.length === 1 ? 'your condo' : 'your condos'} in the last {v.claim_days} days without being in {v.lab}
          </p>
          <table className="w-full"><tbody>
            {claims.map((q) => <Row key={q.netid} q={q} may={may} why={why} busy={busy} onAnswer={answer}
                                    pending={pending.has(q.netid)} setPending={setPending} />)}
          </tbody></table>
        </div>
      )}
      {may && bulk && quiet.length > 0 && (
        <div className="rounded-md border border-amber-500/40 bg-amber-500/5 px-2.5 py-2 space-y-1.5">
          <p>
            {quiet.length === 1 ? 'This one hasn\'t' : `These ${quiet.length} haven't`} sent a job to any cluster
            in the last year, and {quiet.length === 1 ? 'was' : 'were'} in {v.lab} before that:
          </p>
          <p className="font-mono text-[12px] leading-relaxed break-words">{quiet.map((q) => q.netid).join(' ')}</p>
          <p className="text-muted-foreground">
            Someone who works without the clusters (storage only, say) may still be in your lab: you can change
            anyone's answer afterwards.
          </p>
          <div className="flex flex-wrap items-center gap-1">
            <span className="text-[12px]">Mark them as having left; their data:</span>
            {DATA_CHOICES.map((d) => (
              <Choice key={d.key} disabled={busy} title={d.help} onClick={() => markQuiet(d.key)}>{d.label}</Choice>
            ))}
            <button type="button" disabled={busy} onClick={() => setBulk(false)}
                    className="ml-1 text-muted-foreground hover:text-foreground">Cancel</button>
          </div>
        </div>
      )}
      {may && (
        <div className="flex flex-wrap items-center gap-2 pt-1">
          {quiet.length > 0 && !bulk && (
            <button type="button" disabled={busy} onClick={() => setBulk(true)}
                    className="rounded-md border border-amber-500/50 px-2.5 py-1 text-amber-300 hover:bg-amber-500/10 disabled:opacity-50">
              {quiet.length === 1 ? 'The one with' : `The ${quiet.length} with`} no job in a year {quiet.length === 1 ? 'has' : 'have'} left…
            </button>
          )}
          {members.some((q) => !q.answer && !pending.has(q.netid)) && (
            <button type="button" disabled={busy} onClick={restHere}
                    className="rounded-md border border-border px-2.5 py-1 hover:bg-accent disabled:opacity-50">
              The rest are still in my lab
            </button>
          )}
          {!sent && (
            <button type="button" disabled={busy || left > 0} onClick={submit}
                    title={left ? `${left} still to answer` : undefined}
                    className="rounded-md bg-brand-600 px-2.5 py-1 font-medium text-white hover:bg-brand-700 disabled:opacity-50">
              Send it in
            </button>
          )}
          {busy && <Loader2 className="h-3.5 w-3.5 animate-spin text-muted-foreground" />}
          {sent && <span className="text-muted-foreground">You can still change an answer until {v.next_opens}.</span>}
        </div>
      )}
      {error && <p className="text-destructive">{error}</p>}
    </div>
  )
}

// On a lab's card on My lab: the check, when it is on and the lab has someone
// to ask about. Nothing at all otherwise (an older nomad included).
export function LabCheck({ group }) {
  const { data, refetch } = useApi(group ? `/v1/lab/check?group=${encodeURIComponent(group)}` : null)
  const v = data?.labs?.[0]
  if (!v) return null
  return <LabCheckCard v={v} onChanged={refetch} />
}
