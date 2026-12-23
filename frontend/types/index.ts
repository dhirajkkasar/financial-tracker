export type AssetType =
  | 'STOCK_IN' | 'STOCK_US' | 'MF' | 'FD' | 'RD'
  | 'PPF' | 'EPF' | 'NPS' | 'GOLD' | 'SGB' | 'REAL_ESTATE' | 'RSU'

export type AssetClass = 'EQUITY' | 'DEBT' | 'GOLD' | 'REAL_ESTATE' | 'MIXED'

export type TransactionType =
  | 'BUY' | 'SELL' | 'SIP' | 'REDEMPTION' | 'DIVIDEND' | 'INTEREST'
  | 'CONTRIBUTION' | 'WITHDRAWAL' | 'SWITCH_IN' | 'SWITCH_OUT'
  | 'BONUS' | 'SPLIT' | 'VEST' | 'TRANSFER' | 'BILLING'

export interface GoalRef {
  id: number
  name: string
}

export interface Asset {
  id: number
  name: string
  identifier: string | null
  asset_type: AssetType
  asset_class: AssetClass
  currency: string
  is_active: boolean
  scheme_category: string | null
  notes: string | null
  created_at: string
  goals: GoalRef[]
}

export interface Transaction {
  id: number
  txn_id: string
  asset_id: number
  type: TransactionType
  date: string
  units: number | null
  price_per_unit: number | null
  forex_rate: number | null
  amount_inr: number   // INR decimal
  charges_inr: number  // INR decimal
  lot_id: string | null
  notes: string | null
  created_at: string
}

export interface Valuation {
  id: number
  asset_id: number
  date: string
  value_inr: number  // INR decimal
  source: string
  notes: string | null
}

export interface FDDetail {
  id: number
  asset_id: number
  bank: string
  fd_type: 'FD' | 'RD'
  principal_amount: number  // INR decimal
  interest_rate_pct: number
  compounding: 'MONTHLY' | 'QUARTERLY' | 'HALF_YEARLY' | 'YEARLY'
  start_date: string
  maturity_date: string
  maturity_amount: number | null
  is_matured: boolean
  tds_applicable: boolean
  notes: string | null
}

export interface GoalAllocationWithAsset {
  id: number
  goal_id: number
  asset_id: number
  asset_name: string
  asset_type: AssetType
  allocation_pct: number
  current_value_inr: number | null
  value_toward_goal: number | null
}

export interface Goal {
  id: number
  name: string
  target_amount_inr: number  // INR decimal
  target_date: string
  notes: string | null
  created_at: string
  current_value_inr: number
  remaining_inr: number
  progress_pct: number
  allocations: GoalAllocationWithAsset[]
}

export interface GoalAllocation {
  id: number
  goal_id: number
  asset_id: number
  allocation_pct: number
}

export interface ReturnResult {
  asset_id: number
  asset_type: string
  xirr: number | null
  cagr: number | null
  absolute_return: number | null  // current P&L (unrealised only)
  alltime_pnl?: number | null     // unrealised + realised + dividends − fees; null when not computable
  total_invested: number | null
  current_value: number | null
  message: string | null
  maturity_amount: number | null
  accrued_value_today: number | null
  days_to_maturity: number | null
  // Currently held units and average cost (market-based assets only)
  total_units?: number | null
  avg_price?: number | null
  current_price?: number | null
  // Lot-based gain breakdown (null for non-lot assets or SGB)
  st_unrealised_gain?: number | null
  lt_unrealised_gain?: number | null
  st_realised_gain?: number | null
  lt_realised_gain?: number | null
  // FD/RD tax fields
  taxable_interest?: number | null
  potential_tax_30pct?: number | null
  // EPF: paid into the pension scheme (EPS), in none of the figures above
  pension_contributed?: number | null
  // Price cache metadata
  price_is_stale?: boolean | null
  price_fetched_at?: string | null
}

export interface PortfolioSnapshot {
  date: string
  total_value_inr: number
  breakdown: Record<string, number>
}

export interface BulkReturnResponse {
  returns: ReturnResult[]
}

