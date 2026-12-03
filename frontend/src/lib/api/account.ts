import { call, json } from './client'

/** Someone who can sign in. `admin`s can add and remove people. `created` is UTC "YYYY-MM-DD HH:MM:SS". */
export type User = { id: string; name: string; email: string; admin: boolean; created: string }
/** Where someone used the app from in the last 30 days. `ip` is 'local' from the server's own network or the tailnet. */
export type Visit = { ip: string; first: string; last: string }
/**
 * A user as an admin sees them: the size of their library, when they were last here (`seen`), the `pages` they had
 * processed in the last 30 days, and since when they are suspended, if they are.
 */
export type Person = User & {
  projects: number
  documents: number
  bytes: number
  pages: number
  seen: string | null
  suspended: string | null
  visits: Visit[]
}
/** An access token for agents and scripts. `used` is the last use, to the hour, or null. */
export type Token = { id: string; name: string; created: string; used: string | null }

export const PASSWORD_MIN = 10 // keep in step with the backend's app/auth.py

/** Who is signed in; fails with 401 when nobody is. */
export const getMe = () => call<User>('/me')
/** Signs in with a name or email; the server sets the session cookie. */
export const signIn = (login: string, password: string) => call<User>('/auth/login', json('POST', { login, password }))
export const signOut = () => call<void>('/auth/logout', { method: 'POST' })
/** Signs you out everywhere else; access tokens keep working. */
export const changePassword = (current: string, next: string) =>
  call<void>('/me/password', json('PUT', { current, new: next }))

export const listTokens = () => call<Token[]>('/me/tokens')
/** The new token with its `secret`, which is never shown again. */
export const createToken = (name: string) => call<Token & { secret: string }>('/me/tokens', json('POST', { name }))
export const revokeToken = (id: string) => call<void>(`/me/tokens/${id}`, { method: 'DELETE' })

export const listPeople = () => call<Person[]>('/users')
export const addPerson = (p: { name: string; email: string; password: string; admin: boolean }) =>
  call<Person>('/users', json('POST', p))
/** Sets their password and signs them out everywhere. */
export const setPassword = (id: string, password: string) =>
  call<void>(`/users/${id}/password`, json('PUT', { password }))
/** Shuts them out, or lets them back in. Their library is kept. */
export const setSuspended = (id: string, suspended: boolean) =>
  call<void>(`/users/${id}/suspended`, json('PUT', { suspended }))
/** Ends their sessions and revokes their access tokens. */
export const signOutPerson = (id: string) => call<void>(`/users/${id}/sign-out`, { method: 'POST' })
/** Removes them with their whole library. */
export const removePerson = (id: string) => call<void>(`/users/${id}`, { method: 'DELETE' })
