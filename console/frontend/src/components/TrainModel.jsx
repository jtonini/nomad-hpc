// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// Data readiness: training the model (fix 110; nomad 1.45.0; fix 112: the comparisons, nomad 1.45.1;
// fix 113: cores left idle and the 95% ranges, nomad 1.46.0; fix 127: the result in plainer words; fix 131:
// a fairer test, week by week and new people, nomad 1.50.0; fix 132: the card in plain words first,
// the figures under Details, nomad 1.51.0). Where it stands,
// Train... for administrators (the worker takes the request when it next asks),
// and the last result: how well TESSERA and a logistic regression each ranked
// the newest jobs, which neither learned from. GET /api/ml/status,
// POST /api/ml/train, /api/ml/cancel.
import { useEffect, useState } from 'react'
import { BrainCircuit, Loader2 } from 'lucide-react'
import { forgetAnswers, useApi } from '@/hooks/useApi'
import { InfoTip } from '@/components/common/InfoTip'
import { READ_ONLY, viewingAs } from '@/lib/session'
import {
  TARGETS, compareWords, fewWords, meaningWords, partsWords, peopleWords, placeWords, plainWords, planWords, rollingWords,
  runWords, shiftWords, similarityWords, sizeWords, spreadWords, stateWords, testRows, verdictWords,
} from '@/lib/trainModel'

const HELP = 'An administrator asks here; the worker machine (a GPU) takes the request when it next asks the ' +
  'Console, every few minutes. What it is sent, per job: only what Slurm was asked (cores, GPUs, memory, time, ' +
  'when, which partition and cluster, as numbers) and what became of the job. Never a person, a job\'s name or ' +
  'ID, or a command line. The newest jobs are kept from it while it learns; its scores for them are then ' +
  'compared with what happened, and with a logistic regression\'s trained on the same older jobs. AUC: how ' +
  'often it ranks a job that did ahead of one that didn\'t (0.5 is chance, 1 is always).'

async function post(path, body) {
  const res = await fetch(`/api/ml/${path}`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `HTTP ${res.status}`)
  return data
}

// Fix 127: each card says first what the ranking would have meant for the newest jobs,
// then where what the models know comes from, then TESSERA against a simple model;
// sizes and parts last, smaller.
const LABEL = 'text-[11px] font-medium uppercase tracking-wide text-muted-foreground'

