'use client'
import { useMembers } from '@/context/MemberContext'
import { useQuery } from '@/hooks/useQuery'

/** Data that follows the member selector; waits until the members are known. See useQuery for `key`. */
export function useMemberQuery<T>(load: (memberIds: number[]) => Promise<T>, initial: T, key = '') {
  const { selectedMemberIds, loading } = useMembers()
  return useQuery<T>(() => load(selectedMemberIds), initial, `${selectedMemberIds.join(',')}|${key}`, !loading)
}
