import { useEffect, useState, type Dispatch, type SetStateAction } from 'react'
import { ApiError, unreachable } from '../lib/api'

/** A message in the floating bar. Info notices dismiss themselves; errors stay until dismissed or acted on. */
export type Notice = { kind: 'info' | 'error'; text: string; action?: NoticeAction }
export type NoticeAction = { label: string; run: () => void }

const INFO_MS = 5000 // how long an info notice stays

export function useNotice() {
  const [notice, setNotice] = useState<Notice>()

  useEffect(() => {
    if (notice?.kind !== 'info') return
    const t = setTimeout(() => setNotice(undefined), INFO_MS)
    return () => clearTimeout(t)
  }, [notice])

  return {
    notice,
    dismiss: () => setNotice(undefined),
    info: (text: string, action?: NoticeAction) => setNotice({ kind: 'info', text, action }),
    /** Shows an error; a lost connection gets a hint, a limit (429) the server's reason, and `action` offers a way to fix it. */
    fail: (text: string, e: unknown, action?: NoticeAction) =>
      setNotice({ kind: 'error', text: withReason(text, e), action }),
  }
}

function withReason(text: string, e: unknown) {
  if (unreachable(e)) return `${text} Check your connection.`
  return e instanceof ApiError && e.status === 429 && !text.includes(e.message) ? `${text} ${e.message}` : text
}

export type Notices = ReturnType<typeof useNotice>

/** A notice action that re-runs a load which failed, by bumping its attempt counter. */
export const tryAgain = (bump: Dispatch<SetStateAction<number>>): NoticeAction => ({
  label: 'Try again',
  run: () => bump(n => n + 1),
})