export interface OverviewReturns {
  total_invested: number
  total_current_value: number
  current_pnl?: number | null     // unrealised, open holdings
  alltime_pnl?: number | null     // unrealised + realised + dividends − fees, closed holdings included
  absolute_return: number
  xirr: number | null
  st_unrealised_gain?: number | null
  lt_unrealised_gain?: number | null
  st_realised_gain?: number | null
  lt_realised_gain?: number | null
  total_taxable_interest?: number | null
  total_potential_tax?: number | null
}

export interface AssetTypeBreakdownEntry {
  asset_type: AssetType
  total_invested: number
  total_current_value: number
  xirr: number | null
  current_pnl: number | null
  alltime_pnl: number | null
}

export interface BreakdownResponse {
  breakdown: AssetTypeBreakdownEntry[]
}

export interface LotEntry {
  lot_id: string
  buy_date: string
  units_remaining: number
  buy_price_per_unit: number
  buy_amount_inr: number
  current_value: number | null
  unrealised_gain: number | null
  holding_days: number
  is_short_term: boolean
}

export interface MatchedSell {
  lot_id: string
  sell_date: string
  buy_date: string
  units_sold: number
  units_remaining: number
  buy_price_per_unit: number
  sell_price_per_unit: number
  realised_gain_inr: number
}

export interface PaginatedItems<T> {
  items: T[]
  total: number
  page: number
  page_size: number
  total_pages: number
}

export interface LotsResponse {
  open_lots: PaginatedItems<LotEntry>
  matched_sells: PaginatedItems<MatchedSell>
}

export interface PaginatedTransactions {
  items: Transaction[]
  total: number
  page: number
  page_size: number
  total_pages: number
}

export interface AllocationEntry {
  asset_class: string
  value_inr: number
  pct_of_total: number
}

export interface AllocationResponse {
  total_value: number
  allocations: AllocationEntry[]
}

export interface GainerEntry {
  asset_id: number
  name: string
  asset_type: AssetType
  total_invested: number | null
  current_value: number | null
  absolute_return_pct: number | null
  xirr: number | null
}

export interface GainersResponse {
  gainers: GainerEntry[]
  losers: GainerEntry[]
}

export type FamilyCardCategory =
  | 'IDENTITY' | 'EMPLOYER' | 'BANK' | 'CARD' | 'ACCOUNT' | 'MF_FOLIO' | 'INSURANCE' | 'LOAN' | 'PROPERTY'
  | 'VEHICLE' | 'UTILITY' | 'CONTACT' | 'DOCUMENT' | 'LINK' | 'OTHER'

export interface FamilyCardInput {
  category: FamilyCardCategory
  label: string
  member_id: number | null    // null: shared by the household
  fields: Record<string, string> | null
  notes: string | null
}

export interface FamilyCard extends FamilyCardInput { id: number }

/** A holding none of the member's cards mention, and the kind of card to add. */
export interface MissingFamilyCard {
  member_id: number | null
  category: FamilyCardCategory
  holding: string
}

// ── Tax types ──────────────────────────────────────────────────────────────

export interface StcgAssetEntry {
  asset_id: number
  asset_name: string
  asset_type: AssetType
  gain: number
  tax_estimate: number
  is_slab: boolean
  tax_rate_pct: number | null
}

export interface LtcgAssetEntry {
  asset_id: number
  asset_name: string
  asset_type: AssetType
  gain: number
  tax_estimate: number
  is_slab: boolean
  tax_rate_pct: number | null
  ltcg_exempt_eligible: boolean
}

export interface InterestAssetEntry {
  asset_id: number
  asset_name: string
  asset_type: AssetType
  interest: number
  tax_estimate: number
}

export interface StcgSection {
  total_gain: number
  total_tax: number
  has_slab_items: boolean
  assets: StcgAssetEntry[]
}

export interface LtcgSection {
  total_gain: number
  total_tax: number
  ltcg_exemption_used: number
  has_slab_items: boolean
  assets: LtcgAssetEntry[]
}

export interface InterestSection {
  total_interest: number
  total_tax: number
  slab_rate_pct: number
  assets: InterestAssetEntry[]
}

export interface TaxSummaryResponse {
  total_income_inr: number
  income_source_fy: string | null   // null = nothing entered, top slab assumed
  fy: string
  stcg: StcgSection
  ltcg: LtcgSection
  interest: InterestSection
}

