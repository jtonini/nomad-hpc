// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// What the menu holds for whoever is signed in (fix 54): whether they lead a
// lab, teach a course, and whether there is any cloud to show. Asked once
// per page load and shared by the Sidebar, the Header and Search; the course
// answer is asked again after an answer on the courses page.
import { useEffect, useMemo, useState } from 'react'
import { useLocation } from 'react-router-dom'
import { currentUser, isAdmin, isStaff, roleOf } from '@/lib/session'
import { menuFor, placeTracker } from '@/lib/nav'

const json = (url) => fetch(url).then((r) => (r.ok ? r.json() : null)).catch(() => null)

let asked = null
// After an answer on the courses page: asked again (once, however many
// parts of the page hold the menu), and each is told.
const told = new Set()
if (typeof window !== 'undefined') {
  window.addEventListener('nomad:courses-changed', () => {
    asked = null
    for (const tell of told) tell()
  })
}
function ask() {
  if (!asked) {
    const staff = isStaff()
    asked = Promise.all([
      // Does this viewer lead a lab? The server works it out from nomad's rules.
      // Staff too (fix 67): the labs they lead themselves, for their PI view.
      json('/api/diagnostics/scope'),
      json('/api/v1/course?brief=true'),
      staff ? json('/api/cloud/summary') : null,
      // Whether Submit a job is open to them (fix 122: [console] submit).
      staff ? null : json('/api/submit/open'),
      // Research computing's policies (fix 129): Help > Policies once there is one.
      staff ? null : json('/api/policies'),
      // The computing center's name for Ask (fix 134: [support] team in nomad.toml).
      json('/api/help/config'),
      // Whether My files is open to them, on some cluster (fix 135: [console.files]).
      json('/api/files/config'),
      // Admin > Shell, where [console.shell] turns it on (nomad 1.69.0): administrators only.
      isAdmin() ? json('/api/admin/shell') : null,
      // My accounts (nomad 1.76.0): where people ask for their own, or theirs is asked for.
      staff ? null : json('/api/v1/lab/accounts/mine?brief=true'),
    ]).then(([scope, course, cloud, open, policies, help, files, shell, accounts]) => ({
      // Every lab they see as its PI does; of those, the ones they lead and
      // the ones they are a research assistant of (fix 59).
      labs: staff ? [] : (scope?.labs || []),
      ownLeads: staff ? (scope?.own_leads || []) : [],
      led: scope?.led || scope?.labs || [],
      assists: scope?.assists || [],
      hasCourse: Boolean(course?.enabled && (staff || (course.teaches || []).length > 0 || course.questions > 0)),
      teaches: Boolean(course?.enabled && (course.teaches || []).length > 0),
      hasCloud: Boolean(cloud && (cloud.instances?.length > 0 || cloud.total_instances > 0)),
      submit: staff || Boolean(open?.me),
      // How many workstations and storage areas their labs have (fix 123): a
      // lab with none has no such page. null: not said (an older Console).
      labWorkstations: staff ? null : (scope?.workstations ?? null),
      labStorage: staff ? null : (scope?.storage ?? null),
      policies: staff ? null : (policies?.policies?.length || 0),
      team: (help && help.available !== false && help.team) || null,
      files: Boolean(files?.available && files.may && files.clusters?.length),
      shell: Boolean(shell?.enabled),
      accounts: Boolean(accounts?.ask || accounts?.any),
    }))
  }
  return asked
}

// For tests and sign-out: ask again next time.
export function forgetMenu() { asked = null }

export function useMenuFacts() {
  const [facts, setFacts] = useState({ labs: [], led: [], assists: [], ownLeads: [], hasCourse: false, teaches: false, hasCloud: false, submit: false, ready: false })
  useEffect(() => {
    let live = true
    const load = () => ask().then((f) => { if (live) setFacts({ ...f, ready: true }) })
    load()
    told.add(load)
    return () => { live = false; told.delete(load) }
  }, [])
  return facts
}

export function useMenu() {
  const facts = useMenuFacts()
  const user = currentUser()
  const role = roleOf(user)
  const me = user?.username || ''
  const sections = useMemo(() => menuFor({
    role, me, hasLab: facts.labs.length > 0, leadsLab: facts.led.length > 0,
    hasCourse: facts.hasCourse, hasCloud: facts.hasCloud, submit: facts.submit,
    labWorkstations: facts.labWorkstations, labStorage: facts.labStorage, policies: facts.policies,
    team: facts.team, files: facts.files, shell: facts.shell, accounts: facts.accounts,
  }), [role, me, facts.labs.length, facts.led.length, facts.hasCourse, facts.hasCloud, facts.submit,
      facts.labWorkstations, facts.labStorage, facts.policies, facts.team, facts.files, facts.shell, facts.accounts])
  return { sections, facts }
}

// Where you are in the menu (fix 57): one tracker for the page, so the
// Sidebar, the Header and a family's tabs agree, and you stay in the family
// whose link you followed (lib/nav.js placeTracker).
const tracker = placeTracker()
export function followPlace(label, to) { tracker.followed(label, to) }

export function useHere() {
  const { sections, facts } = useMenu()
  const { pathname, search } = useLocation()
  return { sections, facts, here: tracker.here(sections, pathname, search) }
}

// The computing center's name (fix 134: [support] team in nomad.toml), for Ask.
export function useTeam() {
  return useMenuFacts().team || 'Research Computing'
}

// Whether Submit a job, and so each job's Run it again, is open to this
// person (fix 122): staff always; everyone else when nomad.toml says so.
export function useSubmitOpen() {
  const facts = useMenuFacts()
  return isStaff() || facts.submit
}
