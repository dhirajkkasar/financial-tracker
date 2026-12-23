'use client'
import { useState } from 'react'
import { useItrReturn } from '@/hooks/useItrReturn'
import { DocumentsStep } from '@/components/domain/itr/DocumentsStep'
import { IncomeStep } from '@/components/domain/itr/IncomeStep'
import { DeductionsStep } from '@/components/domain/itr/DeductionsStep'
import { ReviewStep } from '@/components/domain/itr/ReviewStep'
import { DownloadStep } from '@/components/domain/itr/DownloadStep'
import { AssetsLiabilitiesInput, ItrReturnDetail } from '@/types'

const STEPS = ['Documents', 'Income', 'Deductions', 'Review', 'Download'] as const
const REVIEW = 3

/** The five steps of one return. Moving to another step saves; Review works the return out. */
export function ReturnSteps({ record, onFiled }: { record: ItrReturnDetail; onFiled: (file: File) => Promise<string[]> }) {
  const work = useItrReturn(record)
  const { form, busy, dirty, draft, readiness } = work
  const [step, setStep] = useState(0)
  const [filed, setFiled] = useState<{ notes: string[]; error: string | null }>({ notes: [], error: null })
  const [found, setFound] = useState<AssetsLiabilitiesInput>({})     // kept while an edit has set the draft aside
  if (draft && draft.portfolio_assets !== found) setFound(draft.portfolio_assets)

  async function go(next: number) {
    if (next >= REVIEW && (dirty || !draft)) {
      // A return that cannot be worked out still opens Review, which says why
      const ok = await work.assemble()
      if (!ok && next > REVIEW) return
    } else if (dirty && !(await work.save())) return
    setStep(next)
    window.scrollTo(0, 0)
  }

  async function addFiled(files: File[]) {
    if (dirty && !(await work.save())) return
    try {
      const notes = await onFiled(files[0])
      await work.refresh()
      setFiled({ notes, error: null })
    } catch (e) {
      setFiled({ notes: [], error: (e as Error).message })
    }
  }

  const missing = readiness?.missing.length ?? 0
  const generated = work.record.status === 'generated' && !dirty
  const status = [
    form.salary?.length ? 'Form 16 added' : 'Form 16 to add', form.salary?.length || form.other_income ? 'Check it' : 'From the tracker',
    'And tax already paid', readiness ? (missing ? `${missing} missing` : 'Nothing missing') : '', generated ? 'File is ready' : 'Not made yet',
  ]
  const done = [Boolean(form.salary?.length), false, false, readiness !== null && missing === 0, generated]

  return (
    <div className="grid gap-8 min-[821px]:grid-cols-[210px_minmax(0,680px)] min-[821px]:gap-12">
      <nav className="steps self-start min-[821px]:sticky min-[821px]:top-24" aria-label="Steps">
        {STEPS.map((name, i) => (
          <button key={name} className={done[i] ? 'done' : ''} aria-current={step === i ? 'step' : undefined} disabled={busy !== null} onClick={() => go(i)}>
            <i>{done[i] ? '✓' : i + 1}</i><b className="font-semibold">{name}</b><small>{status[i]}</small>
          </button>
        ))}
      </nav>
      <div>
        {work.error && <p role="alert" className="mb-5 whitespace-pre-line rounded-xl border border-loss/30 bg-loss-subtle px-4 py-3 text-loss">{work.error}</p>}
        {step === 0 && <DocumentsStep work={work} onFiled={addFiled} />}
        {step === 0 && filed.error && <p role="alert" className="mt-4 text-loss">{filed.error}</p>}
        {step === 0 && filed.notes.length > 0 && <ul role="status" className="mt-4 space-y-1 text-sm">{filed.notes.map((n) => <li key={n}>{n}</li>)}</ul>}
        {step === 1 && <IncomeStep work={work} />}
        {step === 2 && <DeductionsStep work={work} />}
        {step === 3 && <ReviewStep work={work} found={found} />}
        {step === 4 && <DownloadStep work={work} onReview={() => go(REVIEW)} />}
        <div className="mt-9 flex flex-wrap items-center justify-between gap-3">
          {step > 0 ? <button className="ctl" disabled={busy !== null} onClick={() => go(step - 1)}>Back</button> : <span />}
          <span className="flex items-center gap-3">
            {dirty && <><span className="text-sm text-secondary">Not saved yet</span><button className="ctl" disabled={busy !== null} onClick={work.save}>{busy === 'save' ? 'Saving…' : 'Save'}</button></>}
            {step < STEPS.length - 1 && <button className="ctl ctl-main" disabled={busy !== null} onClick={() => go(step + 1)}>{busy === 'assemble' ? 'Working it out…' : `Next: ${STEPS[step + 1]}`}</button>}
          </span>
        </div>
      </div>
    </div>
  )
}
