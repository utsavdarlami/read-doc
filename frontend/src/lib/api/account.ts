import { call, json } from './client'

/** Someone who can sign in. `admin` is the person who runs the server, through the admin site (src/admin). `created` is UTC "YYYY-MM-DD HH:MM:SS". */
export type User = { id: string; name: string; email: string; admin: boolean; created: string }
/** The pages you had processed this month. `limit` is null when you have none; `resets` is when the next month starts, UTC. */
export type MonthPages = { used: number; limit: number | null; resets: string }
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

export const getPages = () => call<MonthPages>('/me/pages')

export const listTokens = () => call<Token[]>('/me/tokens')
/** The new token with its `secret`, which is never shown again. */
export const createToken = (name: string) => call<Token & { secret: string }>('/me/tokens', json('POST', { name }))
export const revokeToken = (id: string) => call<void>(`/me/tokens/${id}`, { method: 'DELETE' })