export interface UnrealisedLot {
  asset_id: number
  asset_name: string
  asset_type: AssetType
  asset_class: AssetClass
  lot_id: string
  buy_date: string
  units_remaining: number
  buy_price_per_unit: number
  buy_amount_inr: number
  current_value: number | null
  unrealised_gain: number | null
  holding_days: number
  is_short_term: boolean
  near_ltcg_threshold: boolean
}

export interface UnrealisedTotals {
  total_st_unrealised: number
  total_lt_unrealised: number
  total_unrealised: number
  near_threshold_count: number
}

export interface UnrealisedResponse {
  lots: UnrealisedLot[]
  totals: UnrealisedTotals
}

interface HarvestRow {
  asset_id: number
  asset_name: string
  asset_type: AssetType
  asset_class: AssetClass
  units_to_sell: number
  sale_value: number
  tax_saved: number
}

export interface LossOpportunity extends HarvestRow {
  unrealised_loss: number
  st_loss: number
  lt_loss: number
}

export interface ProfitOpportunity extends HarvestRow {
  gain: number
}

export interface HarvestResponse {
  fy: string
  opportunities: LossOpportunity[]
  loss_totals: { loss: number; tax_saved: number }
  profit: {
    exemption_limit: number
    exemption_used: number
    exemption_remaining: number
    opportunities: ProfitOpportunity[]   // alternatives: each alone fits in exemption_remaining
  }
}

// ── ITR preparation ───────────────────────────────────────────────────────────

export interface ItrReturnSummary {
  id: number
  member_id: number
  fy_label: string
  ay_label: string
  form_type: string          // "ITR1" | "ITR2"
  status: string             // "draft" | "generated"
  schema_version: string | null
  generated_at: string | null
  created_at: string
  updated_at: string
}

/** One employer's Form 16 as parsed (or hand-entered). */
export interface Form16SummaryInput {
  employer_name?: string
  employer_tan?: string
  period_from?: string | null
  period_to?: string | null
  gross_salary?: number
  exemptions_10?: number
  exemptions_10_new_regime?: number | null    // the part still exempt under s.115BAC
  employer_address?: string
  employer_city?: string
  employer_state_code?: string
  employer_pin?: number | null
  standard_deduction?: number
  professional_tax?: number
  total_taxable_income?: number
  tds?: number
  chapter_via?: Record<string, number>
}

export interface OtherIncomeInput {
  savings_interest?: number
  other_interest?: number
  dividends?: number
  interest_on_it_refund?: number
  term_deposit_interest_override?: number | null
  dividend_quarters?: Record<string, number>
}

export interface PaymentInput {
  reference?: string
  amount?: number
}

export interface HealthInsuranceInput {
  self_premium?: number
  self_insurer?: string
  self_policy?: string
  self_checkup?: number
  parents_premium?: number
  parents_insurer?: string
  parents_policy?: string
  parents_checkup?: number
  parents_senior?: boolean
}

export interface DeductionsInput {
  section_80c?: PaymentInput[]
  health?: HealthInsuranceInput
  other?: Record<string, number>      // schema section name -> amount
}

export interface PropertyInput {
  description?: string
  line1?: string
  area?: string
  city?: string
  state_code?: string
  pin?: number | null
  amount?: number
}

/** Schedule AL, at cost on 31 March. */
export interface AssetsLiabilitiesInput {
  immovable?: PropertyInput[]
  deposits?: number
  shares?: number
  insurance?: number
  loans_given?: number
  cash?: number
  jewellery?: number
  art?: number
  vehicles?: number
  liabilities?: number
  confirmed_fy?: string
}

/** What a return still lacks. Advice only. */
export interface ItrReadiness {
  ready: boolean
  missing: string[]
  sold: string[]
}

export interface ItrAddressInput {
  line1?: string
  building?: string
  road?: string
  line2?: string
  city?: string
  state_code?: string
  pin?: number | null
  mobile?: string | null
  email?: string | null
}

export interface BankAccountInput {
  bank_name?: string
  account_number?: string
  ifsc?: string
  account_type?: string
  is_refund_account?: boolean | string
}

export interface ItrFiledImport extends ItrReturnSummary {
  warnings: string[]
}

export interface TdsCreditInput {
  deductor_name?: string
  tan?: string
  section?: string
  gross_amount?: number
  tds?: number
}

export interface TcsCreditInput {
  collector_name?: string
  tan?: string
  amount?: number
}

