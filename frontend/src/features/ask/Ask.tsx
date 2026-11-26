import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import * as api from '../../lib/api'
import { ago, ApiError, documentName, serverTime, type Passage, type Session } from '../../lib/api'
import { plainClick, routeUrl } from '../../lib/route'
import { ArrowUpIcon, CheckIcon, ChevronDownIcon, CloseIcon, ComposeIcon, RetryIcon } from '../../components/icons'
import { Menu } from '../../components/Menu'

export type Scope = 'document' | 'project'

/**
 * One question in the open chat. `ask` is the saved question with its passages, once the server has it; `busy` while
 * a search runs; `error` when the last one failed. `pdfId` is set when it was asked of one document.
 */
export type Turn = { key: string; q: string; pdfId?: number; pdfName?: string; ask?: api.Ask; busy: boolean; error?: string }
export type Loading = 'loading' | 'ok' | 'failed'

let turnCount = 0 // keys for questions not saved yet

const fromAsk = (a: api.Ask): Turn =>
  ({ key: a.id, q: a.q, pdfId: a.pdf_id ?? undefined, pdfName: a.pdf_name ? documentName(a.pdf_name) : undefined, ask: a, busy: false })

/** "2h ago", "just now", or a date. */
const whenText = (t: string) => { const a = ago(t); return /^\d/.test(a) ? `${a} ago` : a }

// The chat open in each project, remembered per browser: a chat id, or 'new'.
const lastChat = (projectId: number) => { try { return localStorage.getItem(`askChat:${projectId}`) } catch { return null } }
const rememberChat = (projectId: number, id: string | undefined) => {
  try { localStorage.setItem(`askChat:${projectId}`, id ?? 'new') } catch { /* private mode */ }
}

/**
 * The Ask chats of one project, saved on the server. A project opens on the chat used last (or the latest). A new
 * chat is saved with its first question, titled after it; ask() adds a question to the open chat, retry() searches
 * for one again. Requests still running for another chat or project are dropped when it changes (the server may
 * still save a question that was on its way).
 */
