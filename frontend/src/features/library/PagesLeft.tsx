import type { MonthPages } from '../../lib/api'
import { monthStart, pagesLeft } from '../../lib/format'

/** At the foot of the sidebar: the pages left this month. Nothing for someone without a limit. */
export function PagesLeft({ pages }: { pages?: MonthPages }) {
  const left = pagesLeft(pages)
  if (!pages || left === undefined) return null
  const { limit, resets } = pages
  const text = left ? `${left.toLocaleString()} of ${limit!.toLocaleString()} pages left` : 'No pages left this month'
  return (
    <div
      className={'pagesLeft' + (left ? '' : ' none')}
      title="Adding, re-parsing and extracting from a document use its number of pages. Reading and searching are free."
    >
      <span>{text}</span>
      <span className="meter" aria-hidden="true">
        <i style={{ width: `${limit ? (left / limit) * 100 : 0}%` }} />
      </span>
      <span className="pagesReset">Resets {monthStart(resets)}</span>
    </div>
  )
}
