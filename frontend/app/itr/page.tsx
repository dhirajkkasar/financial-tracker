'use client'
import React, { useCallback, useEffect, useState } from 'react'
import { api, apiUrl } from '@/lib/api'
import { maskPan } from '@/lib/formatters'
import { usePrivateMoney } from '@/hooks/usePrivateMoney'
import { useMembers } from '@/context/MemberContext'
import {
  AssetsLiabilitiesInput, BankAccountInput, ChallanInput, DeductionsInput, ForeignAssetOverride, HealthInsuranceInput,
  ItrAddressInput, ItrDraft, ItrInput, ItrReadiness, ItrReturnDetail, PaymentInput, PropertyInput, ItrReturnSummary,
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
  rows, notes, error, busy, onFill, onChange,
}: {
  rows: ForeignAssetOverride[]
  notes: string[]
  error: string | null
  busy: string | null
  onFill: () => void
  onChange: (rows: ForeignAssetOverride[]) => void
}) {
  const set = (i: number, patch: Partial<ForeignAssetOverride>) =>
    onChange(rows.map((r, j) => (j === i
      ? { ...r, ...patch, derived: r.derived?.filter((k) => !(k in patch)) }
      : r)))
  return (
    <div className="mt-6">
      <h2 className={sectionTitle}>Foreign assets (Schedule FA)</h2>
      <p className="mb-3 text-xs text-secondary">
        Every foreign share held at any time in the calendar year ending in this FY, sold or not.
        Enter amounts in {'₹'} unless the row says otherwise. Found holdings appear after you assemble.
      </p>
      <button className={`mb-4 ${button}`} onClick={onFill} disabled={busy !== null}>
        {busy === 'foreign' ? 'Working out…' : 'Work out values'}
      </button>
      <p className="mb-3 text-xs text-tertiary">
        Uses your holdings with each day&apos;s share price and SBI buying rate, once the calendar year has ended.
        Only ticker symbols are sent out.
      </p>
      {error && <p role="alert" className="mb-3 text-xs text-loss">{error}</p>}
      {notes.length > 0 && (
        <ul className="mb-4 space-y-1">
          {notes.map((n, i) => <li key={i} className="text-xs text-secondary">{n}</li>)}
        </ul>
      )}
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

const BANK_COLUMNS: Column<BankAccountInput>[] = [
  { key: 'bank_name', text: 'Bank', type: 'text' },
  { key: 'account_number', text: 'Account number', type: 'password' },
  { key: 'ifsc', text: 'IFSC', type: 'text' },
  {
    key: 'account_type', text: 'Type', options: [
      ['SBA', 'Savings'], ['CA', 'Current'], ['NRO', 'NRO'], ['NRE', 'NRE'], ['OTH', 'Other'],
    ],
  },
  { key: 'is_refund_account', text: 'Refund here', options: [['false', 'No'], ['true', 'Yes']] },
]

// The official form's state codes.
const STATES = [
  'Andaman and Nicobar Islands', 'Andhra Pradesh', 'Arunachal Pradesh', 'Assam', 'Bihar', 'Chandigarh',
  'Dadra and Nagar Haveli', 'Daman and Diu', 'Delhi', 'Goa', 'Gujarat', 'Haryana', 'Himachal Pradesh',
  'Jammu and Kashmir', 'Karnataka', 'Kerala', 'Lakshadweep', 'Madhya Pradesh', 'Maharashtra', 'Manipur',
  'Meghalaya', 'Mizoram', 'Nagaland', 'Odisha', 'Puducherry', 'Punjab', 'Rajasthan', 'Sikkim',
  'Tamil Nadu', 'Tripura', 'Uttar Pradesh', 'West Bengal', 'Chhattisgarh', 'Uttarakhand', 'Jharkhand',
  'Telangana', 'Ladakh',
]

const STATE_OPTIONS: [string, string][] = [
  ['', 'Select'], ...STATES.map((s, i): [string, string] => [String(i + 1).padStart(2, '0'), s]),
]

function StateField({ value, onChange }: { value?: string; onChange: (v: string) => void }) {
  return (
    <div>
      <label className={label}>State</label>
      <select className={input} value={value ?? ''} onChange={(e) => onChange(e.target.value)}>
        {STATE_OPTIONS.map(([v, t]) => <option key={v} value={v}>{t}</option>)}
      </select>
    </div>
  )
}

function TaxpayerEditor({ form, onChange }: { form: ItrInput; onChange: (form: ItrInput) => void }) {
  const isHuf = form.pan?.[3]?.toUpperCase() === 'H'
  const address = form.address ?? {}
  const setAddress = (patch: ItrAddressInput) => onChange({ ...form, address: { ...address, ...patch } })
  const verification = form.verification ?? {}
  const setVerification = (key: string, v: string) =>
    onChange({ ...form, verification: { ...verification, [key]: v } })
  return (
    <>
      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
        {isHuf ? (
          <Field label="HUF name" type="text" value={form.name} onChange={(v) => onChange({ ...form, name: v })} />
        ) : (
          <>
            <Field label="First name" type="text" value={form.first_name} onChange={(v) => onChange({ ...form, first_name: v })} />
            <Field label="Middle name" type="text" value={form.middle_name} onChange={(v) => onChange({ ...form, middle_name: v })} />
            <Field label="Last name" type="text" value={form.last_name} onChange={(v) => onChange({ ...form, last_name: v })} />
            <Field label="Aadhaar" type="password" value={form.aadhaar} onChange={(v) => onChange({ ...form, aadhaar: v })} />
          </>
        )}
        <Field
          label={isHuf ? 'Date formed' : 'Date of birth'} type="date"
          value={form.dob ?? ''} onChange={(v) => onChange({ ...form, dob: v || null })}
        />
        {isHuf && (
          <>
            <Field label="Karta name" type="text" value={String(verification.name ?? '')} onChange={(v) => setVerification('name', v)} />
            <Field label="Karta's own PAN" type="text" value={String(verification.pan ?? '')} onChange={(v) => setVerification('pan', v.toUpperCase())} />
          </>
        )}
        <Field
          label={isHuf ? "Karta's father's name" : "Father's name"} type="text"
          value={String(verification.father_name ?? '')} onChange={(v) => setVerification('father_name', v)}
        />
        <Field label="Flat / house" type="text" value={address.line1} onChange={(v) => setAddress({ line1: v })} />
        <Field label="Building" type="text" value={address.building} onChange={(v) => setAddress({ building: v })} />
        <Field label="Road" type="text" value={address.road} onChange={(v) => setAddress({ road: v })} />
        <Field label="Area" type="text" value={address.line2} onChange={(v) => setAddress({ line2: v })} />
        <Field label="City / district" type="text" value={address.city} onChange={(v) => setAddress({ city: v })} />
        <StateField value={address.state_code} onChange={(v) => setAddress({ state_code: v })} />
        <Field label="PIN code" value={address.pin ?? ''} onChange={(v) => setAddress({ pin: v ? num(v) : null })} />
        <Field label="Mobile" type="text" value={address.mobile ?? ''} onChange={(v) => setAddress({ mobile: v })} />
        <Field label="Email" type="email" value={address.email ?? ''} onChange={(v) => setAddress({ email: v })} />
      </div>
      <RowsEditor
        title="Bank accounts"
        hint="Every account you hold, with at least one marked for the refund."
        columns={BANK_COLUMNS} rows={form.bank_accounts ?? []} blank={{ account_type: 'SBA', is_refund_account: 'false' }}
        addText="Add bank account" onChange={(bank_accounts) => onChange({ ...form, bank_accounts })}
      />
    </>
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

// ── Deductions (Chapter VI-A) ─────────────────────────────────────────────────

const PAYMENT_COLUMNS: Column<PaymentInput>[] = [
  { key: 'reference', text: 'Policy, account or receipt no.', type: 'text' },
  { key: 'amount', text: 'Amount paid' },
]

// Claims the form takes as one figure. The keys are the official schema's names.
const OTHER_SECTIONS: [string, string][] = [
  ['Section80CCD1B', '80CCD(1B): own NPS, extra'],
  ['Section80CCDEmployer', "80CCD(2): employer's NPS"],
  ['Section80E', '80E: education loan interest'],
  ['Section80G', '80G: donations'],
  ['Section80GG', '80GG: rent without HRA'],
]

function DeductionsEditor({ value, onChange }: { value: DeductionsInput; onChange: (v: DeductionsInput) => void }) {
  const health = value.health ?? {}
  const setHealth = (patch: HealthInsuranceInput) => onChange({ ...value, health: { ...health, ...patch } })
  return (
    <>
      <RowsEditor
        title="80C payments (old regime)"
        hint="PPF, life insurance, tax-saving funds, tuition fees, home loan principal. Replaces the Form 16's 80C figure. Limits are applied for you."
        columns={PAYMENT_COLUMNS} rows={value.section_80c ?? []} blank={{}}
        addText="Add payment" onChange={(section_80c) => onChange({ ...value, section_80c })}
      />
      <div className="mt-6">
        <h2 className={sectionTitle}>80D health insurance (old regime)</h2>
        {(['self', 'parents'] as const).map((who) => (
          <div key={who} className="mb-4 grid grid-cols-2 gap-4 md:grid-cols-4">
            <Field
              label={who === 'self' ? 'Premium: you, spouse, children' : 'Premium: parents'}
              value={health[`${who}_premium`]} onChange={(v) => setHealth({ [`${who}_premium`]: num(v) })}
            />
            <Field label="Insurer" type="text" value={health[`${who}_insurer`]} onChange={(v) => setHealth({ [`${who}_insurer`]: v })} />
            <Field label="Policy number" type="text" value={health[`${who}_policy`]} onChange={(v) => setHealth({ [`${who}_policy`]: v })} />
            <Field label="Health check-up" value={health[`${who}_checkup`]} onChange={(v) => setHealth({ [`${who}_checkup`]: num(v) })} />
          </div>
        ))}
        <label className="flex items-center gap-2 text-sm text-primary">
          <input
            type="checkbox" checked={health.parents_senior ?? false}
            onChange={(e) => setHealth({ parents_senior: e.target.checked })}
          />
          A parent is 60 or older
        </label>
      </div>
      <div className="mt-6">
        <h2 className={sectionTitle}>Other deductions</h2>
        <p className="mb-3 text-xs text-secondary">
          Leave a box empty to use the Form 16&apos;s figure. Only the employer&apos;s NPS counts under the new regime.
        </p>
        <div className="grid grid-cols-2 gap-4 md:grid-cols-5">
          {OTHER_SECTIONS.map(([key, text]) => (
            <Field
              key={key} label={text} value={value.other?.[key] || undefined}
              onChange={(v) => onChange({ ...value, other: { ...value.other, [key]: num(v) } })}
            />
          ))}
        </div>
      </div>
    </>
  )
}

// ── Schedule AL ───────────────────────────────────────────────────────────────

const PROPERTY_COLUMNS: Column<PropertyInput>[] = [
  { key: 'description', text: 'Property', type: 'text' },
  { key: 'line1', text: 'Flat or house', type: 'text' },
  { key: 'area', text: 'Area', type: 'text' },
  { key: 'city', text: 'City', type: 'text' },
  { key: 'state_code', text: 'State', options: STATE_OPTIONS },
  { key: 'pin', text: 'PIN code' },
  { key: 'amount', text: 'Cost' },
]

const MOVABLE: ['deposits' | 'shares' | 'insurance' | 'loans_given' | 'cash' | 'jewellery' | 'art' | 'vehicles' | 'liabilities', string][] = [
  ['deposits', 'Bank accounts and deposits'],
  ['shares', 'Shares and funds'],
  ['insurance', 'Insurance policies'],
  ['loans_given', 'Loans given'],
  ['cash', 'Cash in hand'],
  ['jewellery', 'Jewellery and bullion'],
  ['art', 'Art and collections'],
  ['vehicles', 'Vehicles'],
  ['liabilities', 'Loans owed on these'],
]

function AssetsEditor({ value, found, fy, onChange }: {
  value: AssetsLiabilitiesInput
  found: AssetsLiabilitiesInput
  fy: string
  onChange: (v: AssetsLiabilitiesInput) => void
}) {
  // Any edit withdraws the confirmation.
  const set = (patch: AssetsLiabilitiesInput) => onChange({ ...value, confirmed_fy: '', ...patch })
  const useFound = () => set({
    ...found,
    // Keep addresses already typed for the same property.
    immovable: (found.immovable ?? []).map((p) => ({
      ...value.immovable?.find((v) => v.description === p.description), ...p,
    })),
  })
  return (
    <div className="mt-6">
      <h2 className={sectionTitle}>Assets and liabilities (Schedule AL)</h2>
      <p className="mb-3 text-xs text-secondary">
        Needed when total income is above {'₹'}1 crore. Enter what each item cost you, as held on 31 March.
      </p>
      <button className={`mb-3 ${buttonGhost}`} onClick={useFound} disabled={found.shares === undefined}>Use portfolio values</button>
      <p className="mb-4 text-xs text-tertiary">
        {found.shares === undefined && 'Assemble the draft first to fill these in. '}
        The portfolio has deposits, shares, funds, gold and property. Add savings balances and anything else yourself;
        PPF, EPF and NPS are not included.
      </p>
      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
        {MOVABLE.map(([key, text]) => (
          <Field key={key} label={text} value={value[key]} onChange={(v) => set({ [key]: num(v) })} />
        ))}
      </div>
      <RowsEditor
        title="Land and buildings" hint="Each property you own, with its address."
        columns={PROPERTY_COLUMNS} rows={value.immovable ?? []} blank={{}}
        addText="Add property" onChange={(immovable) => set({ immovable })}
      />
      <label className="mt-4 flex items-center gap-2 text-sm text-primary">
        <input
          type="checkbox" checked={value.confirmed_fy === fy}
          onChange={(e) => onChange({ ...value, confirmed_fy: e.target.checked ? fy : '' })}
        />
        These are complete for FY {fy}
      </label>
    </div>
  )
}

// The form's advance-tax periods.
const DIVIDEND_PERIODS: [string, string][] = [
  ['Upto15Of6', 'Up to 15 June'],
  ['Upto15Of9', '16 June to 15 September'],
  ['Up16Of9To15Of12', '16 September to 15 December'],
  ['Up16Of12To15Of3', '16 December to 15 March'],
  ['Up16Of3To31Of3', '16 to 31 March'],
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
  const [statementNotes, setStatementNotes] = useState<string[]>([])
  const [foreignNotes, setForeignNotes] = useState<string[]>([])
  const [importNotes, setImportNotes] = useState<string[]>([])
  const [readiness, setReadiness] = useState<ItrReadiness | null>(null)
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

  // Refresh the checklist whenever the stored input changes.
  const openId = record && record.status !== 'filed' ? record.id : null
  const storedInput = record?.input
  useEffect(() => {
    if (openId === null) return
    let current = true
    api.itr.readiness(openId)
      .then((r) => { if (current) setReadiness(r) })
      .catch(() => { if (current) setReadiness(null) })      // advice only: never in the way
    return () => { current = false }
  }, [openId, storedInput])

  const openRecord = useCallback(async (id: number) => {
    setLoading(true)
    setError(null)
    setReadiness(null)
    setDraft(null)
    setValidation(null)
    setWarnings([])
    setStatementNotes([])
    setForeignNotes([])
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

  const onUploadTaxStatements = (files: File[]) => run('statement', async () => {
    if (!record) return
    // Save first: the upload merges into the stored input, not the edits on screen.
    if (form) await api.itr.updateInput(record.id, form)
    const notes: string[] = []
    try {
      for (const file of files) {
        const result = await api.itr.uploadTaxStatement(record.id, file)
        setForm(result.input)
        setRecord({ ...record, input: result.input })
        notes.push(`${file.name}: read`, ...result.warnings)
      }
    } finally {
      setStatementNotes(notes)
    }
  })

  const onFillForeign = () => run('foreign', async () => {
    if (!record) return
    setForeignNotes([])
    if (form) await api.itr.updateInput(record.id, form)
    const result = await api.itr.fillForeignValues(record.id)
    setForm(result.input)
    setRecord({ ...record, input: result.input })
    setForeignNotes(result.warnings)
  })

  const onImportFiled = (file: File) => run('import', async () => {
    if (memberId === null) return
    const result = await api.itr.importFiled(memberId, file)
    setImportNotes([
      `Imported the filed AY ${result.ay_label} return. Its details and losses will carry into the next year.`,
      ...result.warnings,
    ])
    await loadExisting(memberId)
    // A return opened before the import may have had its blanks filled.
    if (record) await openRecord(record.id)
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
              onChange={(e) => { setMemberId(Number(e.target.value)); setImportNotes([]); setRecord(null); setDraft(null); setForm(null) }}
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

      {/* ── Last year's filed return ── */}
      <div className={card} style={cardStyle}>
        <h2 className={sectionTitle}>Import a filed return</h2>
        <label className={label}>
          The JSON of a return already filed for this PAN (read locally). It brings in personal details, bank
          accounts and losses carried forward.
        </label>
        <input
          type="file"
          accept="application/json,.json"
          className="block w-full text-xs text-secondary file:mr-3 file:rounded-lg file:border-0 file:bg-accent file:px-3 file:py-1.5 file:text-xs file:text-white"
          onChange={(e) => {
            const file = e.target.files?.[0]
            if (file) onImportFiled(file)
            e.target.value = ''
          }}
          disabled={busy !== null || memberId === null}
        />
        {importNotes.length > 0 && (
          <ul className="mt-3 space-y-1">
            {importNotes.map((n) => <li key={n} className="text-xs text-secondary">{n}</li>)}
          </ul>
        )}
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
                    <span className={r.status !== 'draft' ? 'text-gain' : 'text-tertiary'}>{r.status}</span>
                  </td>
                  <td className="py-2.5 text-right">
                    {r.status === 'filed' ? (
                      <a className={buttonGhost} href={apiUrl(`/itr/returns/${r.id}/json`)}>Download</a>
                    ) : (
                      <button className={buttonGhost} onClick={() => openRecord(r.id)} disabled={busy !== null}>Open</button>
                    )}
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
          {/* ── Checklist ── */}
          {readiness && (
            <div className={card} style={cardStyle}>
              <h2 className={sectionTitle}>{readiness.ready ? 'Nothing is missing' : 'Still missing'}</h2>
              {readiness.missing.length > 0 && (
                <ul className="list-disc space-y-1 pl-4">
                  {readiness.missing.map((m) => <li key={m} className="text-xs text-secondary">{m}</li>)}
                </ul>
              )}
              {readiness.sold.length > 0 && (
                <p className="mt-3 text-xs text-tertiary">
                  Sales found this year: {readiness.sold.join(', ')}. If you sold anything else, import that statement.
                </p>
              )}
            </div>
          )}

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
                  ['exemptions_10', 'Exempt allowances (section 10)'],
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
                {(emp.exemptions_10 ?? 0) > 0 && (
                  <Field
                    label="Exempt under the new regime too"
                    value={emp.exemptions_10_new_regime ?? undefined}
                    onChange={(v) => setForm({
                      ...form,
                      salary: salary.map((e2, j) => (
                        j === i ? { ...e2, exemptions_10_new_regime: v.trim() === '' ? null : num(v) } : e2
                      )),
                    })}
                  />
                )}
                {([['employer_address', 'Employer address'], ['employer_city', 'Employer city']] as const).map(([key, text]) => (
                  <Field
                    key={key} label={text} type="text" value={emp[key]}
                    onChange={(v) => setForm({
                      ...form, salary: salary.map((e2, j) => (j === i ? { ...e2, [key]: v } : e2)),
                    })}
                  />
                ))}
                <StateField
                  value={emp.employer_state_code}
                  onChange={(v) => setForm({
                    ...form, salary: salary.map((e2, j) => (j === i ? { ...e2, employer_state_code: v } : e2)),
                  })}
                />
                <Field
                  label="Employer PIN code" value={emp.employer_pin ?? ''}
                  onChange={(v) => setForm({
                    ...form, salary: salary.map((e2, j) => (j === i ? { ...e2, employer_pin: v ? num(v) : null } : e2)),
                  })}
                />
              </div>
            ))}
          </div>

          {/* ── Taxpayer ── */}
          <div className={card} style={cardStyle}>
            <h2 className={sectionTitle}>Taxpayer details</h2>
            <TaxpayerEditor form={form} onChange={setForm} />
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
                Under the new regime only a few Form 16 deductions apply, such as the employer NPS contribution.
              </span>
            </div>
            <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
              <Field
                label="Savings interest"
                value={form.other_income?.savings_interest}
                onChange={(v) => setForm({ ...form, other_income: { ...form.other_income, savings_interest: num(v) } })}
              />
              <Field
                label="Deposit interest (blank = from portfolio)"
                value={form.other_income?.term_deposit_interest_override ?? undefined}
                onChange={(v) => setForm({ ...form, other_income: {
                  ...form.other_income, term_deposit_interest_override: String(v).trim() === '' ? null : num(v),
                } })}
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
            {(form.other_income?.dividends ?? 0) + (form.foreign?.dividends ?? 0) > 0 && (
              <div className="mt-6">
                <h2 className={sectionTitle}>When the dividends were received</h2>
                <p className="mb-3 text-xs text-secondary">
                  Leave empty to use your portfolio&apos;s dates. Fill in if the total includes others, such as foreign ones.
                </p>
                <div className="grid grid-cols-2 gap-4 md:grid-cols-5">
                  {DIVIDEND_PERIODS.map(([key, text]) => (
                    <Field
                      key={key} label={text} value={form.other_income?.dividend_quarters?.[key] || undefined}
                      onChange={(v) => setForm({ ...form, other_income: {
                        ...form.other_income,
                        dividend_quarters: { ...form.other_income?.dividend_quarters, [key]: num(v) },
                      } })}
                    />
                  ))}
                </div>
              </div>
            )}
            <DeductionsEditor value={form.deductions ?? {}} onChange={(deductions) => setForm({ ...form, deductions })} />
            <div className="mt-6">
              <h2 className={sectionTitle}>Tax already paid</h2>
              <label className={label}>
                Form 26AS, AIS and challan receipt PDFs (read locally). The AIS fills in interest and dividends above; the others fill in the lists below.
              </label>
              <input
                type="file"
                accept="application/pdf"
                multiple
                className="block w-full text-xs text-secondary file:mr-3 file:rounded-lg file:border-0 file:bg-accent file:px-3 file:py-1.5 file:text-xs file:text-white"
                onChange={(e) => {
                  const files = Array.from(e.target.files ?? [])
                  if (files.length) onUploadTaxStatements(files)
                  e.target.value = ''
                }}
                disabled={busy !== null}
              />
              {statementNotes.length > 0 && (
                <ul className="mt-3 space-y-1">
                  {statementNotes.map((n, i) => <li key={i} className="text-xs text-secondary">{n}</li>)}
                </ul>
              )}
              {error && <p role="alert" className="mt-3 text-xs text-loss">{error}</p>}
            </div>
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
              notes={foreignNotes}
              error={error}
              busy={busy}
              onFill={onFillForeign}
              onChange={(rows) => setForm({ ...form, foreign: { ...form.foreign, fa_asset_overrides: rows } })}
            />
            {(draft?.needs_assets_liabilities || form.assets_liabilities) && (
              <AssetsEditor
                value={form.assets_liabilities ?? {}} found={draft?.portfolio_assets ?? {}} fy={form.fy_label}
                onChange={(assets_liabilities) => setForm({ ...form, assets_liabilities })}
              />
            )}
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
                {draft.blockers.length > 0 && (
                  <>
                    <h2 className={`mt-5 ${sectionTitle}`}>Needed before the JSON can be generated</h2>
                    <ul className="space-y-1">
                      {draft.blockers.map((b) => <li key={b} className="text-xs text-loss">{b}</li>)}
                    </ul>
                  </>
                )}
                {draft.warnings.length > 0 && (
                  <>
                    <h2 className={`mt-5 ${sectionTitle}`}>Warnings</h2>
                    <ul className="space-y-1">
                      {draft.warnings.filter((w) => !draft.blockers.includes(w)).map((w, i) => <li key={i} className="text-xs text-gold">⚠ {w}</li>)}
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
