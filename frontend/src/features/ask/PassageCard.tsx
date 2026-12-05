import { useLayoutEffect, useRef, useState } from 'react'
import type { Passage } from '../../lib/api'
import { documentName } from '../../lib/format'
import { plainClick, routeUrl } from '../../lib/route'

type Props = {
  p: Passage
  /** The question, whose words are marked in the passage. */
  q: string
  projectId: string
  /** Name the document (questions asked of the whole project). */
  showDoc: boolean
  active: boolean
  onOpen: () => void
}

/**
 * A passage search found: where it is, its section heading, its text (clamped, with More), and how well it matches.
 * When one line of it answers (a receipt's item, a table's row), that line stands for it and the rest is under a button.
 * Clicking it opens the document at its blocks; a passage from a deleted document stays readable but opens nothing.
 */
export function PassageCard({ p, q, projectId, showDoc, active, onOpen }: Props) {
  const [more, setMore] = useState(false)
  const [long, setLong] = useState(false)
  const bodyRef = useRef<HTMLParagraphElement>(null)
  const href = routeUrl({ projectId, documentId: p.pdf_id, blockId: (p.line ?? p).block_ids[0] })
  const open = p.gone ? undefined : onOpen
  // Only offer "More" when the text is actually cut off.
  useLayoutEffect(() => {
    const el = bodyRef.current
    if (el && !more) setLong(el.scrollHeight > el.clientHeight + 1)
  }, [p.body, more])
  const line = p.line?.text

  return (
    <li
      className={'passage' + (active ? ' active' : '') + (p.gone ? ' gone' : '')}
      onClick={
        open &&
        (e => {
          // Not when the click was on a control, or ended a text selection inside the card.
          if ((e.target as HTMLElement).closest('a, button') || !getSelection()?.isCollapsed) return
          open()
        })
      }
    >
      <header className="passageHead">
        {open ? (
          <a
            href={href}
            className="passageWhere"
            onClick={e => {
              if (plainClick(e)) {
                e.preventDefault()
                open()
              }
            }}
          >
            {showDoc && <span className="passageDoc">{documentName(p.pdf_name)}</span>}
            <span className="passagePage">{showDoc ? `p. ${p.page}` : `Page ${p.page}`}</span>
          </a>
        ) : (
          <span className="passageWhere" title="This document has been deleted. The passage is kept as it was found.">
            <span className="passageDoc">{documentName(p.pdf_name)}</span>
            <span className="tag">Deleted</span>
          </span>
        )}
        {p.relevance !== null && <Relevance value={p.relevance} cosine={p.similarity} />}
      </header>
      {p.heading && <p className="passageHeading">{p.heading}</p>}
      {line && (
        <p className="passageLine">
          <Marked text={line} q={q} />
        </p>
      )}
      {(!line || more) && (
        <p ref={bodyRef} className={'passageBody' + (more ? ' open' : '')}>
          <Marked text={p.body} q={q} />
        </p>
      )}
      {(line || long || more) && (
        <button className="passageMore" onClick={() => setMore(m => !m)} aria-expanded={more}>
          {more ? 'Less' : line ? 'Show the text around it' : 'More'}
        </button>
      )}
    </li>
  )
}

const STRONG = 0.6 // relevance at or above: a strong match
const POSSIBLE = 0.25 // at or above: a possible match; below: weak
const MIN_BAR = 6 // percent, so a low score still shows a sliver

/** The reranker's score (0..1) as a number and a short bar; the embedding's cosine too, on hover. */
function Relevance({ value, cosine }: { value: number; cosine: number | null }) {
  const label = value >= STRONG ? 'Strong match' : value >= POSSIBLE ? 'Possible match' : 'Weak match'
  const title = `${label}: relevance ${value.toFixed(3)}` + (cosine !== null ? `, similarity ${cosine.toFixed(3)}` : '')
  return (
    <span className={'relevance' + (value < POSSIBLE ? ' weak' : '')} title={title}>
      <span className="relevanceBar" aria-hidden="true">
        <span style={{ width: `${Math.max(MIN_BAR, Math.round(value * 100))}%` }} />
      </span>
      <span className="relevanceValue" aria-label={`${label}, relevance ${value.toFixed(2)}`}>
        {value.toFixed(2)}
      </span>
    </span>
  )
}

// Words too common to be worth marking in a passage. Shorter words are never marked.
const COMMON = new Set(
  `about above after again against because been before being below between both could does doing
down during each from further have having here hers herself himself into itself just more most once only other ours over
same should some such than that their theirs them then there these they this those through under until very were what
when where which while whom will with would your yours paper papers`.split(/\s+/),
)

/** `text` with the question's words marked, matching word starts, so "arrange" marks "arranged" and "arranging". */
function Marked({ text, q }: { text: string; q: string }) {
  const words = [...new Set(q.toLowerCase().match(/[\p{L}\p{N}]{4,}/gu) ?? [])].filter(w => !COMMON.has(w))
  if (!words.length) return <>{text}</>
  const stems = words.map(w => (w.length > 5 ? w.slice(0, -1) : w).replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))
  const parts = text.split(new RegExp(`(?<![\\p{L}\\p{N}])((?:${stems.join('|')})[\\p{L}\\p{N}]*)`, 'giu'))
  return <>{parts.map((s, i) => (i % 2 ? <mark key={i}>{s}</mark> : s))}</>
}
