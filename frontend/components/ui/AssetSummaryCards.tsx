'use client'
import { OverviewReturns } from '@/types'
import { StatCard } from './StatCard'
import { StatCardSkeleton } from './Skeleton'
import { usePrivateMoney } from '@/hooks/usePrivateMoney'
import { formatXIRR, formatPct } from '@/lib/formatters'

interface AssetSummaryCardsProps {
  data: OverviewReturns | null
  loading: boolean
}

export function AssetSummaryCards({ data, loading }: AssetSummaryCardsProps) {
  const { formatINR } = usePrivateMoney()
  if (loading) {
    return (
      <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-5">
        {[1, 2, 3, 4, 5].map((i) => <StatCardSkeleton key={i} />)}
      </div>
    )
  }

  const invested = data?.total_invested ?? 0
  const current = data?.total_current_value ?? 0

  // Both figures come from the backend, so this page and the home page always agree.
  const currentPnl = data?.current_pnl ?? 0
  const allTimePnl = data?.alltime_pnl ?? null

  const hasInterest = data != null && data.total_taxable_interest != null

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-5">
        <StatCard label="Invested" value={formatINR(invested)} />
        <StatCard label="Current Value" value={formatINR(current)} />
        <StatCard
          label="Current P&L"
          value={formatINR(currentPnl)}
          sub={invested > 0 ? formatPct(currentPnl / invested) : undefined}
          highlight={currentPnl >= 0 ? 'positive' : 'negative'}
        />
        <StatCard
          label="All-time P&L"
          value={allTimePnl != null ? formatINR(allTimePnl) : '—'}
          highlight={allTimePnl == null ? 'neutral' : allTimePnl >= 0 ? 'positive' : 'negative'}
        />
        <StatCard label="XIRR" value={formatXIRR(data?.xirr ?? null)} />
      </div>

      {hasInterest && (
        <div className="grid grid-cols-2 gap-4 sm:grid-cols-2">
          <StatCard
            label="Taxable Interest"
            value={data!.total_taxable_interest != null ? formatINR(data!.total_taxable_interest) : '—'}
          />
          <StatCard
            label="Est. Tax (30%)"
            value={data!.total_potential_tax != null ? formatINR(data!.total_potential_tax) : '—'}
            highlight="negative"
          />
        </div>
      )}
    </div>
  )
}
