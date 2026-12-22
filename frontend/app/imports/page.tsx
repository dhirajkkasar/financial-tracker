'use client'
import { useState } from 'react'
import { api } from '@/lib/api'
import { useImports } from '@/hooks/useImports'
import { useMembers } from '@/context/MemberContext'
import { STATEMENT_LABELS } from '@/constants'
import { formatDate, formatDateTime } from '@/lib/formatters'
import { Skeleton } from '@/components/ui/Skeleton'
import { ErrorBanner } from '@/components/ui/ErrorBanner'
import { CheckResult, ImportBatch, InboxFile } from '@/types'

const card = 'rounded-xl border border-border bg-card p-5 shadow-card'
const heading = 'mb-3 text-[10px] font-semibold uppercase tracking-[0.1em] text-tertiary'
const button = 'rounded-lg border border-border px-3 py-1 text-xs font-medium text-secondary transition-colors hover:bg-border hover:text-primary disabled:opacity-50'
const primary = 'rounded-lg bg-accent px-3 py-1.5 text-xs font-semibold text-white transition-opacity hover:opacity-90 disabled:opacity-50'

const label = (kind: string | null) => (kind ? STATEMENT_LABELS[kind] ?? kind : 'Unrecognised file')

function summary(r: CheckResult): string {
  const count = (s: string) => r.files.filter((f) => f.status === s).length
  const parts = [`${count('saved')} saved`, `${count('matched')} already in the tracker`, `${count('waiting')} waiting`]
  if (r.ignored) parts.push(`${r.ignored} other email${r.ignored > 1 ? 's' : ''} ignored`)
  return `Check finished: ${parts.join(', ')}.`
}

