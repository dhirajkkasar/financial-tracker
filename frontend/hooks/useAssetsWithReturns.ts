'use client'
import { api } from '@/lib/api'
import { Asset, AssetType, ReturnResult } from '@/types'
import { useMemberQuery } from '@/hooks/useMemberQuery'

export interface AssetWithReturns extends Asset {
  total_invested?: number
  current_value?: number
  gain?: number          // absolute_return decimal (e.g. 0.15 = 15%)
  xirr?: number | null
  alltime_pnl?: number | null
  total_units?: number | null
  avg_price?: number | null
  st_unrealised_gain?: number | null
  lt_unrealised_gain?: number | null
  st_realised_gain?: number | null
  lt_realised_gain?: number | null
  taxable_interest?: number | null
  potential_tax_30pct?: number | null
  pension_contributed?: number | null
  price_is_stale?: boolean | null
  price_fetched_at?: string | null
}

// One list call per type, then one bulk call for the returns of them all
async function load(types: (AssetType | undefined)[], active: boolean | undefined, memberIds: number[]): Promise<AssetWithReturns[]> {
  const lists = await Promise.all(types.map((type) => api.assets.list({ type, active, member_ids: memberIds })))
  const assetList = lists.flat()
  if (assetList.length === 0) return []
  let returnsMap: Record<number, ReturnResult> = {}
  try {
    const bulk = await api.returns.bulk(assetList.map((a) => a.id))
    returnsMap = Object.fromEntries(bulk.returns.map((r) => [r.asset_id, r]))
  } catch {
    // returns unavailable — show assets without financial data
  }
  const mapped = assetList.map((a) => {
    const r = returnsMap[a.id]
    return {
      ...a,
      total_invested: r?.total_invested ?? undefined,
      current_value: r?.current_value ?? undefined,
      gain: r?.absolute_return ?? undefined,
      xirr: r?.xirr ?? undefined,
      alltime_pnl: r?.alltime_pnl ?? undefined,
      total_units: r?.total_units ?? undefined,
      avg_price: r?.avg_price ?? undefined,
      st_unrealised_gain: r?.st_unrealised_gain ?? undefined,
      lt_unrealised_gain: r?.lt_unrealised_gain ?? undefined,
      st_realised_gain: r?.st_realised_gain ?? undefined,
      lt_realised_gain: r?.lt_realised_gain ?? undefined,
      taxable_interest: r?.taxable_interest ?? undefined,
      potential_tax_30pct: r?.potential_tax_30pct ?? undefined,
      pension_contributed: r?.pension_contributed ?? undefined,
      price_is_stale: r?.price_is_stale ?? undefined,
      price_fetched_at: r?.price_fetched_at ?? undefined,
    }
  })
  mapped.sort((a, b) => (b.current_value ?? -Infinity) - (a.current_value ?? -Infinity))
  return mapped
}

/** activeOnly=false lists closed holdings too. */
export function useAssetsWithReturns(type?: AssetType | AssetType[], activeOnly = true) {
  const types = Array.isArray(type) ? type : [type]
  const { data, loading, error } = useMemberQuery<AssetWithReturns[]>(
    (memberIds) => load(types, activeOnly ? true : undefined, memberIds), [], `${[...types].sort().join(',')}|${activeOnly}`)
  return { assets: data, loading, error }
}
