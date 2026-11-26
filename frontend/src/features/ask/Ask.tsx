import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import * as api from '../../lib/api'
import { ApiError, documentName, type Passage, type SearchResults } from '../../lib/api'
import { plainClick, routeUrl } from '../../lib/route'
import { ArrowUpIcon, CloseIcon, RetryIcon, TrashIcon } from '../../components/icons'

export type Scope = 'document' | 'project'

/** One question and what search found for it. `pdfId` is set when it was asked of one document. */
export type Turn = {
  id: number; q: string; pdfId?: number; pdfName?: string
  status: 'loading' | 'done' | 'failed'; res?: SearchResults; error?: string
}

let turnCount = 0

/**
 * The question thread for one project: ask() searches and adds a turn, retry() runs a failed one again. The thread
 * starts empty when the project changes, and requests still running for the old project are dropped.
 */
export function useAsk(projectId: number | undefined) {
  const [turns, setTurns] = useState<Turn[]>([])
  const running = useRef(new Map<number, AbortController>())

  const stopAll = () => { running.current.forEach(c => c.abort()); running.current.clear() }
  useEffect(() => { setTurns([]); return stopAll }, [projectId])

  function run(t: Turn) {
    if (projectId === undefined) return
    const ctrl = new AbortController()
    running.current.set(t.id, ctrl)
    const set = (patch: Partial<Turn>) => setTurns(ts => ts.map(x => x.id === t.id ? { ...x, ...patch } : x))
    api.search(projectId, t.q, { pdfId: t.pdfId, signal: ctrl.signal })
      .then(res => set({ status: 'done', res }))
      .catch(e => {
        if (ctrl.signal.aborted) return
        set({ status: 'failed', error: e instanceof ApiError && e.status === 0 ? "Can't reach the server." : "Search didn't work." })
      })
      .finally(() => running.current.delete(t.id))
  }

  return {
    turns,
    ask(q: string, pdf?: { id: number; name: string }) {
      const t: Turn = { id: ++turnCount, q, pdfId: pdf?.id, pdfName: pdf && documentName(pdf.name), status: 'loading' }
      setTurns(ts => [...ts, t])
      run(t)
    },
    retry(t: Turn) {
      setTurns(ts => ts.map(x => x.id === t.id ? { ...x, status: 'loading', error: undefined } : x))
      run(t)
    },
    clear() { stopAll(); setTurns([]) },
  }
}

type Props = {
  projectId: number
  turns: Turn[]
  /** The open document, if any: questions can be asked of it alone. */
  doc?: { id: number; name: string }
  /** How many documents the project has, for the empty state. */
  documents: number
  scope: Scope; onScope: (s: Scope) => void
  onAsk: (q: string, pdf?: { id: number; name: string }) => void
  onRetry: (t: Turn) => void
  onClear: () => void
  onOpen: (p: Passage) => void
  onClose: () => void
  /** Bumped to move the focus to the question box (the / shortcut). */
  focusKey: number
}

/**
 * Ask a question, get the passages that answer it: search by meaning and keyword, reranked, best first. Each passage
 * opens at its blocks in the document. Questions stack up as a thread, newest at the bottom, like a chat.
 */
