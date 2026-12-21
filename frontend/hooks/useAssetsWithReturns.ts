'use client'
import { useState, useEffect } from 'react'
import { api } from '@/lib/api'
import { Asset, AssetType, ReturnResult } from '@/types'
import { useMembers } from '@/context/MemberContext'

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
  price_is_stale?: boolean | null
  price_fetched_at?: string | null
}

export function useAssetsWithReturns(type?: AssetType | AssetType[], activeOnly = true) {
  const [assets, setAssets] = useState<AssetWithReturns[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const { selectedMemberIds } = useMembers()
  const memberKey = selectedMemberIds.join(',')

  // Stable key: inline array literals (e.g. ['FD', 'RD']) get a new identity
  // every render — joining + sorting keeps the effect from refetching in a loop.
  const typeKey = Array.isArray(type) ? [...type].sort().join(',') : (type ?? '')

  // activeOnly=true → send active=true (filter to active only)
  // activeOnly=false → omit active param (backend returns all assets)
  const activeParam = activeOnly ? true : undefined

  useEffect(() => {
    setLoading(true)
    setError(null)
    const types = Array.isArray(type) ? type : type ? [type] : [undefined as AssetType | undefined]

    // N+1 note: assets are listed per type, then one bulk /returns/bulk call
    // covers all assets — no per-asset round trips. Promise.all fans out the
    // per-type list calls concurrently; no backend change needed.
    Promise.all(types.map((t) => api.assets.list({ type: t, active: activeParam, member_ids: selectedMemberIds })))
      .then((results) => results.flat())
      .then(async (assetList) => {
        if (assetList.length === 0) {
          setAssets([])
          return
        }
        const ids = assetList.map((a) => a.id)
        let returnsMap: Record<number, ReturnResult> = {}
        try {
          const bulk = await api.returns.bulk(ids)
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
            price_is_stale: r?.price_is_stale ?? undefined,
            price_fetched_at: r?.price_fetched_at ?? undefined,
          }
        })
        mapped.sort((a, b) => (b.current_value ?? -Infinity) - (a.current_value ?? -Infinity))
        setAssets(mapped)
      })
      .catch((e: Error) => setError(e.message))
      .finally(() => setLoading(false))
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [typeKey, activeParam, memberKey])

  return { assets, loading, error }
}
