import type { Rect } from './annotations'
import { call, json } from './client'

/**
 * A passage found by search: a run of blocks under one section heading. `heading` is its section path ("3 Study >
 * 3.4 Tasks") or null; `body` the text under it. `relevance` (0..1) is the reranker's score, null when it didn't run.
 * `line` is the one line of it that answers, when one clearly does (a receipt's item, a table's row), and where it is;
 * questions saved before 2026-12-03 have none.
 */
export type Passage = {
  pdf_id: string
  pdf_name: string
  page: number
  block_ids: string[]
  heading: string | null
  body: string
  relevance: number | null
  similarity: number | null
  line?: { text: string; block_ids: string[]; page: number; box: Rect; relevance: number } | null
  /** In a saved question: its document has been deleted since. */
  gone?: boolean
}
/**
 * `semantic` is false when only keywords were matched (the search model didn't answer in time); `reranked` is false
 * when the order is the first-pass one. `weak`: reranked passages left out for scoring below `min_relevance`.
 * `unindexed`: documents search can't see yet.
 */
export type SearchResults = {
  results: Passage[]
  semantic: boolean
  reranked: boolean
  weak: number
  min_relevance: number
  unindexed: string[]
}

/** A chat in the Ask panel: a thread of questions. `asks` counts them; `active` is the latest question or search (UTC). */
export type Session = { id: string; project_id: string; title: string; created: string; active: string; asks: number }
/**
 * A question asked in the Ask panel, saved in a chat with what search found for it. `pdf_id` is set when it was asked
 * of one document. `created` is when it was asked, `searched` when `result` was found (UTC); searching again changes only that.
 */
export type Ask = {
  id: string
  project_id: string
  session_id: string
  pdf_id: string | null
  pdf_name: string | null
  q: string
  result: SearchResults
  created: string
  searched: string
}

/** The project's chats, most recently active first. */
export const listSessions = (projectId: string, signal?: AbortSignal) =>
  call<Session[]>(`/projects/${projectId}/sessions`, { signal })
/** A chat's questions, oldest first. */
export const listAsks = (sessionId: string, signal?: AbortSignal) =>
  call<Ask[]>(`/sessions/${sessionId}/asks`, { signal })
export const renameSession = (id: string, title: string) => call<Session>(`/sessions/${id}`, json('PATCH', { title }))
/** Deletes the chat with its questions. */
export const deleteSession = (id: string) => call<void>(`/sessions/${id}`, { method: 'DELETE' })
/**
 * Searches and saves the question in chat `sessionId`, or in a new chat titled after it. In the body, not the URL, so
 * questions stay out of the server's access log.
 */
export function createAsk(
  projectId: string,
  q: string,
  opts: { pdfId?: string; sessionId?: string; signal?: AbortSignal } = {},
) {
  const body = { q, pdf_id: opts.pdfId ?? null, session_id: opts.sessionId ?? null }
  return call<Ask>(`/projects/${projectId}/asks`, { ...json('POST', body), signal: opts.signal })
}
/** Searches for a saved question again, replacing its passages. */
export const rerunAsk = (id: string, signal?: AbortSignal) => call<Ask>(`/asks/${id}/rerun`, { method: 'POST', signal })
