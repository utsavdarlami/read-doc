import { apiUrl, call, json } from './client'

/** A table cell from docling; `col_end` is exclusive, so a header spanning two columns has col_end = col + 2. */
export type Cell = { row: number; col: number; col_end: number; text: string; header: boolean }
/** A segmented region of a page. `id` is "pdf:page:index"; `box` is [x0, y0, x1, y1] as page fractions, top-left origin.
 * A table's `text` is docling's Markdown of it, and `cells` its structure (only tables have them). */
export type Block = {
  id: string
  page: number
  label: string
  text: string
  box: [number, number, number, number]
  cells?: Cell[]
}
/** `done` counts the pages segmented so far; segmentation is finished when `done === pages` or `error` is set. */
export type Pdf = {
  id: string
  project_id: string
  name: string
  pages: number
  done: number
  error: string | null
  /** The schema Extract shows for it at first: a guest's sample documents come with one that fits. */
  schema_id: string | null
}

const POLL_MS = 1500 // how often a document still being segmented is asked for new blocks

/** Segmentation has ended, successfully or not. */
export const finished = (p: Pdf) => p.done >= p.pages || !!p.error

export const listPdfs = (projectId: string) => call<Pdf[]>(`/projects/${projectId}/pdfs`)
export function uploadPdf(projectId: string, file: File) {
  const form = new FormData()
  form.append('file', file)
  return call<Pdf>(`/projects/${projectId}/pdfs`, { method: 'POST', body: form })
}
export const renamePdf = (id: string, name: string) => call<Pdf>(`/pdfs/${id}`, json('PATCH', { name }))
export const deletePdf = (id: string) => call<void>(`/pdfs/${id}`, { method: 'DELETE' })
/** Clears a segmentation error and resumes from the last stored chunk. */
export const retrySegment = (pdfId: string) => call<Pdf>(`/pdfs/${pdfId}/retry`, { method: 'POST' })
/** Segments the document again with the current parser; its blocks stay until each page's new ones arrive. */
export const reparsePdf = (pdfId: string) => call<Pdf>(`/pdfs/${pdfId}/reparse`, { method: 'POST' })
export const pdfUrl = (pdfId: string) => apiUrl(`/pdfs/${pdfId}/file`)
/** The PDF's status and its blocks on pages after `afterPage`. */
export const getBlocks = (pdfId: string, afterPage: number, signal?: AbortSignal) =>
  call<{ pdf: Pdf; blocks: Block[] }>(`/pdfs/${pdfId}/blocks?after_page=${afterPage}`, { signal })

/**
 * Polls a PDF's blocks until segmentation finishes. `onUpdate` gets only blocks it hasn't had yet: pages
 * 1..done never change, so each poll asks for pages after the last `done`. (A chunk may be sent twice; replace by page.)
 */
export async function watchBlocks(pdfId: string, onUpdate: (pdf: Pdf, blocks: Block[]) => void, signal: AbortSignal) {
  for (let after = 0; ; ) {
    const { pdf, blocks } = await getBlocks(pdfId, after, signal)
    signal.throwIfAborted() // a reply that lands just as another document opens must not reach it
    onUpdate(pdf, blocks)
    after = pdf.done
    if (finished(pdf)) return
    await new Promise(r => setTimeout(r, POLL_MS))
    signal.throwIfAborted()
  }
}
