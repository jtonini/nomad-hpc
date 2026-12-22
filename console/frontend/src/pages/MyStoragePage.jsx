// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// Me > My storage (fix 54): your space on each storage server nomad reads,
// which was at the foot of My Activity (fix 49).
import { HardDrive } from 'lucide-react'
import { useApi } from '@/hooks/useApi'
import { MyCopies, MyStorage } from '@/components/StorageUse'

export function MyStoragePage() {
  const { data, loading } = useApi('/storage/me?days=30')
  return (
    <div className="space-y-6">
      <div className="flex items-center gap-3">
        <HardDrive className="h-6 w-6 text-brand-500" aria-hidden="true" />
        <h1 className="text-2xl font-semibold tracking-tight">My storage</h1>
      </div>
      <MyStorage />
      <MyCopies />
      {!loading && !data?.me && (
        <div className="rounded-lg border border-border bg-card p-8 text-center">
          <p className="text-sm text-muted-foreground">
            NØMAÐ finds no space of yours on the storage servers it reads, or none of them is read yet.
          </p>
        </div>
      )}
    </div>
  )
}
