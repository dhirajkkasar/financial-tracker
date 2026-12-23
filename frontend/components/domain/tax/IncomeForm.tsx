'use client'
import { FormEvent, useState } from 'react'
import { api } from '@/lib/api'
import { Field } from '@/components/ui/Field'

interface Props { fy: string; memberId: number; income: number | null; onSaved: () => void; onCancel: () => void }

/** The year's total income, from which the slab rate and surcharge follow. */
export function IncomeForm({ fy, memberId, income, onSaved, onCancel }: Props) {
  const [draft, setDraft] = useState(income === null ? '' : income.toLocaleString('en-IN'))
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function save(e: FormEvent) {
    e.preventDefault()
    const value = Number(draft.replace(/[,\s]/g, ''))
    if (!draft.trim() || !Number.isFinite(value) || value < 0) return setError('Enter an amount in rupees, for example 32,00,000.')
    setBusy(true)
    try {
      await api.tax.setIncome(fy, memberId, value)
      onSaved()
    } catch (err) {
      setError((err as Error).message)
      setBusy(false)
    }
  }

  return (
    <form onSubmit={save} className="mt-5 max-w-xl rounded-xl border border-border bg-card p-5">
      <Field label={`Total income for ${fy}, ₹`} hint="Include salary, RSUs vesting by 31 March, interest and gains.">
        <input className="input" inputMode="numeric" autoFocus value={draft} onChange={(e) => setDraft(e.target.value)} />
      </Field>
      {error && <p role="alert" className="mt-3 text-loss">{error}</p>}
      <div className="mt-4 flex gap-3"><button className="ctl ctl-main" disabled={busy}>Save</button><button type="button" className="ctl" onClick={onCancel}>Cancel</button></div>
    </form>
  )
}
