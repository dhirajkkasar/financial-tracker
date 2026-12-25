'use client'
import { ReactNode } from 'react'
import { ItrWork } from '@/hooks/useItrReturn'
import { usePrivateMoney } from '@/hooks/usePrivateMoney'
import { BANK_COLUMNS, num, taxPaid } from '@/lib/itr'
import { maskPan } from '@/lib/formatters'
import { Choice, Fields, FileButton, Input, Notes, Part, RowsEditor, StateField } from '@/components/domain/itr/fields'
import { FilingInput, ItrAddressInput, ItrInput } from '@/types'

function Document({ title, note, children }: { title: string; note: string; children: ReactNode }) {
  return <div className="ln flex-wrap items-center"><span className="min-w-0 flex-1 basis-60"><b className="font-medium">{title}</b><span className="block text-sm text-secondary">{note}</span></span>{children}</div>
}

function Details({ form, onChange }: { form: ItrInput; onChange: (form: ItrInput) => void }) {
  const isHuf = form.pan?.[3]?.toUpperCase() === 'H'
  const address = form.address ?? {}
  const verification = form.verification ?? {}
  const setAddress = (patch: ItrAddressInput) => onChange({ ...form, address: { ...address, ...patch } })
  const setVerification = (key: string, v: string) => onChange({ ...form, verification: { ...verification, [key]: v } })
  const written = (key: string) => String(verification[key] ?? '')
  return (
    <Fields>
      {isHuf ? <Input label="HUF name" type="text" value={form.name} onChange={(name) => onChange({ ...form, name })} /> : (
        <>
          <Input label="First name" type="text" value={form.first_name} onChange={(first_name) => onChange({ ...form, first_name })} />
          <Input label="Middle name" type="text" value={form.middle_name} onChange={(middle_name) => onChange({ ...form, middle_name })} />
          <Input label="Last name" type="text" value={form.last_name} onChange={(last_name) => onChange({ ...form, last_name })} />
          <Input label="Aadhaar" type="password" value={form.aadhaar} onChange={(aadhaar) => onChange({ ...form, aadhaar })} />
        </>
      )}
      <Input label={isHuf ? 'Date formed' : 'Date of birth'} type="date" value={form.dob} onChange={(v) => onChange({ ...form, dob: v || null })} />
      {isHuf && (
        <>
          <Input label="Karta name" type="text" value={written('name')} onChange={(v) => setVerification('name', v)} />
          <Input label="Karta's own PAN" type="text" value={written('pan')} onChange={(v) => setVerification('pan', v.toUpperCase())} />
        </>
      )}
      <Input label={isHuf ? "Karta's father's name" : "Father's name"} type="text" value={written('father_name')} onChange={(v) => setVerification('father_name', v)} />
      <Input label="Flat or house" type="text" value={address.line1} onChange={(line1) => setAddress({ line1 })} />
      <Input label="Building" type="text" value={address.building} onChange={(building) => setAddress({ building })} />
      <Input label="Road" type="text" value={address.road} onChange={(road) => setAddress({ road })} />
      <Input label="Area" type="text" value={address.line2} onChange={(line2) => setAddress({ line2 })} />
      <Input label="City or district" type="text" value={address.city} onChange={(city) => setAddress({ city })} />
      <StateField value={address.state_code} onChange={(state_code) => setAddress({ state_code })} />
      <Input label="PIN code" value={address.pin} onChange={(v) => setAddress({ pin: v ? num(v) : null })} />
      <Input label="Mobile" type="text" value={address.mobile} onChange={(mobile) => setAddress({ mobile })} />
      <Input label="Email" type="email" value={address.email} onChange={(email) => setAddress({ email })} />
    </Fields>
  )
}

const KINDS: [string, string][] = [['original', 'On time'], ['late', 'Late, after the due date'], ['revised', 'Revised: it replaces one already filed']]

