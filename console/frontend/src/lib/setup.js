// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// nomad init --web (nomad 1.72.0): the lab's setup in the browser. What the
// page works out by itself, without the server: the steps, the first
// answers from what nomad found, what is missing before going on, and what
// is sent. No JSX: node --test reads it.

export const STEPS = [
  { id: 'start', label: 'Start' },
  { id: 'look', label: 'A look around' },
  { id: 'lab', label: 'The lab' },
  { id: 'machines', label: 'Machines' },
  { id: 'storage', label: 'Storage' },
  { id: 'condo', label: 'A condo' },
  { id: 'alerts', label: 'Alerts' },
  { id: 'review', label: 'Review' },
  { id: 'done', label: 'Done' },
]

export const NAME_RX = /^[A-Za-z0-9_][A-Za-z0-9._-]{0,63}$/
export const HOST_RX = /^[A-Za-z0-9_][A-Za-z0-9._-]{0,252}$/
export const USER_HOST_RX = /^([A-Za-z0-9_][A-Za-z0-9._-]{0,63}@)?[A-Za-z0-9][A-Za-z0-9.-]{0,252}$/
export const EMAIL_RX = /^[^@\s]{1,64}@[A-Za-z0-9.-]{1,253}\.[A-Za-z]{2,}$/
export const PATH_RX = /^\/[A-Za-z0-9._/-]{0,255}$/

// "kim, lee  pat" -> ['kim', 'lee', 'pat'], each once.
export const words = (text) => [...new Set(String(text || '').split(/[\s,]+/).filter(Boolean))]

