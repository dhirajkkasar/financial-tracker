'use client'
import React, { useCallback, useEffect, useState } from 'react'
import { api, apiUrl } from '@/lib/api'
import { maskPan } from '@/lib/formatters'
import { usePrivateMoney } from '@/hooks/usePrivateMoney'
import { useMembers } from '@/context/MemberContext'
import {
  ChallanInput, ForeignAssetOverride, ItrDraft, ItrInput, ItrReturnDetail, ItrReturnSummary,
  ItrValidation, TcsCreditInput, TdsCreditInput,
} from '@/types'
import { Skeleton } from '@/components/ui/Skeleton'
import { ErrorBanner } from '@/components/ui/ErrorBanner'
import { StatCard } from '@/components/ui/StatCard'

// ── Shared styles ─────────────────────────────────────────────────────────────

const card = 'rounded-xl border border-border bg-card p-5'
const cardStyle = { boxShadow: 'var(--shadow-card)' }
const sectionTitle = 'mb-4 text-[10px] font-semibold uppercase tracking-[0.12em] text-tertiary'
const input = 'w-full rounded-lg border border-border bg-card px-3 py-2 text-sm text-primary focus:outline-none focus:ring-2 focus:ring-accent'
const label = 'mb-1 block text-xs text-secondary'
const button = 'rounded-lg bg-accent px-4 py-2 text-sm font-medium text-white transition-colors hover:opacity-90 disabled:opacity-50'
const buttonGhost = 'rounded-lg border border-border bg-card px-4 py-2 text-sm font-medium text-primary transition-colors hover:bg-accent-subtle/40 disabled:opacity-50'

function num(value: string): number {
  const n = Number(value)
  return Number.isFinite(n) ? n : 0
}

function Field({
  label: text, value, onChange, type = 'number',
}: {
  label: string
  value: string | number | undefined
  onChange: (v: string) => void
  type?: string
}) {
  return (
    <div>
      <label className={label}>{text}</label>
      <input className={input} type={type} value={value ?? ''} onChange={(e) => onChange(e.target.value)} />
    </div>
  )
}

function Money({ value, fmt }: { value: number; fmt: (n: number) => string }) {
  return <span className="font-mono">{fmt(value)}</span>
}

// ── Schedule FA ───────────────────────────────────────────────────────────────

/** One editable row per foreign holding: those already saved, plus any the portfolio found. */
function foreignRows(form: ItrInput, draft: ItrDraft | null): ForeignAssetOverride[] {
  const saved = form.foreign?.fa_asset_overrides ?? []
  const known = new Set(
    saved.flatMap((r) => [r.asset, r.entity]).filter(Boolean).map((k) => k!.trim().toLowerCase()),
  )
  const found = (draft?.foreign_holdings ?? []).filter(
    (h) => ![h.name, h.identifier].some((k) => k && known.has(k.trim().toLowerCase())),
  )
  return [
    ...saved,
    ...found.map((h) => ({ asset: h.name, country: 'UNITED STATES OF AMERICA', entity: h.name })),
  ]
}

