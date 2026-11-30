// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// Ask for help (fix 134, nomad 1.54.0): the words and choices of the Ask page (lib/help.js is
// what the scores mean).
// The computing center's name is the site's ([support] team in nomad.toml:
// "Ask HPC"); nothing of one institution here. No JSX: node --test reads it.

export const DEFAULT_TEAM = 'Research Computing'
export const SUBJECT_MAX = 200
export const MESSAGE_MAX = 20000

export const teamOf = (config) => (config && typeof config.team === 'string' && config.team.trim()) || DEFAULT_TEAM
export const askLabel = (team) => `Ask ${team || DEFAULT_TEAM}`

// What a request can be about, in the order offered.
export const ABOUT = [
  ['job', 'One of my jobs'],
  ['storage', 'My storage'],
  ['software', 'Software or a module'],
  ['account', 'An account'],
  ['other', 'Something else'],
]

// The parts that can go with a request, and whether they are offered for it.
// What each part holds, beyond its title (fix 135: not the title again).
export const PART_HELP = {
  job: 'Its state, what it asked for, when it ran and how it ended.',
  nodes: 'How busy each one was and its memory: they may have changed since.',
  output: 'Read from its cluster just now, as you: the last lines of each output file.',
  storage: 'How much space you use on each storage server, from the last scan.',
  page: 'So they can see what you saw.',
}

// The address's choices (/help?about=job&job=123&site=hpc1&submit=...&from=/edu/explain).
export function fromQuery(params) {
  const get = (k) => (params && typeof params.get === 'function' ? params.get(k) : null) || null
  const about = ABOUT.some(([k]) => k === get('about')) ? get('about') : (get('job') ? 'job' : null)
  const from = get('from')
  return {
    about,
    job: get('job'),
    site: get('site'),
    submit: get('submit'),
    page: from && from.startsWith('/') && !from.startsWith('//') ? from.slice(0, 200) : null,
    request: /^\d{1,9}$/.test(get('request') || '') ? Number(get('request')) : null,
  }
}

// /help/context's query for the choices made.
export function contextQuery({ about, job, site, submit, page }) {
  const p = new URLSearchParams()
  if (about === 'job' && job) {
    p.set('job_id', job)
    if (site) p.set('site', site)
    if (submit) p.set('submit_time', submit)
  }
  if (about === 'storage') p.set('storage', 'true')
  if (page) p.set('page', page)
  return p.toString()
}

// What is wrong with a request before it is sent, in words; null when nothing.
export function problem({ subject, message, about, job }) {
  if (!String(subject || '').trim()) return 'Say in a few words what it is about.'
  if (String(subject).length > SUBJECT_MAX) return `The subject is longer than ${SUBJECT_MAX} characters.`
  if (!String(message || '').trim()) return 'Say what happened or what you need.'
  if (String(message).length > MESSAGE_MAX) return 'The message is too long.'
  if (about === 'job' && !job) return 'Pick the job, or choose "Something else".'
  return null
}

// The state of a request, as the person reads it.
export function stateWords(state, team) {
  if (state === 'open') return `Waiting for ${team || DEFAULT_TEAM}`
  if (state === 'answered') return 'Answered'
  if (state === 'closed') return 'Closed'
  return String(state || '')
}

// Who said a message.
export function sideWords(m, me, team) {
  if (m.side === 'note') return 'Note (staff only)'
  if (m.side === 'staff') return team || DEFAULT_TEAM
  return m.by === me ? 'You' : m.by
}

// What became of an email, said plainly; null when it went.
export function emailNote(how, whom) {
  const s = String(how || '')
  if (!s || s === 'sent') return null
  return `The email to ${whom} wasn't sent (${s.replace(/^not sent: /, '')}); the request is kept here all the same.`
}

// A request's last move, for a list: "You, 17 Nov 14:05" / "Research Computing, ...".
export function lastWords(r, me, team) {
  const who = r.last_side === 'staff' ? (team || DEFAULT_TEAM) : r.last_by === me ? 'You' : r.last_by
  return `${who}, ${day(r.last_at)}`
}

export function day(iso) {
  if (!iso) return ''
  const d = new Date(String(iso).replace(' ', 'T'))
  if (Number.isNaN(d.getTime())) return String(iso)
  const two = (n) => String(n).padStart(2, '0')
  return `${d.getDate()} ${MONTHS[d.getMonth()]} ${two(d.getHours())}:${two(d.getMinutes())}`
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
