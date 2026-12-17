// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// The Console's pages under /demo (1.87.0): a hub's visitor's own demo, which
// the hub's Console passes on (nomad.console.demo_visits) at the same address
// as the real Console. Imported first (main.jsx), this makes the pages work
// there: their API calls go to /demo/api, the router's paths start at /demo,
// and what they keep in this browser (the sign-in above all) is kept under
// other names, apart from the real Console's.

export const BASE = typeof window !== 'undefined' && /^\/demo(\/|$)/.test(window.location.pathname) ? '/demo' : ''

// A path of the pages, where they are: /settings is /demo/settings under /demo.
export const here = (path, base = BASE) =>
  base && typeof path === 'string' && path.startsWith('/') && !path.startsWith('//') &&
  path !== base && !path.startsWith(`${base}/`) ? base + path : path

// This page's path within the pages: /demo/display is /display.
export const route = (pathname = window.location.pathname, base = BASE) =>
  (base && pathname.startsWith(base) ? pathname.slice(base.length) || '/' : pathname)

// What the pages keep under a name of theirs (nomad_token, nomad_user, …) is
// kept under demo:… in the demo.
export const kept = (key, base = BASE) => (base && typeof key === 'string' && key.startsWith('nomad') ? `demo:${key}` : key)

if (BASE) {
  const fetchFirst = window.fetch.bind(window)
  window.fetch = (input, init) =>
    fetchFirst(typeof input === 'string' && (input === '/api' || input.startsWith('/api/')) ? BASE + input : input, init)
  for (const name of ['getItem', 'setItem', 'removeItem']) {
    const was = Storage.prototype[name]
    Storage.prototype[name] = function keptApart(key, ...rest) { return was.call(this, kept(key), ...rest) }
  }
}
