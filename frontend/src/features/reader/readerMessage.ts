import type { Project } from '../../lib/api'
import { documentName } from '../../lib/format'

/** What the reader shows when it has no pages to show. */
export type ReaderMessage =
  | { kind: 'opening'; name?: string }
  | { kind: 'offline' }
  | { kind: 'noProject'; projectId: number }
  | { kind: 'noDocument'; project?: Project; documentId: number }
  | { kind: 'pick' }

/** Which message the reader shows, if any, while the document's pages can't be shown. */
export function readerMessage(s: {
  open?: { name: string }
  hasDoc: boolean
  projectId?: number
  projectKnown: boolean
  documentId?: number
  documentsState: 'loading' | 'ok' | 'failed'
  offline: boolean
  projectsLoaded: boolean
  project?: Project
}): ReaderMessage | undefined {
  if (s.open) return s.hasDoc ? undefined : { kind: 'opening', name: documentName(s.open.name) }
  const findingDocument = s.projectKnown && s.documentId !== undefined && s.documentsState === 'loading'
  if (findingDocument) return { kind: 'opening' }
  if (!s.offline && !s.projectsLoaded) return undefined
  if (s.offline) return { kind: 'offline' }
  if (s.projectId !== undefined && !s.projectKnown) return { kind: 'noProject', projectId: s.projectId }
  if (s.documentId !== undefined && s.documentsState === 'ok')
    return { kind: 'noDocument', project: s.project, documentId: s.documentId }
  return { kind: 'pick' }
}