export interface ChallanInput {
  bsr_code?: string
  date?: string
  serial?: string
  amount?: number
}

/** A foreign holding the portfolio found for Schedule FA. */
export interface ForeignHolding {
  asset_id: number
  name: string
  identifier: string
  units_opening: number
  units_closing: number
  first_acquired: string
  initial_inr: number
  gross_proceeds_inr: number
}

export interface ForeignAssetOverride {
  asset?: string            // portfolio asset this row describes
  country: string
  entity: string
  address?: string
  zip_code?: string
  currency?: string
  fx_rate?: number | null
  initial?: number
  peak?: number
  closing?: number
  gross_paid?: number
  derived?: string[]        // cells the app filled; typing in one makes it yours
}

export interface ForeignInput {
  country?: string
  tin?: string
  dividends?: number
  tax_paid_abroad?: number
  relief_section?: '90' | '90A' | '91'
  fa_asset_overrides?: ForeignAssetOverride[]
}

export interface ItrInput {
  member_id: number
  fy_label: string
  ay_label: string
  regime?: 'new' | 'old'
  pan?: string
  name?: string
  dob?: string | null
  first_name?: string
  middle_name?: string
  last_name?: string
  aadhaar?: string
  address?: ItrAddressInput
  bank_accounts?: BankAccountInput[]
  salary?: Form16SummaryInput[]
  other_income?: OtherIncomeInput
  foreign?: ForeignInput
  tds_credits?: TdsCreditInput[]
  tcs_credits?: TcsCreditInput[]
  challans?: ChallanInput[]
  deductions?: DeductionsInput
  assets_liabilities?: AssetsLiabilitiesInput | null
  verification?: Record<string, unknown>
}

export interface ItrReturnDetail extends ItrReturnSummary {
  input: ItrInput
}

export interface ItrRegimeTax {
  regime: string
  normal_income: number
  total_tax_inr: number
  chapter_via_inr: number
  [key: string]: number | string
}

export interface ItrRegimeComparison {
  new: ItrRegimeTax
  old: ItrRegimeTax
  better: 'new' | 'old'
  saving_inr: number
}

export interface ItrDraft {
  member_id: number
  fy_label: string
  ay_label: string
  form: string               // "ITR1" | "ITR2"
  form_reasons: string[]
  salary_taxable: number
  buckets: Record<string, number>
  gross: Record<string, number>
  tax: Record<string, number | string>
  schedule_112a: Record<string, unknown>
  setoff: Record<string, number>
  carryforward: Record<string, unknown>
  cyl: Record<string, number>
  foreign_assets: unknown[]
  foreign_income: unknown[]
  foreign_holdings: ForeignHolding[]
  blockers: string[]         // subset of warnings; generation is refused until resolved
  regime_comparison: ItrRegimeComparison
  dividend_periods: Record<string, number>
  portfolio_assets: AssetsLiabilitiesInput
  needs_assets_liabilities: boolean
  warnings: string[]
}

export interface ItrValidationIssue {
  path: string
  message: string
  rule: string
}

export interface ItrValidation {
  ok: boolean
  form: string
  schema_version: string
  issues: ItrValidationIssue[]
}

export interface ItrForm16Upload {
  input: ItrInput
  warnings: string[]
}

// ── Statements inbox ────────────────────────────────────────────────────────

export type InboxFileStatus = 'saved' | 'matched' | 'waiting' | 'duplicate' | 'dismissed'

export interface InboxFile {
  id: number | null
  filename: string
  sender: string
  subject: string
  received_at: string | null
  kind: string | null
  member_id: number | null
  status: InboxFileStatus
  reasons: string[]
  added: number
  matched: number
  batch_id: number | null
}

export interface CheckResult {
  dry_run: boolean
  files: InboxFile[]
  ignored: number
}

export interface JobStatus {
  last_ok: string | null
  last_error: string | null
}

export interface ScheduleStatus {
  enabled: boolean
  prices: JobStatus
  statements: JobStatus & { next: string }
}

export interface MissingStatement {
  member_id: number
  kind: string
  last_received: string
}

export interface ImportBatch {
  id: number
  source: string
  filename: string | null
  member_id: number | null
  period_start: string | null
  period_end: string | null
  inserted: number
  skipped: number
  pruned: number
  changes: number
  created_at: string
  undone_at: string | null
}
