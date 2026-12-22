import { AssetType, AssetClass } from '@/types'

export interface Member {
  id: number
  pan: string
  name: string
  is_default: boolean
  created_at: string
}

export const ASSET_TYPE_TO_CLASS: Record<AssetType, AssetClass> = {
  STOCK_IN: 'EQUITY',
  STOCK_US: 'EQUITY',
  RSU: 'EQUITY',
  MF: 'EQUITY',
  NPS: 'DEBT',
  FD: 'DEBT',
  RD: 'DEBT',
  PPF: 'DEBT',
  EPF: 'DEBT',
  GOLD: 'GOLD',
  SGB: 'GOLD',
  REAL_ESTATE: 'REAL_ESTATE',
}

export const ASSET_TYPE_LABELS: Record<AssetType, string> = {
  STOCK_IN: 'Indian Stocks',
  STOCK_US: 'US Stocks',
  MF: 'Mutual Funds',
  FD: 'Fixed Deposit',
  RD: 'Recurring Deposit',
  PPF: 'PPF',
  EPF: 'EPF',
  NPS: 'NPS',
  GOLD: 'Gold',
  SGB: 'Gold',   // taxed as a bond, shown as gold everywhere
  REAL_ESTATE: 'Real Estate',
  RSU: 'RSU',
}

export const ASSET_CLASS_COLORS: Record<AssetClass, string> = {
  EQUITY: '#6366f1',
  DEBT: '#22c55e',
  GOLD: '#f59e0b',
  REAL_ESTATE: '#ec4899',
  MIXED: '#8b5cf6',
}

export const ASSET_TYPE_COLORS: Record<AssetType, string> = {
  STOCK_IN: '#6366f1',
  STOCK_US: '#818cf8',
  MF: '#8b5cf6',
  FD: '#22c55e',
  RD: '#4ade80',
  PPF: '#14b8a6',
  EPF: '#06b6d4',
  NPS: '#0ea5e9',
  GOLD: '#f59e0b',
  SGB: '#fbbf24',
  REAL_ESTATE: '#ec4899',
  RSU: '#f97316',
}

export const XIRR_THRESHOLDS = { good: 0.12, average: 0.08 }

export interface NavPage { label: string; href: string }
export interface NavGroup { label: string; pages: readonly NavPage[] }

// Main tabs; a group with several pages shows them as subtabs and opens the first. Page addresses never change.
export const NAV_GROUPS: readonly NavGroup[] = [
  { label: 'Overview', pages: [{ label: 'Overview', href: '/' }] },
  { label: 'Equity', pages: [
    { label: 'Mutual Funds', href: '/mutual-funds' },
    { label: 'Stocks', href: '/stocks' },
    { label: 'US Stocks', href: '/us-stocks' },
  ] },
  { label: 'Fixed', pages: [
    { label: 'FD', href: '/deposits' },
    { label: 'PPF', href: '/ppf' },
    { label: 'EPF', href: '/epf' },
    { label: 'NPS', href: '/nps' },
  ] },
  { label: 'Gold', pages: [{ label: 'Gold', href: '/gold' }] },
  { label: 'Real Estate', pages: [{ label: 'Real Estate', href: '/real-estate' }] },
  { label: 'Tax', pages: [
    { label: 'ITR', href: '/itr' },
    { label: 'Tax', href: '/tax' },
  ] },
  { label: 'Goals', pages: [{ label: 'Goals', href: '/goals' }] },
  { label: 'Personal Info', pages: [{ label: 'Personal Info', href: '/personal-info' }] },
  { label: 'Imports', pages: [{ label: 'Imports', href: '/imports' }] },
]

// The page an asset detail belongs under, for highlighting the navigation
export const ASSET_TYPE_PAGE: Record<string, string> = {
  STOCK_IN: '/stocks', MF: '/mutual-funds', STOCK_US: '/us-stocks', RSU: '/us-stocks',
  FD: '/deposits', RD: '/deposits', PPF: '/ppf', EPF: '/epf', NPS: '/nps',
  GOLD: '/gold', SGB: '/gold', REAL_ESTATE: '/real-estate',
}

// What each kind of statement or import is called on the Imports page
export const STATEMENT_LABELS: Record<string, string> = {
  cas: 'CAMS statement', cdsl: 'CDSL eCAS', mfcentral: 'MF Central CAS', mfu: 'MFU statement',
  nps: 'NPS statement', epf: 'EPF passbook', ppf: 'PPF statement', zerodha: 'Zerodha tradebook',
  ibkr: 'IBKR trades', fidelity_open: 'Fidelity open lots', fidelity_closed: 'Fidelity closed lots',
  hdfc_fd: 'HDFC FD advice', icici_fd: 'ICICI FD advice', sbi_fd: 'SBI FD advice', paasa: 'Paasa weekly snapshot', paasa_order: 'Paasa order',
}
