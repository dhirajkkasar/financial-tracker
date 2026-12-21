'use client'
import React, { useState, useEffect, useMemo } from 'react'
import Link from 'next/link'
import { api } from '@/lib/api'
import { ASSET_TYPE_LABELS } from '@/constants'
import { usePrivateMoney } from '@/hooks/usePrivateMoney'
import { useMembers } from '@/context/MemberContext'
import {
  TaxSummaryResponse,
  UnrealisedResponse, UnrealisedLot, HarvestResponse, AssetType,
} from '@/types'
import { Skeleton } from '@/components/ui/Skeleton'
import { ErrorBanner } from '@/components/ui/ErrorBanner'
import { Pagination } from '@/components/ui/Pagination'
import { TaxIncomeCard } from '@/components/domain/TaxIncomeCard'
import { maskPan } from '@/lib/formatters'

function inferCurrentFy(): string {
  const now = new Date()
  const year = now.getFullYear()
  const month = now.getMonth() + 1 // 1-based
  const startYear = month >= 4 ? year : year - 1
  return `${startYear}-${String(startYear + 1).slice(-2)}`
}

function pickDefaultFy(fys: string[]): string {
  const current = inferCurrentFy()
  return fys.includes(current) ? current : fys[fys.length - 1] ?? current
}

const ASSET_CLASS_LABELS: Record<string, string> = {
  EQUITY: 'Equity',
  DEBT: 'Debt',
  GOLD: 'Gold',
  REAL_ESTATE: 'Real Estate',
}

// Unrealised section still groups by asset_class (now in response)
interface UnrealisedRow { cls: string; st: number; lt: number }

function rollupUnrealised(lots: UnrealisedLot[]): UnrealisedRow[] {
  const map: Record<string, UnrealisedRow> = {}
  for (const lot of lots) {
    if (lot.unrealised_gain == null) continue
    const cls = lot.asset_class ?? 'Other'
    if (!map[cls]) map[cls] = { cls, st: 0, lt: 0 }
    if (lot.is_short_term) map[cls].st += lot.unrealised_gain
    else map[cls].lt += lot.unrealised_gain
  }
  return Object.values(map).sort((a, b) => Math.abs(b.st + b.lt) - Math.abs(a.st + a.lt))
}

// ── Shared styles ─────────────────────────────────────────────────────────────

const card = 'rounded-xl border border-border bg-card p-5'
const cardStyle = { boxShadow: 'var(--shadow-card)' }
const th = 'pb-3 text-left text-[10px] font-semibold uppercase tracking-[0.1em] text-tertiary'
const thr = `${th} text-right`

function GainAmt({ value, fmt }: { value: number; fmt: (n: number) => string }) {
  if (value === 0) return <span className="text-tertiary">—</span>
  return <span className={`font-mono ${value >= 0 ? 'text-gain' : 'text-loss'}`}>{fmt(value)}</span>
}

function TaxEstimate({ value, fmt }: { value: number; fmt: (n: number) => string }) {
  if (value === 0) return <span className="text-tertiary">—</span>
  return <span className="font-mono text-loss">{fmt(value)}</span>
}

// ── Main page ─────────────────────────────────────────────────────────────────

