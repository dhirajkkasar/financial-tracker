'use client'
import React, { useState } from 'react'
import { api } from '@/lib/api'
import { usePrivateMoney } from '@/hooks/usePrivateMoney'

interface Props {
  fy: string
  memberId: number
  income: number
  sourceFy: string | null
  onSaved: () => void
}

/** The income the page's slab rate and surcharge are worked out from. Remount (key) per member and year. */
export function TaxIncomeCard({ fy, memberId, income, sourceFy, onSaved }: Props) {
  const { formatINR } = usePrivateMoney()
  const [draft, setDraft] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const save = async (e: React.FormEvent) => {
    e.preventDefault()
    const value = Number((draft ?? '').replace(/,/g, ''))
    if (!draft?.trim() || !Number.isFinite(value) || value < 0) {
      setError('Enter an amount in rupees, for example 1,30,00,000')
      return
    }
    setSaving(true)
    setError(null)
    try {
      await api.tax.setIncome(fy, memberId, value)
      setDraft(null)
      onSaved()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save income')
    } finally {
      setSaving(false)
    }
  }

  const note = sourceFy === fy
    ? 'Sets your slab rate and surcharge.'
    : sourceFy
      ? `Not entered for FY ${fy}, so FY ${sourceFy} is used.`
      : 'Not entered, so the highest tax band is assumed.'

  return (
    <div className="rounded-xl border border-border bg-card p-5" style={{ boxShadow: 'var(--shadow-card)' }}>
      <h2 className="text-[10px] font-semibold uppercase tracking-[0.12em] text-tertiary">Total Income — FY {fy}</h2>
      {draft === null ? (
        <div className="mt-2 flex items-center gap-3">
          <span className="font-mono text-lg text-primary">{formatINR(income)}</span>
          <button
            onClick={() => setDraft(sourceFy ? income.toLocaleString('en-IN') : '')}
            className="text-xs font-medium text-accent hover:underline"
          >
            {sourceFy === fy ? 'Edit' : 'Enter income'}
          </button>
        </div>
      ) : (
        <form onSubmit={save} className="mt-2 flex items-center gap-3 flex-wrap">
          <input
            autoFocus
            inputMode="numeric"
            aria-label={`Total income for FY ${fy} in rupees`}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            className="w-44 rounded-lg border border-border bg-card px-3 py-1.5 font-mono text-sm text-primary focus:outline-none focus:ring-2 focus:ring-accent"
          />
          <button type="submit" disabled={saving} className="text-xs font-medium text-accent hover:underline disabled:opacity-50">
            {saving ? 'Saving…' : 'Save'}
          </button>
          <button type="button" onClick={() => { setDraft(null); setError(null) }} className="text-xs text-tertiary hover:underline">
            Cancel
          </button>
        </form>
      )}
      {error && <p className="mt-2 text-xs text-loss">{error}</p>}
      <p className="mt-2 text-xs text-tertiary">
        {note} Include salary, RSUs vesting by 31 March, interest and capital gains.
      </p>
    </div>
  )
}
