// Managing the server: only the admin site uses these. Not part of './index', so the app itself carries none of it.
import type { User } from './account'
import { call, json } from './client'

/** Sent with every request from the admin site. The app's own address strips it, and the backend then refuses. */
const manage = <T>(path: string, init?: RequestInit) =>
  call<T>(path, { ...init, headers: { ...init?.headers, 'X-Reader-Admin': '1' } })

/** Where someone used the app from in the last 30 days. `ip` is 'local' from the server's own network or the tailnet. */
export type Visit = { ip: string; first: string; last: string }
/**
 * A user as an admin sees them: the size of their library and how many MB it may be (`storage_limit`, null: no
 * limit), when they were last here (`seen`), the `pages` they had
 * processed this month and how many they may (`page_limit`, null: no limit), and since when they are suspended, if they are.
 */
export type Person = User & {
  projects: number
  documents: number
  bytes: number
  storage_limit: number | null
  pages: number
  page_limit: number | null
  seen: string | null
  suspended: string | null
  visits: Visit[]
}
/** Signs in, if the account may manage the server. */
export const signInAdmin = (login: string, password: string) =>
  manage<User>('/auth/login', json('POST', { login, password }))

/** Whether visitors can make themselves guest accounts, and how much guests use, each with its limit. */
export type Guests = {
  open: boolean
  days: number
  guests: number
  guests_max: number
  pages_today: number
  pages_day: number
  samples: string[]
}
export const getGuests = () => manage<Guests>('/guests')
export const setGuestsOpen = (open: boolean) => manage<Guests>('/guests', json('PUT', { open }))

/** Everyone who can sign in, oldest first. */
export const listPeople = () => manage<Person[]>('/users')
export const addPerson = (p: { name: string; email: string; password: string; admin: boolean }) =>
  manage<Person>('/users', json('POST', p))
/** Sets their password and signs them out everywhere. */
export const setPassword = (id: string, password: string) =>
  manage<void>(`/users/${id}/password`, json('PUT', { password }))
/** Shuts them out, or lets them back in. Their library is kept. */
export const setSuspended = (id: string, suspended: boolean) =>
  manage<void>(`/users/${id}/suspended`, json('PUT', { suspended }))
/** How many pages they may have processed a month; null: no limit. */
export const setPageLimit = (id: string, limit: number | null) =>
  manage<void>(`/users/${id}/page-limit`, json('PUT', { limit }))
/** How many MB their files may take; null: no limit. */
export const setStorageLimit = (id: string, mb: number | null) =>
  manage<void>(`/users/${id}/storage-limit`, json('PUT', { mb }))
/** Gives them their whole month's pages again; the limit stays. */
export const resetPages = (id: string) => manage<void>(`/users/${id}/reset-pages`, { method: 'POST' })
/** Ends their sessions and revokes their access tokens. */
export const signOutPerson = (id: string) => manage<void>(`/users/${id}/sign-out`, { method: 'POST' })
/** Removes them with their whole library. */
export const removePerson = (id: string) => manage<void>(`/users/${id}`, { method: 'DELETE' })
