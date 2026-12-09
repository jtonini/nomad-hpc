// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// My clusters (fix 133): /api/home/accounts says, for each cluster this
// Console sends jobs to, whether you have an account on it ("yes", "no" or
// "unknown": nomad hasn't seen you there), and how to get one. A cluster's
// gate refusing "no account NAME here" is that answer, not a cluster that
// didn't answer. No JSX here: node --test reads it.

export const NO_ACCOUNT = /^no account \S+ here$/

export function noAccount(error) {
  return NO_ACCOUNT.test(String(error || '').trim())
}

export const list = (xs) => (xs.length < 2 ? xs.join('') : `${xs.slice(0, -1).join(', ')} and ${xs[xs.length - 1]}`)

const named = (data, state) => (data?.sites || []).filter((s) => s?.account === state).map((s) => s.name)
export const have = (data) => named(data, 'yes')
export const missing = (data) => named(data, 'no')
export const unseen = (data) => named(data, 'unknown')

// A cluster's line: what it says about you.
export function accountWords(site) {
  if (site?.account === 'yes') return 'you have an account'
  if (site?.account === 'no') return 'no account for you yet'
  return "nomad hasn't seen you there yet"
}

// How to get an account: {text, to?, label?}; null without an answer. team: the computing
// center's name ([support] team; fix 134).
export function askFor(ask, team) {
  if (!ask) return null
  if (ask.how === 'request') {
    return { text: 'You can ask for it yourself: on My lab, under Members, choose Ask for accounts.',
             to: '/lab?tab=members', label: 'Open My lab' }
  }
  // nomad 1.76.0: where people ask for their own account, their PI approving it.
  if (ask.how === 'self') {
    return { text: 'You can ask for one here: your PI approves it, then Research Computing makes it.',
             to: '/accounts', label: 'Ask for an account' }
  }
  if (ask.how === 'pi') {
    const labs = (ask.labs || []).filter(Boolean)
    return { text: `Ask ${labs.length ? `the PI of ${list(labs)}` : "your lab's PI"} to ask for one for you: `
                   + 'they do it on their My lab page here.' }
  }
  return { text: `Ask ${team || 'Research Computing'} for one${ask.email ? ` (${ask.email})` : ''}.`,
           to: '/help?about=account', label: 'Ask' }
}
