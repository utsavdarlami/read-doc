import { call, json } from './client'

/** Someone who can sign in. `admin` is the person who runs the server, through the admin site (src/admin). `created` is UTC "YYYY-MM-DD HH:MM:SS". */
export type User = {
  id: string
  name: string
  email: string
  admin: boolean
  created: string
  /** A guest's account and library are deleted then, UTC; null for everyone else. */
  guest_until: string | null
}
/** What the sign-in screen offers a visitor, when guests are let in (`open`). */
export type GuestOffer = { open: boolean; days: number; pages: number; samples: number }
/**
 * The pages you had processed this month, or as a guest in all. `limit` is null when you have none; `resets` is when the
 * next month starts, UTC, and null for a guest, whose pages don't come back.
 */
export type MonthPages = { used: number; limit: number | null; resets: string | null }
/** The bytes your files take, and how many they may; `limit` is null when you have none. */
export type Storage = { used: number; limit: number | null }
/** An access token for agents and scripts. `used` is the last use, to the hour, or null. */
export type Token = { id: string; name: string; created: string; used: string | null }

// Keep both in step with the backend's features/accounts (security.py and routes.py).
export const PASSWORD_MIN = 10
export const NAME_PATTERN = '[A-Za-z0-9][A-Za-z0-9._\\-]{1,39}'

/** Who is signed in; fails with 401 when nobody is. */
export const getMe = () => call<User>('/me')
/** Signs in with a name or email; the server sets the session cookie. */
export const signIn = (login: string, password: string) => call<User>('/auth/login', json('POST', { login, password }))
export const getGuestOffer = () => call<GuestOffer>('/auth/guest')
/** Makes a guest account with this name and password, and signs in to it. */
export const joinAsGuest = (name: string, password: string) =>
  call<User>('/auth/guest', json('POST', { name, password }))
export const signOut = () => call<void>('/auth/logout', { method: 'POST' })
/** Signs you out everywhere else; access tokens keep working. */
export const changePassword = (current: string, next: string) =>
  call<void>('/me/password', json('PUT', { current, new: next }))
/** Deletes your account and everything in it, for good. */
export const deleteAccount = (password: string) => call<void>('/me/delete', json('POST', { password }))

export const getPages = () => call<MonthPages>('/me/pages')
export const getStorage = () => call<Storage>('/me/storage')

export const listTokens = () => call<Token[]>('/me/tokens')
/** The new token with its `secret`, which is never shown again. */
export const createToken = (name: string) => call<Token & { secret: string }>('/me/tokens', json('POST', { name }))
export const revokeToken = (id: string) => call<void>(`/me/tokens/${id}`, { method: 'DELETE' })
