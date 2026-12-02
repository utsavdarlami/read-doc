import { useEffect, useMemo, useState } from 'react'
// The legacy build: same API, plus polyfills for browsers a year or two old (the modern one needs e.g.
// Map.prototype.getOrInsertComputed, and pages with images, like scanned receipts, render blank without it).
import { getDocument, GlobalWorkerOptions, type PDFDocumentProxy } from 'pdfjs-dist/legacy/build/pdf.mjs'
import workerUrl from 'pdfjs-dist/legacy/build/pdf.worker.min.mjs?url'
import * as api from '../../lib/api'
import type { Block, Pdf } from '../../lib/api'
import { useLatest } from '../../hooks/useLatest'
import { useResetOnChange } from '../../hooks/useResetOnChange'
import { tryAgain, type Notices } from '../../hooks/useNotice'

GlobalWorkerOptions.workerSrc = workerUrl

const LETTER = { w: 612, h: 792 } // page size in points until the first page has loaded

/**
 * The open document: its PDF for drawing, and its blocks by page, followed until segmentation ends. `key` names
 * what's open (project and document); a new one starts empty. `onStatus` gets the document's progress as it comes.
 */
export function useDocument(
  open: Pdf | undefined,
  key: string,
  onStatus: (pdf: Pdf) => void,
  { fail }: Pick<Notices, 'fail'>,
) {
  const [doc, setDoc] = useState<PDFDocumentProxy>()
  const [base, setBase] = useState(LETTER) // the first page's unscaled size
  const [byPage, setByPage] = useState(new Map<number, Block[]>())
  const [docAttempt, setDocAttempt] = useState(0)
  const [watchAttempt, setWatchAttempt] = useState(0)
  const loadId = open?.id
  const callbacks = useLatest({ onStatus, fail })

  useResetOnChange(key, () => {
    setDoc(undefined)
    setByPage(new Map())
  })

  useEffect(() => {
    if (!loadId) return
    let cancelled = false
    const task = getDocument({ url: api.pdfUrl(loadId), withCredentials: true })
    task.promise
      .then(async d => {
        const vp = (await d.getPage(1)).getViewport({ scale: 1 })
        if (cancelled) return
        setBase({ w: vp.width, h: vp.height })
        setDoc(d)
      })
      .catch(e => {
        if (!cancelled) callbacks.current.fail("Couldn't open this document.", e, tryAgain(setDocAttempt))
      })
    return () => {
      cancelled = true
      task.destroy()
    }
  }, [loadId, docAttempt, callbacks])

  // Separate from the PDF, so a retry here doesn't redraw the pages.
  useEffect(() => {
    if (!loadId) return
    const ctrl = new AbortController()
    api
      .watchBlocks(
        loadId,
        (pdf, blocks) => {
          // Replace only the pages that came back, so the other pages keep their props and don't re-render.
          if (blocks.length) setByPage(m => new Map([...m, ...Map.groupBy(blocks, b => b.page)]))
          callbacks.current.onStatus(pdf)
        },
        ctrl.signal,
      )
      .catch(e => {
        if (!ctrl.signal.aborted)
          callbacks.current.fail("Couldn't load this document's blocks.", e, tryAgain(setWatchAttempt))
      })
    return () => ctrl.abort()
  }, [loadId, watchAttempt, callbacks])

  const blockById = useMemo(() => new Map([...byPage.values()].flat().map(b => [b.id, b])), [byPage])
  const pageNos = useMemo(() => Array.from({ length: doc?.numPages ?? 0 }, (_, i) => i + 1), [doc])

  return {
    doc,
    base,
    byPage,
    blockById,
    pageNos,
    /** Follow the blocks again, e.g. after segmentation was retried. */
    rewatch: () => setWatchAttempt(n => n + 1),
  }
}
