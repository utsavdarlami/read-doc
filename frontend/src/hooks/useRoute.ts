import { useEffect, useState } from 'react'
import { parseRoute, routeUrl, type Route } from '../lib/route'

/**
 * What's open, from the address bar. go() opens a project, document or block, adding a history entry unless
 * `replace`; Back and Forward work. `seek` lists blocks to scroll to and select once their page has loaded: the one
 * the URL names, or `also` more (a passage's blocks).
 */
export function useRoute() {
  const [route, setRoute] = useState(parseRoute)
  const [seek, setSeek] = useState(route.blockId ? [route.blockId] : undefined)

  function go(next: Route, replace = false, also: string[] = []) {
    const url = routeUrl(next)
    if (url !== location.pathname + location.hash) history[replace ? 'replaceState' : 'pushState'](null, '', url)
    setSeek(next.blockId ? [...new Set([next.blockId, ...also])] : undefined)
    setRoute(next)
  }

  useEffect(() => {
    const onPop = () => {
      const r = parseRoute()
      setSeek(r.blockId ? [r.blockId] : undefined)
      setRoute(r)
    }
    addEventListener('popstate', onPop)
    return () => removeEventListener('popstate', onPop)
  }, [])

  return { route, go, seek, setSeek }
}

export type Go = ReturnType<typeof useRoute>['go']
