import type { Person, Visit } from '../lib/api/admin'
import { plural, serverTime } from '../lib/format'

export const MB = 1024 ** 2
const WEEK = 7 * 86400 * 1000 // in ms

/** Where a visit came from, in words when it has no address. */
export const placeOf = (v: Visit) => (v.ip === 'local' ? 'Private network' : v.ip)

/** How many of them used the app in the last seven days. */
export const hereThisWeek = (users: Person[]) =>
  users.filter(p => p.seen && Date.now() - serverTime(p.seen).getTime() < WEEK).length

/** Whether they have no pages left this month. */
export const overLimit = (p: Person) => p.page_limit !== null && p.pages >= p.page_limit

/** Whether their files take all the space they may. */
export const full = (p: Person) => p.storage_limit !== null && p.bytes >= p.storage_limit * MB

/** What a limit gives them: "50 pages a month", or for a guest "20 pages in all". */
export const allowance = (p: Person, limit: number) =>
  `${plural(limit, 'page')} ${p.guest_until ? 'in all' : 'a month'}`
