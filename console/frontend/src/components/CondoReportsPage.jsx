// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
//
// Settings → Condo reports (admins, fix 47). The monthly reports to condo
// owners are set in report.toml; this page shows what it says, the condos the
// nodes show with the owners nomad guesses, and changes the file the way
// `nomad usage-report condos set` does: a change is shown first, then
// written, with a copy of the old file kept. It also previews a report as its
// owner gets it and sends a month to review_to (never to owners from here).
import { useEffect, useId, useMemo, useRef, useState } from 'react'
import { useWords } from '@/hooks/useWords'
import { AlertTriangle, Check, Eye, Info, Loader2, Plus, Send, Undo2 } from 'lucide-react'
import { forgetAnswers, useApi } from '@/hooks/useApi'
import { InfoTip } from '@/components/common/InfoTip'
import { cn } from '@/lib/utils'
import { completeFrom } from '@/lib/complete'
import { TabChoices, useTabComplete } from '@/components/TabComplete'

const LISTS = new Set(['review_to', 'summary_to', 'formats'])
// What this page itself does about an item of nomad's list (nomad says the
// command; here the field or button below does it).
const HERE = {
  unconfirmed: 'Tick Confirmed below once the owner is right.',
  no_owner: 'Fill in Owners below.',
  new: 'Add them with the button below.',
  not_configured: 'Add them with the button below.',
  no_address: 'Set Mail domain below.',
  no_sender: 'Set Sent from below.',
  reviewing: '',          // nomad's words already say what to clear
}
const LABS = [
  ['mail_domain', 'Mail domain', "An owner's address is NETID@ this domain, unless the condo sets email."],
  ['review_to', 'Review to', 'While set, every report goes only here, marked with whom it would go to. Clear it to send reports to owners. Commas between addresses.'],
  ['summary_to', 'Summary to', 'Who gets the summary of every condo (default: Review to).', 'the Review to addresses'],
  ['send_from', 'Sent from', 'The sender, e.g. Research Computing <rc@example.edu> (default: [mail] from in nomad.toml).', '[mail] from in nomad.toml'],
  ['contact', 'Contact line', 'The line at the foot of each report.'],
  ['institution', 'Institution', "The name at the top, when nomad.toml has no [console.branding]."],
]
const POLICY = [
  ['owner_start_minutes', 'Start guarantee (minutes)', "An owner's job starts on its own nodes within this."],
  ['guest_max_days', 'Guest time limit (days)', 'The longest a guest job may run on a condo.'],
  ['guest_grace_minutes', 'Grace (minutes)', 'Allowed beyond the guest limit before a job counts as over it.'],
  ['use_below', 'Use below (share)', 'Below this share of what jobs ask for, the report suggests asking for less (0.25: a quarter).'],
]

