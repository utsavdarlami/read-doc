import { useEffect, useState } from 'react'
import * as api from '../lib/api'
import type { Project } from '../lib/api'

/** Every project. Fetched again on each visit home (`isHome`), so its document and note counts are current. */
export function useProjects(isHome: boolean) {
  const [projects, setProjects] = useState<Project[]>([])
  const [loaded, setLoaded] = useState(false)
  const [offline, setOffline] = useState(false) // the list couldn't be loaded at all
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    api
      .listProjects()
      .then(ps => {
        setOffline(false)
        setProjects(ps)
        setLoaded(true)
      })
      .catch(() => setOffline(true))
  }, [attempt, isHome])

  return {
    projects,
    setProjects,
    loaded,
    offline,
    state: offline ? ('offline' as const) : loaded ? ('ok' as const) : ('loading' as const),
    retry: () => setAttempt(n => n + 1),
  }
}