export function AskPanel(props: Props) {
  const { turns, doc, scope, onScope, onAsk, onClear, onClose, focusKey } = props
  const [draft, setDraft] = useState('')
  const inputRef = useRef<HTMLTextAreaElement>(null)
  const threadRef = useRef<HTMLDivElement>(null)
  const turnRefs = useRef(new Map<number, HTMLElement>())
  const lastId = turns.at(-1)?.id
  const inDoc = !!doc && scope === 'document'

  useEffect(() => { inputRef.current?.focus({ preventScroll: true }) }, [focusKey])
  // A new question scrolls to its top, so its first results show under it as they arrive.
  useLayoutEffect(() => {
    if (lastId === undefined) return
    const el = turnRefs.current.get(lastId), thread = threadRef.current
    if (el && thread) thread.scrollTop = el.offsetTop - 12
  }, [lastId])

  function submit() {
    const q = draft.trim()
    if (!q) return
    onAsk(q, inDoc ? doc : undefined)
    setDraft('')
  }

  return (
    <aside className="notes ask" aria-label="Ask">
      <header className="notesHead">
        <div className="notesTitle">
          {doc ? (
            <div className="segmented" role="radiogroup" aria-label="Search in">
              <button role="radio" aria-checked={scope === 'document'} onClick={() => onScope('document')} title={`Only ${documentName(doc.name)}`}>This document</button>
              <button role="radio" aria-checked={scope === 'project'} onClick={() => onScope('project')} title="Every document in the project">All</button>
            </div>
          ) : <span className="askTitle">Ask</span>}
          <div className="notesNav">
            <button className="iconBtn sm" onClick={onClear} disabled={!turns.length} aria-label="Clear questions" title="Clear questions"><TrashIcon /></button>
            <button className="iconBtn sm" onClick={onClose} aria-label="Hide Ask" title="Hide Ask"><CloseIcon /></button>
          </div>
        </div>
      </header>

      <div ref={threadRef} className="notesBody askThread" aria-live="polite">
        {!turns.length ? (
          <div className="notesEmpty askEmpty">
            <strong>Ask about {inDoc ? 'this document' : 'your documents'}</strong>
            <p>Finds the passages that answer your question, by meaning and by keyword, best first. Click one to open it.</p>
            {!inDoc && props.documents === 0 && <p>Add documents to this project first.</p>}
          </div>
        ) : turns.map(t => (
          <section key={t.id} className="askTurn" ref={el => { if (el) turnRefs.current.set(t.id, el); else turnRefs.current.delete(t.id) }}>
            <p className="askQ">{t.q}</p>
            <TurnBody {...props} t={t} />
          </section>
        ))}
      </div>

      <form className="askComposer" onSubmit={e => { e.preventDefault(); submit() }}>
        <textarea
          ref={inputRef} value={draft} rows={1} maxLength={2000} aria-label="Question"
          placeholder={inDoc ? 'Ask this document…' : 'Ask your documents…'}
          onChange={e => setDraft(e.target.value)}
          onKeyDown={e => {
            if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); submit() }
            else if (e.key === 'Escape') e.currentTarget.blur()
          }}
        />
        <button className="askSend" type="submit" disabled={!draft.trim()} aria-label="Ask" title="Ask  ↵"><ArrowUpIcon /></button>
      </form>
    </aside>
  )
}