export default function ImportsPage() {
  const { status, waiting, recentFiles, missing, batches, loading, error, reload } = useImports()
  const { members } = useMembers()
  const [checking, setChecking] = useState(false)
  const [result, setResult] = useState<string | null>(null)
  const memberName = (id: number | null) => members.find((m) => m.id === id)?.name ?? 'Whose is not known'

  async function checkNow() {
    setChecking(true)
    setResult(null)
    try {
      setResult(summary(await api.inbox.check()))
    } catch (e) {
      setResult(`The check failed: ${(e as Error).message}`)
    } finally {
      setChecking(false)
      reload()
    }
  }

  if (loading) return <Skeleton className="h-64 w-full" />

  const notes = recentFiles.filter((f) => f.reasons.length > 0).slice(0, 10)

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-xl font-semibold text-primary">Imports</h1>
        <button onClick={checkNow} disabled={checking} className={primary}>
          {checking ? 'Checking the mailbox…' : 'Check now'}
        </button>
      </div>

      {error && <ErrorBanner message={error} onRetry={reload} />}
      {result && <p className="rounded-xl border border-border bg-card px-4 py-3 text-sm text-secondary" role="status">{result}</p>}

      {status && (
        <section className={`${card} grid gap-4 text-sm sm:grid-cols-3`}>
          <div>
            <p className={heading}>Last statement check</p>
            <p className="text-primary">{formatDateTime(status.statements.last_ok)}</p>
            {status.statements.last_error && <p className="mt-1 text-xs text-loss">Failed: {status.statements.last_error}</p>}
          </div>
          <div>
            <p className={heading}>Next check</p>
            <p className="text-primary">
              {status.enabled ? formatDate(status.statements.next) : 'Only on Check now'}
            </p>
            {!status.enabled && (
              <p className="mt-1 text-xs text-tertiary">The server runs checks by itself when started by the login agent.</p>
            )}
          </div>
          <div>
            <p className={heading}>Prices and net worth</p>
            <p className="text-primary">{formatDateTime(status.prices.last_ok)}</p>
            {status.prices.last_error && <p className="mt-1 text-xs text-loss">Failed: {status.prices.last_error}</p>}
          </div>
        </section>
      )}

      <section className={card}>
        <p className={heading}>Waiting for you ({waiting.length})</p>
        {waiting.length === 0 ? (
          <p className="text-sm text-tertiary">Nothing is waiting.</p>
        ) : (
          <ul className="divide-y divide-border">
            {waiting.map((f) => (
              <WaitingFile key={f.id} file={f} memberName={memberName} members={members} onDone={reload} />
            ))}
          </ul>
        )}
      </section>

      {missing.length > 0 && (
        <section className={card}>
          <p className={heading}>Statements not received</p>
          <ul className="space-y-1 text-sm">
            {missing.map((m) => (
              <li key={`${m.member_id}-${m.kind}`} className="text-secondary">
                <span className="text-primary">{label(m.kind)}</span> for {memberName(m.member_id)}: the last came on{' '}
                {formatDate(m.last_received)}.
              </li>
            ))}
          </ul>
        </section>
      )}

      {notes.length > 0 && (
        <section className={card}>
          <p className={heading}>Saved, with something to know</p>
          <ul className="divide-y divide-border">
            {notes.map((f) => (
              <li key={f.id} className="py-2 text-sm">
                <p className="text-primary">{label(f.kind)} · {memberName(f.member_id)} <span className="text-tertiary">· {f.filename}</span></p>
                <ul className="mt-1 list-disc pl-5 text-xs text-secondary">
                  {f.reasons.map((r) => <li key={r}>{r}</li>)}
                </ul>
              </li>
            ))}
          </ul>
        </section>
      )}

      <section className={card}>
        <p className={heading}>Recent imports</p>
        {batches.length === 0 ? (
          <p className="text-sm text-tertiary">No imports yet.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border text-left text-[10px] font-semibold uppercase tracking-[0.1em] text-tertiary">
                  <th className="pb-2">When</th>
                  <th className="pb-2">What</th>
                  <th className="pb-2">Whose</th>
                  <th className="pb-2">Period</th>
                  <th className="pb-2 text-right">Added</th>
                  <th className="pb-2 text-right">Changed</th>
                  <th className="pb-2" />
                </tr>
              </thead>
              <tbody>
                {batches.slice(0, 20).map((b) => (
                  <BatchRow key={b.id} batch={b} memberName={memberName} onDone={reload} />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  )
}

function WaitingFile({ file, memberName, members, onDone }: {
  file: InboxFile
  memberName: (id: number | null) => string
  members: { id: number; name: string }[]
  onDone: () => void
}) {
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const [whose, setWhose] = useState<number | ''>(file.member_id ?? '')

  async function act(action: () => Promise<unknown>) {
    setBusy(true)
    setProblem(null)
    try {
      await action()
      onDone()
    } catch (e) {
      setProblem((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const id = file.id as number
  return (
    <li className="py-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="text-sm text-primary">
            {label(file.kind)} · {memberName(file.member_id)}
          </p>
          <p className="truncate text-xs text-tertiary">
            {file.filename} · {file.subject} · {formatDateTime(file.received_at)}
          </p>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          {file.member_id == null && (
            <select
              value={whose}
              onChange={(e) => setWhose(e.target.value ? Number(e.target.value) : '')}
              className="rounded-lg border border-border bg-card px-2 py-1 text-xs text-primary"
              aria-label="Whose file it is"
            >
              <option value="">Whose?</option>
              {members.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
            </select>
          )}
          <button
            disabled={busy || (file.member_id == null && whose === '')}
            onClick={() => act(() => api.inbox.approve(id, whose === '' ? undefined : whose))}
            className={button}
            title="Save it in spite of the reasons below"
          >
            Approve
          </button>
          <button disabled={busy} onClick={() => act(() => api.inbox.dismiss(id))} className={button} title="Never offer this file again">
            Dismiss
          </button>
        </div>
      </div>
      <ul className="mt-2 list-disc pl-5 text-xs text-secondary">
        {file.reasons.map((r) => <li key={r}>{r}</li>)}
      </ul>
      {problem && <p className="mt-2 text-xs text-loss" role="alert">{problem}</p>}
    </li>
  )
}

function BatchRow({ batch, memberName, onDone }: {
  batch: ImportBatch
  memberName: (id: number | null) => string
  onDone: () => void
}) {
  const [confirming, setConfirming] = useState(false)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)

  async function undo() {
    setBusy(true)
    setProblem(null)
    try {
      await api.importBatches.undo(batch.id)
      setConfirming(false)
      onDone()
    } catch (e) {
      setProblem((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const period = batch.period_start && batch.period_end
    ? `${formatDate(batch.period_start)} – ${formatDate(batch.period_end)}`
    : '—'

  return (
    <>
      <tr className="border-b border-border/60 align-top">
        <td className="py-2 pr-3 whitespace-nowrap text-secondary">{formatDateTime(batch.created_at)}</td>
        <td className="py-2 pr-3 text-primary">
          {label(batch.source)}
          {batch.filename && <span className="block max-w-[16rem] truncate text-xs text-tertiary">{batch.filename}</span>}
        </td>
        <td className="py-2 pr-3 text-secondary">{memberName(batch.member_id)}</td>
        <td className="py-2 pr-3 whitespace-nowrap text-secondary">{period}</td>
        <td className="py-2 pr-3 text-right font-mono text-secondary">{batch.inserted}</td>
        <td className="py-2 pr-3 text-right font-mono text-secondary">{batch.changes}</td>
        <td className="py-2 text-right whitespace-nowrap">
          {batch.undone_at ? (
            <span className="text-xs text-tertiary">Undone {formatDate(batch.undone_at)}</span>
          ) : batch.changes === 0 ? null : confirming ? (
            <span className="inline-flex items-center gap-2">
              <span className="text-xs text-secondary">Put back {batch.changes} row{batch.changes > 1 ? 's' : ''}?</span>
              <button disabled={busy} onClick={undo} className={button}>Yes, undo</button>
              <button disabled={busy} onClick={() => { setConfirming(false); setProblem(null) }} className={button}>Cancel</button>
            </span>
          ) : (
            <button onClick={() => setConfirming(true)} className={button}>Undo</button>
          )}
        </td>
      </tr>
      {problem && (
        <tr>
          <td colSpan={7} className="pb-2 text-xs text-loss" role="alert">{problem}</td>
        </tr>
      )}
    </>
  )
}
