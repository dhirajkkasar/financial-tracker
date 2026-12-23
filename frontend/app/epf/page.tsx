'use client'
import { useState } from 'react'
import { useAssetsWithReturns } from '@/hooks/useAssetsWithReturns'
import { useOverview } from '@/hooks/useOverview'
import { HoldingsTable } from '@/components/domain/HoldingsTable'
import { PensionNote } from '@/components/domain/PensionNote'
import { AssetSummaryCards } from '@/components/ui/AssetSummaryCards'

export default function EpfPage() {
  const [activeOnly, setActiveOnly] = useState(true)
  const { assets, loading } = useAssetsWithReturns('EPF', activeOnly)
  const { data: summary, loading: summaryLoading } = useOverview(['EPF'])

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-semibold text-primary">EPF</h1>
        <button
          onClick={() => setActiveOnly((v) => !v)}
          className={`rounded-lg border px-3 py-1.5 text-xs font-medium transition-colors ${
            activeOnly
              ? 'border-border bg-card text-secondary hover:text-primary'
              : 'border-accent/40 bg-accent/10 text-accent'
          }`}
        >
          {activeOnly ? 'Show Inactive' : 'Hide Inactive'}
        </button>
      </div>
      <AssetSummaryCards data={summary} loading={summaryLoading} />
      {!loading && <PensionNote amount={assets.reduce((sum, a) => sum + (a.pension_contributed ?? 0), 0)} />}
      <div className="rounded-xl border bg-card p-5 shadow-card">
        <HoldingsTable assets={assets} loading={loading} />
      </div>
    </div>
  )
}
