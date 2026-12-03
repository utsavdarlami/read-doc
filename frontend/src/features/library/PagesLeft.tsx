import type { MonthPages } from '../../lib/api'
import { longDate, monthStart, pagesLeft } from '../../lib/format'

/** At the foot of the sidebar: the pages left, and when they come back, or when a guest's library goes. Nothing for someone
 * without a limit. */
export function PagesLeft({ pages, guestUntil }: { pages?: MonthPages; guestUntil: string | null }) {
  const left = pagesLeft(pages)
  if (!pages || left === undefined) return null
  const { limit, resets } = pages
  const text = left
    ? `${left.toLocaleString()} of ${limit!.toLocaleString()} pages left`
    : resets
      ? 'No pages left this month'
      : 'No pages left'
  return (
    <div
      className={'pagesLeft' + (left ? '' : ' none')}
      title="Adding, re-parsing and extracting from a document use its number of pages. Reading and searching are free."
    >
      <span>{text}</span>
      <span className="meter" aria-hidden="true">
        <i style={{ width: `${limit ? (left / limit) * 100 : 0}%` }} />
      </span>
      {resets && <span className="pagesReset">Resets {monthStart(resets)}</span>}
      {guestUntil && <span className="pagesReset">Guest library until {longDate(guestUntil)}</span>}
    </div>
  )
}
