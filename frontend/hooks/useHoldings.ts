'use client'
import { api } from '@/lib/api'
import { AssetType, HoldingsResponse } from '@/types'
import { useMemberQuery } from '@/hooks/useMemberQuery'
import { useQuery } from '@/hooks/useQuery'

/** Every holding of the selected members, open and closed, with the totals by type, class and owner. */
export function useHoldings(types?: AssetType[]) {
  return useMemberQuery<HoldingsResponse | null>((memberIds) => api.returns.holdings(types, memberIds), null, types?.join(',') ?? '')
}

/** Open holdings of the whole household, whoever is selected: goals count them all. */
export function useHouseholdHoldings() {
  const { data, loading, error, reload } = useQuery<HoldingsResponse | null>(() => api.returns.holdings(), null)
  return { holdings: (data?.holdings ?? []).filter((h) => h.is_active), loading, error, reload }
}