// The key in the link's address ("#abc..."), or ''.
export const keyFromHash = (hash) => {
  const t = String(hash || '').replace(/^#/, '').trim()
  return /^[A-Za-z0-9_-]{16,}$/.test(t) ? t : ''
}

// What nomad found, by kind (only those the key signs in to).
export const signedIn = (look, kind) =>
  (look?.machines || []).filter((m) => m.state === 'signs_in' && (!kind || m.kind === kind))

// The machines to show with a fix (or a word) beside them: not signed in to,
// or not read (a Mac).
export const notReady = (look) =>
  (look?.machines || []).filter((m) => m.state !== 'signs_in' || m.kind === 'mac' || m.kind === 'other')

// The one line that fixes a machine, if there is one.
export function fixLine(m) {
  if (m.state === 'needs_key') return `ssh-copy-id ${m.name}`
  if (m.state === 'unknown_host') return `ssh ${m.name}`
  return ''
}

// ok | fix | wait | off: how a machine's line is marked.
export function markOf(m) {
  if (m.state === 'signs_in') return (m.kind === 'mac' || m.kind === 'other') ? 'off' : 'ok'
  if (m.state === 'needs_key' || m.state === 'unknown_host') return 'fix'
  if (m.state === 'host_changed') return 'off'
  return 'wait'
}

// The site a condo's cluster is under, for [usernames]: Slurm's own name for
// it, else the login node's first name.
export function siteFor(look, host) {
  const name = String(host || '').split('@').pop()
  const m = (look?.machines || []).find((x) => x.name === name)
  return m?.slurm?.cluster || name.split('.')[0]
}

// People found under another username on the condo's cluster.
export function matchesFor(look, condoHost) {
  const name = String(condoHost || '').split('@').pop()
  return (look?.matches || []).filter((x) => x[1] === name)
}

// The answers' first values, from what was found ({} when nothing was).
export function firstAnswers(look, hello) {
  const d = look?.defaults || {}
  const groups = look?.here?.groups || []
  const mail = d.mail || {}
  return {
    name: look?.lab_name || '',
    pi: hello?.user || '',
    group: groups.length ? groups[0][0] : '',
    typed: '',
    machines: [...(d.machines || [])],
    ssh_user: d.ssh_user || hello?.user || '',
    nas: [...(d.nas || [])],
    nas_kinds: { ...(d.nas_kinds || {}) },
    attached: [...(look?.attached || [])],
    condo: Boolean(d.condo_host),
    condo_host: d.condo_host || '',
    condo_account: d.condo_account || '',
    condo_partition: d.condo_partition || '',
    usernames: [],
    email: '',
    mail_host: mail.host || '',
    mail_port: mail.port || '',
    mail_starttls: mail.starttls || '',
    mail_from: '',
  }
}

// The people the lab will have, the PI apart.
export function peopleOf(look, a) {
  if (a.group) {
    const g = (look?.here?.groups || []).find(([name]) => name === a.group)
    return (g ? g[1] : []).filter((p) => p !== a.pi)
  }
  return words(a.typed).filter((p) => p !== a.pi)
}

// What is sent to the server: the answers it reads, nothing of the page's own.
export function toSend(a) {
  const condo = Boolean(a.condo)
  return {
    name: a.name,
    pi: a.pi,
    group: a.group,
    members: a.group ? [] : words(a.typed),
    machines: a.machines,
    ssh_user: a.ssh_user,
    nas: a.nas,
    nas_kinds: Object.fromEntries(Object.entries(a.nas_kinds || {}).filter(([k]) => a.nas.includes(k))),
    attached: a.attached,
    condo_host: condo ? a.condo_host.trim() : '',
    condo_account: condo ? a.condo_account.trim() : '',
    condo_partition: condo ? a.condo_partition.trim() : '',
    usernames: condo ? a.usernames : [],
    email: a.email.trim(),
    mail_host: a.email.trim() ? a.mail_host.trim() : '',
    mail_port: a.mail_port === '' ? '' : Number(a.mail_port),
    mail_starttls: a.mail_starttls,
    mail_from: a.mail_from.trim(),
  }
}

// What is missing or wrong before going on from a step, in words.
export function problems(step, a) {
  const out = []
  if (step === 'lab') {
    if (!a.name.trim()) out.push("The lab needs a name.")
    if (!NAME_RX.test(a.pi)) out.push(`"${a.pi}" isn't a username.`)
    if (!a.group) {
      const bad = words(a.typed).filter((w) => !NAME_RX.test(w))
      if (bad.length) out.push(`Not usernames: ${bad.join(', ')}`)
    }
  }
  if (step === 'machines') {
    const bad = a.machines.filter((m) => !HOST_RX.test(m))
    if (bad.length) out.push(`Not machine names: ${bad.join(', ')}`)
  }
  if (step === 'storage') {
    const bad = a.nas.filter((m) => !HOST_RX.test(m))
    if (bad.length) out.push(`Not machine names: ${bad.join(', ')}`)
    const paths = a.attached.filter((p) => !PATH_RX.test(p))
    if (paths.length) out.push(`Not folders: ${paths.join(', ')}`)
  }
  if (step === 'condo' && a.condo) {
    if (!USER_HOST_RX.test(a.condo_host.trim())) out.push("The cluster's login node, as USER@HOST.")
    for (const v of [a.condo_account, a.condo_partition]) {
      if (v.trim() && !NAME_RX.test(v.trim())) out.push(`"${v}" isn't a Slurm name.`)
    }
  }
  if (step === 'alerts' && a.email.trim()) {
    if (!EMAIL_RX.test(a.email.trim())) out.push(`"${a.email}" isn't an email address.`)
    if (a.mail_host.trim() && !HOST_RX.test(a.mail_host.trim())) out.push("The mail server's name isn't one.")
    if (a.mail_from.trim() && !EMAIL_RX.test(a.mail_from.trim())) out.push(`"${a.mail_from}" isn't an email address.`)
  }
  return out
}

// A link the server made for localhost:PORT, on the address this page has
// (the same machine, or the same tunnel).
export function here(link, origin) {
  try {
    const u = new URL(link)
    return `${String(origin || '').replace(/\/+$/, '')}${u.pathname}${u.hash}`
  } catch {
    return link
  }
}

// Turning a machine on or off in a list of names.
export const toggled = (list, name, on) =>
  on ? (list.includes(name) ? list : [...list, name]) : list.filter((x) => x !== name)
