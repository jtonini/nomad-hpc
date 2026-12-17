// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// The NØMAÐ app's start page (nomad app, 1.86.0): what each part says.

// The demo, in words, from GET /api/app/demo.
export function demoWords(d) {
  const s = d?.state || 'off'
  if (s === 'ready') return 'The demo is running.'
  if (s === 'starting') return 'Making the demo and starting it: about a minute.'
  if (s === 'stopped') return 'The demo has stopped.'
  return ''
}

// The setup, in words, from GET /api/app/setup.
export function setupWords(d) {
  const s = d?.state || 'off'
  if (s === 'ready') return 'The setup is open in its own tab.'
  if (s === 'starting') return 'Starting the setup…'
  if (s === 'stopped') return 'The setup has finished.'
  return ''
}

// The ssh line that brings a lab machine's setup to this computer.
export const tunnel = (user, machine, port = 8000) =>
  `ssh -N -L ${port}:localhost:${port} ${user || 'you'}@${machine || 'labmachine'}`
