import { useEffect, useRef } from 'react'

/**
 * Calls `onKey` for key presses without Cmd, Ctrl or Alt, outside text fields and dialogs, unless something else took
 * the key (a menu closing on Esc).
 */
export function useKeyboard(onKey: (e: KeyboardEvent) => void) {
  const latest = useRef(onKey)
  useEffect(() => {
    latest.current = onKey
  })
  useEffect(() => {
    function handle(e: KeyboardEvent) {
      if (e.defaultPrevented || e.metaKey || e.ctrlKey || e.altKey) return
      if ((e.target as HTMLElement).closest('input, textarea, select, [contenteditable], dialog')) return
      latest.current(e)
    }
    addEventListener('keydown', handle)
    return () => removeEventListener('keydown', handle)
  }, [])
}
