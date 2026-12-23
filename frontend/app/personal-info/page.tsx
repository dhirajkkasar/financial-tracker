'use client'
import { useState } from 'react'
import { useFamilyInfo } from '@/hooks/useFamilyInfo'
import { useMembers } from '@/context/MemberContext'
import { usePrivateMode } from '@/context/PrivateModeContext'
import { matchesSearch, startCard } from '@/lib/familyInfo'
import { CARD_KINDS, FAMILY_SECTIONS } from '@/constants/familyInfo'
import { ErrorBanner } from '@/components/ui/ErrorBanner'
import { Skeleton } from '@/components/ui/Skeleton'
import { FamilyInfoCard } from '@/components/domain/FamilyInfoCard'
import { CardDraft, FamilyInfoForm } from '@/components/domain/FamilyInfoForm'

const buttonClass = 'rounded-lg border border-border bg-card px-3 py-1.5 text-xs font-medium text-primary transition-colors hover:bg-border'

export default function FamilyInfoPage() {
  const { cards, gaps, loading, error, reload, save, remove } = useFamilyInfo()
  const { members, selectedMemberIds } = useMembers()
  const { isPrivate } = usePrivateMode()
  const [query, setQuery] = useState('')
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState<CardDraft | null>(null)

  const ownerOf = (memberId: number | null) =>
    memberId === null ? 'Shared' : members.find((m) => m.id === memberId)?.name ?? ''
  const isShown = (memberId: number | null) => memberId === null || selectedMemberIds.includes(memberId)

  const shown = cards.filter((c) => isShown(c.member_id) && matchesSearch(c, ownerOf(c.member_id), query.trim()))
  const missing = editing ? gaps.filter((g) => isShown(g.member_id)) : []
  // a new card starts with the one person being looked at, if there is one
  const newOwner = selectedMemberIds.length === 1 ? selectedMemberIds[0] : null

  return (
    <div className="space-y-8">
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="mr-auto text-xl font-semibold text-primary">Family Info</h1>
        <input type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search" aria-label="Search family info"
               className="w-48 rounded-lg border border-border bg-card px-3 py-1.5 text-sm text-primary focus:outline-none focus:ring-2 focus:ring-accent print:hidden" />
        <button onClick={() => window.print()} className={`${buttonClass} print:hidden`}
                title={isPrivate ? 'Private mode is on, so numbers are hidden in the PDF too' : 'Choose "Save as PDF" in the print window'}>
          Print / PDF
        </button>
        <button onClick={() => setEditing(!editing)} aria-pressed={editing} className={`${buttonClass} print:hidden`}>
          {editing ? 'Done' : 'Edit'}
        </button>
      </div>

      {error && <ErrorBanner message={error} onRetry={reload} />}

      {missing.length > 0 && (
        <div className="rounded-xl border border-border bg-card p-4 text-xs print:hidden">
          <p className="mb-2 text-secondary">In the tracker, but not on any card here. Click one to add it.</p>
          <div className="flex flex-wrap gap-2">
            {missing.map((g) => (
              <button key={`${g.member_id}-${g.category}-${g.holding}`} className={buttonClass}
                      onClick={() => setDraft(startCard(g))}>
                {g.holding}
                <span className="text-tertiary"> · {CARD_KINDS[g.category].label}{members.length > 1 && ` · ${ownerOf(g.member_id)}`}</span>
              </button>
            ))}
          </div>
        </div>
      )}

      {loading ? (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">{[1, 2, 3].map((i) => <Skeleton key={i} className="h-36 w-full" />)}</div>
      ) : (
        <>
          {!editing && !error && shown.length === 0 && (
            <p className="text-sm text-tertiary">{query.trim() ? `Nothing matches "${query.trim()}"` : 'Nothing here yet. Click Edit to add the first card.'}</p>
          )}
          {FAMILY_SECTIONS.map(({ title, categories }) => {
            const entries = categories.flatMap((category) => shown.filter((c) => c.category === category))
            if (entries.length === 0 && (!editing || query.trim())) return null
            return (
              <section key={title}>
                <div className="mb-3 flex items-baseline gap-3 break-after-avoid">
                  <h2 className="text-xs font-semibold uppercase tracking-widest text-tertiary">{title}</h2>
                  {editing && (
                    <button onClick={() => setDraft({ category: categories[0], member_id: newOwner })} aria-label={`Add to ${title}`}
                            className="text-xs font-medium text-accent hover:underline print:hidden">
                      Add
                    </button>
                  )}
                </div>
                <div className="grid items-start gap-3 sm:grid-cols-2 lg:grid-cols-3">
                  {entries.map((card) => (
                    <FamilyInfoCard key={card.id} card={card} owner={members.length > 1 ? ownerOf(card.member_id) : null} editing={editing}
                                    onEdit={() => setDraft({ card, category: card.category, member_id: card.member_id })} />
                  ))}
                </div>
              </section>
            )
          })}
        </>
      )}

      {draft && <FamilyInfoForm draft={draft} members={members} onSave={save} onDelete={remove} onClose={() => setDraft(null)} />}
    </div>
  )
}
