import { Suspense } from 'react'
import { NAV_GROUPS } from '@/constants'
import { TabNavClient } from './TabNavClient'

export function TabNav() {
  return (
    <nav className="print:hidden border-b border-border bg-card" style={{ boxShadow: '0 1px 0 0 var(--border)' }}>
      <div className="mx-auto max-w-7xl px-4">
        <Suspense fallback={<div className="h-11" />}>
          <TabNavClient groups={NAV_GROUPS} />
        </Suspense>
      </div>
    </nav>
  )
}
