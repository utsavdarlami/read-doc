import { useState } from 'react'
import { ApiError } from '../lib/api'

/**
 * Runs an async action, tracking busy state and an error message; closes the dialog on success. `failure` is the
 * message to show (for a limit, 429, the server's reason is shown instead), or a function of the error.
 */
export function useAction(onClose: () => void) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string>()
  async function run(action: () => Promise<void>, failure: string | ((e: unknown) => string)) {
    setBusy(true)
    setError(undefined)
    try {
      await action()
      onClose()
    } catch (e) {
      setError(
        typeof failure !== 'string' ? failure(e) : e instanceof ApiError && e.status === 429 ? e.message : failure,
      )
      setBusy(false)
    }
  }
  return { busy, error, run }
}

/** The server's reason for a refusal (403, 409, 422, 429: it is written for people), or `fallback`. */
export const serverSays = (fallback: string) => (e: unknown) =>
  e instanceof ApiError && [401, 403, 409, 422, 429].includes(e.status) ? sentence(e.message) : fallback

const sentence = (s: string) => {
  const t = s.charAt(0).toUpperCase() + s.slice(1)
  return /[.!?]$/.test(t) ? t : t + '.'
}
