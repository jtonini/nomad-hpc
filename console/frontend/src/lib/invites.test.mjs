import test from 'node:test'
import assert from 'node:assert/strict'
import { inviteLink, inviteMessage, passwordProblem, tokenFromHash, untilWords } from './invites.js'

test('the link keeps its token after a #', () => {
  assert.equal(inviteLink('https://lab.example.edu/', 'Abc_def-123456789012'), 'https://lab.example.edu/welcome#Abc_def-123456789012')
  assert.equal(tokenFromHash('#Abc_def-123456789012'), 'Abc_def-123456789012')
  assert.equal(tokenFromHash('#short'), '')
  assert.equal(tokenFromHash('#bad token with spaces'), '')
  assert.equal(tokenFromHash(''), '')
})

test('what the password form says', () => {
  assert.equal(passwordProblem('', ''), '')
  assert.equal(passwordProblem('abc', ''), 'At least 12 characters (3 so far).')
  assert.equal(passwordProblem('a long password', 'a long passwrd'), "The two don't match.")
  assert.equal(passwordProblem('a long password', 'a long password'), '')
  assert.equal(passwordProblem('abcdefgh', '', 8), '')
})

test('the words around it', () => {
  assert.match(untilWords('2026-12-07T09:00:00'), /^until Mon 7 Dec, 09:00$/)
  assert.equal(untilWords('not a date'), '')
  assert.equal(inviteMessage('kim', 'https://x/welcome#t', 'until Mon 7 Dec, 09:00'),
    'kim: this link lets you set your password for the NØMAÐ Console. It works once, until Mon 7 Dec, 09:00.\nhttps://x/welcome#t')
})
