'use client'
import { usePrivateMoney } from '@/hooks/usePrivateMoney'

/** Why the EPF figures are lower than the passbook's: the pension share (EPS) is not counted. */
export function PensionNote({ amount }: { amount: number | null | undefined }) {
  const { formatINR } = usePrivateMoney()
  if (!amount) return null
  return (
    <p className="text-xs text-tertiary">
      Pension (EPS): <span className="font-mono text-secondary">{formatINR(amount)}</span> paid in, shown in the EPFO passbook but not
      counted here or in net worth, returns and goals. It pays a monthly pension later and is not a balance you can withdraw.
    </p>
  )
}