// Fix 131: each test, one row each (a period held out in turn, or a group of new people); one that
// couldn't be measured says why.
function Tests({ list, first }) {
  const rows = testRows(list)
  const without = rows.some((m) => m.without)
  return (
    <details>
      <summary className="cursor-pointer text-[11px] text-muted-foreground">Each test</summary>
      <div className="mt-1 overflow-x-auto">
        <table className="w-full text-[11px] text-muted-foreground">
          <thead>
            <tr className="text-left">
              <th className="pr-2 font-medium">{first}</th>
              <th className="pr-2 font-medium text-right">Tested</th>
              <th className="pr-2 font-medium text-right">Did it</th>
              <th className="pr-2 font-medium text-right">TESSERA</th>
              <th className="pr-2 font-medium text-right">Basic model</th>
              <th className="pr-2 font-medium">Difference</th>
              {without && <th className="font-medium">Without partition and cluster</th>}
            </tr>
          </thead>
          <tbody>
            {rows.map((m) => (
              <tr key={m.key} className="border-t border-border/50">
                <td className="pr-2">{m.key}</td>
                <td className="pr-2 text-right">{m.tested}</td>
                <td className="pr-2 text-right">{m.rate}</td>
                {m.skipped ? <td colSpan={without ? 4 : 3}>{m.skipped}</td> : (
                  <>
                    <td className="pr-2 text-right">{m.tessera}</td>
                    <td className="pr-2 text-right">{m.baseline}</td>
                    <td className="pr-2">{m.difference}</td>
                    {without && <td>{m.without}</td>}
                  </>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  )
}

function Result({ r }) {
  const s = r.summary || {}
  const threshold = r.plan?.waste_threshold
  return (
    <div className="space-y-3">
      <p className="text-muted-foreground">{runWords(r)}</p>
      <div className="grid gap-3 md:grid-cols-2">
        {Object.entries(s.targets || {}).map(([target, t]) => {
          const verdict = !t.skipped && verdictWords(t, target, r.plan)
          const plain = !t.skipped ? plainWords(t, target) : {}
          const meaning = !t.skipped && meaningWords(t, target)
          const shift = !t.skipped && shiftWords(t, target)
          const few = !t.skipped && fewWords(t, target)
          const place = !t.skipped && placeWords(t)
          const rolling = !t.skipped && rollingWords(t)
          const people = !t.skipped && peopleWords(t)
          const sim = similarityWords(s, t)
          return (
            <div key={target} className="rounded-md border border-border p-3 space-y-3">
              <h4 className="font-medium">{TARGETS[target]?.title || target}</h4>
              {t.skipped && <p className="text-muted-foreground">{t.skipped}</p>}
              {verdict && (
                <div className="space-y-1">
                  <p className={`font-medium ${verdict.good ? 'text-emerald-300' : 'text-amber-300'}`}>{verdict.text}</p>
                  {verdict.why && <p className="text-muted-foreground">{verdict.why}</p>}
                </div>
              )}
              {few && <p className="text-amber-300">{few}</p>}
              {['warns', 'rule', 'months', 'people', 'relies'].filter((k) => plain[k]).map((k) => (
                <p key={k}>{plain[k]}</p>
              ))}
              {!t.skipped && (
                <details className="space-y-3">
                  <summary className="cursor-pointer text-[11px] text-muted-foreground">Details</summary>
                  {meaning && (
                    <div className="space-y-1">
                      <p className={LABEL}>What it would have meant</p>
                      <p className="text-muted-foreground">{meaning.first}</p>
                      <p className="text-muted-foreground">{meaning.then}</p>
                    </div>
                  )}
                  {shift && <p className="text-amber-300">{shift}</p>}
                  {place && (
                    <div className="space-y-1">
                      <p className={LABEL}>Where it comes from</p>
                      <p className="text-muted-foreground">{place}</p>
                    </div>
                  )}
                  <div className="space-y-1">
                    <p className={LABEL}>TESSERA and a basic statistical model</p>
                    <p className="text-muted-foreground">{compareWords(t)}</p>
                  </div>
                  {[[rolling, (t.rolling?.days || 7) === 7 ? 'Week by week' : 'Period by period', t.rolling?.periods, 'Held out'],
                    [people, 'New people', t.people?.groups, 'People']].map(([w, label, list, first]) => w && (
                    <div key={label} className="space-y-1">
                      <p className={LABEL}>{label}</p>
                      <p className="text-muted-foreground">{w.first}</p>
                      {w.without && <p className="text-muted-foreground">{w.without}</p>}
                      {w.then && <p className="text-muted-foreground">{w.then}</p>}
                      <Tests list={list} first={first} />
                    </div>
                  ))}
                  <p className="text-[11px] text-muted-foreground">{sizeWords(t, target)}</p>
                  {t.weights && (
                    <p className="text-[11px] text-muted-foreground">
                      TESSERA's parts, by weight: {partsWords(t.weights)}{sim ? ` · ${sim}` : ''}
                    </p>
                  )}
                  {t.spread && (
                    <p className="text-[11px] text-muted-foreground">
                      {spreadWords(t.spread, target === 'idle' ? r.plan?.idle_threshold : threshold)}
                    </p>
                  )}
                </details>
              )}
            </div>
          )
        })}
      </div>
      <p className="text-[11px] text-muted-foreground">
        In Details, AUC is how often a model ranks a job that did it ahead of one that didn't (0.5 is chance, 1 is
        always), and the range in brackets is where 95 in 100 resamples of the newest jobs put it. The basic
        statistical model is a logistic regression trained on the same jobs.
      </p>
    </div>
  )
}

export function TrainModel() {
  const [polling, setPolling] = useState(false)
  const { data, error, refetch } = useApi('/ml/status', { refreshInterval: polling ? 20000 : undefined })
  const [asking, setAsking] = useState(false)
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(null)
  const live = Boolean(data?.current)
  useEffect(() => { setPolling(live) }, [live])        // asks again every 20 s while one is queued or running
  if (error) {
    return (
      <section className="rounded-lg border border-border bg-card p-6 text-sm">
        <h3 className="font-medium flex items-center gap-2"><BrainCircuit className="h-4 w-4 text-muted-foreground" />The model</h3>
        <p className="mt-2 text-muted-foreground">{error.replace(/^HTTP \d+: /, '')}</p>
      </section>
    )
  }
  if (!data) return null
  const viewing = Boolean(viewingAs())
  const act = async (path, body, after) => {
    setBusy(true)
    setFailed(null)
    try {
      await post(path, body)
      forgetAnswers()
      after?.()
      await refetch()
    } catch (e) {
      setFailed(e.message)
    } finally {
      setBusy(false)
    }
  }
  const cur = data.current
  return (
    <section className="rounded-lg border border-border bg-card p-6 space-y-3 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <BrainCircuit className="h-4 w-4 text-muted-foreground" />
        <h3 className="font-medium">The model</h3>
        <InfoTip label="How training works">{HELP}</InfoTip>
        {data.enabled && !cur && data.can_train && !asking && (
          <button type="button" disabled={busy || viewing || !data.key_ready} onClick={() => setAsking(true)}
                  title={viewing ? READ_ONLY : !data.key_ready ? 'No worker key on the hub yet (nomad ml key)' : undefined}
                  className="ml-auto rounded-md bg-brand-600 px-3 py-1 font-medium text-white hover:bg-brand-700 disabled:opacity-50">
            Train…
          </button>
        )}
      </div>
      {!data.enabled && (
        <p className="text-muted-foreground">
          Training from the Console is off. To turn it on: [ml.train] enabled = true in the hub's nomad.toml, a worker
          key (nomad ml key, as the account the Console runs as), and a worker set up with [ml.worker].
        </p>
      )}
      {(data.problems || []).map((p) => <p key={p} className="text-amber-300">{p}</p>)}
      {data.enabled && !data.key_ready && (
        <p className="text-amber-300">No worker can ask yet: there is no worker key on the hub (nomad ml key).</p>
      )}
      {cur && (
        <div className="flex flex-wrap items-center gap-2">
          <Loader2 className="h-4 w-4 animate-spin text-brand-500" />
          <span>{stateWords(cur)}</span>
          {cur.state === 'queued' && data.can_train && (
            <button type="button" disabled={busy || viewing} onClick={() => act('cancel', { id: cur.id })}
                    className="rounded-md border border-border px-2 py-0.5 hover:bg-accent disabled:opacity-50">
              Cancel
            </button>
          )}
        </div>
      )}
      {asking && (
        <div className="rounded-md border border-brand-500/40 bg-brand-500/5 p-3 space-y-2">
          <p>{planWords(data.plan, data.trainer)}</p>
          <input type="text" value={note} maxLength={300} onChange={(e) => setNote(e.target.value)} aria-label="Why"
                 placeholder="Why (optional, for the record)"
                 className="w-full max-w-md rounded-md border border-border bg-background px-2 py-1" />
          <div className="flex flex-wrap gap-2">
            <button type="button" disabled={busy} onClick={() => act('train', { note: note || null }, () => { setAsking(false); setNote('') })}
                    className="rounded-md bg-brand-600 px-3 py-1 font-medium text-white hover:bg-brand-700 disabled:opacity-50">
              {busy ? 'Asking…' : `Ask ${data.trainer || 'the worker'} to train`}
            </button>
            <button type="button" disabled={busy} onClick={() => setAsking(false)}
                    className="rounded-md border border-border px-3 py-1 hover:bg-accent">Not now</button>
          </div>
        </div>
      )}
      {failed && <p className="text-destructive">{failed}</p>}
      {data.last ? <Result r={data.last} /> : (
        data.enabled && <p className="text-muted-foreground">No result yet: it has not been trained from the Console.</p>
      )}
      {data.history?.some((r) => r.state === 'failed' || r.state === 'cancelled') && (
        <details>
          <summary className="cursor-pointer text-muted-foreground">Earlier requests ({data.history.length})</summary>
          <ul className="mt-1 space-y-0.5 text-muted-foreground">
            {data.history.map((r) => <li key={r.id}>{stateWords(r)}</li>)}
          </ul>
        </details>
      )}
    </section>
  )
}