function ForeignAssetsEditor({
  rows, onChange,
}: {
  rows: ForeignAssetOverride[]
  onChange: (rows: ForeignAssetOverride[]) => void
}) {
  const set = (i: number, patch: Partial<ForeignAssetOverride>) =>
    onChange(rows.map((r, j) => (j === i ? { ...r, ...patch } : r)))
  return (
    <div className="mt-6">
      <h2 className={sectionTitle}>Foreign assets (Schedule FA)</h2>
      <p className="mb-3 text-xs text-secondary">
        Every foreign share held at any time in the calendar year ending in this FY, sold or not.
        Enter amounts in {'₹'} unless the row says otherwise. Found holdings appear after you assemble.
      </p>
      {rows.map((r, i) => (
        <div key={i} className="mb-4 grid grid-cols-2 gap-4 md:grid-cols-4">
          <Field label="Company" type="text" value={r.entity} onChange={(v) => set(i, { entity: v })} />
          <Field label="Country" type="text" value={r.country} onChange={(v) => set(i, { country: v })} />
          <Field label="Company address" type="text" value={r.address} onChange={(v) => set(i, { address: v })} />
          <Field label="ZIP code" type="text" value={r.zip_code} onChange={(v) => set(i, { zip_code: v })} />
          <Field label={`Peak value (${r.currency ?? 'INR'})`} value={r.peak} onChange={(v) => set(i, { peak: num(v) })} />
          <Field label={`Closing value, 31 Dec (${r.currency ?? 'INR'})`} value={r.closing} onChange={(v) => set(i, { closing: num(v) })} />
          <Field label={`Dividends received (${r.currency ?? 'INR'})`} value={r.gross_paid} onChange={(v) => set(i, { gross_paid: num(v) })} />
        </div>
      ))}
      <button
        className={buttonGhost}
        onClick={() => onChange([...rows, { country: 'UNITED STATES OF AMERICA', entity: '' }])}
      >
        Add foreign asset
      </button>
    </div>
  )
}

// ── Taxes already paid ────────────────────────────────────────────────────────

type Column<T> = { key: keyof T & string; text: string; type?: string; options?: [string, string][] }

/** An add/remove list of small records, one grid row each. */
function RowsEditor<T extends object>({
  title, hint, columns, rows, blank, addText, onChange,
}: {
  title: string
  hint: string
  columns: Column<T>[]
  rows: T[]
  blank: T
  addText: string
  onChange: (rows: T[]) => void
}) {
  const set = (i: number, key: string, value: string | number) =>
    onChange(rows.map((r, j) => (j === i ? { ...r, [key]: value } : r)))
  return (
    <div className="mt-6">
      <h2 className={sectionTitle}>{title}</h2>
      <p className="mb-3 text-xs text-secondary">{hint}</p>
      {rows.map((r, i) => (
        <div key={i} className="mb-4 grid grid-cols-2 items-end gap-4 md:grid-cols-6">
          {columns.map((c) => c.options ? (
            <div key={c.key}>
              <label className={label}>{c.text}</label>
              <select
                className={input}
                value={String(r[c.key] ?? c.options[0][0])}
                onChange={(e) => set(i, c.key, e.target.value)}
              >
                {c.options.map(([v, t]) => <option key={v} value={v}>{t}</option>)}
              </select>
            </div>
          ) : (
            <Field
              key={c.key} label={c.text} type={c.type}
              value={r[c.key] as string | number | undefined}
              onChange={(v) => set(i, c.key, c.type ? v : num(v))}
            />
          ))}
          <button className={buttonGhost} onClick={() => onChange(rows.filter((_, j) => j !== i))}>Remove</button>
        </div>
      ))}
      <button className={buttonGhost} onClick={() => onChange([...rows, blank])}>{addText}</button>
    </div>
  )
}

const TDS_COLUMNS: Column<TdsCreditInput>[] = [
  { key: 'deductor_name', text: 'Deductor', type: 'text' },
  { key: 'tan', text: 'TAN', type: 'text' },
  {
    key: 'section', text: 'Section', options: [
      ['194A', '194A: deposit interest'], ['194', '194: dividends'], ['194K', '194K: mutual funds'],
      ['193', '193: bonds'], ['192A', '192A: PF withdrawal'], ['194DA', '194DA: life insurance'],
    ],
  },
  { key: 'gross_amount', text: 'Amount paid to you' },
  { key: 'tds', text: 'Tax deducted' },
]
const TCS_COLUMNS: Column<TcsCreditInput>[] = [
  { key: 'collector_name', text: 'Collector', type: 'text' },
  { key: 'tan', text: 'TAN', type: 'text' },
  { key: 'amount', text: 'Tax collected' },
]
const CHALLAN_COLUMNS: Column<ChallanInput>[] = [
  { key: 'bsr_code', text: 'BSR code', type: 'text' },
  { key: 'date', text: 'Date paid', type: 'date' },
  { key: 'serial', text: 'Challan number', type: 'text' },
  { key: 'amount', text: 'Amount' },
]

