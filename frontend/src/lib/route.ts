// The address bar holds what's open, so a refresh, Back and a shared link all land in the same place.
//   /                              the library (opens the last project you used)
//   /projects/3                    a project
//   /projects/3/documents/12          a document in it
//   /projects/3/documents/12#12:4:2   that document, scrolled to block 12:4:2 and selected

export type Route = { projectId?: number; documentId?: number; blockId?: string }

// Ids are parsed here and nowhere else, so changing their format (e.g. to UUIDs) touches only this file and the API types.
const parseId = (s: string | undefined) => (s && /^\d+$/.test(s) ? Number(s) : undefined)

export function parseRoute(loc: { pathname: string; hash: string } = location): Route {
  const [, projects, projectId, documents, documentId] = loc.pathname.split('/')
  if (projects !== 'projects') return {}
  const route: Route = { projectId: parseId(projectId) }
  if (route.projectId !== undefined && documents === 'documents') route.documentId = parseId(documentId)
  const block = decodeURIComponent(loc.hash.slice(1))
  if (route.documentId !== undefined && block) route.blockId = block
  return route
}

export function routeUrl({ projectId, documentId, blockId }: Route) {
  if (projectId === undefined) return '/'
  let url = `/projects/${projectId}`
  if (documentId !== undefined)
    url += `/documents/${documentId}` + (blockId ? `#${encodeURIComponent(blockId).replace(/%3A/g, ':')}` : '')
  return url
}

/** A click the app should handle itself; Ctrl/Cmd/Shift or middle clicks are left to the browser (new tab or window). */
export const plainClick = (e: React.MouseEvent) =>
  e.button === 0 && !e.metaKey && !e.ctrlKey && !e.shiftKey && !e.altKey
