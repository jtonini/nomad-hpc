import test from 'node:test'
import assert from 'node:assert/strict'
import {
  STEPS, consoleAt, earlierLines, firstAnswers, fixLine, here, keyFromHash, markOf, matchesFor,
  notReady, peopleOf,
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

test("the Console's own address, when the setup ran beside it (1.85.0)", () => {
  assert.equal(consoleAt('http://localhost:8001', 8000), 'http://localhost:8000')
  assert.equal(consoleAt('http://localhost:8000/', 8000), 'http://localhost:8000')
  assert.equal(consoleAt('http://localhost:8000', undefined), 'http://localhost:8000')
  assert.equal(consoleAt('http://127.0.0.1:8001', '8002'), 'http://127.0.0.1:8002')
})

test('what was there before, line by line (1.85.0)', () => {
  assert.deepEqual(earlierLines(null, 'x'), [])
  const lines = earlierLines({
    config: 'lab', lab: 'Smith Lab', written: '2026-12-01 14:03', left_out: ['[usernames]'],
    roles: [['kim', 'operator']], db: 'smithlab.db', db_size: '3.1 MB', console_port: 8000,
    console_up: true, demo: '/home/pat/nomad-demo',
  }, '/home/pat/.config/nomad/nomad.toml')
  assert.equal(lines.length, 6)
  assert.match(lines[0], /^Smith Lab's settings from 2026-12-01 14:03: replaced only when you write/)
  assert.match(lines[1], /\[usernames\]/)
  assert.match(lines[2], /kim \(operator\)/)
  assert.match(lines[3], /smithlab\.db, 3\.1 MB\): kept, and read on/)
  assert.match(lines[4], /port 8000: it keeps running while you set up/)
  assert.match(lines[5], /nomad-demo: apart from this/)
  assert.deepEqual(earlierLines({ config: '', demo: '/home/pat/nomad-demo', left_out: [], roles: [] }, 'x').length, 1)
  assert.match(earlierLines({ config: 'lab', console_port: 8000, console_up: false }, 'x')[1], /starts again on port 8000/)
})

test('a second setup starts from the first one too (1.85.0)', () => {
  const hello = {
    user: 'pat', host: 'labws1.example.edu',
    earlier: { lab: 'Smith Lab', email: 'pat@example.edu', machines: ['labws1', 'labws9'],
               nas: [['nas7', 'synology', ['/volume2']]] },
  }
  const a = firstAnswers({ lab_name: '', defaults: { machines: ['labws2'], nas: [], nas_kinds: {} } }, hello)
  assert.equal(a.name, 'Smith Lab')
  assert.equal(a.email, 'pat@example.edu')
  assert.deepEqual(a.machines, ['labws2', 'labws9'])            // not this machine
  assert.deepEqual(a.nas, ['nas7'])
  assert.deepEqual(a.nas_kinds, { nas7: ['synology', ['/volume2']] })
  // what it finds now wins for a name it found
  const found = firstAnswers({ lab_name: 'Smith Lab (found)', defaults: { nas: ['nas7'], nas_kinds: { nas7: ['zfs', []] } } }, hello)
  assert.equal(found.name, 'Smith Lab (found)')
  assert.deepEqual(found.nas_kinds, { nas7: ['zfs', []] })
  assert.equal(firstAnswers({}, { user: 'pat' }).name, '')
})