function TurnBody({ t, projectId, onRetry, onOpen }: Props & { t: Turn }) {
  const [opened, setOpened] = useState<string>()
  if (t.status === 'loading') return (
    <div className="askLoading" role="status" aria-label="Searching">
      {[0, 1, 2].map(i => <div key={i} className="passage skeleton"><span /><span /><span /></div>)}
    </div>
  )
  if (t.status === 'failed') return (
    <div className="askError" role="alert">
      <span>{t.error}</span>
      <button className="pill" onClick={() => onRetry(t)}><RetryIcon />Try again</button>
    </div>
  )
  const { results, semantic, reranked, weak, min_relevance, unindexed } = t.res!
  const where = t.pdfName ? `in ${t.pdfName}` : 'in this project'
  return <>
    <p className="askMeta">
      {results.length ? `${results.length} ${results.length === 1 ? 'passage' : 'passages'} ${where}`
        : weak ? `No strong matches ${where}.` : `Nothing found ${where}.`}
    </p>
    {results.length > 0 && (
      <ol className="passages">
        {results.map(p => {
          const key = p.block_ids[0] ?? `${p.pdf_id}:${p.page}`
          return <PassageCard key={key} p={p} q={t.q} projectId={projectId} showDoc={t.pdfId === undefined}
            active={opened === key} onOpen={() => { setOpened(key); onOpen(p) }} />
        })}
      </ol>
    )}
    {(!semantic || (!reranked && results.length > 1) || weak > 0 || unindexed.length > 0) && (
      <ul className="askCaveats">
        {!semantic && <li>Matched by keyword only: the search model didn't answer in time, so passages that say it in other words were missed.</li>}
        {semantic && !reranked && results.length > 1 && <li>Not reranked: the reranker didn't answer in time, so the order is rougher.</li>}
        {weak > 0 && <li>{weak} weaker {weak === 1 ? 'match' : 'matches'} (relevance below {min_relevance.toFixed(2)}) left out.</li>}
        {unindexed.length > 0 && <li>{unindexed.length} {unindexed.length === 1 ? "document isn't" : "documents aren't"} searchable yet (still being processed).</li>}
      </ul>
    )}
  </>
}

function PassageCard({ p, q, projectId, showDoc, active, onOpen }: {
  p: Passage; q: string; projectId: number; showDoc: boolean; active: boolean; onOpen: () => void
}) {
  const [more, setMore] = useState(false)
  const [long, setLong] = useState(false)
  const bodyRef = useRef<HTMLParagraphElement>(null)
  const href = routeUrl({ projectId, documentId: p.pdf_id, blockId: p.block_ids[0] })
  // Only offer "More" when the text is actually cut off.
  useLayoutEffect(() => { const el = bodyRef.current; if (el && !more) setLong(el.scrollHeight > el.clientHeight + 1) }, [p.body, more])

  return (
    <li className={'passage' + (active ? ' active' : '')}
      onClick={e => {
        // Not when the click was on a control, or ended a text selection inside the card.
        if ((e.target as HTMLElement).closest('a, button') || !getSelection()?.isCollapsed) return
        onOpen()
      }}>
      <header className="passageHead">
        <a href={href} className="passageWhere" onClick={e => { if (plainClick(e)) { e.preventDefault(); onOpen() } }}>
          {showDoc && <span className="passageDoc">{documentName(p.pdf_name)}</span>}
          <span className="passagePage">{showDoc ? `p. ${p.page}` : `Page ${p.page}`}</span>
        </a>
        {p.relevance !== null && <Relevance value={p.relevance} cosine={p.similarity} />}
      </header>
      {p.heading && <p className="passageHeading">{p.heading}</p>}
      <p ref={bodyRef} className={'passageBody' + (more ? ' open' : '')}><Marked text={p.body} q={q} /></p>
      {(long || more) && (
        <button className="passageMore" onClick={() => setMore(m => !m)} aria-expanded={more}>{more ? 'Less' : 'More'}</button>
      )}
    </li>
  )
}

/** The reranker's score (0..1) as a number and a short bar; the embedding's cosine too, on hover. */
function Relevance({ value, cosine }: { value: number; cosine: number | null }) {
  const label = value >= 0.6 ? 'Strong match' : value >= 0.25 ? 'Possible match' : 'Weak match'
  return (
    <span className={'relevance' + (value < 0.25 ? ' weak' : '')}
      title={`${label}: relevance ${value.toFixed(3)} (reranker)` + (cosine !== null ? `, similarity ${cosine.toFixed(3)} (embedding)` : '')}>
      <span className="relevanceBar" aria-hidden="true"><span style={{ width: `${Math.max(6, Math.round(value * 100))}%` }} /></span>
      <span className="relevanceValue" aria-label={`${label}, relevance ${value.toFixed(2)}`}>{value.toFixed(2)}</span>
    </span>
  )
}

// Words too common to be worth marking in a passage. Shorter words are never marked.
const COMMON = new Set(`about above after again against because been before being below between both could does doing
down during each from further have having here hers herself himself into itself just more most once only other ours over
same should some such than that their theirs them then there these they this those through under until very were what
when where which while whom will with would your yours paper papers`.split(/\s+/))

/** `text` with the question's words marked, matching word starts, so "arrange" marks "arranged" and "arranging". */
function Marked({ text, q }: { text: string; q: string }) {
  const words = [...new Set(q.toLowerCase().match(/[\p{L}\p{N}]{4,}/gu) ?? [])].filter(w => !COMMON.has(w))
  if (!words.length) return <>{text}</>
  const stems = words.map(w => (w.length > 5 ? w.slice(0, -1) : w).replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))
  const parts = text.split(new RegExp(`(?<![\\p{L}\\p{N}])((?:${stems.join('|')})[\\p{L}\\p{N}]*)`, 'giu'))
  return <>{parts.map((s, i) => i % 2 ? <mark key={i}>{s}</mark> : s)}</>
}
