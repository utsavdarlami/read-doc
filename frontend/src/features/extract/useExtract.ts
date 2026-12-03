import { useEffect, useState } from 'react'
import * as api from '../../lib/api'
import type { Extraction, ExtractSchema, JsonSchema, NewValue, Pdf } from '../../lib/api'
import { store, stored } from '../../lib/storage'
import { serverSays } from '../../hooks/useAction'
import { useLatest } from '../../hooks/useLatest'
import { useResetOnChange } from '../../hooks/useResetOnChange'
import { tryAgain, type Notices } from '../../hooks/useNotice'

const POLL_MS = 1500 // how often a queued run is checked on
type Loading = 'loading' | 'ok' | 'failed'

// The schema picked for a document, remembered per browser; a document never extracted gets the one it came
// with (a guest's samples), or the project's last one.
const docKey = (pdfId: string) => `extractSchema:doc:${pdfId}`
const projectKey = (projectId: string) => `extractSchema:project:${projectId}`

/**
 * Extraction for the open document: the project's schemas, the document's extractions (one per schema), and the
 * schema picked. Runs only when asked (run()); a queued run is polled until it's done or failed. Requests for another
 * project or document are dropped when it changes. `onRun`: a run started or was refused, so the pages left may differ.
 */
export function useExtract(projectId: string | undefined, doc: Pdf | undefined, notices: Notices, onRun: () => void) {
  const pdfId = doc?.id
  const [schemas, setSchemas] = useState<ExtractSchema[]>([])
  const [schemasState, setSchemasState] = useState<Loading>('loading')
  const [schemasAttempt, setSchemasAttempt] = useState(0)
  const [extractions, setExtractions] = useState<Extraction[]>([])
  const [extractionsState, setExtractionsState] = useState<Loading>('loading')
  const [extractionsAttempt, setExtractionsAttempt] = useState(0)
  const [picked, setPicked] = useState<string>()
  const [starting, setStarting] = useState(false) // a run was asked for and the server hasn't answered yet
  const notify = useLatest(notices)
  const at = useLatest({ projectId, pdfId })

  useResetOnChange(projectId, () => {
    setSchemas([])
    setSchemasState('loading')
  })
  useResetOnChange(pdfId, () => {
    setExtractions([])
    setExtractionsState('loading')
    setPicked(undefined)
  })

  useEffect(() => {
    if (projectId === undefined) return
    const ctrl = new AbortController()
    api
      .listSchemas(projectId, ctrl.signal)
      .then(s => {
        setSchemas(s)
        setSchemasState('ok')
      })
      .catch(e => {
        if (ctrl.signal.aborted) return
        setSchemasState('failed')
        notify.current.fail("Couldn't load the schemas.", e, tryAgain(setSchemasAttempt))
      })
    return () => ctrl.abort()
  }, [projectId, schemasAttempt, notify])

  useEffect(() => {
    if (pdfId === undefined) return
    const ctrl = new AbortController()
    api
      .listExtractions(pdfId, ctrl.signal)
      .then(x => {
        setExtractions(x)
        setExtractionsState('ok')
      })
      .catch(e => {
        if (ctrl.signal.aborted) return
        setExtractionsState('failed')
        notify.current.fail("Couldn't load this document's extractions.", e, tryAgain(setExtractionsAttempt))
      })
    return () => ctrl.abort()
  }, [pdfId, extractionsAttempt, notify])

  // While a run is queued, check on it. A failed check is retried on the next tick, quietly.
  const queued = extractions.some(x => x.status === 'queued')
  useEffect(() => {
    if (pdfId === undefined || !queued) return
    const ctrl = new AbortController()
    const t = setTimeout(
      () =>
        api
          .listExtractions(pdfId, ctrl.signal)
          .then(setExtractions)
          .catch(() => {
            if (!ctrl.signal.aborted) setExtractions(xs => [...xs]) // a new array: the effect runs again
          }),
      POLL_MS,
    )
    return () => {
      clearTimeout(t)
      ctrl.abort()
    }
  }, [pdfId, queued, extractions])

  // The schema shown: the one picked, else the one picked for this document before, else the one it came with, else the
  // project's last.
  const remembered =
    (pdfId !== undefined && stored(docKey(pdfId))) ||
    doc?.schema_id ||
    (projectId !== undefined && stored(projectKey(projectId)))
  const schema =
    schemas.find(s => s.id === picked) ??
    schemas.find(s => s.id === remembered) ??
    schemas.find(s => extractions.some(x => x.schema_id === s.id)) ??
    schemas[0]
  const extraction = schema && extractions.find(x => x.schema_id === schema.id)

  function pick(id: string) {
    setPicked(id)
    if (pdfId !== undefined) store(docKey(pdfId), id)
    if (projectId !== undefined) store(projectKey(projectId), id)
  }

  const replace = (x: Extraction) =>
    setExtractions(xs => (xs.some(o => o.id === x.id) ? xs.map(o => (o.id === x.id ? x : o)) : [...xs, x]))

  /** Runs `schemaId` (default: the one shown) on the open document. */
  async function run(schemaId = schema?.id) {
    if (pdfId === undefined || !schemaId) return
    const forPdf = pdfId
    setStarting(true)
    try {
      const x = await api.runExtraction(forPdf, schemaId)
      if (at.current.pdfId === forPdf) replace(x)
    } catch (e) {
      notify.current.fail(serverSays("Couldn't start the extraction.")(e), e)
    } finally {
      setStarting(false)
      onRun()
    }
  }

  /** Sets the user's value at `path` (null: back to the model's). Throws, so the editor can stay open. */
  async function edit(path: string, value: NewValue | null) {
    if (!extraction) return
    const forPdf = pdfId
    const x = await api.editValue(extraction.id, path, value)
    if (at.current.pdfId === forPdf) replace(x)
  }

  /** Creates (no id) or updates a schema and shows it. Throws, so the dialog can show the server's reason. */
  async function saveSchema(id: string | undefined, name: string, json: JsonSchema) {
    const forProject = projectId
    if (forProject === undefined) return
    const s = id ? await api.updateSchema(id, name, json) : await api.createSchema(forProject, name, json)
    if (at.current.projectId !== forProject) return
    setSchemas(ss => (ss.some(o => o.id === s.id) ? ss.map(o => (o.id === s.id ? s : o)) : [...ss, s]))
    pick(s.id)
    return s
  }

  async function deleteSchema(id: string) {
    await api.deleteSchema(id)
    setSchemas(ss => ss.filter(s => s.id !== id))
    setExtractions(xs => xs.filter(x => x.schema_id !== id))
    if (picked === id) setPicked(undefined)
  }

  return {
    schemas,
    schemasState,
    reloadSchemas: () => setSchemasAttempt(n => n + 1),
    extractionsState,
    reloadExtractions: () => setExtractionsAttempt(n => n + 1),
    schema,
    extraction,
    starting,
    pick,
    run,
    edit,
    saveSchema,
    deleteSchema,
  }
}

export type ExtractState = ReturnType<typeof useExtract>
