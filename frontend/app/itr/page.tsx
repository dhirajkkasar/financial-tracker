'use client'
import { Suspense, useState } from 'react'
import { api, apiUrl } from '@/lib/api'
import { useItrReturns, useItrYears } from '@/hooks/useItrReturn'
import { useQuery } from '@/hooks/useQuery'
import { useTaxPerson } from '@/hooks/useTaxPerson'
import { lastCompletedFy } from '@/lib/fy'
import { FileButton } from '@/components/domain/itr/fields'
import { ReturnSteps } from '@/components/domain/itr/ReturnSteps'
import { TaxHeader } from '@/components/domain/tax/TaxHeader'
import { ErrorBanner } from '@/components/ui/ErrorBanner'
import { RowsSkeleton } from '@/components/ui/Skeleton'
import { ItrReturnDetail } from '@/types'

const importFiled = async (memberId: number, file: File) => {
  const result = await api.itr.importFiled(memberId, file)
  return [`Read the filed return for assessment year ${result.ay_label}. Its details and losses carry into the next year.`, ...result.warnings]
}

function OpenReturn({ id, memberId }: { id: number; memberId: number }) {
  const { data, loading, error, reload } = useQuery<ItrReturnDetail | null>(() => api.itr.get(id), null, String(id))
  if (error) return <ErrorBanner message={error} onRetry={reload} />
  if (!data) return loading ? <RowsSkeleton rows={6} /> : null
  return <ReturnSteps key={id} record={data} onFiled={(file) => importFiled(memberId, file)} />
}

function Returns({ memberId }: { memberId: number }) {
  const { data: years } = useItrYears()
  const { data: returns, loading, error, reload } = useItrReturns(memberId)
  const [chosen, setChosen] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [notes, setNotes] = useState<string[]>([])
  const [problem, setProblem] = useState<string | null>(null)

  // Only a year that has ended can be filed; the last one is what people come for. Returns begun earlier stay reachable
  const ended = years.filter((y) => y <= lastCompletedFy()).sort().reverse()
  const fallback = ended[0] ?? lastCompletedFy()
  const offered = [...new Set([...ended, ...returns.map((r) => r.fy_label), fallback])].sort().reverse()
  const fy = chosen ?? fallback
  const record = returns.find((r) => r.fy_label === fy)

  async function act(work: () => Promise<void>) {
    setBusy(true)
    setProblem(null)
    try {
      await work()
      reload()
    } catch (e) {
      setProblem((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <div className="mb-7 flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2>Return for {fy}</h2>
          <p className="mt-1 text-secondary">{!record ? 'Not started' : record.status === 'filed' ? 'Filed' : record.form_type === 'ITR1' ? 'ITR-1' : 'ITR-2'}</p>
        </div>
        <label className="ctl"><span className="text-secondary">Year</span>
          <select className="bg-card" value={fy} onChange={(e) => { setChosen(e.target.value); setNotes([]); setProblem(null) }}>{offered.map((y) => <option key={y}>{y}</option>)}</select>
        </label>
      </div>
      {error ? <ErrorBanner message={error} onRetry={reload} /> : loading && returns.length === 0 ? <RowsSkeleton /> : record?.status === 'filed' ? (
        <div className="max-w-[680px] rounded-xl border border-border bg-card p-6">
          <p className="mb-4">This return is filed. Its losses and details carry into the next year.</p>
          <a className="ctl" href={apiUrl(`/itr/returns/${record.id}/json`)}>Download the filed return</a>
        </div>
      ) : record ? <OpenReturn key={record.id} id={record.id} memberId={memberId} /> : (
        <div className="max-w-[680px] rounded-xl border border-border bg-card p-6">
          <h3>Start with the Form 16</h3>
          <p className="mb-5 mt-1.5">Gains, interest and dividends come from the tracker. You only add what it does not know.</p>
          <div className="flex flex-wrap gap-3">
            <button className="ctl ctl-main" disabled={busy} onClick={() => act(async () => { await api.itr.prepare(memberId, fy) })}>Start return</button>
            <FileButton text="Add a return already filed" accept="application/json,.json" disabled={busy} onFiles={(files) => act(async () => setNotes(await importFiled(memberId, files[0])))} />
          </div>
        </div>
      )}
      {problem && <p role="alert" className="mt-4 text-loss">{problem}</p>}
      {notes.length > 0 && <ul role="status" className="mt-4 space-y-1">{notes.map((n) => <li key={n}>{n}</li>)}</ul>}
    </>
  )
}

function ItrContent() {
  const { members, person, setPerson } = useTaxPerson()
  return (
    <>
      <TaxHeader tab="return" members={members} person={person} onPerson={setPerson} />
      {person ? <Returns key={person.id} memberId={person.id} /> : <RowsSkeleton />}
    </>
  )
}

export default function ItrPage() {
  return <div className="wrap pt-8"><Suspense fallback={<RowsSkeleton />}><ItrContent /></Suspense></div>
}
