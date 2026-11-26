// Per-browser preferences in localStorage. Reads and writes can fail (private windows, blocked storage); the app
// then works without remembering.
import { useEffect, useState } from 'react'

export function stored(key: string): string | null {
  try {
    return localStorage.getItem(key)
  } catch {
    return null
  }
}

export function store(key: string, value: string) {
  try {
    localStorage.setItem(key, value)
  } catch {
    /* not remembered */
  }
}

/** State that starts from what `key` holds (`read` turns it into a value, null when unset) and is saved on change. */
export function useStoredState<T extends string | boolean>(key: string, read: (raw: string | null) => T) {
  const [value, setValue] = useState(() => read(stored(key)))
  useEffect(() => {
    store(key, String(value))
  }, [key, value])
  return [value, setValue] as const
}
