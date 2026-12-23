'use client'
import { api } from '@/lib/api'
import { AssetType, OverviewReturns } from '@/types'
import { useMemberQuery } from '@/hooks/useMemberQuery'

export function useOverview(types?: AssetType[]) {
  return useMemberQuery<OverviewReturns | null>(
    (memberIds) => api.returns.overview(types, memberIds), null, types ? [...types].sort().join(',') : '')
}
