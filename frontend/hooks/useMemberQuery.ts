'use client'
import { useEffect, useState } from 'react'
import { useMembers } from '@/context/MemberContext'

/**
 * Data that follows the member selector. Waits until the members are known, and drops an answer that a newer
 * selection has replaced: a slow one arriving late must never show one person's holdings under another.
 * `key` stands for everything else `load` depends on.
 */
export function useMemberQuery<T>(load: (memberIds: number[]) => Promise<T>, initial: T, key = '') {
  const { selectedMemberIds, loading: membersLoading } = useMembers()
  const [data, setData] = useState<T>(initial)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const memberKey = selectedMemberIds.join(',')

  useEffect(() => {
    if (membersLoading) return
    let current = true
    setLoading(true)
    setError(null)
    load(selectedMemberIds)
      .then((result) => { if (current) setData(result) })
      .catch((e: Error) => { if (current) setError(e.message) })
      .finally(() => { if (current) setLoading(false) })
    return () => { current = false }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [membersLoading, memberKey, key])

  return { data, loading, error }
}
