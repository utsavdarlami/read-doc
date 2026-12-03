import { useEffect, useState } from 'react'

/** A list fetched once: undefined while loading, 'failed' if it couldn't be. `reload` tries again. */
export function useList<T>(load: () => Promise<T[]>) {
  const [items, setItems] = useState<T[] | 'failed'>()
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    let live = true
    load().then(
      xs => live && setItems(xs),
      () => live && setItems('failed'),
    )
    return () => {
      live = false
    }
  }, [load, attempt]) // `load` is a module function, so only `attempt` changes
  return {
    items,
    setItems: (f: (xs: T[]) => T[]) => setItems(xs => (Array.isArray(xs) ? f(xs) : xs)),
    reload: () => {
      setItems(undefined)
      setAttempt(n => n + 1)
    },
  }
}