export function useAsk(projectId: number | undefined) {
  const [sessions, setSessions] = useState<Session[]>([])
  const [sessionsState, setSessionsState] = useState<Loading>('loading')
  const [sessionsAttempt, setSessionsAttempt] = useState(0)
  const [sessionId, setSessionId] = useState<string>() // the open chat; undefined: a new one, not saved yet
  const [turns, setTurns] = useState<Turn[]>([])
  const [thread, setThread] = useState<Loading>('ok') // the open chat's questions
  const running = useRef(new Map<string, AbortController>())
  const threadLoad = useRef<AbortController>(undefined)
  // For requests that finish later: the project and chat open now, and a new chat's first question while it's saved.
  const projectRef = useRef(projectId)
  const sessionRef = useRef<string>(undefined)
  const creating = useRef<Promise<string | undefined>>(undefined)

  const stopAll = () => { running.current.forEach(c => c.abort()); running.current.clear(); threadLoad.current?.abort() }

  /** Opens chat `id` (undefined: a new chat) and loads its questions. */
  function open(id: string | undefined) {
    stopAll()
    creating.current = undefined
    sessionRef.current = id
    setSessionId(id)
    setTurns([])
    if (projectRef.current !== undefined) rememberChat(projectRef.current, id)
    if (id === undefined) return setThread('ok')
    setThread('loading')
    const ctrl = new AbortController()
    threadLoad.current = ctrl
    api.listAsks(id, ctrl.signal)
      .then(asks => { setTurns(asks.map(fromAsk)); setThread('ok') })
      .catch(() => { if (!ctrl.signal.aborted) setThread('failed') })
  }

  const refreshSessions = (pid: number) =>
    api.listSessions(pid).then(list => { if (projectRef.current === pid) setSessions(list) }).catch(() => { /* the list stays as it was */ })

  useEffect(() => {
    projectRef.current = projectId
    sessionRef.current = undefined
    setSessions([]); setSessionId(undefined); setTurns([]); setThread('ok'); setSessionsState('loading')
    return stopAll
  }, [projectId])
  useEffect(() => {
    if (projectId === undefined) return
    setSessionsState('loading')
    const ctrl = new AbortController()
    api.listSessions(projectId, ctrl.signal)
      .then(list => {
        setSessions(list); setSessionsState('ok')
        const last = lastChat(projectId)
        if (sessionRef.current === undefined && !running.current.size)  // unless a question was asked meanwhile
          open(last === 'new' ? undefined : list.find(s => s.id === last)?.id ?? list[0]?.id)
      })
      .catch(() => { if (!ctrl.signal.aborted) setSessionsState('failed') })
    return () => ctrl.abort()
    // eslint-disable-next-line react-hooks/exhaustive-deps -- open() only reads refs and setters
  }, [projectId, sessionsAttempt])

  const patch = (key: string, p: Partial<Turn>) => setTurns(ts => ts.map(x => x.key === key ? { ...x, ...p } : x))

  /** Searches for `t`: saves it in the open chat if it isn't saved yet (starting the chat if needed), or replaces its passages. */
  function run(t: Turn) {
    const pid = projectRef.current
    if (pid === undefined) return
    running.current.get(t.key)?.abort()
    const ctrl = new AbortController()
    running.current.set(t.key, ctrl)
    patch(t.key, { busy: true, error: undefined })
    const save = (sessionId: string | undefined) => api.createAsk(pid, t.q, { pdfId: t.pdfId, sessionId, signal: ctrl.signal })
    let req: Promise<api.Ask>
    if (t.ask) req = api.rerunAsk(t.ask.id, ctrl.signal)
    else if (sessionRef.current || !creating.current) {
      req = save(sessionRef.current)
      if (!sessionRef.current) creating.current = req.then(a => a.session_id, () => undefined)
    } else req = creating.current.then(save) // a second question before the new chat is saved goes in the same chat
    req
      .then(ask => {
        if (ctrl.signal.aborted) return
        setTurns(ts => ts.map(x => x.key === t.key
          ? { ...x, ask, busy: false, pdfName: ask.pdf_name ? documentName(ask.pdf_name) : undefined } : x))
        if (sessionRef.current !== ask.session_id) { // the new chat is saved now
          sessionRef.current = ask.session_id
          setSessionId(ask.session_id)
          rememberChat(pid, ask.session_id)
        }
        refreshSessions(pid)
      })
      .catch(e => {
        if (ctrl.signal.aborted) return
        const unreachable = e instanceof ApiError && e.status === 0
        patch(t.key, { busy: false, error: unreachable ? "Can't reach the server." : t.ask ? "Couldn't search again." : "Search didn't work." })
      })
      .finally(() => { if (running.current.get(t.key) === ctrl) running.current.delete(t.key) })
  }

  return {
    sessions, sessionsState, sessionId, turns, thread,
    reloadSessions: () => setSessionsAttempt(n => n + 1),
    reloadThread: () => open(sessionRef.current),
    open,
    ask(q: string, pdf?: { id: number; name: string }) {
      const t: Turn = { key: `new-${++turnCount}`, q, pdfId: pdf?.id, pdfName: pdf && documentName(pdf.name), busy: true }
      setTurns(ts => [...ts, t])
      run(t)
    },
    retry: run,
    async rename(id: string, title: string) {
      const s = await api.renameSession(id, title)
      setSessions(ss => ss.map(x => x.id === id ? s : x))
    },
    /** Deletes a chat; if it was open, a new chat opens. */
    async remove(id: string) {
      await api.deleteSession(id)
      setSessions(ss => ss.filter(x => x.id !== id))
      if (sessionRef.current === id) open(undefined)
    },
  }
}

type Props = {
  projectId: number
  sessions: Session[]; sessionsState: Loading; onReloadSessions: () => void
  /** The open chat, undefined for a new one; `thread` says whether its questions have loaded. */
  sessionId?: string; turns: Turn[]; thread: Loading; onReloadThread: () => void
  onOpenChat: (id: string | undefined) => void
  /** Ask to rename or delete a chat (the caller shows the dialog). */
  onRename: (s: Session) => void; onDelete: (s: Session) => void
  /** The open document, if any: questions can be asked of it alone. */
  doc?: { id: number; name: string }
  /** How many documents the project has, for the empty state. */
  documents: number
  scope: Scope; onScope: (s: Scope) => void
  onAsk: (q: string, pdf?: { id: number; name: string }) => void
  onRetry: (t: Turn) => void
  onOpen: (p: Passage) => void
  onClose: () => void
  /** Bumped to move the focus to the question box (the / shortcut). */
  focusKey: number
}

