'use client'
import { api } from '@/lib/api'
import { AssetTypeBreakdownEntry } from '@/types'
import { useMemberQuery } from '@/hooks/useMemberQuery'

export function useBreakdown() {
  const { data, loading, error } = useMemberQuery<AssetTypeBreakdownEntry[]>(
    (memberIds) => api.returns.breakdown(memberIds).then((r) => r.breakdown), [])
  return { breakdown: data, loading, error }
}
