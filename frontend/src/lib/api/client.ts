// The HTTP client for the Document Reader backend (../backend). One module per area sits beside this one.

// By default the backend is on the same machine as the page, port 8000, so the app works from other machines too.
const API = import.meta.env.VITE_API_URL ?? `${location.protocol}//${location.hostname}:8000`

export const apiUrl = (path: string) => API + path

/** A failed API call. `status` is 0 when the server couldn't be reached at all. */
export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

/** The server couldn't be reached at all (as opposed to answering with an error). */
export const unreachable = (e: unknown) => e instanceof ApiError && e.status === 0

/** Fired on `window` when the server says the session is gone (expired, or signed out elsewhere): back to sign-in. */
export const SIGNED_OUT = 'dr:signed-out'

export async function call<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response
  try {
    // credentials: the sign-in cookie goes along in development too, where the backend is on another port.
    res = await fetch(API + path, { ...init, credentials: 'include' })
  } catch (e) {
    if (init?.signal?.aborted) throw e
    throw new ApiError(0, "Can't reach the server")
  }
  if (res.status === 401 && !path.startsWith('/auth/')) dispatchEvent(new Event(SIGNED_OUT))
  if (!res.ok) {
    const body = await res.json().catch(() => null)
    throw new ApiError(res.status, body?.detail ?? `Request failed (${res.status})`)
  }
  return res.status === 204 ? (undefined as T) : res.json()
}

/** A request with a JSON body. */
export const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
})
