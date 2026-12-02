import { useState } from 'react'
import type { Passage } from '../../lib/api'
import { agoPhrase, serverTime } from '../../lib/format'
import { RetryIcon } from '../../components/icons'
import { PassageCard } from './PassageCard'
import type { Turn } from './useAsk'

type Props = {
  t: Turn
  projectId: string
  /** Search for the question again (also after a failure). */
  onRetry: (t: Turn) => void
  onOpen: (p: Passage) => void
}

/** A question and what search found: loading placeholders, an error with Try again, or the passages with caveats. */
export function TurnView({ t, projectId, onRetry, onOpen }: Props) {
  return (
    <>
      <p className="askQ">{t.q}</p>
      <TurnResults t={t} projectId={projectId} onRetry={onRetry} onOpen={onOpen} />
    </>
  )
}

function TurnResults({ t, projectId, onRetry, onOpen }: Props) {
  const [opened, setOpened] = useState<string>()
  if (t.busy)
    return (
      <div className="askLoading" role="status" aria-label="Searching">
        {[0, 1, 2].map(i => (
          <div key={i} className="passage skeleton">
            <span />
            <span />
            <span />
          </div>
        ))}
      </div>
    )
  const failed = t.error && (
    <div className="askError" role="alert">
      <span>{t.error}</span>
      <button className="pill" onClick={() => onRetry(t)}>
        <RetryIcon />
        Try again
      </button>
    </div>
  )
  if (!t.ask) return failed
  const { results, weak } = t.ask.result
  const where = t.pdfName ? `in ${t.pdfName}` : 'in this project'
  return (
    <>
      <div className="askMeta">
        <span>
          {results.length
            ? `${results.length} ${results.length === 1 ? 'passage' : 'passages'} ${where}`
            : weak
              ? `No strong matches ${where}`
              : `Nothing found ${where}`}
          <span className="askWhen" title={`Searched ${serverTime(t.ask.searched).toLocaleString()}`}>
            {' '}
            · {agoPhrase(t.ask.searched)}
          </span>
        </span>
        {!t.error && (
          <button
            className="iconBtn sm askAgain"
            onClick={() => onRetry(t)}
            aria-label="Search again"
            title="Search again, for passages added or changed since"
          >
            <RetryIcon />
          </button>
        )}
      </div>
      {failed}
      {results.length > 0 && (
        <ol className="passages">
          {results.map(p => {
            const key = p.block_ids[0] ?? `${p.pdf_id}:${p.page}`
            return (
              <PassageCard
                key={key}
                p={p}
                q={t.q}
                projectId={projectId}
                showDoc={t.pdfId === undefined}
                active={opened === key}
                onOpen={() => {
                  setOpened(key)
                  onOpen(p)
                }}
              />
            )
          })}
        </ol>
      )}
      <Caveats res={t.ask.result} />
    </>
  )
}

/** Notes on why a search was weaker than usual, if it was. */
function Caveats({ res }: { res: NonNullable<Turn['ask']>['result'] }) {
  const { results, semantic, reranked, weak, min_relevance, unindexed } = res
  const roughOrder = semantic && !reranked && results.length > 1
  if (semantic && !roughOrder && !weak && !unindexed.length) return null
  return (
    <ul className="askCaveats">
      {!semantic && (
        <li>
          Matched by keyword only: the search model didn't answer in time, so passages that say it in other words were
          missed.
        </li>
      )}
      {roughOrder && <li>Not reranked: the reranker didn't answer in time, so the order is rougher.</li>}
      {weak > 0 && (
        <li>
          {weak} weaker {weak === 1 ? 'match' : 'matches'} (relevance below {min_relevance.toFixed(2)}) left out.
        </li>
      )}
      {unindexed.length > 0 && (
        <li>
          {unindexed.length} {unindexed.length === 1 ? "document wasn't" : "documents weren't"} searchable yet (still
          being processed).
        </li>
      )}
    </ul>
  )
}
