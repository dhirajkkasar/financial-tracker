'use client'
import { api } from '@/lib/api'
import { Asset, AssetType } from '@/types'
import { useMemberQuery } from '@/hooks/useMemberQuery'

export function useAssets(type?: AssetType, active = true) {
  const { data, loading, error } = useMemberQuery<Asset[]>(
    (memberIds) => api.assets.list({ type, active, member_ids: memberIds }), [], `${type}|${active}`)
  return { assets: data, loading, error }
}
