'use client'
import { useEffect, useState } from 'react'
import Link from 'next/link'
import { usePathname, useSearchParams } from 'next/navigation'
import { ASSET_TYPE_PAGE, NavGroup } from '@/constants'
import { api } from '@/lib/api'
import MemberSelector from '@/components/ui/MemberSelector'
import { usePrivateMode } from '@/context/PrivateModeContext'
import { useDarkMode } from '@/context/DarkModeContext'

// Pages whose figures do not follow the member selection: their own one-PAN picker, or not per member
const NO_MEMBER_FILTER = ['/tax', '/itr', '/goals', '/imports', '/personal-info', '/assets/detail']

const matches = (href: string, path: string) => (href === '/' ? path === '/' : path.startsWith(href))

/** The page the navigation should highlight: an asset's detail page counts as the page of its type. */
function useCurrentPage(): string {
  const pathname = usePathname()
  const assetId = useSearchParams().get('id')
  const onAsset = pathname.startsWith('/assets/detail') && assetId
  const [assetPage, setAssetPage] = useState<{ id: string; href: string } | null>(null)
  useEffect(() => {
    if (!onAsset) return
    let live = true
    api.assets.get(Number(assetId))
      .then((a) => { if (live) setAssetPage({ id: assetId, href: ASSET_TYPE_PAGE[a.asset_type] ?? '' }) })
      .catch(() => {})
    return () => { live = false }
  }, [onAsset, assetId])
  if (onAsset) return assetPage?.id === assetId ? assetPage.href : ''
  return pathname
}

const tabClass = (active: boolean) =>
  `whitespace-nowrap rounded-md px-3 py-1.5 text-xs font-semibold uppercase tracking-[0.08em] transition-colors ${
    active ? 'bg-accent/15 text-accent ring-1 ring-accent/30' : 'text-secondary hover:bg-border hover:text-primary'
  }`

const subtabClass = (active: boolean) =>
  `whitespace-nowrap border-b-2 px-3 py-2 text-xs font-medium transition-colors ${
    active ? 'border-accent text-accent' : 'border-transparent text-secondary hover:text-primary'
  }`

export function TabNavClient({ groups }: { groups: readonly NavGroup[] }) {
  const page = useCurrentPage()
  const { isPrivate, toggle } = usePrivateMode()
  const { isDark, toggle: toggleDark } = useDarkMode()
  const current = groups.find((g) => g.pages.some((p) => matches(p.href, page)))
  const pathname = usePathname()
  const filtered = !NO_MEMBER_FILTER.some((p) => pathname.startsWith(p))

  return (
    <>
    <div className="flex items-center gap-2 py-2.5">
    {/* the tabs scroll on a narrow screen; the controls stay put, so the member menu is never clipped */}
    <div className="flex min-w-0 flex-1 items-center gap-1 overflow-x-auto">
      <span className="mr-5 font-serif text-base font-normal tracking-tight text-primary">
        Portfolio
      </span>
      {groups.map((group) => (
        <Link key={group.label} href={group.pages[0].href} className={tabClass(group === current)}
              aria-current={group === current ? 'page' : undefined}>
          {group.label}
        </Link>
      ))}
    </div>
      {filtered && <MemberSelector />}
      <button
        onClick={toggleDark}
        title={isDark ? 'Switch to light mode' : 'Switch to dark mode'}
        className="rounded-md px-2 py-1.5 text-secondary transition-colors hover:bg-border hover:text-primary"
      >
        {isDark ? (
          <svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <circle cx="12" cy="12" r="5"/>
            <line x1="12" y1="1" x2="12" y2="3"/>
            <line x1="12" y1="21" x2="12" y2="23"/>
            <line x1="4.22" y1="4.22" x2="5.64" y2="5.64"/>
            <line x1="18.36" y1="18.36" x2="19.78" y2="19.78"/>
            <line x1="1" y1="12" x2="3" y2="12"/>
            <line x1="21" y1="12" x2="23" y2="12"/>
            <line x1="4.22" y1="19.78" x2="5.64" y2="18.36"/>
            <line x1="18.36" y1="5.64" x2="19.78" y2="4.22"/>
          </svg>
        ) : (
          <svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/>
          </svg>
        )}
      </button>
      <button
        onClick={toggle}
        title={isPrivate ? 'Exit private mode' : 'Enter private mode'}
        className={`rounded-md px-2 py-1.5 transition-colors ${
          isPrivate
            ? 'bg-accent-subtle text-accent'
            : 'text-secondary hover:bg-border hover:text-primary'
        }`}
      >
        {isPrivate ? (
          <svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94"/>
            <path d="M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19"/>
            <line x1="1" y1="1" x2="23" y2="23"/>
          </svg>
        ) : (
          <svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/>
            <circle cx="12" cy="12" r="3"/>
          </svg>
        )}
      </button>
    </div>
    {current && current.pages.length > 1 && (
      <div className="-mt-1 flex items-center gap-1 overflow-x-auto" aria-label={`${current.label} pages`}>
        {current.pages.map((p) => (
          <Link key={p.href} href={p.href} className={subtabClass(matches(p.href, page))}
                aria-current={matches(p.href, page) ? 'page' : undefined}>
            {p.label}
          </Link>
        ))}
      </div>
    )}
    </>
  )
}
