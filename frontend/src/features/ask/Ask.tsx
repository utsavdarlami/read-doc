import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import * as api from '../../lib/api'
import { ago, ApiError, documentName, serverTime, type Passage } from '../../lib/api'
import { plainClick, routeUrl } from '../../lib/route'
import { ArrowUpIcon, CloseIcon, RetryIcon, TrashIcon } from '../../components/icons'

export type Scope = 'document' | 'project'

/**
 * One question in the thread. `ask` is the saved question with its passages, once the server has it; `busy` while a
 * search runs; `error` when the last one failed. `pdfId` is set when it was asked of one document.
 */
export type Turn = { key: string; q: string; pdfId?: number; pdfName?: string; ask?: api.Ask; busy: boolean; error?: string }
export type History = 'loading' | 'ok' | 'failed'

let turnCount = 0 // keys for questions not saved yet

const fromAsk = (a: api.Ask): Turn =>
  ({ key: a.id, q: a.q, pdfId: a.pdf_id ?? undefined, pdfName: a.pdf_name ? documentName(a.pdf_name) : undefined, ask: a, busy: false })

/**
 * The question thread for one project, saved on the server: it loads when the project opens, ask() searches and
 * saves a question, retry() searches for one again, clear() deletes them all. Requests still running for the old
 * project are dropped when the project changes (the server may still save a question that was on its way).
 */
export function useAsk(projectId: number | undefined) {
  const [turns, setTurns] = useState<Turn[]>([])
  const [history, setHistory] = useState<History>('loading')
  const [attempt, setAttempt] = useState(0)
  const running = useRef(new Map<string, AbortController>())

  const stopAll = () => { running.current.forEach(c => c.abort()); running.current.clear() }
  useEffect(() => { setTurns([]); return stopAll }, [projectId])
  useEffect(() => {
    if (projectId === undefined) return
    setHistory('loading')
    const ctrl = new AbortController()
    api.listAsks(projectId, ctrl.signal)
      .then(asks => {
        const saved = new Set(asks.map(a => a.id))
        // Questions asked while it loaded go after the saved ones.
        setTurns(ts => [...asks.map(fromAsk), ...ts.filter(t => !t.ask || !saved.has(t.ask.id))])
        setHistory('ok')
      })
      .catch(() => { if (!ctrl.signal.aborted) setHistory('failed') })
    return () => ctrl.abort()
  }, [projectId, attempt])

  const patch = (key: string, p: Partial<Turn>) => setTurns(ts => ts.map(x => x.key === key ? { ...x, ...p } : x))

  /** Searches for `t`: saves it if it isn't saved yet, or replaces its saved passages. */
  function run(t: Turn) {
    if (projectId === undefined) return
    running.current.get(t.key)?.abort()
    const ctrl = new AbortController()
    running.current.set(t.key, ctrl)
    patch(t.key, { busy: true, error: undefined })
    const req = t.ask ? api.rerunAsk(t.ask.id, ctrl.signal) : api.createAsk(projectId, t.q, t.pdfId, ctrl.signal)
    req
      .then(ask => setTurns(ts => ts
        .filter(x => x.key === t.key || x.ask?.id !== ask.id) // the history may have loaded it already
        .map(x => x.key === t.key ? { ...x, ask, busy: false, pdfName: ask.pdf_name ? documentName(ask.pdf_name) : undefined } : x)))
      .catch(e => {
        if (ctrl.signal.aborted) return
        const unreachable = e instanceof ApiError && e.status === 0
        patch(t.key, { busy: false, error: unreachable ? "Can't reach the server." : t.ask ? "Couldn't search again." : "Search didn't work." })
      })
      .finally(() => { if (running.current.get(t.key) === ctrl) running.current.delete(t.key) })
  }

  return {
    turns, history,
    reload: () => setAttempt(n => n + 1),
    ask(q: string, pdf?: { id: number; name: string }) {
      const t: Turn = { key: `new-${++turnCount}`, q, pdfId: pdf?.id, pdfName: pdf && documentName(pdf.name), busy: true }
      setTurns(ts => [...ts, t])
      run(t)
    },
    retry: run,
    /** Deletes every saved question in the project. */
    async clear() {
      if (projectId === undefined) return
      await api.clearAsks(projectId)
      stopAll()
      setTurns([])
    },
  }
}

