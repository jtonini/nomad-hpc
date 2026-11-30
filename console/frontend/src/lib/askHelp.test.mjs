import { test } from 'node:test'
import assert from 'node:assert/strict'
import { askLabel, contextQuery, emailNote, fromQuery, lastWords, problem, sideWords, stateWords, teamOf } from './askHelp.js'

test('fix 134: the center is the site\'s, with a plain default', () => {
  assert.equal(teamOf({ team: 'Helpdesk' }), 'Helpdesk')
  assert.equal(teamOf({}), 'Research Computing')
  assert.equal(teamOf(null), 'Research Computing')
  assert.equal(askLabel('Helpdesk'), 'Ask Helpdesk')
  assert.equal(askLabel(), 'Ask Research Computing')
})

test('fix 134: the address chooses what it is about', () => {
  const q = fromQuery(new URLSearchParams('job=123&site=hpc1&submit=2026-11-17T10:00:00&from=/edu/explain?x=1'))
  assert.deepEqual(q, { about: 'job', job: '123', site: 'hpc1', submit: '2026-11-17T10:00:00',
                        page: '/edu/explain?x=1', request: null })
  assert.equal(fromQuery(new URLSearchParams('about=storage')).about, 'storage')
  assert.equal(fromQuery(new URLSearchParams('about=weather')).about, null)
  assert.equal(fromQuery(new URLSearchParams('from=//evil.example')).page, null)
  assert.equal(fromQuery(new URLSearchParams('request=42')).request, 42)
  assert.equal(fromQuery(new URLSearchParams('request=x')).request, null)
})

test('fix 134: what is asked for the parts', () => {
  assert.equal(contextQuery({ about: 'job', job: '123', site: 'hpc1', page: '/home' }),
               'job_id=123&site=hpc1&page=%2Fhome')
  assert.equal(contextQuery({ about: 'storage' }), 'storage=true')
  assert.equal(contextQuery({ about: 'other', job: '123' }), '')
})

test('fix 134: what is wrong before sending, and the words of a request', () => {
  assert.match(problem({ subject: '', message: 'x' }), /few words/)
  assert.match(problem({ subject: 'x', message: ' ' }), /what happened/)
  assert.match(problem({ subject: 'x', message: 'x', about: 'job' }), /Pick the job/)
  assert.equal(problem({ subject: 'x', message: 'x', about: 'job', job: '1' }), null)
  assert.equal(stateWords('open', 'Helpdesk'), 'Waiting for Helpdesk')
  assert.equal(sideWords({ side: 'staff', by: 'lee' }, 'amy', 'Helpdesk'), 'Helpdesk')
  assert.equal(sideWords({ side: 'person', by: 'amy' }, 'amy', 'Helpdesk'), 'You')
  assert.equal(sideWords({ side: 'note', by: 'lee' }, 'amy', 'Helpdesk'), 'Note (staff only)')
  assert.equal(emailNote('sent', 'you'), null)
  assert.match(emailNote('not sent: no sender', 'you'), /wasn't sent \(no sender\)/)
  assert.match(lastWords({ last_side: 'staff', last_by: 'lee', last_at: '2026-11-17T14:05:00' }, 'amy', 'Helpdesk'),
               /^Helpdesk, 17 Nov/)
})
