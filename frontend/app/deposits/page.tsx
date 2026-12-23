'use client'
import { useState, useEffect } from 'react'
import { useAssetsWithReturns } from '@/hooks/useAssetsWithReturns'
import { useOverview } from '@/hooks/useOverview'
import { HoldingsTable } from '@/components/domain/HoldingsTable'
import { AssetSummaryCards } from '@/components/ui/AssetSummaryCards'
import { ErrorBanner } from '@/components/ui/ErrorBanner'
import { api } from '@/lib/api'
import type { AssetWithReturns } from '@/hooks/useAssetsWithReturns'

export default function DepositsPage() {
  const [activeOnly, setActiveOnly] = useState(true)
  const { assets, loading, error } = useAssetsWithReturns(['FD', 'RD'], activeOnly)
  const { data: summary, loading: summaryLoading, error: summaryError } = useOverview(['FD', 'RD'])

  const [enriched, setEnriched] = useState<(AssetWithReturns & {
    start_date?: string
    maturity_date?: string
    interest_rate_pct?: number
    fd_type?: string
  })[]>([])

  useEffect(() => {
    if (assets.length === 0) {
      // eslint-disable-next-line react-hooks/set-state-in-effect -- clear stale enrichment when the asset list empties
      setEnriched([])
      return
    }
    // Batch N+1: one fd-detail request per asset, fanned out concurrently via
    // Promise.all. Volumes here are small (tens of deposits); if this ever
    // grows, add a backend bulk fd-detail endpoint instead.
    let current = true
    Promise.all(
      assets.map((a) =>
        api.fdDetail.get(a.id).then((fd) => ({
          ...a,
          start_date: fd.start_date,
          maturity_date: fd.maturity_date,
          interest_rate_pct: fd.interest_rate_pct,
          fd_type: fd.fd_type,
        })).catch(() => a)
      )
    ).then((list) => { if (current) setEnriched(list) })
    return () => { current = false }
  }, [assets])

  const pageError = error ?? summaryError

  return (
    <div className="space-y-6">
      {pageError && <ErrorBanner message={pageError} />}
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-semibold text-primary">Deposits</h1>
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
      <div className="rounded-xl border bg-card p-5 shadow-card">
        <HoldingsTable assets={enriched.length > 0 ? enriched : assets} loading={loading} variant="fd-tax" />
      </div>
    </div>
  )
}
