import { useCallback, useEffect, useState } from 'react'
import { getPages, type MonthPages } from '../../lib/api'

/**
 * The pages you have left this month. `refresh` after anything that uses some; coming back to the tab does too, as another
 * tab may have used them. Undefined until known: the app works without it, as the server does the refusing.
 */
export function usePages() {
  const [pages, setPages] = useState<MonthPages>()
  const refresh = useCallback(() => {
    getPages().then(setPages, () => {}) // the last known number stays
  }, [])

  useEffect(() => {
    refresh()
    const back = () => document.visibilityState === 'visible' && refresh()
    document.addEventListener('visibilitychange', back)
    return () => document.removeEventListener('visibilitychange', back)
  }, [refresh])

  return { pages, refresh }
}
