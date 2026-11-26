// Client for the Document Reader backend (../backend): projects, stored PDFs and their docling blocks.

/** A segmented region of a page. `id` is "pdf:page:index"; `box` is [x0, y0, x1, y1] as page fractions, top-left origin. */
export type Block = { id: string; page: number; label: string; text: string; box: [number, number, number, number] }
/**
 * `documents` and `notes` count what's in the project (notes = all highlights and underlines). `created` and `active`
 * (the latest creation, upload or annotation) are UTC "YYYY-MM-DD HH:MM:SS", or null for projects older than the field.
 */
export type Project = { id: number; name: string; documents: number; notes: number; created: string | null; active: string | null }

/** A server time ("YYYY-MM-DD HH:MM:SS", UTC) as a Date. */
export const serverTime = (t: string) => new Date(t.replace(' ', 'T') + 'Z')
/** How long ago, briefly: "just now", "5m", "3h", "6d", then a date. */
export function ago(t: string, now = Date.now()) {
  const s = (now - serverTime(t).getTime()) / 1000
  if (s < 60) return 'just now'
  if (s < 3600) return `${Math.floor(s / 60)}m`
  if (s < 86400) return `${Math.floor(s / 3600)}h`
  if (s < 30 * 86400) return `${Math.floor(s / 86400)}d`
  const d = serverTime(t)
  return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', ...(d.getFullYear() !== new Date(now).getFullYear() && { year: 'numeric' }) })
}
/** `done` counts the pages segmented so far; segmentation is finished when `done === pages` or `error` is set. */
export type Pdf = { id: number; project_id: number; name: string; pages: number; done: number; error: string | null }

/** Segmentation has ended, successfully or not. */
export const finished = (p: Pdf) => p.done >= p.pages || !!p.error
export const documentName = (name: string) => name.replace(/\.(pdf|png|jpe?g|webp)$/i, '')

/** What can be uploaded: PDFs, and images (receipts, scans), which the backend stores as one-page PDFs and OCRs. */
export const DOCUMENT_TYPES = 'application/pdf,image/png,image/jpeg,image/webp,.pdf,.png,.jpg,.jpeg,.webp'
/** Whether a drag carries files. Some browser and file-manager pairs list them only under `items`, not as 'Files'. */
export const draggingFiles = (dt: DataTransfer) =>
  dt.types.includes('Files') || dt.types.includes('application/x-moz-file') || [...dt.items].some(i => i.kind === 'file')

/** The files in a drop: `files`, or `items` where a browser leaves `files` empty. */
export function droppedFiles(dt: DataTransfer): File[] {
  if (dt.files.length) return [...dt.files]
  return [...dt.items].flatMap(i => { const f = i.kind === 'file' ? i.getAsFile() : null; return f ? [f] : [] })
}
export const isDocumentFile = (f: File) =>
  ['application/pdf', 'image/png', 'image/jpeg', 'image/webp'].includes(f.type) || /\.(pdf|png|jpe?g|webp)$/i.test(f.name)
export const status = (p: Pdf) =>
  p.error ? "Couldn't find blocks" : finished(p) ? `${p.pages} ${p.pages === 1 ? "page" : "pages"}` : `Finding blocks: ${p.done} of ${p.pages}`

// Docling labels in the words a reader would use.
const LABELS: Record<string, string> = {
  title: 'Title', section_header: 'Section heading', text: 'Paragraph', paragraph: 'Paragraph',
  list_item: 'List item', caption: 'Caption', footnote: 'Footnote', formula: 'Equation',
  table: 'Table', picture: 'Figure', chart: 'Chart', code: 'Code', reference: 'Reference',
}
export const labelOf = (label: string) => LABELS[label] ?? label.replace(/_/g, ' ').replace(/^./, c => c.toUpperCase())

// By default the backend is on the same machine as the page, port 8000, so the app works from other machines too.
const API = import.meta.env.VITE_API_URL ?? `${location.protocol}//${location.hostname}:8000`

/** A failed API call. `status` is 0 when the server couldn't be reached at all. */
export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response
  try {
    res = await fetch(API + path, init)
  } catch (e) {
    if (init?.signal?.aborted) throw e
    throw new ApiError(0, "Can't reach the server")
  }
  if (!res.ok) {
    const body = await res.json().catch(() => null)
    throw new ApiError(res.status, body?.detail ?? `Request failed (${res.status})`)
  }
  return res.status === 204 ? (undefined as T) : res.json()
}

export const listProjects = () => call<Project[]>('/projects')
export const createProject = (name: string) =>
  call<Project>('/projects', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name }) })
