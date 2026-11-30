// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// The weekly email's setting in words (fix 96): /api/notices/me's answer
// ({on, every_days, last, sending}). No JSX here: node --test reads it.

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

function day(iso) {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(iso || ''))
  return m ? `${Number(m[3])} ${MONTHS[Number(m[2]) - 1]} ${m[1]}` : ''
}

// {what, note}: the line under the switch, and a smaller one when there is more to say.
export function choiceWords(d) {
  const every = d?.every_days === 7 ? 'once a week' : `once every ${d?.every_days || 7} days`
  const what = d?.on
    ? `On: at most ${every}, and only when there is something new on this page.`
    : 'Off: you get no such emails. This page still shows everything.'
  let note = ''
  if (d?.sending && d.sending !== 'people') {
    note = 'These emails have not started yet; your choice is kept for when they do.'
  } else if (d?.on && d?.last) {
    note = `The last one: ${day(d.last)}.`
  }
  return { what, note }
}
