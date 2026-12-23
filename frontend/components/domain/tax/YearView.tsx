'use client'
import { Fragment, useState } from 'react'
import Link from 'next/link'
import { useTaxSummary, useTaxYears } from '@/hooks/useTax'
import { usePrivateMoney } from '@/hooks/usePrivateMoney'
import { TAX_ROW_LABELS, assetHref } from '@/constants'
import { formatDate } from '@/lib/formatters'
import { currentFy } from '@/lib/fy'
import { IncomeForm } from '@/components/domain/tax/IncomeForm'
import { Payments } from '@/components/domain/tax/Payments'
import { ErrorBanner } from '@/components/ui/ErrorBanner'
import { RowsSkeleton } from '@/components/ui/Skeleton'
import { TaxRow, TaxSummaryResponse } from '@/types'

const rate = (r: TaxRow) => (r.is_slab ? `Your slab, ${r.rate_pct}%` : r.key === 'ltcg_112a' ? `${r.rate_pct}% above the tax-free part` : `${r.rate_pct}%`)

function Breakdown({ summary }: { summary: TaxSummaryResponse }) {
  const { formatINR } = usePrivateMoney()
  const [open, setOpen] = useState<string[]>([])
  const { rows, rebate_inr, total_tax_inr } = summary.estimate
  if (rows.length === 0) return <p className="text-secondary">No gains, interest or dividends in {summary.fy}.</p>
  return (
    <table className="tbl">
      <thead><tr><th>Income</th><th className="only-wide">Amount</th><th className="only-wide">Taxable</th><th>Tax</th></tr></thead>
      <tbody>
        {rows.map((r) => {
          const shown = open.includes(r.key)
          return (
            <Fragment key={r.key}>
              <tr>
                <td>
                  <button className="flex items-baseline gap-2 text-left font-semibold" aria-expanded={shown}
                    onClick={() => setOpen(shown ? open.filter((k) => k !== r.key) : [...open, r.key])}><span className="chev" aria-hidden />{TAX_ROW_LABELS[r.key]}</button>
                  <small className="pl-[18px]">{rate(r)}. {r.holdings.length} {r.holdings.length === 1 ? 'holding' : 'holdings'}<span className="only-phone block">{formatINR(r.amount_inr)}, of which {formatINR(r.taxable_inr)} taxable</span></small>
                </td>
                <td className="only-wide">{formatINR(r.amount_inr)}</td><td className="only-wide">{formatINR(r.taxable_inr)}</td><td>{formatINR(r.tax_inr)}</td>
              </tr>
              {shown && r.holdings.map((h) => (
                <tr key={h.asset_id} className="text-secondary">
                  <td className="pl-9!"><Link href={assetHref(h.asset_id)} className="hover:text-accent">{h.asset_name}</Link><span className="only-phone block">{formatINR(h.amount_inr)}</span></td>
                  <td className="only-wide">{formatINR(h.amount_inr)}</td><td className="only-wide" /><td />
                </tr>
              ))}
            </Fragment>
          )
        })}
        {rebate_inr > 0 && <tr><td>Rebate for a low total income</td><td className="only-wide" /><td className="only-wide" /><td>{formatINR(-rebate_inr)}</td></tr>}
      </tbody>
      <tfoot><tr><td>Estimated tax, with surcharge and cess</td><td className="only-wide" /><td className="only-wide" /><td>{formatINR(total_tax_inr)}</td></tr></tfoot>
    </table>
  )
}

export function YearView({ memberId }: { memberId: number }) {
  const running = currentFy()
  const { data: years } = useTaxYears()
  const [fy, setFy] = useState(running)
  const { data, loading, error, reload } = useTaxSummary(fy, memberId)
  const { formatINR } = usePrivateMoney()
  const [editing, setEditing] = useState(false)
  const summary = data?.fy === fy ? data : null
  const e = summary?.estimate
  const part = (label: string, value: number) => <div><p className="text-sm text-secondary">{label}</p><p className="text-lg font-semibold">{formatINR(value)}</p></div>
  const sign = (s: string) => <span className="self-end text-lg text-secondary">{s}</span>

  return (
    <>
      <div className="flex flex-wrap items-start justify-between gap-4">
        <p className="text-secondary">{fy === running ? (e && e.still_to_pay_inr < 0 ? 'Paid more than is due' : 'Still to pay') : 'Estimated tax'}, {fy}</p>
        <label className="ctl"><span className="text-secondary">Year</span>
          <select className="bg-card" value={fy} onChange={(ev) => { setFy(ev.target.value); setEditing(false) }}>
            {[...new Set([running, ...years.filter((y) => y <= running)])].sort().reverse().map((y) => <option key={y}>{y}</option>)}
          </select>
        </label>
      </div>
      {error && <ErrorBanner message={error} onRetry={reload} />}
      {!summary || !e ? loading && <RowsSkeleton /> : (
        <div className={loading ? 'opacity-60' : ''}>
          <p className="font-serif text-[clamp(38px,6vw,56px)] leading-none">{formatINR(fy === running ? Math.abs(e.still_to_pay_inr) : e.total_tax_inr)}</p>
          {fy === running ? (
            <>
              <p className="mt-3">{e.next_advance_tax_date
                ? <>The next advance-tax date is <b>{formatDate(e.next_advance_tax_date)}</b>.</> : 'All advance-tax dates of this year have passed.'}</p>
              <div className="mt-6 flex flex-wrap gap-x-5 gap-y-3 border-y border-border py-5">
                {part('Estimated tax', e.total_tax_inr)}{sign('−')}{part('Already paid', e.paid_inr)}{sign('=')}
                {part(e.still_to_pay_inr < 0 ? 'Paid too much' : 'Still to pay', Math.abs(e.still_to_pay_inr))}
              </div>
            </>
          ) : <p className="mt-3">This year has ended. <Link href={`/itr?member=${memberId}`} className="lnk">File a return</Link> works out the exact tax.{e.paid_inr > 0 && <> Of this estimate, {formatINR(e.paid_inr)} is paid.</>}</p>}
          <p className="mt-4 max-w-[78ch] text-sm text-secondary">
            On gains, interest and dividends {fy === running ? 'so far this year' : 'of that year'}. Salary is left out, because the employer deducts that.{' '}
            {summary.income_source_fy === null ? 'No total income is entered, so the highest tax band is assumed.'
              : <>Uses a total income of {formatINR(summary.total_income_inr)}{summary.income_source_fy !== fy && `, entered for ${summary.income_source_fy}`}.</>}{' '}
            <button className="lnk" aria-expanded={editing} onClick={() => setEditing(!editing)}>{summary.income_source_fy === null ? 'Enter income' : 'Change income'}</button>
          </p>
          {editing && <IncomeForm key={fy} fy={fy} memberId={memberId} income={summary.income_source_fy === null ? null : summary.total_income_inr}
            onCancel={() => setEditing(false)} onSaved={() => { setEditing(false); reload() }} />}
          <section className="mt-10"><h2 className="mb-4">What is taxed</h2><Breakdown summary={summary} /></section>
          <Payments fy={fy} memberId={memberId} payments={e.payments} total={e.paid_inr} onChange={reload} />
        </div>
      )}
    </>
  )
}