// ── Page ──────────────────────────────────────────────────────────────────────

export default function ItrPage() {
  const { formatINR } = usePrivateMoney()
  const { members } = useMembers()

  const [memberId, setMemberId] = useState<number | null>(null)
  const [fyOptions, setFyOptions] = useState<string[]>([])
  const [fy, setFy] = useState('')
  const [existing, setExisting] = useState<ItrReturnSummary[]>([])
  const [record, setRecord] = useState<ItrReturnDetail | null>(null)
  const [draft, setDraft] = useState<ItrDraft | null>(null)
  const [validation, setValidation] = useState<ItrValidation | null>(null)
  const [warnings, setWarnings] = useState<string[]>([])
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  // The editable copy of the input document.
  const [form, setForm] = useState<ItrInput | null>(null)

  useEffect(() => {
    if (members.length > 0 && memberId === null) setMemberId(members[0].id)
  }, [members, memberId])

  useEffect(() => {
    api.itr.fiscalYears()
      .then(({ fiscal_years }) => {
        setFyOptions(fiscal_years)
        setFy((f) => f || fiscal_years[fiscal_years.length - 1] || '')
      })
      .catch((e: Error) => setError(e.message))
  }, [])

  const loadExisting = useCallback(async (id: number) => {
    try {
      const { returns } = await api.itr.list(id)
      setExisting(returns)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to list returns')
    }
  }, [])

  useEffect(() => {
    if (memberId === null) return
    void loadExisting(memberId)
  }, [memberId, loadExisting])

  const openRecord = useCallback(async (id: number) => {
    setLoading(true)
    setError(null)
    setDraft(null)
    setValidation(null)
    setWarnings([])
    try {
      const detail = await api.itr.get(id)
      setRecord(detail)
      setForm(detail.input)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to open the return')
    } finally {
      setLoading(false)
    }
  }, [])

  const run = useCallback(async (name: string, fn: () => Promise<void>) => {
    setBusy(name)
    setError(null)
    try {
      await fn()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Request failed')
    } finally {
      setBusy(null)
    }
  }, [])

  const onPrepare = () => run('prepare', async () => {
    if (memberId === null || !fy) return
    const created = await api.itr.prepare(memberId, fy)
    await loadExisting(memberId)
    await openRecord(created.id)
  })

  const onSaveInput = () => run('save', async () => {
    if (!record || !form) return
    const saved = await api.itr.updateInput(record.id, form)
    setRecord(saved)
    setForm(saved.input)
  })

  const onUpload = (file: File) => run('upload', async () => {
    if (!record) return
    const result = await api.itr.uploadForm16(record.id, file)
    setForm(result.input)
    setRecord({ ...record, input: result.input })
    setWarnings(result.warnings)
  })

  const onAssemble = () => run('assemble', async () => {
    if (!record) return
    // Save first: the draft is built from the stored input, and reloading it below
    // would otherwise discard unsaved edits.
    if (form) await api.itr.updateInput(record.id, form)
    setDraft(await api.itr.assemble(record.id))
    setValidation(null)
    const detail = await api.itr.get(record.id)
    setRecord(detail)
    setForm(detail.input)
  })

  const onValidate = () => run('validate', async () => {
    if (!record) return
    setValidation(await api.itr.validate(record.id))
  })

  const onGenerate = () => run('generate', async () => {
    if (!record) return
    const updated = await api.itr.generate(record.id)
    setRecord({ ...record, ...updated })
    setWarnings([])
  })

  const selectedMember = members.find((m) => m.id === memberId)
  const salary = form?.salary ?? []
  const standardDeduction = salary.reduce((s, e) => s + (e.standard_deduction ?? 0), 0)
  const totalTax = Number(draft?.tax?.total_tax_inr ?? 0)
  const comparison = draft?.regime_comparison

  return (
    <div className="space-y-8">
      {error && <ErrorBanner message={error} />}

      {/* ── Header: PAN + FY ── */}
      <div className="flex items-center justify-between gap-3 flex-wrap">
        <div>
          <h1 className="text-2xl text-primary">ITR Preparation</h1>
          <p className="mt-1 text-xs text-tertiary">
            Local, offline preparation — the generated JSON is imported with the official
            Common Offline Utility, never uploaded from here.
          </p>
        </div>
        <div className="flex items-center gap-2">
          {members.length > 0 && (
            <select
              value={memberId ?? ''}
              onChange={(e) => { setMemberId(Number(e.target.value)); setRecord(null); setDraft(null); setForm(null) }}
              className="rounded-lg border border-border bg-card px-3 py-1.5 text-sm text-primary focus:outline-none focus:ring-2 focus:ring-accent"
            >
              {members.map((m) => (
                <option key={m.id} value={m.id}>{m.name} — {maskPan(m.pan)}</option>
              ))}
            </select>
          )}
          <select
            value={fy}
            onChange={(e) => { setFy(e.target.value); setRecord(null); setDraft(null); setForm(null) }}
            className="rounded-lg border border-border bg-card px-3 py-1.5 text-sm text-primary focus:outline-none focus:ring-2 focus:ring-accent"
          >
            {fyOptions.map((f) => <option key={f} value={f}>FY {f}</option>)}
          </select>
          <button className={button} onClick={onPrepare} disabled={busy !== null || memberId === null}>
            {busy === 'prepare' ? 'Preparing…' : 'Prepare return'}
          </button>
        </div>
      </div>

      {/* ── Existing returns for this PAN ── */}
      {existing.length > 0 && (
        <div className={card} style={cardStyle}>
          <h2 className={sectionTitle}>Returns for {selectedMember?.name ?? 'this PAN'}</h2>
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border">
                <th className="pb-3 text-left text-[10px] font-semibold uppercase tracking-[0.1em] text-tertiary">FY</th>
                <th className="pb-3 text-left text-[10px] font-semibold uppercase tracking-[0.1em] text-tertiary">AY</th>
                <th className="pb-3 text-left text-[10px] font-semibold uppercase tracking-[0.1em] text-tertiary">Form</th>
                <th className="pb-3 text-left text-[10px] font-semibold uppercase tracking-[0.1em] text-tertiary">Status</th>
                <th className="pb-3" />
              </tr>
            </thead>
            <tbody>
              {existing.map((r) => (
                <tr key={r.id} className="border-b border-border last:border-0">
                  <td className="py-2.5 pr-4 text-primary">{r.fy_label}</td>
                  <td className="py-2.5 pr-4 text-secondary">{r.ay_label}</td>
                  <td className="py-2.5 pr-4 text-secondary">{r.form_type}</td>
                  <td className="py-2.5 pr-4">
                    <span className={r.status === 'generated' ? 'text-gain' : 'text-tertiary'}>{r.status}</span>
                  </td>
                  <td className="py-2.5 text-right">
                    <button className={buttonGhost} onClick={() => openRecord(r.id)} disabled={busy !== null}>Open</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {loading && <Skeleton className="h-40 rounded" />}

      {record && form && (
        <>
          {/* ── Form 16 + identity ── */}
          <div className={card} style={cardStyle}>
            <div className="mb-4 flex items-baseline justify-between">
              <h2 className={sectionTitle}>Form 16 — FY {record.fy_label}</h2>
              <span className="text-xs text-tertiary">
                {selectedMember?.name} — {maskPan(form.pan ?? selectedMember?.pan ?? '')}
              </span>
            </div>
            <label className={label}>Attach the Form 16 PDF (parsed locally, never uploaded)</label>
            <input
              type="file"
              accept="application/pdf"
              className="mb-4 block w-full text-xs text-secondary file:mr-3 file:rounded-lg file:border-0 file:bg-accent file:px-3 file:py-1.5 file:text-xs file:text-white"
              onChange={(e) => {
                const file = e.target.files?.[0]
                if (file) onUpload(file)
                e.target.value = ''
              }}
              disabled={busy !== null}
            />
            {warnings.length > 0 && (
              <ul className="mb-4 space-y-1">
                {warnings.map((w, i) => <li key={i} className="text-xs text-gold">⚠ {w}</li>)}
              </ul>
            )}

            {salary.map((emp, i) => (
              <div key={i} className="mb-4 grid grid-cols-2 gap-4 border-t border-border pt-4 md:grid-cols-4">
                <Field
                  label="Employer"
                  type="text"
                  value={emp.employer_name}
                  onChange={(v) => setForm({
                    ...form,
                    salary: salary.map((e2, j) => (j === i ? { ...e2, employer_name: v } : e2)),
                  })}
                />
                <Field
                  label="Employer TAN"
                  type="text"
                  value={emp.employer_tan}
                  onChange={(v) => setForm({
                    ...form,
                    salary: salary.map((e2, j) => (j === i ? { ...e2, employer_tan: v.toUpperCase() } : e2)),
                  })}
                />
                {([
                  ['gross_salary', 'Gross salary'],
                  ['standard_deduction', 'Standard deduction'],
                  ['professional_tax', 'Professional tax'],
                  ['tds', 'TDS deducted'],
                ] as const).map(([key, text]) => (
                  <Field
                    key={key}
                    label={text}
                    value={emp[key]}
                    onChange={(v) => setForm({
                      ...form,
                      salary: salary.map((e2, j) => (j === i ? { ...e2, [key]: num(v) } : e2)),
                    })}
                  />
                ))}
              </div>
            ))}
          </div>

          {/* ── Income + regime ── */}
          <div className={card} style={cardStyle}>
            <h2 className={sectionTitle}>Income, deductions and regime</h2>
            <div className="mb-4 flex items-center gap-6">
              {(['new', 'old'] as const).map((r) => (
                <label key={r} className="flex items-center gap-2 text-sm text-primary">
                  <input
                    type="radio"
                    checked={(form.regime ?? 'new') === r}
                    onChange={() => setForm({ ...form, regime: r })}
                  />
                  {r === 'new' ? 'New regime (s.115BAC)' : 'Old regime'}
                </label>
              ))}
              <span className="text-[11px] text-tertiary">
                Chapter VI-A deductions from the Form 16 only apply under the old regime.
              </span>
            </div>
            <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
              <Field
                label="Savings interest"
                value={form.other_income?.savings_interest}
                onChange={(v) => setForm({ ...form, other_income: { ...form.other_income, savings_interest: num(v) } })}
              />
              <Field
                label="Other interest"
                value={form.other_income?.other_interest}
                onChange={(v) => setForm({ ...form, other_income: { ...form.other_income, other_interest: num(v) } })}
              />
              <Field
                label="Dividends (Indian)"
                value={form.other_income?.dividends}
                onChange={(v) => setForm({ ...form, other_income: { ...form.other_income, dividends: num(v) } })}
              />
              <Field
                label="Foreign dividends"
                value={form.foreign?.dividends}
                onChange={(v) => setForm({ ...form, foreign: { ...form.foreign, dividends: num(v) } })}
              />
              <Field
                label="Foreign tax paid"
                value={form.foreign?.tax_paid_abroad}
                onChange={(v) => setForm({ ...form, foreign: { ...form.foreign, tax_paid_abroad: num(v) } })}
              />
            </div>
            {form.pan?.[3]?.toUpperCase() === 'H' && (
              <div className="mt-6">
                <h2 className={sectionTitle}>Karta (signs the HUF return)</h2>
                <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
                  {([['name', 'Karta name'], ['pan', "Karta's own PAN"], ['father_name', "Karta's father's name"]] as const).map(([key, text]) => (
                    <Field
                      key={key} label={text} type="text"
                      value={String(form.verification?.[key] ?? '')}
                      onChange={(v) => setForm({
                        ...form,
                        verification: { ...form.verification, [key]: key === 'pan' ? v.toUpperCase() : v },
                      })}
                    />
                  ))}
                </div>
              </div>
            )}
            <RowsEditor
              title="Tax deducted by banks and others (TDS)"
              hint="From Form 26AS, not counting your employer. Tax left out here is a refund you lose."
              columns={TDS_COLUMNS} rows={form.tds_credits ?? []} blank={{ section: '194A' }}
              addText="Add TDS" onChange={(tds_credits) => setForm({ ...form, tds_credits })}
            />
            <RowsEditor
              title="Tax collected at source (TCS)"
              hint="For example on money sent abroad. Also in Form 26AS."
              columns={TCS_COLUMNS} rows={form.tcs_credits ?? []} blank={{}}
              addText="Add TCS" onChange={(tcs_credits) => setForm({ ...form, tcs_credits })}
            />
            <RowsEditor
              title="Tax you paid yourself"
              hint="Advance tax and self-assessment tax, from each challan receipt."
              columns={CHALLAN_COLUMNS} rows={form.challans ?? []} blank={{}}
              addText="Add challan" onChange={(challans) => setForm({ ...form, challans })}
            />
            <ForeignAssetsEditor
              rows={foreignRows(form, draft)}
              onChange={(rows) => setForm({ ...form, foreign: { ...form.foreign, fa_asset_overrides: rows } })}
            />
            <div className="mt-5 flex items-center gap-3">
              <button className={button} onClick={onSaveInput} disabled={busy !== null}>
                {busy === 'save' ? 'Saving…' : 'Save input'}
              </button>
              <button className={buttonGhost} onClick={onAssemble} disabled={busy !== null}>
                {busy === 'assemble' ? 'Assembling…' : 'Assemble draft'}
              </button>
            </div>
          </div>

          {/* ── Draft ── */}
          {draft && (
            <>
              <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
                <StatCard label="Form" value={draft.form === 'ITR1' ? 'ITR-1' : 'ITR-2'} />
                <StatCard label="Taxable salary" value={formatINR(draft.salary_taxable)} />
                <StatCard label="Tax payable" value={formatINR(totalTax)} />
                <StatCard
                  label="Regime chosen"
                  value={String(draft.tax?.regime ?? 'new') === 'old' ? 'Old' : 'New'}
                  sub={comparison ? `Cheaper: ${comparison.better === 'old' ? 'old' : 'new'}` : undefined}
                />
              </div>

              <div className={card} style={cardStyle}>
                <h2 className={sectionTitle}>Why this form</h2>
                <ul className="space-y-1 text-xs text-secondary">
                  {draft.form_reasons.map((r, i) => <li key={i}>{r}</li>)}
                </ul>
                {draft.warnings.length > 0 && (
                  <>
                    <h2 className={`mt-5 ${sectionTitle}`}>Warnings</h2>
                    <ul className="space-y-1">
                      {draft.warnings.map((w, i) => <li key={i} className="text-xs text-gold">⚠ {w}</li>)}
                    </ul>
                  </>
                )}
              </div>

              {comparison && (
                <div className={card} style={cardStyle}>
                  <h2 className={sectionTitle}>Old regime vs new regime</h2>
                  <table className="w-full text-sm">
                    <thead>
                      <tr className="border-b border-border">
                        <th className="pb-3 text-left text-[10px] font-semibold uppercase tracking-[0.1em] text-tertiary">Regime</th>
                        <th className="pb-3 text-right text-[10px] font-semibold uppercase tracking-[0.1em] text-tertiary">Taxable income</th>
                        <th className="pb-3 text-right text-[10px] font-semibold uppercase tracking-[0.1em] text-tertiary">Chapter VI-A</th>
                        <th className="pb-3 text-right text-[10px] font-semibold uppercase tracking-[0.1em] text-tertiary">Total tax</th>
                      </tr>
                    </thead>
                    <tbody>
                      {(['new', 'old'] as const).map((r) => (
                        <tr key={r} className={`border-b border-border last:border-0 ${comparison.better === r ? 'font-medium' : ''}`}>
                          <td className="py-3 pr-4 text-primary">
                            {r === 'new' ? 'New (s.115BAC)' : 'Old'}
                            {comparison.better === r && <span className="ml-2 rounded bg-gain/10 px-1.5 py-0.5 text-[9px] text-gain">cheaper</span>}
                          </td>
                          <td className="py-3 pr-4 text-right text-secondary">
                            <Money value={Number(comparison[r].normal_income)} fmt={formatINR} />
                          </td>
                          <td className="py-3 pr-4 text-right text-secondary">
                            <Money value={Number(comparison[r].chapter_via_inr)} fmt={formatINR} />
                          </td>
                          <td className="py-3 text-right text-primary">
                            <Money value={Number(comparison[r].total_tax_inr)} fmt={formatINR} />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  <p className="mt-3 text-[11px] text-tertiary">
                    Choosing {comparison.better === 'old' ? 'the old' : 'the new'} regime saves{' '}
                    {formatINR(comparison.saving_inr)} on these facts.
                    {standardDeduction > 0 && ' Deductions are taken from the Form 16; per-section caps are your responsibility.'}
                  </p>
                </div>
              )}

              <div className={card} style={cardStyle}>
                <div className="mb-4 flex items-center justify-between">
                  <h2 className={sectionTitle}>Validate &amp; generate</h2>
                  <div className="flex items-center gap-3">
                    <button className={buttonGhost} onClick={onValidate} disabled={busy !== null}>
                      {busy === 'validate' ? 'Validating…' : 'Validate'}
                    </button>
                    <button className={button} onClick={onGenerate} disabled={busy !== null}>
                      {busy === 'generate' ? 'Generating…' : 'Generate JSON'}
                    </button>
                  </div>
                </div>
                {/* Repeated here: the page-top banner is out of sight from these buttons. */}
                {error && <p role="alert" className="mb-3 whitespace-pre-line text-xs text-loss">{error}</p>}

                {validation && (
                  validation.ok ? (
                    <p className="text-xs text-gain">
                      ✓ Passes the bundled {validation.form} schema ({validation.schema_version}) and all tie-out rules.
                    </p>
                  ) : (
                    <ul className="space-y-1">
                      {validation.issues.map((i, n) => (
                        <li key={n} className="text-xs text-loss">
                          ✗ <span className="font-mono">{i.path}</span> — {i.message} ({i.rule})
                        </li>
                      ))}
                    </ul>
                  )
                )}

                {record.status === 'generated' && (
                  <div className="mt-4 rounded-lg border border-border bg-accent-subtle/30 p-4">
                    <p className="text-xs text-secondary">
                      Generated on {record.generated_at?.slice(0, 10)} — {record.form_type} for AY{' '}
                      {record.ay_label}, schema {record.schema_version}. Import it with the official
                      <span className="font-medium text-primary"> Common Offline Utility</span> (the portal
                      rejects third-party JSON).
                    </p>
                    <a className={`${button} mt-3 inline-block`} href={apiUrl(`/itr/returns/${record.id}/json`)}>
                      Download JSON
                    </a>
                  </div>
                )}
              </div>
            </>
          )}
        </>
      )}

      {!record && !loading && (
        <div className={card} style={cardStyle}>
          <p className="py-8 text-center text-sm text-tertiary">
            Pick a PAN and financial year, then <span className="text-primary">Prepare return</span>.
          </p>
        </div>
      )}
    </div>
  )
}
