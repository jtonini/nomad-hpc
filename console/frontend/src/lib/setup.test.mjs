import test from 'node:test'
import assert from 'node:assert/strict'
import {
  STEPS, firstAnswers, fixLine, here, keyFromHash, markOf, matchesFor, notReady, peopleOf,
  problems, signedIn, siteFor, toSend, toggled, words,
} from './setup.js'

const LOOK = {
  lab_name: 'Smith Lab',
  here: { groups: [['smithlab', ['pat', 'kim', 'jdoe']], ['staff', ['pat']]] },
  attached: ['/data'],
  machines: [
    { name: 'labws2', state: 'signs_in', kind: 'workstation' },
    { name: 'nas1', state: 'signs_in', kind: 'storage', storage: 'synology' },
    { name: 'login1', state: 'signs_in', kind: 'login', slurm: { cluster: 'orion' } },
    { name: 'labws3', state: 'needs_key', kind: '' },
    { name: 'oldbox', state: 'unknown_host', kind: '' },
    { name: 'macmini', state: 'signs_in', kind: 'mac' },
  ],
  matches: [['jdoe', 'login1', 'jd123', 'Jane Doe']],
  defaults: {
    machines: ['labws2'], ssh_user: 'pat', nas: ['nas1'], nas_kinds: { nas1: ['synology', ['/volume1']] },
    condo_host: 'psmith@login1', condo_account: 'smithlab', condo_partition: 'smith',
    mail: { host: 'localhost', port: 25, starttls: 'off' },
  },
}

test('the steps, and the key from the link', () => {
  assert.equal(STEPS[0].id, 'start')
  assert.equal(STEPS.at(-1).id, 'done')
  assert.equal(keyFromHash('#Abc_def-123456789012'), 'Abc_def-123456789012')
  assert.equal(keyFromHash('#short'), '')
  assert.deepEqual(words('kim, lee  pat,kim'), ['kim', 'lee', 'pat'])
})

test('the first answers come from what was found', () => {
  const a = firstAnswers(LOOK, { user: 'pat' })
  assert.equal(a.name, 'Smith Lab')
  assert.equal(a.group, 'smithlab')
  assert.deepEqual(a.machines, ['labws2'])
  assert.deepEqual(a.nas_kinds, { nas1: ['synology', ['/volume1']] })
  assert.equal(a.condo, true)
  assert.equal(a.condo_host, 'psmith@login1')
  assert.equal(a.mail_host, 'localhost')
  assert.deepEqual(peopleOf(LOOK, a), ['kim', 'jdoe'])
  const none = firstAnswers({}, { user: 'pat' })
  assert.equal(none.name, '')
  assert.equal(none.condo, false)
  assert.equal(none.group, '')
})

test('machines: which sign in, which need a line, how each is marked', () => {
  assert.deepEqual(signedIn(LOOK, 'workstation').map((m) => m.name), ['labws2'])
  assert.deepEqual(notReady(LOOK).map((m) => m.name), ['labws3', 'oldbox', 'macmini'])
  assert.equal(fixLine(LOOK.machines[3]), 'ssh-copy-id labws3')
  assert.equal(fixLine(LOOK.machines[4]), 'ssh oldbox')
  assert.equal(fixLine(LOOK.machines[0]), '')
  assert.deepEqual(LOOK.machines.map(markOf), ['ok', 'ok', 'ok', 'fix', 'fix', 'off'])
  assert.deepEqual(toggled(['a'], 'b', true), ['a', 'b'])
  assert.deepEqual(toggled(['a', 'b'], 'a', false), ['b'])
  assert.deepEqual(toggled(['a'], 'a', true), ['a'])
})

test('the condo: its site and its people under other usernames', () => {
  assert.equal(siteFor(LOOK, 'psmith@login1'), 'orion')
  assert.equal(siteFor(LOOK, 'pat@login9.example.edu'), 'login9')
  assert.deepEqual(matchesFor(LOOK, 'psmith@login1'), [['jdoe', 'login1', 'jd123', 'Jane Doe']])
  assert.deepEqual(matchesFor(LOOK, 'other'), [])
})

test('what is sent, and what stops a step', () => {
  const a = { ...firstAnswers(LOOK, { user: 'pat' }), usernames: [['jdoe', 'orion', 'jd123']] }
  const sent = toSend({ ...a, condo: false, email: ' pat@example.edu ' })
  assert.equal(sent.condo_host, '')
  assert.deepEqual(sent.usernames, [])
  assert.equal(sent.email, 'pat@example.edu')
  assert.equal(sent.mail_port, 25)
  assert.deepEqual(toSend({ ...a, group: '', typed: 'kim lee' }).members, ['kim', 'lee'])
  assert.deepEqual(toSend({ ...a, nas: [] }).nas_kinds, {})
  assert.deepEqual(problems('lab', { ...a, name: ' ' }), ['The lab needs a name.'])
  assert.deepEqual(problems('lab', { ...a, group: '', typed: 'kim; rm' }), ['Not usernames: kim;'])
  assert.deepEqual(problems('machines', { ...a, machines: ['ok', 'bad name'] }), ['Not machine names: bad name'])
  assert.deepEqual(problems('condo', { ...a, condo_host: 'login1; x' }), ["The cluster's login node, as USER@HOST."])
  assert.deepEqual(problems('condo', { ...a, condo: false, condo_host: 'x y' }), [])
  assert.deepEqual(problems('alerts', { ...a, email: 'pat' }), ['"pat" isn\'t an email address.'])
  assert.deepEqual(problems('alerts', a), [])
})

test('a link on this page\'s own address', () => {
  assert.equal(here('http://localhost:8000/welcome#abc', 'http://127.0.0.1:8000/'), 'http://127.0.0.1:8000/welcome#abc')
  assert.equal(here('not a link', 'x'), 'not a link')
})
