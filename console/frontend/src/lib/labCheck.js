// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// The lab membership check's words (fix 89): what each answer says, as
// nomad.lab_check keeps it (here, left, not_mine; mine, guest; keep,
// remove, ask), and the to-do's kinds.

export const MEMBER_CHOICES = [
  { key: 'here', label: 'Still in my lab', help: 'They are still one of your lab\'s people.' },
  { key: 'left', label: 'Has left', tone: 'warn',
    help: 'They have left your lab: Research Computing takes them out of its group, and asks what to do with their data.' },
  { key: 'not_mine', label: 'Not in my lab', tone: 'warn',
    help: 'They are in your lab\'s group but not one of your lab\'s people (Research Computing takes them out of it).' },
]
export const CLAIM_CHOICES = [
  { key: 'mine', label: 'In my lab', help: 'One of your lab\'s people: Research Computing adds them to its group.' },
  { key: 'guest', label: 'A guest', help: 'Not one of your lab\'s people: another lab\'s member using your condo.' },
]
export const DATA_CHOICES = [
  { key: 'keep', label: 'Keep it for the lab', help: 'Their files stay, for the lab.' },
  { key: 'remove', label: 'It can be removed', help: 'Their files can be removed.' },
  { key: 'ask', label: 'Ask me first', help: 'Research Computing asks you before doing anything with their files.' },
]
const SAID = {
  here: 'still in the lab', left: 'has left', not_mine: 'not in the lab', mine: 'in the lab', guest: 'a guest',
  keep: 'keep their data for the lab', remove: 'their data can be removed', ask: 'ask the PI first about their data',
}
export const KIND_LABELS = { remove: 'Take out of the group', add: 'Put in the group', data: "A leaver's data",
  no_answer: 'No answer' }

// What an answer says, with what to do with their data when they left.
export function saidOf(answer, data) {
  if (!answer) return 'not answered yet'
  const a = SAID[answer] || answer
  return answer === 'left' && data ? `${a}; ${SAID[data] || data}` : a
}

// How many questions have no answer yet ("has left" counts once its data is said).
export function unanswered(questions) {
  return (questions || []).filter((q) => !q.answer || (q.answer === 'left' && !q.data)).length
}

// "2026-09-20T10:01:02" -> "2026-09-20".
export function whenOf(at) {
  return typeof at === 'string' ? at.slice(0, 10) : ''
}

// The to-do a site at a time, the sites in order and the items with no site
// ("everywhere": data, no answer) last.
export function bySite(items) {
  const out = new Map()
  for (const i of items || []) {
    const k = i.site || ''
    if (!out.has(k)) out.set(k, [])
    out.get(k).push(i)
  }
  return [...out.entries()].sort(([a], [b]) => (a === '' ? 1 : b === '' ? -1 : a.localeCompare(b)))
}

// When someone last sent a job, as a row says it (fix 90; nomad 1.33.1).
export function lastJobOf(q) {
  if (!q || !('last_job' in q)) return ''
  return q.last_job ? `last job ${q.last_job}` : 'no job on record'
}

// The members a PI may mark as left at once: no job in a year, in the
// group longer, and not answered yet (nor waiting for their data).
export function quietOnes(questions, pending) {
  return (questions || []).filter((q) => q.kind === 'member' && q.quiet && !q.answer
    && !(pending && pending.has(q.netid)))
}
