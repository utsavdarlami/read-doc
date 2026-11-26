import { useState } from 'react'

/**
 * Runs `reset` during render as soon as `key` differs from the last render's, so state that belonged to the old key
 * (another project or document) never shows for a frame. React's pattern for adjusting state when a prop changes.
 */
export function useResetOnChange(key: unknown, reset: () => void) {
  const [last, setLast] = useState(key)
  if (last !== key) {
    setLast(key)
    reset()
  }
}
