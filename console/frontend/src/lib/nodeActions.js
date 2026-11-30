// Draining a node and resuming it from the Console (fix 85, nomad 1.31): what
// the page needs besides the requests. Pure, so it can be tested.

export const REASON_MAX = 200

// Why a note can't be sent (nomad's own rule: one line of printable
// characters, at most 200, without " or \), or null.
export function reasonProblem(text) {
  const t = String(text ?? '').trim()
  if (!t) return 'Say why.'
  if (t.length > REASON_MAX) return `At most ${REASON_MAX} characters.`
  // Python's isprintable(): no control, format or unassigned characters, no
  // line or paragraph breaks, no spaces but the plain one.
  if (/[\p{C}\p{Zl}\p{Zp}]|[^\S ]/u.test(t)) return 'One line, without tabs or control characters.'
  if (/["\\]/.test(t)) return 'Without " or \\.'
  return null
}

// Which of drain and resume fit a node in this state (as last collected: it
// may have changed since, and the dry run says what Slurm has now).
export function fitting(state) {
  const s = String(state || '').toUpperCase()
  if (!s) return { drain: true, resume: true }
  const out = /DRAIN|DOWN|FAIL/.test(s)
  return { drain: !/DRAIN/.test(s), resume: out }
}

// The site's answer: the JSON nomad printed, or { error } in words.
export function answerOf(run) {
  if (!run) return { error: 'No answer.' }
  const text = String(run.output || '').trim()
  if (text.startsWith('{')) {
    try {
      const a = JSON.parse(text)
      if (a && typeof a === 'object') return a
    } catch { /* not JSON: said below */ }
  }
  if (run.error) {
    return { error: /no action called 'node\.(drain|resume)'/.test(run.error)
      ? `${run.site || 'The site'} has a nomad older than 1.31: upgrade it there first.`
      : run.error }
  }
  if (run.timed_out) return { error: 'The site did not answer in time.' }
  const err = String(run.errors || '').trim().split('\n').filter(Boolean).pop()
  return { error: err || text || `The site answered nothing (exit ${run.exit_code ?? '?'}).` }
}

// A command line as a person would type it (shown, never run).
export function commandText(argv) {
  return (argv || []).map((w) => (/^[A-Za-z0-9_./=:,@%+-]+$/.test(w) ? w : `'${String(w).replace(/'/g, "'\\''")}'`)).join(' ')
}

// "MIXED+DRAIN" in words.
export function stateWords(n) {
  if (!n) return 'unknown'
  const flags = n.flags || []
  const base = String(n.base || '').toUpperCase()
  let w
  if (flags.includes('DRAIN')) {
    w = ['ALLOCATED', 'ALLOC', 'MIXED', 'COMPLETING'].includes(base) ? 'draining, its jobs still running'
      : base === 'DOWN' ? 'drained and down' : 'drained'
  } else {
    w = base === 'DOWN' ? 'down' : base.toLowerCase() || 'unknown'
  }
  if (flags.includes('NOT_RESPONDING')) w += ', not responding'
  return w
}

// What is to happen, in a sentence.
export function whatHappens(a) {
  if (!a) return ''
  if (a.what === 'drain') {
    const n = a.jobs_running
    return n ? `No new job starts on ${a.node}; the ${n === 1 ? 'job' : `${n} jobs`} running there run${n === 1 ? 's' : ''} to the end.`
      : `No new job starts on ${a.node}; nothing runs there now.`
  }
  return `${a.node} takes jobs again${a.before?.reason ? ', and its reason goes' : ''}.`
}