function lastMonth() {
  const d = new Date()
  d.setDate(1)
  d.setMonth(d.getMonth() - 1)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`
}

const shown = (v) => (Array.isArray(v) ? v.join(', ') : v == null ? '' : String(v))

async function post(url, body) {
  const res = await fetch(`/api${url}`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `Refused (HTTP ${res.status}).`)
  return data
}

// The tip sits beside the label, not in it: a button inside a <label> would
// take the label's clicks and its name from the input.
// A condo's owners, "a, b" (1.81.1): Tab finishes the last name from the
// lab groups nomad saw run in the condos, and the owners named already.
function OwnersInput({ value, onChange, changed, options, placeholder, label }) {
  const box = useRef(null)
  const tab = useTabComplete((t) => completeFrom(options, t, { many: true }), onChange)
  return (
    <div className="space-y-1">
      <input ref={box} value={value} onChange={(ev) => { onChange(ev.target.value); tab.clear() }} onKeyDown={tab.onKeyDown}
             placeholder={placeholder} aria-label={label} autoComplete="off" spellCheck={false}
             className={cn('w-40 rounded-md border bg-background px-2 py-1 font-mono text-sm', changed ? 'border-brand-500' : 'border-border')} />
      <TabChoices tab={tab} input={box} className="max-w-[16rem]" />
    </div>
  )
}

function Field({ label, help, value, onChange, changed, type = 'text', placeholder }) {
  const id = useId()
  return (
    <div className="space-y-1">
      <span className="flex items-center gap-1 text-xs text-muted-foreground">
        <label htmlFor={id}>{label}</label>{help && <InfoTip label={`What "${label}" means`}>{help}</InfoTip>}
      </span>
      <input id={id} type={type} value={value} placeholder={placeholder} onChange={(e) => onChange(e.target.value)}
             className={cn('w-full rounded-md border bg-background px-2 py-1.5 text-sm',
               changed ? 'border-brand-500 ring-1 ring-brand-500/40' : 'border-border')} />
    </div>
  )
}

function Card({ title, help, children, right }) {
  return (
    <div className="rounded-lg border border-border bg-card p-4 sm:p-6 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="flex items-center gap-1 text-sm font-medium">
          {title}{help && <InfoTip label={`About ${title}`}>{help}</InfoTip>}
        </h3>
        {right}
      </div>
      {children}
    </div>
  )
}

// onChanged: report.toml was written (Settings refreshes the count it shows).
export function CondoReportsPage({ onChanged } = {}) {
  const w = useWords()
  const { data: s, loading, error, refetch } = useApi('/condos/settings')
  const { data: found, loading: finding, error: findError, refetch: refind } = useApi('/condos/found')
  const { data: left, refetch: releft } = useApi('/condos/status')
  const [labs, setLabs] = useState({})
  const [policy, setPolicy] = useState({})
  const [owners, setOwners] = useState({})          // "cluster/condo" -> "a, b"
  const [confirmed, setConfirmed] = useState({})    // "cluster/condo" -> bool
  const [plan, setPlan] = useState(null)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState(null)
  const [problem, setProblem] = useState(null)
  const [draft, setDraft] = useState(null)          // what "Add them" would add, shown first

  const original = useMemo(() => {
    const o = { owners: {}, confirmed: {} }
    for (const cl of s?.clusters || []) {
      for (const c of cl.condos) {
        o.owners[`${cl.name}/${c.name}`] = c.owners.join(', ')
        o.confirmed[`${cl.name}/${c.name}`] = c.confirmed
      }
    }
    return o
  }, [s])

  const changes = useMemo(() => {
    const body = { labs: {}, policy: {}, confirm: [], unconfirm: [], owners: {} }
    for (const [k, v] of Object.entries(labs)) {
      if (typeof v === 'boolean') {
        if (Boolean(s?.delivery?.[k]) !== v) body.labs[k] = v
        continue
      }
      if (shown(s?.delivery?.[k]) === v) continue
      body.labs[k] = LISTS.has(k) ? v.split(',').map((x) => x.trim()).filter(Boolean) : v
    }
    for (const [k, v] of Object.entries(policy)) {
      if (String(s?.policy?.[k] ?? '') === v) continue
      const n = Number(v)
      body.policy[k] = v.trim() !== '' && !Number.isNaN(n) ? n : v
    }
    for (const [k, v] of Object.entries(owners)) {
      if ((original.owners[k] || '') === v) continue
      body.owners[k] = v.split(/[,\s]+/).map((x) => x.trim()).filter(Boolean)
    }
    for (const [k, v] of Object.entries(confirmed)) {
      if (original.confirmed[k] === v) continue
      ;(v ? body.confirm : body.unconfirm).push(k)
    }
    return body
  }, [labs, policy, owners, confirmed, s, original])
  // What is written is only ever what was shown: a plan stands for the
  // changes it was asked for, and goes when they change (the fields are
  // also locked while the Console works). The file itself is checked on the
  // server: if it changed since the review, nothing is written.
  const asked = JSON.stringify(changes)
  const current = useRef(asked)
  current.current = asked
  useEffect(() => { setPlan((p) => (p && p.asked !== asked ? null : p)) }, [asked])
  const count = Object.keys(changes.labs).length + Object.keys(changes.policy).length +
    Object.keys(changes.owners).length + changes.confirm.length + changes.unconfirm.length

  const discard = () => {
    setLabs({}); setPolicy({}); setOwners({}); setConfirmed({}); setPlan(null); setProblem(null)
  }
  const review = async () => {
    setBusy(true); setProblem(null); setMessage(null)
    const body = changes
    const mine = JSON.stringify(body)
    try {
      const out = await post('/condos/plan', body)
      if (current.current === mine) setPlan({ ...out, body, asked: mine })
    } catch (e) { setProblem(e.message); setPlan(null) }
    setBusy(false)
  }
  const write = async () => {
    setBusy(true); setProblem(null)
    try {
      const out = await post('/condos/apply', { ...plan.body, base: plan.base })
      setMessage(out.changed ? `Written. The old file is kept as ${out.backup}.` : 'Nothing to change.')
      discard()
      forgetAnswers()
      refetch(); refind(); releft(); onChanged?.()
    } catch (e) {
      setProblem(e.message)
      setPlan(null)                 // reviewed again before anything is written
      refetch()
    }
    setBusy(false)
  }

  if (loading && !s) return <div className="flex items-center text-sm text-muted-foreground"><Loader2 className="h-4 w-4 animate-spin mr-2" /> Loading...</div>
  if (error) {
    return (
      <div className="rounded-lg border border-border bg-card p-6 text-sm text-destructive">
        {String(error).includes('409')
          ? "The condo reports' settings need nomad 1.15.3 or later where the Console runs."
          : `The settings could not be read (${error}).`}
      </div>
    )
  }
  if (!s) return null
  const d = s.delivery
  const foundBy = {}
  for (const cl of found?.clusters || []) foundBy[cl.name] = cl
  const notListed = (found?.clusters || []).flatMap((cl) => cl.condos.filter((c) => !c.listed).map((c) => ({ ...c, cluster: cl.name })))

  return (
    // Capped: on a wide screen the fields would stretch past easy reading.
    <div className="space-y-4 max-w-5xl">
      <Card title="Condo reports"
            help="Each condo's owner gets a monthly report on their nodes and their lab, and you get a summary of every condo. They are built from the hub's data with `nomad usage-report condos`, on a timer on the 1st. This page changes report.toml the way `nomad usage-report condos set` does.">
        <p className="text-sm text-muted-foreground">
          Settings in <span className="font-mono break-all">{s.path}</span>
          {s.exists ? '' : ' (not there yet)'}.
          {d.reviewing
            ? ` While Review to is set (${d.review_to.join(', ')}), every report goes there, marked with whom it would go to.`
            : ' Review to is empty: reports go to their owners.'}
        </p>
        {!s.writable && (
          <p className="flex items-start gap-2 rounded-md border border-amber-500/40 bg-amber-500/10 p-2 text-sm">
            <AlertTriangle className="h-4 w-4 mt-0.5 text-amber-500 shrink-0" /> {s.why_not}
          </p>
        )}
        {s.problem && <p className="text-sm text-destructive">report.toml doesn't read: {s.problem}</p>}
        {message && <p className="text-sm text-emerald-600 dark:text-emerald-400">{message}</p>}
      </Card>

      {left?.error && (
        <p className="rounded-md border border-amber-500/40 bg-amber-500/10 p-2 text-sm">{left.error}</p>
      )}
      {left?.available && left.items.length > 0 && (
        <Card title={left.todo ? `To set up (${left.todo})` : 'Worth knowing'}
              help="nomad's list of what is left before the reports go out as meant (`nomad usage-report condos status` prints the same). Notes are not to do.">
          <ul className="space-y-2 text-sm">
            {left.items.map((it, i) => (
              <li key={`${it.kind}-${it.cluster || ''}-${i}`} className="flex items-start gap-2">
                {it.level === 'todo'
                  ? <AlertTriangle className="h-4 w-4 mt-0.5 shrink-0 text-amber-500" aria-label="to do" />
                  : <Info className="h-4 w-4 mt-0.5 shrink-0 text-muted-foreground" aria-label="note" />}
                <span>
                  <span className={it.level === 'todo' ? '' : 'text-muted-foreground'}>{it.text}</span>
                  {it.kind in HERE
                    ? HERE[it.kind] && <span className="block text-xs text-muted-foreground">{HERE[it.kind]}</span>
                    : it.how && <span className="block font-mono text-xs text-muted-foreground break-all">{it.how}</span>}
                </span>
              </li>
            ))}
          </ul>
        </Card>
      )}

      <fieldset disabled={busy} className="contents space-y-4">
      <Card title="Delivery">
        <div className="grid gap-3 sm:grid-cols-2">
          {LABS.map(([k, label, help, placeholder]) => (
            <Field key={k} label={label} help={help} placeholder={placeholder} value={labs[k] ?? shown(d[k])}
                   changed={k in labs && labs[k] !== shown(d[k])}
                   onChange={(v) => setLabs({ ...labs, [k]: v })} />
          ))}
        </div>
        <div className="flex flex-wrap gap-4 text-sm">
          {[['name_members', "Name the lab's members in an owner's report"],
            ['branding', 'Head reports with the logo and names of [console.branding]']].map(([k, label]) => (
            <label key={k} className="inline-flex items-center gap-2">
              <input type="checkbox" checked={labs[k] !== undefined ? labs[k] : Boolean(d[k])}
                     onChange={(e) => setLabs({ ...labs, [k]: e.target.checked })} />
              {label}
            </label>
          ))}
        </div>
      </Card>

      <Card title="What the reports check against">
        <div className="grid gap-3 sm:grid-cols-4">
          {POLICY.map(([k, label, help]) => (
            <Field key={k} label={label} help={help} type="number" value={policy[k] ?? String(s.policy[k] ?? '')}
                   changed={k in policy && policy[k] !== String(s.policy[k] ?? '')}
                   onChange={(v) => setPolicy({ ...policy, [k]: v })} />
          ))}
        </div>
        <p className="text-xs text-muted-foreground">
          Quotas (set in report.toml): lab scratch {s.policy.lab_scratch_quota_tb.soft} TB, up to{' '}
          {s.policy.lab_scratch_quota_tb.hard} TB; home {s.policy.home_quota_gb.soft} GB, up to{' '}
          {s.policy.home_quota_gb.hard} GB ({s.policy.scratch_path}).
        </p>
      </Card>

      {s.clusters.map((cl) => {
        const f = foundBy[cl.name]
        const ownerNames = [
          ...Object.values(foundBy).flatMap((x) => (x?.condos || []).flatMap((c) => c.guess || [])),
          ...[...Object.values(original.owners || {}), ...Object.values(owners)].flatMap((v) => String(v || '').split(/[\s,]+/)),
        ]
        const evidence = {}
        for (const c of f?.condos || []) evidence[c.partition] = c
        return (
          <Card key={cl.name} title={`${cl.label || cl.name}: condos`}
                help="Owners and confirmations. A report goes to its owners only once confirmed (and, while Review to is set, only to Review to). The evidence is nomad's: the partition's name and the lab groups of the people who ran in it.">
            {cl.condos.length === 0 ? (
              <p className="text-sm text-muted-foreground">No condos listed for this cluster{f?.condos?.length ? '' : ', and none on its nodes'}.</p>
            ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="text-xs text-muted-foreground">
                  <tr>
                    <th className="pb-1 pr-3 text-left font-medium">Condo</th>
                    <th className="pb-1 pr-3 text-left font-medium">Owners</th>
                    <th className="pb-1 pr-3 text-left font-medium">Confirmed</th>
                    <th className="pb-1 text-left font-medium">Evidence</th>
                  </tr>
                </thead>
                <tbody>
                  {cl.condos.map((c) => {
                    const key = `${cl.name}/${c.name}`
                    const e = evidence[c.partition]
                    const value = owners[key] ?? original.owners[key]
                    const on = confirmed[key] ?? original.confirmed[key]
                    return (
                      <tr key={key} className="border-t border-border/50 align-top">
                        <td className="py-2 pr-3">
                          <div className="font-mono">{c.name}</div>
                          {e && <div className="text-xs text-muted-foreground">{e.node_list}: {e.cores} cores{e.gpus ? `, ${e.gpus} GPUs` : ''}</div>}
                        </td>
                        <td className="py-2 pr-3">
                          <OwnersInput value={value} onChange={(v) => setOwners((o) => ({ ...o, [key]: v }))}
                                       changed={value !== original.owners[key]} options={ownerNames}
                                       placeholder={`${w.username}, ${w.username}`} label={`Owners of ${c.name} (Tab finishes a name)`} />
                        </td>
                        <td className="py-2 pr-3">
                          <input type="checkbox" checked={Boolean(on)} aria-label={`Confirm ${c.name}`}
                                 onChange={(ev) => setConfirmed({ ...confirmed, [key]: ev.target.checked })} />
                        </td>
                        <td className="py-2 text-xs text-muted-foreground">
                          {(finding || findError) && !e ? '…' : e ? (
                            <>
                              {/* CHECK is for deciding; once confirmed it is only a note. */}
                              {e.disagree && (original.confirmed[key]
                                ? <span className="mr-1 italic">name and users differ;</span>
                                : <span className="mr-1 rounded bg-amber-500/15 px-1.5 py-0.5 font-medium text-amber-600 dark:text-amber-400">CHECK</span>)}
                              {e.guess.length > 0 && e.guess.join(', ') !== value && <span className="mr-1">guess: <span className="font-mono">{e.guess.join(', ')}</span>.</span>}
                              {e.notes.join('; ')}
                            </>
                          ) : 'not on the nodes now'}
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
            )}
          </Card>
        )
      })}

      </fieldset>

      {findError && (
        <p className="rounded-md border border-amber-500/40 bg-amber-500/10 p-2 text-sm">
          The condos on the nodes couldn't be read ({findError}), so there is no evidence beside the owners now.
        </p>
      )}

      {notListed.length > 0 && (
        <Card title="On the nodes, not in report.toml yet"
              help="Condo partitions the node readings show that report.toml doesn't list. Adding them drafts each with nomad's owner guess, not confirmed, as `nomad usage-report condos init --apply` does.">
          <ul className="text-sm space-y-1">
            {notListed.map((c) => (
              <li key={`${c.cluster}/${c.partition}`}>
                <span className="font-mono">{c.cluster}/{c.partition}</span>
                <span className="text-muted-foreground"> ({c.nodes} node{c.nodes === 1 ? '' : 's'}): guess {c.guess.join(', ') || 'none'}</span>
              </li>
            ))}
          </ul>
          {draft ? (
            <>
              <p className="text-sm">This is what would be added at the end of report.toml:</p>
              <pre className="max-h-64 overflow-auto rounded-md border border-border bg-muted/40 p-2 text-xs">{draft.text}</pre>
              <div className="flex flex-wrap gap-2">
                <button type="button" disabled={busy || !s.writable}
                        onClick={async () => {
                          setBusy(true); setProblem(null)
                          try {
                            const out = await post(`/condos/draft?apply=true&base=${encodeURIComponent(draft.base || '')}`)
                            setMessage(out.added.length
                              ? `Added: ${out.added.join('; ')}.` + (out.backup ? ` The old file is kept as ${out.backup}.` : '')
                              : 'Nothing to add.')
                            forgetAnswers(); refetch(); refind(); releft(); onChanged?.()
                          } catch (e) { setProblem(e.message) }
                          setDraft(null)
                          setBusy(false)
                        }}
                        className="inline-flex items-center gap-1.5 rounded-md bg-brand-500 px-3 py-1.5 text-sm font-medium text-white hover:bg-brand-600 disabled:opacity-50">
                  <Check className="h-4 w-4" /> Add them
                </button>
                <button type="button" onClick={() => setDraft(null)} disabled={busy}
                        className="inline-flex items-center gap-1.5 rounded-md border border-border px-3 py-1.5 text-sm hover:bg-accent">
                  <Undo2 className="h-4 w-4" /> Not now
                </button>
              </div>
            </>
          ) : (
            <button type="button" disabled={busy || !s.writable}
                    onClick={async () => {
                      setBusy(true); setProblem(null)
                      try { setDraft(await post('/condos/draft')) } catch (e) { setProblem(e.message) }
                      setBusy(false)
                    }}
                    className="inline-flex items-center gap-1.5 rounded-md border border-border px-3 py-1.5 text-sm hover:bg-accent disabled:opacity-50">
              <Plus className="h-4 w-4" /> Add them to report.toml…
            </button>
          )}
        </Card>
      )}

      {(count > 0 || plan || problem) && (
        <div className="sticky bottom-2 z-10 rounded-lg border border-brand-500/50 bg-card p-4 shadow-lg space-y-2">
          {problem && <p className="text-sm text-destructive">{problem}</p>}
          {plan ? (
            <>
              <p className="text-sm">{plan.changed ? 'This is what changes in report.toml:' : 'report.toml already says this.'}</p>
              {plan.changed && <pre className="max-h-64 overflow-auto rounded-md border border-border bg-muted/40 p-2 text-xs">{plan.diff}</pre>}
            </>
          ) : (
            <p className="text-sm">{count} change{count === 1 ? '' : 's'} not written yet.</p>
          )}
          <div className="flex flex-wrap gap-2">
            {!plan && (
              <button type="button" onClick={review} disabled={busy || count === 0}
                      className="inline-flex items-center gap-1.5 rounded-md bg-brand-500 px-3 py-1.5 text-sm font-medium text-white hover:bg-brand-600 disabled:opacity-50">
                {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Eye className="h-4 w-4" />} Review the change
              </button>
            )}
            {plan?.changed && (
              <button type="button" onClick={write} disabled={busy || !s.writable}
                      className="inline-flex items-center gap-1.5 rounded-md bg-brand-500 px-3 py-1.5 text-sm font-medium text-white hover:bg-brand-600 disabled:opacity-50">
                {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Check className="h-4 w-4" />} Write it
              </button>
            )}
            <button type="button" onClick={discard} disabled={busy}
                    className="inline-flex items-center gap-1.5 rounded-md border border-border px-3 py-1.5 text-sm hover:bg-accent">
              <Undo2 className="h-4 w-4" /> Discard
            </button>
          </div>
        </div>
      )}

      <Preview clusters={s.clusters} />
      <SendReview reviewing={d.reviewing} reviewTo={d.review_to} />
    </div>
  )
}

function Preview({ clusters }) {
  const [month, setMonth] = useState(lastMonth())
  const [which, setWhich] = useState('')
  const [page, setPage] = useState(null)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState(null)
  const options = clusters.flatMap((cl) => cl.condos.map((c) => ({ value: `${cl.name}/${c.name}`, label: `${cl.label || cl.name}: ${c.name}` })))
  const show = async () => {
    setBusy(true); setProblem(null)
    const [cluster, condo] = which ? which.split('/') : [null, null]
    const q = new URLSearchParams({ month })
    if (cluster) q.set('cluster', cluster)
    if (condo) q.set('condo', condo)
    try {
      const res = await fetch(`/api/condos/preview?${q}`)
      if (!res.ok) {
        const data = await res.json().catch(() => ({}))
        throw new Error(typeof data.detail === 'string' ? data.detail : `HTTP ${res.status}`)
      }
      setPage(await res.text())
    } catch (e) { setProblem(e.message); setPage(null) }
    setBusy(false)
  }
  return (
    <Card title="Preview a report" help="Built now from the hub's data, as its owner (or you, for the summary) would get it. It can take several seconds.">
      <div className="flex flex-wrap items-end gap-2">
        <label className="space-y-1">
          <span className="block text-xs text-muted-foreground">Month</span>
          <input type="month" value={month} onChange={(e) => setMonth(e.target.value)}
                 className="rounded-md border border-border bg-background px-2 py-1.5 text-sm" />
        </label>
        <label className="space-y-1">
          <span className="block text-xs text-muted-foreground">Report</span>
          <select value={which} onChange={(e) => setWhich(e.target.value)}
                  className="rounded-md border border-border bg-background px-2 py-1.5 text-sm">
            <option value="">The summary</option>
            {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
          </select>
        </label>
        <button type="button" onClick={show} disabled={busy || !month}
                className="inline-flex items-center gap-1.5 rounded-md border border-border px-3 py-1.5 text-sm hover:bg-accent disabled:opacity-50">
          {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Eye className="h-4 w-4" />} Show
        </button>
      </div>
      {problem && <p className="text-sm text-destructive">{problem}</p>}
      {/* sandbox="": the report can't run anything or follow its links here. */}
      {page && <iframe title="Report preview" sandbox="" srcDoc={page} className="block w-full h-[1100px] rounded-md border border-border" />}
    </Card>
  )
}

function SendReview({ reviewing, reviewTo }) {
  const [month, setMonth] = useState(lastMonth())
  const [resend, setResend] = useState(false)
  const [state, setState] = useState(null)          // the server's: running, month, results, error
  const [problem, setProblem] = useState(null)
  const timer = useRef(null)
  const alive = useRef(true)

  // The send runs on the server on its own (it takes minutes); this asks how
  // it is going every 2 seconds while it runs, and once on opening the page.
  const poll = async () => {
    try {
      const res = await fetch('/api/condos/send-review')
      if (!res.ok) throw new Error(`HTTP ${res.status}`)
      const st = await res.json()
      if (!alive.current) return
      setState(st)
      if (st.running) timer.current = setTimeout(poll, 2000)
    } catch (e) {
      if (alive.current) setProblem(`How the send is going couldn't be read (${e.message}).`)
    }
  }
  useEffect(() => {
    alive.current = true
    poll()
    return () => { alive.current = false; clearTimeout(timer.current) }
  }, [])

  const send = async () => {
    setProblem(null)
    try {
      const st = await post(`/condos/send-review?month=${encodeURIComponent(month)}${resend ? '&resend=true' : ''}`)
      setState(st)
      clearTimeout(timer.current)
      timer.current = setTimeout(poll, 2000)
    } catch (e) { setProblem(e.message) }
  }
  const running = Boolean(state?.running)
  return (
    <Card title="Send a month for review"
          help="Builds the month's reports and the summary and mails them all to Review to, with their PDFs. It takes a few minutes; you can leave the page. The Console never sends to owners: once Review to is cleared, owners get theirs from the timer on the 1st (or `nomad usage-report condos --send`).">
      {!reviewing && !running ? (
        <p className="text-sm text-muted-foreground">Review to is empty, so the Console doesn't send: these would go to owners.</p>
      ) : (
        <div className="flex flex-wrap items-end gap-3">
          <label className="space-y-1">
            <span className="block text-xs text-muted-foreground">Month</span>
            <input type="month" value={month} onChange={(e) => setMonth(e.target.value)}
                   className="rounded-md border border-border bg-background px-2 py-1.5 text-sm" />
          </label>
          <label className="inline-flex items-center gap-2 text-sm pb-1.5">
            <input type="checkbox" checked={resend} onChange={(e) => setResend(e.target.checked)} />
            Send again what was already sent
          </label>
          <button type="button" onClick={send} disabled={running || !month || !reviewing}
                  className="inline-flex items-center gap-1.5 rounded-md bg-brand-500 px-3 py-1.5 text-sm font-medium text-white hover:bg-brand-600 disabled:opacity-50">
            {running ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />} Send to {reviewTo.join(', ')}
          </button>
        </div>
      )}
      {problem && <p className="text-sm text-destructive">{problem}</p>}
      {running && (
        <p className="text-sm text-muted-foreground">Sending {state.month}, started {state.started?.slice(11, 16)}. Building every report first; this takes a few minutes.</p>
      )}
      {!running && state?.finished && (
        <>
          <p className="text-sm text-muted-foreground">
            The last send here: {state.month}, finished {state.finished.slice(0, 16).replace('T', ' ')}.
          </p>
          {state.error && <p className="text-sm text-destructive">{state.error}</p>}
          {state.results && (
            <table className="w-full text-sm">
              <tbody>
                {state.results.map((r) => (
                  <tr key={r.report} className="border-t border-border/50">
                    <td className="py-1 pr-3 font-mono">{r.report}</td>
                    <td className="py-1 pr-3">{r.status}</td>
                    <td className="py-1 pr-3 text-xs">{shown(r.to)}</td>
                    <td className="py-1 text-xs text-muted-foreground">{r.why || (r.would_go_to ? `would go to ${shown(r.would_go_to)}` : '')}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </>
      )}
    </Card>
  )
}