export default function TaxPage() {
  const { formatINR } = usePrivateMoney()
  const { members } = useMembers()
  const [taxMemberId, setTaxMemberId] = useState<number | null>(null)
  const [fyOptions, setFyOptions] = useState<string[]>([])
  const [fy, setFy] = useState('')
  const [summary, setSummary] = useState<TaxSummaryResponse | null>(null)
  const [unrealised, setUnrealised] = useState<UnrealisedResponse | null>(null)
  const [harvest, setHarvest] = useState<HarvestResponse | null>(null)
  const [loadingSummary, setLoadingSummary] = useState(true)
  const [loadingUnrealised, setLoadingUnrealised] = useState(true)
  const [loadingHarvest, setLoadingHarvest] = useState(true)
  const [fyError, setFyError] = useState<string | null>(null)
  const [summaryError, setSummaryError] = useState<string | null>(null)
  const [unrealisedError, setUnrealisedError] = useState<string | null>(null)
  const [harvestError, setHarvestError] = useState<string | null>(null)

  // Bumped when income is saved: tax and savings depend on it
  const [incomeVersion, setIncomeVersion] = useState(0)

  const [harvestPage, setHarvestPage] = useState(1)
  const [harvestPageSize, setHarvestPageSize] = useState(10)

  // Set default member when members load
  useEffect(() => {
    if (members.length > 0 && taxMemberId === null) {
      setTaxMemberId(members[0].id)
    }
  }, [members, taxMemberId])

  useEffect(() => {
    api.tax.fiscalYears().then(({ fiscal_years }) => {
      setFyOptions(fiscal_years)
      setFy(pickDefaultFy(fiscal_years))
      setFyError(null)
    }).catch((e: Error) => setFyError(e.message))
  }, [])

  useEffect(() => {
    if (taxMemberId === null) return
    setLoadingUnrealised(true)
    setLoadingHarvest(true)
    setUnrealisedError(null)
    setHarvestError(null)
    api.tax.unrealised(taxMemberId).then(setUnrealised).catch((e: Error) => setUnrealisedError(e.message)).finally(() => setLoadingUnrealised(false))
    api.tax.harvestOpportunities(taxMemberId).then(setHarvest).catch((e: Error) => setHarvestError(e.message)).finally(() => setLoadingHarvest(false))
  }, [taxMemberId, incomeVersion])

  useEffect(() => {
    if (!fy || taxMemberId === null) return
    void (async () => {
      setLoadingSummary(true)
      setSummary(null)
      setSummaryError(null)
      try {
        const data = await api.tax.summary(fy, taxMemberId)
        setSummary(data)
      } catch (e) {
        setSummaryError(e instanceof Error ? e.message : 'Failed to load tax summary')
      } finally {
        setLoadingSummary(false)
      }
    })()
  }, [fy, taxMemberId, incomeVersion])

  const unrealisedRows = useMemo(() => rollupUnrealised(unrealised?.lots ?? []), [unrealised])
  const harvestRows = harvest?.opportunities ?? []
  const profit = harvest?.profit

  const harvestTotal = harvestRows.length
  const harvestTotalPages = Math.max(1, Math.ceil(harvestTotal / harvestPageSize))
  // Render-time clamp: when rows shrink or page size grows, show the last
  // valid page instead of an empty one. Handlers below clamp on change too.
  const safeHarvestPage = Math.min(Math.max(1, harvestPage), harvestTotalPages)
  const harvestSlice = harvestRows.slice((safeHarvestPage - 1) * harvestPageSize, safeHarvestPage * harvestPageSize)

  return (
    <div className="space-y-8">
      {(fyError ?? summaryError ?? unrealisedError ?? harvestError) && (
        <ErrorBanner message={(fyError ?? summaryError ?? unrealisedError ?? harvestError)!} />
      )}
      {/* Header + member + FY selector */}
      <div className="flex items-center justify-between gap-3 flex-wrap">
        <h1 className="text-2xl text-primary">Tax Summary</h1>
        <div className="flex items-center gap-2">
          {members.length > 0 && (
            <select
              value={taxMemberId ?? ''}
              onChange={(e) => setTaxMemberId(Number(e.target.value))}
              className="rounded-lg border border-border bg-card px-3 py-1.5 text-sm text-primary focus:outline-none focus:ring-2 focus:ring-accent"
            >
              {members.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name} — {maskPan(m.pan)}
                </option>
              ))}
            </select>
          )}
          <select
            value={fy}
            onChange={(e) => setFy(e.target.value)}
            className="rounded-lg border border-border bg-card px-3 py-1.5 text-sm text-primary focus:outline-none focus:ring-2 focus:ring-accent"
          >
            {fyOptions.map((f) => <option key={f} value={f}>FY {f}</option>)}
          </select>
        </div>
      </div>

      {summary && taxMemberId !== null && (
        <TaxIncomeCard
          key={`${taxMemberId}-${fy}`}
          fy={fy}
          memberId={taxMemberId}
          income={summary.total_income_inr}
          sourceFy={summary.income_source_fy}
          onSaved={() => setIncomeVersion((v) => v + 1)}
        />
      )}

      {/* ── Short-Term Capital Gains ── */}
      <div className={card} style={cardStyle}>
        <h2 className="mb-4 text-[10px] font-semibold uppercase tracking-[0.12em] text-tertiary">
          Short-Term Capital Gains — FY {fy}
        </h2>
        {loadingSummary ? (
          <div className="space-y-3">{[1,2,3].map((i) => <Skeleton key={i} className="h-10 rounded" />)}</div>
        ) : !summary?.stcg.assets.length ? (
          <p className="py-10 text-center text-sm text-tertiary">No short-term capital gains for FY {fy}</p>
        ) : (
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border">
                <th className={th}>Asset</th>
                <th className={thr}>Gain / Loss</th>
                <th className={thr}>Tax Rate</th>
                <th className={thr}>Tax Est.</th>
              </tr>
            </thead>
            <tbody>
              {summary.stcg.assets.map((a) => (
                <tr key={a.asset_id} className="border-b border-border last:border-0 hover:bg-accent-subtle/30 transition-colors">
                  <td className="py-3 pr-4">
                    <Link href={`/assets/detail?id=${a.asset_id}`} className="font-medium text-accent hover:underline">{a.asset_name}</Link>
                    <span className="ml-2 text-[10px] text-tertiary">{ASSET_TYPE_LABELS[a.asset_type as AssetType] ?? a.asset_type}</span>
                  </td>
                  <td className="py-3 pr-4 text-right"><GainAmt value={a.gain} fmt={formatINR} /></td>
                  <td className="py-3 pr-4 text-right text-xs text-secondary">
                    {a.is_slab ? 'slab' : a.tax_rate_pct !== null ? `${Number(a.tax_rate_pct.toFixed(2))}%` : '—'}
                  </td>
                  <td className="py-3 text-right"><TaxEstimate value={a.tax_estimate} fmt={formatINR} /></td>
                </tr>
              ))}
              {/* Footer total */}
              <tr className="border-t-2 border-border font-semibold">
                <td className="py-3 pr-4 text-primary">Total STCG</td>
                <td className="py-3 pr-4 text-right"><GainAmt value={summary.stcg.total_gain} fmt={formatINR} /></td>
                <td className="py-3 pr-4" />
                <td className="py-3 text-right"><TaxEstimate value={summary.stcg.total_tax} fmt={formatINR} /></td>
              </tr>
            </tbody>
          </table>
        )}
        {summary?.stcg.has_slab_items && !loadingSummary && (
          <p className="mt-3 text-[11px] text-tertiary">* Taxed at your slab rate, from the total income above.</p>
        )}
      </div>

      {/* ── Long-Term Capital Gains ── */}
      <div className={card} style={cardStyle}>
        <div className="mb-4 flex items-baseline justify-between">
          <h2 className="text-[10px] font-semibold uppercase tracking-[0.12em] text-tertiary">
            Long-Term Capital Gains — FY {fy}
          </h2>
          {summary && summary.ltcg.ltcg_exemption_used > 0 && !loadingSummary && (
            <span className="text-xs text-tertiary">
              Exemption: <span className="font-mono text-gain">{formatINR(summary.ltcg.ltcg_exemption_used)}</span>
            </span>
          )}
        </div>
        {loadingSummary ? (
          <div className="space-y-3">{[1,2,3].map((i) => <Skeleton key={i} className="h-10 rounded" />)}</div>
        ) : !summary?.ltcg.assets.length ? (
          <p className="py-10 text-center text-sm text-tertiary">No long-term capital gains for FY {fy}</p>
        ) : (
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border">
                <th className={th}>Asset</th>
                <th className={thr}>Gain / Loss</th>
                <th className={thr}>Tax Rate</th>
                <th className={thr}>Tax Est.</th>
              </tr>
            </thead>
            <tbody>
              {summary.ltcg.assets.map((a) => (
                <tr key={a.asset_id} className="border-b border-border last:border-0 hover:bg-accent-subtle/30 transition-colors">
                  <td className="py-3 pr-4">
                    <Link href={`/assets/detail?id=${a.asset_id}`} className="font-medium text-accent hover:underline">{a.asset_name}</Link>
                    <span className="ml-2 text-[10px] text-tertiary">{ASSET_TYPE_LABELS[a.asset_type as AssetType] ?? a.asset_type}</span>
                    {a.ltcg_exempt_eligible && (
                      <span className="ml-2 rounded bg-gain/10 px-1.5 py-0.5 text-[9px] font-medium text-gain">112A</span>
                    )}
                  </td>
                  <td className="py-3 pr-4 text-right"><GainAmt value={a.gain} fmt={formatINR} /></td>
                  <td className="py-3 pr-4 text-right text-xs text-secondary">
                    {a.is_slab ? 'slab' : a.tax_rate_pct !== null ? `${Number(a.tax_rate_pct.toFixed(2))}%` : '—'}
                  </td>
                  <td className="py-3 text-right"><TaxEstimate value={a.tax_estimate} fmt={formatINR} /></td>
                </tr>
              ))}
              {/* Footer total */}
              <tr className="border-t-2 border-border font-semibold">
                <td className="py-3 pr-4 text-primary">Total LTCG</td>
                <td className="py-3 pr-4 text-right"><GainAmt value={summary.ltcg.total_gain} fmt={formatINR} /></td>
                <td className="py-3 pr-4" />
                <td className="py-3 text-right"><TaxEstimate value={summary.ltcg.total_tax} fmt={formatINR} /></td>
              </tr>
            </tbody>
          </table>
        )}
        {summary?.ltcg.has_slab_items && !loadingSummary && (
          <p className="mt-3 text-[11px] text-tertiary">* Taxed at your slab rate, from the total income above.</p>
        )}
      </div>

      {/* ── Interest Income ── */}
      <div className={card} style={cardStyle}>
        <div className="mb-4 flex items-baseline justify-between">
          <h2 className="text-[10px] font-semibold uppercase tracking-[0.12em] text-tertiary">
            Interest Income — FY {fy}
          </h2>
          {summary && !loadingSummary && summary.interest.slab_rate_pct != null && (
            <span className="text-xs text-tertiary">Slab rate: {summary.interest.slab_rate_pct}%</span>
          )}
        </div>
        {loadingSummary ? (
          <div className="space-y-3">{[1,2,3].map((i) => <Skeleton key={i} className="h-10 rounded" />)}</div>
        ) : !summary?.interest.assets.length ? (
          <p className="py-10 text-center text-sm text-tertiary">No interest income for FY {fy}</p>
        ) : (
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border">
                <th className={th}>Asset</th>
                <th className={thr}>Interest</th>
                <th className={thr}>Tax Est.</th>
              </tr>
            </thead>
            <tbody>
              {summary.interest.assets.map((a) => (
                <tr key={a.asset_id} className="border-b border-border last:border-0 hover:bg-accent-subtle/30 transition-colors">
                  <td className="py-3 pr-4">
                    <Link href={`/assets/detail?id=${a.asset_id}`} className="font-medium text-accent hover:underline">{a.asset_name}</Link>
                    <span className="ml-2 text-[10px] text-tertiary">{ASSET_TYPE_LABELS[a.asset_type as AssetType] ?? a.asset_type}</span>
                  </td>
                  <td className="py-3 pr-4 text-right font-mono text-gain">{formatINR(a.interest)}</td>
                  <td className="py-3 text-right"><TaxEstimate value={a.tax_estimate} fmt={formatINR} /></td>
                </tr>
              ))}
              {/* Footer total */}
              <tr className="border-t-2 border-border font-semibold">
                <td className="py-3 pr-4 text-primary">Total Interest</td>
                <td className="py-3 pr-4 text-right font-mono text-gain">{summary ? formatINR(summary.interest.total_interest) : '—'}</td>
                <td className="py-3 text-right"><TaxEstimate value={summary?.interest.total_tax ?? 0} fmt={formatINR} /></td>
              </tr>
            </tbody>
          </table>
        )}
        <p className="mt-3 text-[11px] text-tertiary">Interest income is taxed at your income slab rate.</p>
      </div>

      {/* ── Unrealised gains ── */}
      <div className={card} style={cardStyle}>
        <div className="mb-4 flex items-baseline justify-between">
          <h2 className="text-[10px] font-semibold uppercase tracking-[0.12em] text-tertiary">Unrealised Gains (Open Positions)</h2>
          {unrealised && (
            <span className="text-xs text-tertiary">
              Total: <span className={`font-mono ${unrealised.totals.total_unrealised >= 0 ? 'text-gain' : 'text-loss'}`}>{formatINR(unrealised.totals.total_unrealised)}</span>
              {unrealised.totals.near_threshold_count > 0 && (
                <span className="ml-3 text-gold">⚠ {unrealised.totals.near_threshold_count} near ₹1.25L threshold</span>
              )}
            </span>
          )}
        </div>
        {loadingUnrealised ? (
          <div className="space-y-3">{[1,2,3].map((i) => <Skeleton key={i} className="h-10 rounded" />)}</div>
        ) : unrealisedRows.length === 0 ? (
          <p className="py-8 text-center text-sm text-tertiary">No open positions with price data</p>
        ) : (
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border">
                <th className={th}>Category</th>
                <th className={thr}>ST Unrealised</th>
                <th className={thr}>LT Unrealised</th>
                <th className={thr}>Total</th>
              </tr>
            </thead>
            <tbody>
              {unrealisedRows.map((row) => (
                <tr key={row.cls} className="border-b border-border last:border-0 hover:bg-accent-subtle/30 transition-colors">
                  <td className="py-3 pr-4 font-medium text-primary">{ASSET_CLASS_LABELS[row.cls] ?? row.cls}</td>
                  <td className="py-3 pr-4 text-right"><GainAmt value={row.st} fmt={formatINR} /></td>
                  <td className="py-3 pr-4 text-right"><GainAmt value={row.lt} fmt={formatINR} /></td>
                  <td className={`py-3 text-right font-mono font-medium ${row.st + row.lt >= 0 ? 'text-gain' : 'text-loss'}`}>
                    {formatINR(row.st + row.lt)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {/* ── Tax-profit harvesting ── */}
      <div className={card} style={cardStyle}>
        <div className="mb-1 flex items-baseline justify-between gap-3 flex-wrap">
          <h2 className="text-[10px] font-semibold uppercase tracking-[0.12em] text-tertiary">
            Tax-Profit Harvesting Opportunities{harvest ? ` — FY ${harvest.fy}` : ''}
          </h2>
          {profit && (
            <span className="text-xs text-tertiary">
              Tax-free gain left: <span className="font-mono text-gain">{formatINR(profit.exemption_remaining)}</span>
              {' '}of {formatINR(profit.exemption_limit)}
            </span>
          )}
        </div>
        <p className="mt-1 text-xs text-tertiary">
          Long-term gains on Indian shares and equity funds are tax-free up to the yearly limit. Selling these units and
          buying them back raises your purchase cost, so less is taxed later.
        </p>
        {loadingHarvest ? (
          <div className="mt-4 space-y-3">{[1,2,3].map((i) => <Skeleton key={i} className="h-10 rounded" />)}</div>
        ) : !profit?.opportunities.length ? (
          <p className="py-8 text-center text-sm text-tertiary">
            {profit && profit.exemption_remaining <= 0
              ? 'The tax-free limit for this year is already used'
              : 'No long-term equity gains to harvest'}
          </p>
        ) : (
          <>
            <table className="mt-4 w-full text-sm">
              <thead>
                <tr className="border-b border-border">
                  <th className={th}>Asset</th>
                  <th className={thr}>Units to Sell</th>
                  <th className={thr}>Sale Value</th>
                  <th className={thr}>Tax-Free Gain</th>
                  <th className={thr}>Future Tax Saved</th>
                </tr>
              </thead>
              <tbody>
                {profit.opportunities.map((row) => (
                  <tr key={row.asset_id} className="border-b border-border last:border-0 hover:bg-accent-subtle/30 transition-colors">
                    <td className="py-2.5 pr-4">
                      <Link href={`/assets/detail?id=${row.asset_id}`} className="font-medium text-accent hover:underline">{row.asset_name}</Link>
                      <span className="ml-2 text-[10px] text-tertiary">{ASSET_TYPE_LABELS[row.asset_type]}</span>
                    </td>
                    <td className="py-2.5 pr-4 text-right font-mono">{row.units_to_sell.toLocaleString('en-IN', { maximumFractionDigits: 3 })}</td>
                    <td className="py-2.5 pr-4 text-right font-mono">{formatINR(row.sale_value)}</td>
                    <td className="py-2.5 pr-4 text-right font-mono text-gain">{formatINR(row.gain)}</td>
                    <td className="py-2.5 text-right font-mono font-semibold text-gain">{formatINR(row.tax_saved)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="mt-3 text-[11px] text-tertiary">
              Each row is an alternative. If you combine them, keep the total gain within {formatINR(profit.exemption_remaining)}.
              Units are sold oldest first. Units you buy back need another 12 months to be long-term, and exit loads or
              brokerage are not included.
            </p>
          </>
        )}
      </div>

      {/* ── Tax-loss harvesting ── */}
      <div className={card} style={cardStyle}>
        <div className="mb-1 flex items-baseline justify-between gap-3 flex-wrap">
          <h2 className="text-[10px] font-semibold uppercase tracking-[0.12em] text-tertiary">
            Tax-Loss Harvesting Opportunities{harvest ? ` — FY ${harvest.fy}` : ''}
          </h2>
          {harvestRows.length > 0 && harvest && (
            <span className="text-xs text-tertiary">
              All together: <span className="font-mono text-loss">{formatINR(harvest.loss_totals.loss)}</span> loss,
              saves <span className="font-mono text-gain">{formatINR(harvest.loss_totals.tax_saved)}</span>
            </span>
          )}
        </div>
        <p className="mt-1 text-xs text-tertiary">Selling these books a loss that is set off against gains you have already booked this year.</p>
        {loadingHarvest ? (
          <div className="mt-4 space-y-3">{[1,2,3].map((i) => <Skeleton key={i} className="h-10 rounded" />)}</div>
        ) : harvestRows.length === 0 ? (
          <p className="py-8 text-center text-sm text-tertiary">No losses that can be booked</p>
        ) : (
          <>
            <table className="mt-4 w-full text-sm">
              <thead>
                <tr className="border-b border-border">
                  <th className={th}>Asset</th>
                  <th className={thr}>Units to Sell</th>
                  <th className={thr}>Sale Value</th>
                  <th className={thr}>ST Loss</th>
                  <th className={thr}>LT Loss</th>
                  <th className={thr}>Tax Saved This Year</th>
                </tr>
              </thead>
              <tbody>
                {harvestSlice.map((row) => (
                  <tr key={row.asset_id} className="border-b border-border last:border-0 hover:bg-loss-subtle/30 transition-colors">
                    <td className="py-2.5 pr-4">
                      <Link href={`/assets/detail?id=${row.asset_id}`} className="font-medium text-accent hover:underline">{row.asset_name}</Link>
                      <span className="ml-2 text-[10px] text-tertiary">{ASSET_TYPE_LABELS[row.asset_type]}</span>
                    </td>
                    <td className="py-2.5 pr-4 text-right font-mono">{row.units_to_sell.toLocaleString('en-IN', { maximumFractionDigits: 3 })}</td>
                    <td className="py-2.5 pr-4 text-right font-mono">{formatINR(row.sale_value)}</td>
                    <td className="py-2.5 pr-4 text-right font-mono text-loss">{row.st_loss ? formatINR(row.st_loss) : '—'}</td>
                    <td className="py-2.5 pr-4 text-right font-mono text-loss">{row.lt_loss ? formatINR(row.lt_loss) : '—'}</td>
                    <td className="py-2.5 text-right font-mono font-semibold text-gain">
                      {row.tax_saved > 0 ? formatINR(row.tax_saved) : <span className="font-normal text-tertiary">carries forward</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <Pagination
              page={safeHarvestPage}
              pageSize={harvestPageSize}
              total={harvestTotal}
              totalPages={harvestTotalPages}
              onPageChange={(p) => setHarvestPage(Math.min(Math.max(1, p), harvestTotalPages))}
              onPageSizeChange={(s) => { setHarvestPageSize(s); setHarvestPage(1) }}
            />
            <p className="mt-3 text-[11px] text-tertiary">
              Indian shares and funds are sold oldest first, so losses that sit behind older gains are not listed. A loss you
              cannot use this year carries forward for 8 years if you file your return on time.
            </p>
          </>
        )}
      </div>
    </div>
  )
}