/**
 * Ask a question, get the passages that answer it: search by meaning and keyword, reranked, best first. Each passage
 * opens at its blocks in the document. Questions stack up in a chat, newest at the bottom; the header switches chats.
 */
export function AskPanel(props: Props) {
  const { sessions, sessionId, turns, thread, doc, scope, onScope, onAsk, onOpenChat, onClose, focusKey } = props
  const [draft, setDraft] = useState('')
  const inputRef = useRef<HTMLTextAreaElement>(null)
  const threadRef = useRef<HTMLDivElement>(null)
  const turnRefs = useRef(new Map<string, HTMLElement>())
  const lastId = turns.at(-1)?.key
  const inDoc = !!doc && scope === 'document'
  const current = sessions.find(s => s.id === sessionId)
  // A chat saved a moment ago may not be in the list yet: its first question stands in for the title.
  const title = current?.title ?? (sessionId ? turns[0]?.q : undefined) ?? 'New chat'
  const fresh = !sessionId && !turns.length // an empty new chat

  useEffect(() => { inputRef.current?.focus({ preventScroll: true }) }, [focusKey, sessionId === undefined])
  // A new question scrolls to its top, so its first results show under it as they arrive; so does the latest one
  // when a chat opens.
  useLayoutEffect(() => {
    if (lastId === undefined) return
    const el = turnRefs.current.get(lastId), box = threadRef.current
    if (el && box) box.scrollTop = el.offsetTop - 12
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
          <ChatPicker {...props} title={title} />
          <div className="notesNav">
            <button className="iconBtn sm" onClick={() => onOpenChat(undefined)} disabled={fresh} aria-label="New chat" title="New chat"><ComposeIcon /></button>
            {current && (
              <Menu label={`Actions for chat ${current.title}`} items={[
                { label: 'Rename', onSelect: () => props.onRename(current) },
                { label: 'Delete', danger: true, onSelect: () => props.onDelete(current) },
              ]} />
            )}
            <button className="iconBtn sm" onClick={onClose} aria-label="Hide Ask" title="Hide Ask"><CloseIcon /></button>
          </div>
        </div>
      </header>

      <div ref={threadRef} className="notesBody askThread" aria-live="polite" aria-busy={thread === 'loading'}>
        {thread === 'failed' && (
          <div className="askError" role="alert">
            <span>Couldn't load this chat.</span>
            <button className="pill" onClick={props.onReloadThread}><RetryIcon />Try again</button>
          </div>
        )}
        {!turns.length ? !sessionId && (
          <div className="notesEmpty askEmpty">
            <strong>Ask about {inDoc ? 'this document' : 'your documents'}</strong>
            <p>Finds the passages that answer your question, by meaning and by keyword, best first. Click one to open it.</p>
            {!inDoc && props.documents === 0 && <p>Add documents to this project first.</p>}
            {sessions.length > 0 && (
              <div className="askRecent">
                <span className="askRecentHead">Recent chats</span>
                {sessions.slice(0, 4).map(s => (
                  <button key={s.id} className="askRecentItem" onClick={() => onOpenChat(s.id)}>
                    <span className="askRecentTitle">{s.title}</span>
                    <span className="askRecentWhen">{ago(s.active)}</span>
                  </button>
                ))}
              </div>
            )}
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
        <div className="askTools">
          {doc ? (
            <div className="segmented sm" role="radiogroup" aria-label="Search in">
              <button type="button" role="radio" aria-checked={scope === 'document'} onClick={() => onScope('document')} title={`Only ${documentName(doc.name)}`}>This document</button>
              <button type="button" role="radio" aria-checked={scope === 'project'} onClick={() => onScope('project')} title="Every document in the project">All</button>
            </div>
          ) : <span className="askScope">All documents</span>}
          <button className="askSend" type="submit" disabled={!draft.trim()} aria-label="Ask" title="Ask  ↵"><ArrowUpIcon /></button>
        </div>
      </form>
    </aside>
  )
}

/**
 * The open chat's title; click it for the project's chats, latest first, and New chat. Arrow keys move through the
 * list; Esc or a click outside closes it.
 */
function ChatPicker({ title, sessions, sessionsState, sessionId, onOpenChat, onReloadSessions }: Props & { title: string }) {
  const [open, setOpen] = useState(false)
  const trigger = useRef<HTMLButtonElement>(null)
  const list = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    const items = list.current?.querySelectorAll<HTMLElement>('[role=menuitemradio]')
    ;([...items ?? []].find(el => el.getAttribute('aria-checked') === 'true') ?? items?.[0])?.focus()
    const outside = (e: PointerEvent) => {
      if (!list.current?.contains(e.target as Node) && !trigger.current?.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener('pointerdown', outside)
    return () => document.removeEventListener('pointerdown', outside)
  }, [open])

  function choose(id: string | undefined) { setOpen(false); trigger.current?.focus(); onOpenChat(id) }
  function onKeyDown(e: React.KeyboardEvent) {
    const els = [...list.current!.querySelectorAll<HTMLElement>('[role=menuitemradio], .chatListRetry')]
    const i = els.indexOf(document.activeElement as HTMLElement)
    const go = (n: number) => { e.preventDefault(); els[(n + els.length) % els.length]?.focus() }
    if (e.key === 'ArrowDown') go(i + 1)
    else if (e.key === 'ArrowUp') go(i - 1)
    else if (e.key === 'Home') go(0)
    else if (e.key === 'End') go(els.length - 1)
    else if (e.key === 'Escape') { e.preventDefault(); setOpen(false); trigger.current?.focus() }
    else if (e.key === 'Tab') setOpen(false)
  }

  return (
    <>
      <button ref={trigger} className="chatPicker" onClick={() => setOpen(o => !o)} aria-haspopup="menu" aria-expanded={open} title="Chats">
        <span className="chatPickerTitle">{title}</span>
        <ChevronDownIcon />
      </button>
      {open && (
        <div ref={list} className="chatList" role="menu" aria-label="Chats" onKeyDown={onKeyDown}>
          <button role="menuitemradio" aria-checked={!sessionId} tabIndex={-1} className="chatItem chatNew" onClick={() => choose(undefined)}>
            <ComposeIcon /><span className="chatItemTitle">New chat</span>
          </button>
          {sessions.length > 0 && <div className="chatListHead" role="presentation">Chats</div>}
          <div className="chatListScroll" role="presentation">
            {sessions.map(s => (
              <button key={s.id} role="menuitemradio" aria-checked={s.id === sessionId} tabIndex={-1} className="chatItem" onClick={() => choose(s.id)}>
                <span className="chatItemText">
                  <span className="chatItemTitle">{s.title}</span>
                  <span className="chatItemMeta">{s.asks} {s.asks === 1 ? 'question' : 'questions'} · {whenText(s.active)}</span>
                </span>
                {s.id === sessionId && <CheckIcon />}
              </button>
            ))}
          </div>
          {sessionsState === 'loading' && <p className="chatListNote">Loading chats…</p>}
          {sessionsState === 'failed' && (
            <p className="chatListNote error">Couldn't load your chats. <button className="chatListRetry" onClick={onReloadSessions}>Try again</button></p>
          )}
          {sessionsState === 'ok' && !sessions.length && <p className="chatListNote">Chats you start show here.</p>}
        </div>
      )}
    </>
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
  return <>
    <div className="askMeta">
      <span>
        {results.length ? `${results.length} ${results.length === 1 ? 'passage' : 'passages'} ${where}`
          : weak ? `No strong matches ${where}` : `Nothing found ${where}`}
        <span className="askWhen" title={`Searched ${serverTime(t.ask.searched).toLocaleString()}`}> · {whenText(t.ask.searched)}</span>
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
