import { FamilyCard, MissingFamilyCard } from '@/types'
import { CARD_KINDS } from '@/constants/familyInfo'

const DATE = /\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b|\b\d{4}-\d{2}-\d{2}\b/g

export const isLink = (value: string) => /^https?:\/\/\S+$/i.test(value.trim())

/** Numbers and sign-in names: what private mode hides, and what is worth copying. */
export function isIdentifier(name: string, value: string): boolean {
  if (isLink(value)) return false
  return /\d{4}/.test(value.replace(DATE, '').replace(/[\s-]/g, '')) || /\S@\S/.test(value) || /login|user ?id|last 4/i.test(name)
}

/** Usual fields this card does not have yet. "Customer ID / Login" counts as having "Customer ID". */
export function missingFields(card: FamilyCard): string[] {
  const written = Object.entries(card.fields ?? {})
    .filter(([, value]) => String(value).trim())
    .map(([name]) => name.toLowerCase())
  return CARD_KINDS[card.category].fields.filter((f) => !written.some((w) => w.includes(f.toLowerCase())))
}

export function matchesSearch(card: FamilyCard, owner: string, query: string): boolean {
  const text = [card.label, owner, CARD_KINDS[card.category].label, card.notes ?? '',
    ...Object.entries(card.fields ?? {}).flat()].join(' ').toLowerCase()
  return query.toLowerCase().split(/\s+/).every((word) => text.includes(word))
}

/** How to start a card for a holding: named after it, except shares, which go on a card named after their broker. */
export function startCard(gap: MissingFamilyCard) {
  const share = gap.category === 'ACCOUNT' && !CARD_KINDS.ACCOUNT.names.includes(gap.holding)
  return {
    category: gap.category,
    member_id: gap.member_id,
    ...(share ? { fields: { Holds: gap.holding } } : { label: gap.holding }),
  }
}
