import { usePrivateMode } from '@/context/PrivateModeContext'
import { formatINR, formatINR2, formatINRShort, withSign } from '@/lib/formatters'

const MASK = '•••••'
const masked = () => MASK

/** Rupee formatters that show dots while amounts are hidden. */
export function usePrivateMoney() {
  const { isPrivate } = usePrivateMode()
  if (isPrivate) return { formatINR: masked, formatINR2: masked, short: masked, signed: masked, signedShort: masked }
  return {
    formatINR,
    formatINR2,
    short: formatINRShort,
    signed: (n: number) => withSign(n, formatINR),
    signedShort: (n: number) => withSign(n, formatINRShort),
  }
}

export type Money = ReturnType<typeof usePrivateMoney>
