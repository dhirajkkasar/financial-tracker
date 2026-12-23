'use client'
import { useCallback, useEffect, useState } from 'react'
import { api } from '@/lib/api'
import { useQuery } from '@/hooks/useQuery'
import { ItrDraft, ItrInput, ItrReturnDetail, ItrReturnSummary, ItrValidation } from '@/types'

export const useItrYears = () => useQuery<string[]>(() => api.itr.fiscalYears().then((r) => r.fiscal_years), [])

/** The returns of one person, one per year. */
export const useItrReturns = (memberId: number) =>
  useQuery<ItrReturnSummary[]>(() => api.itr.list(memberId).then((r) => r.returns), [], String(memberId))

const useReadiness = (id: number, version: string) =>
  useQuery(() => api.itr.readiness(id).catch(() => null), null, `${id}|${version}`)     // advice only: never in the way

export type ItrAction = 'save' | 'form16' | 'statement' | 'foreign' | 'assemble' | 'generate'

/**
 * One return being worked on. `form` is what is on the screen; whatever reads the stored document (uploads, the draft, the file)
 * saves it first, so no edit is lost. Remount (key) per return.
 */
export function useItrReturn(record: ItrReturnDetail) {
  const [stored, setStored] = useState(record)
  const [form, setFormState] = useState<ItrInput>(record.input)
  const [dirty, setDirty] = useState(false)
  const [draft, setDraft] = useState<ItrDraft | null>(null)
  const [validation, setValidation] = useState<ItrValidation | null>(null)
  const [notes, setNotes] = useState<string[]>([])
  const [busy, setBusy] = useState<ItrAction | null>(null)
  const [error, setError] = useState<string | null>(null)
  const readiness = useReadiness(record.id, stored.updated_at)

  useEffect(() => {
    if (!dirty) return
    const warn = (e: BeforeUnloadEvent) => e.preventDefault()
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [dirty])

  const setForm = useCallback((next: ItrInput) => {
    setFormState(next)
    setDirty(true)
    setDraft(null)                // it was worked out from the earlier figures
    setValidation(null)
  }, [])

  /** Runs one action at a time; false when it failed and `error` says why. */
  async function run(action: ItrAction, work: () => Promise<void>): Promise<boolean> {
    if (busy) return false
    setBusy(action)
    setError(null)
    try {
      await work()
      return true
    } catch (e) {
      setError((e as Error).message)
      return false
    } finally {
      setBusy(null)
    }
  }

  async function store(input: ItrInput) {
    if (!dirty) return
    const saved = await api.itr.updateInput(record.id, input)
    setStored(saved)
    setFormState(saved.input)
    setDirty(false)
  }

  async function refresh() {
    const detail = await api.itr.get(record.id)
    setStored(detail)
    setFormState(detail.input)
    setDirty(false)
    setDraft(null)
    setValidation(null)
  }

  const save = () => run('save', () => store(form))

  const uploadForm16 = (files: File[]) => run('form16', async () => {
    await store(form)
    setNotes([])
    const result = await api.itr.uploadForm16(record.id, files[0])
    await refresh()
    setNotes([`${files[0].name}: read`, ...result.warnings])
  })

  const uploadStatements = (files: File[]) => run('statement', async () => {
    await store(form)
    const read: string[] = []
    try {
      for (const file of files) {
        const result = await api.itr.uploadTaxStatement(record.id, file)
        read.push(`${file.name}: read`, ...result.warnings)
      }
    } finally {
      setNotes(read)
      await refresh()
    }
  })

  const fillForeign = () => run('foreign', async () => {
    await store(form)
    const result = await api.itr.fillForeignValues(record.id)
    await refresh()
    setNotes(result.warnings)
  })

  /** Saves, works out the return, and checks it against the official form. */
  const assemble = (input: ItrInput = form) => run('assemble', async () => {
    if (dirty || input !== form) {
      const saved = await api.itr.updateInput(record.id, input)
      setStored(saved)
      setFormState(saved.input)
      setDirty(false)
    }
    setValidation(null)
    setDraft(await api.itr.assemble(record.id))
    const detail = await api.itr.get(record.id)
    setStored(detail)
    setFormState(detail.input)
  })

  const generate = () => run('generate', async () => {
    await store(form)
    const check = await api.itr.validate(record.id)
    setValidation(check)
    if (!check.ok) return
    await api.itr.generate(record.id)
    setStored(await api.itr.get(record.id))
  })

  return {
    record: stored, form, setForm, dirty, draft, validation, notes, busy, error, readiness: readiness.data,
    save, uploadForm16, uploadStatements, fillForeign, assemble, generate, refresh,
  }
}

export type ItrWork = ReturnType<typeof useItrReturn>
