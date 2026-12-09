// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// Admin > Shell (nomad 1.69.0): what the page says of each machine, the time a
// shell has left, the keys a phone lacks, and where the terminal connects.
// The server decides everything; these only word it.

// What a machine said of your key (GET /api/admin/shell/status), in words.
// tone: ok | warn | bad | muted (the badge also has a word, never colour alone).
export const STATES = {
  ready: { label: 'Ready', tone: 'ok', help: 'This machine takes your key.' },
  not_set_up: {
    label: 'Not set up', tone: 'warn',
    help: "Your key isn't on this machine yet. The install kit puts it there (staff run it once for you).",
  },
  host_key_unknown: {
    label: 'Not known here', tone: 'warn',
    help: "The hub doesn't know this machine's host key yet, so it won't connect. The install kit adds it.",
  },
  host_key_changed: {
    label: 'Host key changed', tone: 'bad',
    help: "This machine's host key isn't the one the hub knows. Nothing is sent to it until staff find out why.",
  },
  unreachable: { label: 'No answer', tone: 'muted', help: "The machine didn't answer the hub just now." },
  no_key: { label: 'No key', tone: 'muted', help: 'Set up your key first.' },
  no_ssh: { label: 'No ssh', tone: 'bad', help: "ssh isn't installed on the hub." },
}

export function stateOf(answer) {
  if (!answer || typeof answer !== 'object') return null
  if (answer.state === 'unknown') {
    const jump = STATES[answer.jump] || STATES.unreachable
    const at = String(answer.jump_at || 'the jump')
    if (answer.jump === 'ready') {
      return { label: `${at}: ready`, tone: 'muted',
        help: `The hub can only ask ${at}, which it goes through: that one takes your key. ` +
              'This machine answers when a shell opens.' }
    }
    return { label: `${at}: ${jump.label.toLowerCase()}`, tone: jump.tone === 'ok' ? 'muted' : jump.tone,
      help: `The hub goes through ${at} to reach this machine. ${jump.help}` }
  }
  return STATES[answer.state] || STATES.unreachable
}

// "3 h 12 min", "8 min", "less than a minute" (ms).
export function timeLeft(ms) {
  if (!Number.isFinite(ms) || ms <= 0) return 'no time'
  const minutes = Math.floor(ms / 60000)
  if (minutes < 1) return 'less than a minute'
  const h = Math.floor(minutes / 60)
  const m = minutes % 60
  if (!h) return `${m} min`
  return m ? `${h} h ${m} min` : `${h} h`
}

// The keys a phone's keyboard lacks, as the terminal sends them; and Paste
// (1.75.0), which a phone can't do in the terminal itself (press and hold
// doesn't offer it there): the clipboard, or a box to paste into.
export const PHONE_KEYS = [
  { label: 'Paste', paste: true, name: 'Paste' },
  { label: 'Esc', send: '\x1b', name: 'Escape' },
  { label: 'Tab', send: '\t', name: 'Tab' },
  { label: 'Ctrl', ctrl: true, name: 'Control (then a letter)' },
  { label: '←', send: '\x1b[D', name: 'Left' },
  { label: '↑', send: '\x1b[A', name: 'Up' },
  { label: '↓', send: '\x1b[B', name: 'Down' },
  { label: '→', send: '\x1b[C', name: 'Right' },
  { label: '|', send: '|', name: 'Pipe' },
  { label: '~', send: '~', name: 'Tilde' },
  { label: '/', send: '/', name: 'Slash' },
  { label: '-', send: '-', name: 'Dash' },
]

// What Ctrl plus what was typed sends: Ctrl-C is \x03. Anything that has no
// control form goes as typed.
export function withCtrl(text) {
  if (typeof text !== 'string' || text.length !== 1) return text
  const c = text.toUpperCase().charCodeAt(0)
  if (c >= 64 && c <= 95) return String.fromCharCode(c - 64)      // @ A-Z [ \ ] ^ _
  if (text === '?') return '\x7f'
  return text
}

// What a paste sends (1.75.0): the text as copied, with Windows line endings
// made the terminal's; nothing when there is nothing to send.
export function pasteText(text) {
  if (typeof text !== 'string') return ''
  return text.replace(/\r\n/g, '\n')
}

// The terminal's connection, on this page's own address.
export function wsUrl(loc) {
  const scheme = loc.protocol === 'https:' ? 'wss:' : 'ws:'
  return `${scheme}//${loc.host}/api/admin/shell/ws`
}

// A refusal's words: FastAPI's detail, a string or { code, text }.
export function detailOf(body, status) {
  const d = body?.detail
  if (typeof d === 'string') return { text: d }
  if (d && typeof d === 'object' && typeof d.text === 'string') return { text: d.text, code: d.code }
  return { text: `The Console answered ${status}.` }
}

// Scrolling with a finger (nomad 1.69.1): xterm.js has no touch scrolling on
// phones, so the page does it. How many lines a swipe of dy pixels moves, with
// what is left over kept for the next move. A finger moving down (dy > 0)
// pulls earlier lines into view.
export function swipeLines(carry, dy, cellHeight) {
  if (!(cellHeight > 0) || !Number.isFinite(dy)) return { lines: 0, carry: 0 }
  const total = (Number.isFinite(carry) ? carry : 0) + dy
  const lines = Math.trunc(total / cellHeight) || 0     // never -0
  return { lines, carry: total - lines * cellHeight }
}

// A full-screen program (less, top, an editor) has no scrollback: a swipe
// sends it arrow keys instead, as a mouse wheel does in a desktop terminal.
// lines > 0: earlier (up). At most 30 at once, so a flick can't flood it.
export function arrowsFor(lines, applicationCursor) {
  const n = Math.min(Math.abs(Math.trunc(lines)) || 0, 30)
  if (!n) return ''
  const key = lines > 0 ? 'A' : 'B'
  return (applicationCursor ? `\x1bO${key}` : `\x1b[${key}`).repeat(n)
}
