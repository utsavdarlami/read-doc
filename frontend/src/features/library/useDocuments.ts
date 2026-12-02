import { useEffect, useState } from 'react'
import * as api from '../../lib/api'
import { finished, type Pdf } from '../../lib/api'
import { useLatest } from '../../hooks/useLatest'
import { useResetOnChange } from '../../hooks/useResetOnChange'
import { tryAgain, type Notices } from '../../hooks/useNotice'

const STATUS_POLL_MS = 3000 // how often the list refreshes while a document is still being segmented

/**
 * The open project's documents, refreshed while any is still being segmented. Each request is dropped if the project
 * changes before it answers, so one project's documents never show in another. `known`: the project exists (only ids
 * the server listed are loaded).
 */
export function useDocuments(projectId: string | undefined, known: boolean, { fail }: Pick<Notices, 'fail'>) {
  const [pdfs, setPdfs] = useState<Pdf[]>([])
  const [state, setState] = useState<'loading' | 'ok' | 'failed'>('loading')
  const [attempt, setAttempt] = useState(0)
  const notify = useLatest(fail)

  useResetOnChange(projectId, () => {
    setPdfs([])
    setState('loading')
  })

  useEffect(() => {
    if (!projectId || !known) return
    let cancelled = false
    api
      .listPdfs(projectId)
      .then(ps => {
        if (!cancelled) {
          setPdfs(ps)
          setState('ok')
        }
      })
      .catch(e => {
        if (!cancelled) {
          setState('failed')
          notify.current("Couldn't load this project's documents.", e, tryAgain(setAttempt))
        }
      })
    return () => {
      cancelled = true
    }
  }, [projectId, known, attempt, notify])

  useEffect(() => {
    if (!projectId || !known || pdfs.every(finished)) return
    let cancelled = false
    const t = setTimeout(
      () =>
        api
          .listPdfs(projectId)
          .then(ps => {
            if (!cancelled) setPdfs(ps)
          })
          .catch(e => {
            if (!cancelled)
              notify.current(
                'Lost touch with the server while documents were being processed.',
                e,
                tryAgain(setAttempt),
              )
          }),
      STATUS_POLL_MS,
    )
    return () => {
      cancelled = true
      clearTimeout(t)
    }
  }, [projectId, known, pdfs, attempt, notify])

  /** Puts `pdf` in place of the listed one with its id (newer status, a new name). */
  const replace = (pdf: Pdf) => setPdfs(ps => ps.map(p => (p.id === pdf.id ? pdf : p)))
  /** Adds a new document, unless the status refresh has listed it already (with newer progress). */
  const add = (pdf: Pdf) => setPdfs(ps => (ps.some(p => p.id === pdf.id) ? ps : [...ps, pdf]))
  const remove = (id: string) => setPdfs(ps => ps.filter(p => p.id !== id))

  return { pdfs, state, replace, add, remove, reload: () => setAttempt(n => n + 1) }
}
