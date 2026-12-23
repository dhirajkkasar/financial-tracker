'use client'
import { useState } from 'react'
import { FamilyCard } from '@/types'
import { CARD_KINDS } from '@/constants/familyInfo'
import { isIdentifier, isLink, missingFields } from '@/lib/familyInfo'
import { usePrivateMode } from '@/context/PrivateModeContext'

function CopyButton({ name, value }: { name: string; value: string }) {
  const [copied, setCopied] = useState(false)
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(value)
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    } catch {
      setCopied(false)
    }
  }
  return (
    <button onClick={copy} aria-label={`Copy ${name}`}
            className="ml-2 text-[11px] text-tertiary hover:text-accent print:hidden">
      {copied ? 'Copied' : 'Copy'}
    </button>
  )
}

function FieldValue({ name, value }: { name: string; value: string }) {
  const { isPrivate } = usePrivateMode()
  if (isLink(value)) {
    return (
      <a href={value.trim()} target="_blank" rel="noopener noreferrer" className="break-all text-accent hover:underline">
        {value}
      </a>
    )
  }
  const identifier = isIdentifier(name, value)
  return (
    <span className="min-w-0 break-words text-primary">
      {identifier && isPrivate ? '••••••' : value}
      {identifier && <CopyButton name={name} value={value} />}
    </span>
  )
}

interface Props {
  card: FamilyCard
  owner: string | null    // null when there is nobody to tell apart
  editing: boolean
  onEdit: () => void
}

export function FamilyInfoCard({ card, owner, editing, onEdit }: Props) {
  const fields = Object.entries(card.fields ?? {}).filter(([, value]) => String(value).trim())
  const toAdd = editing ? missingFields(card) : []
  return (
    <div className="break-inside-avoid rounded-xl border border-border bg-card p-4 shadow-card">
      <div className="mb-2.5 flex items-start justify-between gap-2">
        <div className="min-w-0">
          <h3 className="text-sm font-semibold text-primary">{card.label}</h3>
          <p className="text-[11px] text-tertiary">
            {[CARD_KINDS[card.category].label, owner].filter(Boolean).join(' · ')}
          </p>
        </div>
        {editing && (
          <button onClick={onEdit} aria-label={`Edit ${card.label}`}
                  className="text-xs font-medium text-accent hover:underline print:hidden">
            Edit
          </button>
        )}
      </div>
      <dl className="space-y-1 text-xs">
        {fields.map(([name, value]) => (
          <div key={name} className="flex gap-2">
            <dt className="w-28 shrink-0 text-secondary">{name}</dt>
            <dd className="min-w-0"><FieldValue name={name} value={String(value)} /></dd>
          </div>
        ))}
      </dl>
      {card.notes && <p className="mt-2 whitespace-pre-wrap text-xs text-secondary">{card.notes}</p>}
      {toAdd.length > 0 && (
        <p className="mt-2 border-t border-border pt-2 text-[11px] text-tertiary print:hidden">To add: {toAdd.join(', ')}</p>
      )}
    </div>
  )
}
