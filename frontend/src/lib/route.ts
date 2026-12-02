// The address bar holds what's open, so a refresh, Back and a shared link all land in the same place.
//   /                                          the library (opens the last project you used)
//   /settings                                  your account, access tokens, and (for admins) people
//   /projects/k3x9p2qa7m                       a project
//   /projects/k3x9p2qa7m/documents/m7c4h2pz9e  a document in it
//   /projects/k3x9p2qa7m/documents/m7c4h2pz9e#m7c4h2pz9e:4:2   that document, scrolled to block m7c4h2pz9e:4:2 and selected

export type Route = { projectId?: string; documentId?: string; blockId?: string; settings?: boolean }

// Ids are random lowercase letters and digits (backend app/ids.py). Parsed here and nowhere else. An old numeric
// address still parses, and then shows "not found" like any id that isn't yours.
const parseId = (s: string | undefined) => (s && /^[a-z0-9]{1,64}$/.test(s) ? s : undefined)

export function parseRoute(loc: { pathname: string; hash: string } = location): Route {
  const [, first, projectId, documents, documentId] = loc.pathname.split('/')
  if (first === 'settings') return { settings: true }
  if (first !== 'projects') return {}
  const route: Route = { projectId: parseId(projectId) }
  if (route.projectId !== undefined && documents === 'documents') route.documentId = parseId(documentId)
  const block = decodeURIComponent(loc.hash.slice(1))
  if (route.documentId !== undefined && block) route.blockId = block
  return route
}

export function routeUrl({ projectId, documentId, blockId, settings }: Route) {
  if (settings) return '/settings'
  if (projectId === undefined) return '/'
  let url = `/projects/${projectId}`
  if (documentId !== undefined)
    url += `/documents/${documentId}` + (blockId ? `#${encodeURIComponent(blockId).replace(/%3A/g, ':')}` : '')
  return url
}

/** A click the app should handle itself; Ctrl/Cmd/Shift or middle clicks are left to the browser (new tab or window). */
export const plainClick = (e: React.MouseEvent) =>
  e.button === 0 && !e.metaKey && !e.ctrlKey && !e.shiftKey && !e.altKey