function Filing({ form, onChange }: { form: ItrInput; onChange: (form: ItrInput) => void }) {
  const filing = form.filing ?? {}
  const set = (patch: FilingInput) => onChange({ ...form, filing: { ...filing, ...patch } })
  return (
    <Fields>
      <Choice label="This return is" value={filing.kind ?? 'original'} options={KINDS} onChange={(kind) => set({ kind: kind as FilingInput['kind'] })} />
      {filing.kind === 'revised' && <>
        <span className="hidden sm:block" />
        <Input label="Acknowledgement number of the first return" type="text" value={filing.receipt_no} onChange={(v) => set({ receipt_no: v.trim() })} />
        <Input label="Date it was filed" type="date" value={filing.filed_on} onChange={(filed_on) => set({ filed_on })} />
      </>}
    </Fields>
  )
}

export function DocumentsStep({ work, onFiled }: { work: ItrWork; onFiled: (files: File[]) => void }) {
  const { form, setForm, busy } = work
  const { formatINR } = usePrivateMoney()
  const forms = (form.salary ?? []).filter((s) => s.source !== 'prefill')
  const paid = taxPaid(form)
  const accounts = form.bank_accounts ?? []
  const refund = accounts.some((a) => String(a.is_refund_account) === 'true')
  const waiting = busy !== null
  const isHuf = form.pan?.[3]?.toUpperCase() === 'H'
  return (
    <>
      <h2>Documents</h2>
      <p className="mb-4 mt-1.5 text-secondary">Files are read on this computer and never uploaded.</p>
      <Document title="Pre-filled file" note={form.prefill ? 'Added. Add it again when the department updates it' : 'Start here. On the income tax portal: e-File, Income Tax Returns, Download pre-filled data. Fills in most of the return, and Review compares it with yours'}>
        <FileButton text={busy === 'prefill' ? 'Reading…' : form.prefill ? 'Add again' : 'Add'} accept="application/json,.json" disabled={waiting} onFiles={work.uploadPrefill} />
      </Document>
      {!isHuf && <Document title="Form 16" note={forms.length ? forms.map((s) => `${s.employer_name || 'Employer'}, salary ${formatINR(s.gross_salary ?? 0)}`).join('; ') : 'From your employer, in June. Has the exemptions and deductions the pre-filled file lacks'}>
        <FileButton text={busy === 'form16' ? 'Reading…' : forms.length ? 'Add another' : 'Add'} accept="application/pdf" disabled={waiting} onFiles={work.uploadForm16} />
      </Document>}
      <Document title="26AS, AIS and challans (optional)" note={paid.others + paid.self > 0 ? `Tax paid outside salary: ${formatINR(paid.others + paid.self)}` : 'More detail than the pre-filled file, if you want to check it. Nothing is counted twice'}>
        <FileButton text={busy === 'statement' ? 'Reading…' : 'Add'} accept="application/pdf" multiple disabled={waiting} onFiles={work.uploadStatements} />
      </Document>
      <Document title="Last filed return (optional)" note="The JSON file. Brings your details, bank accounts and losses, when you have no pre-filled file">
        <FileButton text="Add" accept="application/json,.json" disabled={waiting} onFiles={onFiled} />
      </Document>
      <div className="my-5"><Notes items={work.notes} /></div>
      <h3 className="mb-3 mt-8">Which return this is</h3>
      <Filing form={form} onChange={setForm} />
      <h3 className="mb-3 mt-8">Who is filing</h3>
      <Part title="Your details" note={form.pan ? `PAN ${maskPan(form.pan)}` : undefined} value={form.dob ? '' : <span className="text-warn">To fill in</span>}><Details form={form} onChange={setForm} /></Part>
      <Part title="Bank accounts" note="Every account you hold, one of them for the refund" value={accounts.length ? (refund ? accounts.length : <span className="text-warn">No refund account</span>) : <span className="text-warn">None yet</span>}>
        <RowsEditor columns={BANK_COLUMNS} rows={accounts} blank={{ account_type: 'SBA', is_refund_account: 'false' }} addText="Add bank account"
          onChange={(bank_accounts) => setForm({ ...form, bank_accounts })} />
      </Part>
    </>
  )
}
