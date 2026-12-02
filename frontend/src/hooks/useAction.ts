import { useState } from 'react'

/** Runs an async action, tracking busy state and an error message; closes the dialog on success. */
export function useAction(onClose: () => void) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string>()
  async function run(action: () => Promise<void>, failure: string) {
    setBusy(true)
    setError(undefined)
    try {
      await action()
      onClose()
    } catch {
      setError(failure)
      setBusy(false)
    }
  }
  return { busy, error, run }
}
