// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
//
// The size units in use (fix 136, lib/units.js): [binary, setBinary]. The
// site's default comes once from /api/branding (nomad.toml's [console]
// size_units); a person's choice is kept in this browser and holds on every
// page, in every tab.
import { useEffect, useState } from 'react'
import { binaryNow, chooseBinary, onUnits } from '@/lib/units'
import { askSite } from '@/hooks/siteSettings'

export function useBinary() {
  const [binary, setBinary] = useState(binaryNow)
  useEffect(() => {
    askSite()
    const again = () => setBinary(binaryNow())
    const off = onUnits(again)
    const other = (e) => { if (e.key === 'nomad_size_units' || e.key === null) again() }
    window.addEventListener('storage', other)
    again()
    return () => { off(); window.removeEventListener('storage', other) }
  }, [])
  return [binary, chooseBinary]
}
