// How values read on screen: times, document names, statuses and block types.
import type { MonthPages, Pdf } from './api'
import { finished } from './api'

/** A server time ("YYYY-MM-DD HH:MM:SS", UTC) as a Date. */
export const serverTime = (t: string) => new Date(t.replace(' ', 'T') + 'Z')

const MINUTE = 60,
  HOUR = 3600,
  DAY = 86400,
  MONTH = 30 * DAY // in seconds

/** How long ago, briefly: "just now", "5m", "3h", "6d", then a date. */
export function ago(t: string, now = Date.now()) {
  const s = (now - serverTime(t).getTime()) / 1000
  if (s < MINUTE) return 'just now'
  if (s < HOUR) return `${Math.floor(s / MINUTE)}m`
  if (s < DAY) return `${Math.floor(s / HOUR)}h`
  if (s < MONTH) return `${Math.floor(s / DAY)}d`
  const d = serverTime(t)
  return d.toLocaleDateString(undefined, {
    month: 'short',
    day: 'numeric',
    ...(d.getFullYear() !== new Date(now).getFullYear() && { year: 'numeric' }),
  })
}

/** `ago` as a phrase: "2h ago", "just now", or a date. */
export const agoPhrase = (t: string) => {
  const a = ago(t)
  return /^\d/.test(a) ? `${a} ago` : a
}

/** "1 page", "1,200 pages". */
export const plural = (n: number, one: string) => `${n.toLocaleString()} ${one}${n === 1 ? '' : 's'}`

/** A server time as a date: "Dec 3, 2026". */
export const longDate = (t: string) => serverTime(t).toLocaleDateString(undefined, { dateStyle: 'medium' })

/** How many pages are left this month; undefined without a limit. Never below 0, though the limit may have been lowered. */
export const pagesLeft = (p?: MonthPages) => (p && p.limit !== null ? Math.max(0, p.limit - p.used) : undefined)

/** The day a month starts, "January 1": in UTC, as the server counts, so it never reads as the last day of the old one. */
export const monthStart = (t: string) =>
  serverTime(t).toLocaleDateString(undefined, { month: 'long', day: 'numeric', timeZone: 'UTC' })

/** A size in the unit it reads best in: "0 MB", "0.4 MB", "282 MB", "1.3 GB". */
export function fileSize(bytes: number) {
  const mb = bytes / 1024 ** 2
  const [n, unit] = mb < 1000 ? [mb, 'MB'] : [mb / 1024, 'GB']
  return `${n.toLocaleString(undefined, { maximumFractionDigits: n < 10 ? 1 : 0 })} ${unit}`
}

/** A document's name without its file extension. */
export const documentName = (name: string) => name.replace(/\.(pdf|png|jpe?g|webp)$/i, '')

/** A document's segmentation status, for its row in the sidebar. */
export const status = (p: Pdf) =>
  p.error
    ? "Couldn't find blocks"
    : finished(p)
      ? `${p.pages} ${p.pages === 1 ? 'page' : 'pages'}`
      : `Finding blocks: ${p.done} of ${p.pages}`

// Docling labels in the words a reader would use.
const LABELS: Record<string, string> = {
  title: 'Title',
  section_header: 'Section heading',
  text: 'Paragraph',
  paragraph: 'Paragraph',
  list_item: 'List item',
  caption: 'Caption',
  footnote: 'Footnote',
  formula: 'Equation',
  table: 'Table',
  picture: 'Figure',
  chart: 'Chart',
  code: 'Code',
  reference: 'Reference',
}
export const labelOf = (label: string) => LABELS[label] ?? label.replace(/_/g, ' ').replace(/^./, c => c.toUpperCase())