type Props = {
  projectId: number
  turns: Turn[]
  /** Whether the saved questions have loaded; `onReload` tries again after a failure. */
  history: History; onReload: () => void
  /** The open document, if any: questions can be asked of it alone. */
  doc?: { id: number; name: string }
  /** How many documents the project has, for the empty state. */
  documents: number
  scope: Scope; onScope: (s: Scope) => void
  onAsk: (q: string, pdf?: { id: number; name: string }) => void
  onRetry: (t: Turn) => void
  /** Asks to delete every question (the caller confirms first). */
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
  const { turns, history, doc, scope, onScope, onAsk, onClear, onClose, focusKey } = props
  const [draft, setDraft] = useState('')
  const inputRef = useRef<HTMLTextAreaElement>(null)
  const threadRef = useRef<HTMLDivElement>(null)
  const turnRefs = useRef(new Map<string, HTMLElement>())
  const lastId = turns.at(-1)?.key
  const inDoc = !!doc && scope === 'document'

  useEffect(() => { inputRef.current?.focus({ preventScroll: true }) }, [focusKey])
  // A new question scrolls to its top, so its first results show under it as they arrive; so does the latest saved
  // one when the thread loads.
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

      <div ref={threadRef} className="notesBody askThread" aria-live="polite" aria-busy={history === 'loading'}>
        {history === 'failed' && (
          <div className="askError" role="alert">
            <span>Couldn't load earlier questions.</span>
            <button className="pill" onClick={props.onReload}><RetryIcon />Try again</button>
          </div>
        )}
        {!turns.length ? history === 'ok' && (
          <div className="notesEmpty askEmpty">
            <strong>Ask about {inDoc ? 'this document' : 'your documents'}</strong>
            <p>Finds the passages that answer your question, by meaning and by keyword, best first. Click one to open it.</p>
            {!inDoc && props.documents === 0 && <p>Add documents to this project first.</p>}
          </div>
        ) : turns.map(t => (
          <section key={t.key} className="askTurn" ref={el => { if (el) turnRefs.current.set(t.key, el); else turnRefs.current.delete(t.key) }}>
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
  if (t.busy) return (
    <div className="askLoading" role="status" aria-label="Searching">
      {[0, 1, 2].map(i => <div key={i} className="passage skeleton"><span /><span /><span /></div>)}
    </div>
  )
  const failed = t.error && (
    <div className="askError" role="alert">
      <span>{t.error}</span>
      <button className="pill" onClick={() => onRetry(t)}><RetryIcon />Try again</button>
    </div>
  )
  if (!t.ask) return failed
  const { results, semantic, reranked, weak, min_relevance, unindexed } = t.ask.result
  const where = t.pdfName ? `in ${t.pdfName}` : 'in this project'
  const when = ago(t.ask.searched)
  return <>
    <div className="askMeta">
      <span>
        {results.length ? `${results.length} ${results.length === 1 ? 'passage' : 'passages'} ${where}`
          : weak ? `No strong matches ${where}` : `Nothing found ${where}`}
        <span className="askWhen" title={`Searched ${serverTime(t.ask.searched).toLocaleString()}`}> · {/^\d/.test(when) ? `${when} ago` : when}</span>
      </span>
      {!t.error && (
        <button className="iconBtn sm askAgain" onClick={() => onRetry(t)} aria-label="Search again" title="Search again, for passages added or changed since">
          <RetryIcon />
        </button>
      )}
    </div>
    {failed}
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
        {unindexed.length > 0 && <li>{unindexed.length} {unindexed.length === 1 ? "document wasn't" : "documents weren't"} searchable yet (still being processed).</li>}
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
  const open = p.gone ? undefined : onOpen
  // Only offer "More" when the text is actually cut off.
  useLayoutEffect(() => { const el = bodyRef.current; if (el && !more) setLong(el.scrollHeight > el.clientHeight + 1) }, [p.body, more])

  return (
    <li className={'passage' + (active ? ' active' : '') + (p.gone ? ' gone' : '')}
      onClick={open && (e => {
        // Not when the click was on a control, or ended a text selection inside the card.
        if ((e.target as HTMLElement).closest('a, button') || !getSelection()?.isCollapsed) return
        open()
      })}>
      <header className="passageHead">
        {open ? (
          <a href={href} className="passageWhere" onClick={e => { if (plainClick(e)) { e.preventDefault(); open() } }}>
            {showDoc && <span className="passageDoc">{documentName(p.pdf_name)}</span>}
            <span className="passagePage">{showDoc ? `p. ${p.page}` : `Page ${p.page}`}</span>
          </a>
        ) : (
          <span className="passageWhere" title="This document has been deleted. The passage is kept as it was found.">
            <span className="passageDoc">{documentName(p.pdf_name)}</span>
            <span className="passageGone">Deleted</span>
          </span>
        )}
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