const json = (method: string, body: unknown): RequestInit =>
  ({ method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
export const renameProject = (id: number, name: string) => call<Project>(`/projects/${id}`, json('PATCH', { name }))
/** Deletes the project with all its documents. */
export const deleteProject = (id: number) => call<void>(`/projects/${id}`, { method: 'DELETE' })
export const renamePdf = (id: number, name: string) => call<Pdf>(`/pdfs/${id}`, json('PATCH', { name }))
export const deletePdf = (id: number) => call<void>(`/pdfs/${id}`, { method: 'DELETE' })
export const listPdfs = (projectId: number) => call<Pdf[]>(`/projects/${projectId}/pdfs`)
export function uploadPdf(projectId: number, file: File) {
  const form = new FormData()
  form.append('file', file)
  return call<Pdf>(`/projects/${projectId}/pdfs`, { method: 'POST', body: form })
}
/** Clears a segmentation error and resumes from the last stored chunk. */
export const retrySegment = (pdfId: number) => call<Pdf>(`/pdfs/${pdfId}/retry`, { method: 'POST' })
export const pdfUrl = (pdfId: number) => `${API}/pdfs/${pdfId}/file`
/** The PDF's status and its blocks on pages after `afterPage`. */
export const getBlocks = (pdfId: number, afterPage: number, signal?: AbortSignal) =>
  call<{ pdf: Pdf; blocks: Block[] }>(`/pdfs/${pdfId}/blocks?after_page=${afterPage}`, { signal })

/**
 * Polls a PDF's blocks until segmentation finishes. `onUpdate` gets only blocks it hasn't had yet: pages
 * 1..done never change, so each poll asks for pages after the last `done`. (A chunk may be sent twice; replace by page.)
 */
export async function watchBlocks(pdfId: number, onUpdate: (pdf: Pdf, blocks: Block[]) => void, signal: AbortSignal) {
  for (let after = 0; ; ) {
    const { pdf, blocks } = await getBlocks(pdfId, after, signal)
    signal.throwIfAborted() // a reply that lands just as another document opens must not reach it
    onUpdate(pdf, blocks)
    after = pdf.done
    if (pdf.done >= pdf.pages || pdf.error) return
    await new Promise(r => setTimeout(r, 1500))
    signal.throwIfAborted()
  }
}

/**
 * A passage found by search: a run of blocks under one section heading. `heading` is its section path ("3 Study >
 * 3.4 Tasks") or null; `body` the text under it. `relevance` (0..1) is the reranker's score, null when it didn't run.
 */
export type Passage = {
  pdf_id: number; pdf_name: string; page: number; block_ids: string[]
  heading: string | null; body: string; relevance: number | null; similarity: number | null
  /** In a saved question: its document has been deleted since. */
  gone?: boolean
}
/**
 * `semantic` is false when only keywords were matched (the search model didn't answer in time); `reranked` is false
 * when the order is the first-pass one. `weak`: reranked passages left out for scoring below `min_relevance`.
 * `unindexed`: documents search can't see yet.
 */
export type SearchResults = {
  results: Passage[]; semantic: boolean; reranked: boolean; weak: number; min_relevance: number; unindexed: number[]
}

/** Passages for `q` in a project, or in one document of it, best first. */
export function search(projectId: number, q: string, opts: { pdfId?: number; limit?: number; signal?: AbortSignal } = {}) {
  const params = new URLSearchParams({ q, limit: String(opts.limit ?? 8) })
  if (opts.pdfId !== undefined) params.set('pdf_id', String(opts.pdfId))
  return call<SearchResults>(`/projects/${projectId}/search?${params}`, { signal: opts.signal })
}

/** A chat in the Ask panel: a thread of questions. `asks` counts them; `active` is the latest question or search (UTC). */
export type Session = { id: string; project_id: number; title: string; created: string; active: string; asks: number }
/**
 * A question asked in the Ask panel, saved in a chat with what search found for it. `pdf_id` is set when it was asked
 * of one document. `created` is when it was asked, `searched` when `result` was found (UTC); searching again changes only that.
 */
export type Ask = {
  id: string; project_id: number; session_id: string; pdf_id: number | null; pdf_name: string | null; q: string
  result: SearchResults; created: string; searched: string
}
/** The project's chats, most recently active first. */
export const listSessions = (projectId: number, signal?: AbortSignal) => call<Session[]>(`/projects/${projectId}/sessions`, { signal })
/** A chat's questions, oldest first. */
export const listAsks = (sessionId: string, signal?: AbortSignal) => call<Ask[]>(`/sessions/${sessionId}/asks`, { signal })
export const renameSession = (id: string, title: string) => call<Session>(`/sessions/${id}`, json('PATCH', { title }))
/** Deletes the chat with its questions. */
export const deleteSession = (id: string) => call<void>(`/sessions/${id}`, { method: 'DELETE' })
/**
 * Searches and saves the question in chat `sessionId`, or in a new chat titled after it. In the body, not the URL, so
 * questions stay out of the server's access log.
 */
export const createAsk = (projectId: number, q: string, opts: { pdfId?: number; sessionId?: string; signal?: AbortSignal } = {}) =>
  call<Ask>(`/projects/${projectId}/asks`, { ...json('POST', { q, pdf_id: opts.pdfId ?? null, session_id: opts.sessionId ?? null }), signal: opts.signal })
/** Searches for a saved question again, replacing its passages. */
export const rerunAsk = (id: string, signal?: AbortSignal) => call<Ask>(`/asks/${id}/rerun`, { method: 'POST', signal })

export type Rect = [number, number, number, number]
export type Color = 'yellow' | 'green' | 'blue' | 'pink'
export const COLORS: Color[] = ['yellow', 'green', 'blue', 'pink']
/** Where an annotation sits on one page: rects as page fractions, and the block they fall in, if any. */
export type Anchor = { page: number; block_id: string | null; rects: Rect[] }
export type NewAnnotation = { kind: 'highlight' | 'underline'; color: Color; note: string; quote: string; anchors: Anchor[] }
/** `page` and `top` say where it starts, for reading order. */
export type Annotation = NewAnnotation & { id: number; pdf_id: number; page: number; top: number; created: string }

export const listAnnotations = (pdfId: number) => call<Annotation[]>(`/pdfs/${pdfId}/annotations`)
export const createAnnotation = (pdfId: number, a: NewAnnotation) => call<Annotation>(`/pdfs/${pdfId}/annotations`, json('POST', a))
export const updateAnnotation = (id: number, fields: Partial<Pick<Annotation, 'kind' | 'color' | 'note'>>) =>
  call<Annotation>(`/annotations/${id}`, json('PATCH', fields))
export const deleteAnnotation = (id: number) => call<void>(`/annotations/${id}`, { method: 'DELETE' })
