import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { Passage, Session } from '../../lib/api'
import { ago, documentName } from '../../lib/format'
import { ArrowUpIcon, CloseIcon, ComposeIcon, RetryIcon, SearchIcon } from '../../components/icons'
import { Menu } from '../../components/Menu'
import { ChatPicker } from './ChatPicker'
import { TurnView } from './Turn'
import type { AskState, Scope } from './useAsk'

type Doc = { id: number; name: string }

type Props = {
  projectId: number
  /** The project's chats and the open one (useAsk). */
  chat: AskState
  /** The open document, if any: questions can be asked of it alone. */
  doc?: Doc
  /** How many documents the project has, for the empty state. */
  documents: number
  scope: Scope
  onScope: (s: Scope) => void
  /** Open a passage in its document. */
  onOpen: (p: Passage) => void
  /** Ask to rename or delete a chat (the caller shows the dialog). */
  onRename: (s: Session) => void
  onDelete: (s: Session) => void
  onClose: () => void
  /** Bumped to move the focus to the question box (the / shortcut). */
  focusKey: number
}

const RECENT_CHATS = 4 // listed in an empty new chat
const SCROLL_MARGIN = 12 // px above a question scrolled to the top

/**
 * Ask a question, get the passages that answer it: search by meaning and keyword, reranked, best first. Each passage
 * opens at its blocks in the document. Questions stack up in a chat, newest at the bottom; the header switches chats.
 */
export function AskPanel({
  projectId,
  chat,
  doc,
  documents,
  scope,
  onScope,
  onOpen,
  onRename,
  onDelete,
  onClose,
  focusKey,
}: Props) {
  const { sessions, sessionId, turns, thread } = chat
  const threadRef = useRef<HTMLDivElement>(null)
  const turnRefs = useRef(new Map<string, HTMLElement>())
  const lastId = turns.at(-1)?.key
  const inDoc = !!doc && scope === 'document'
  const current = sessions.find(s => s.id === sessionId)
  // A chat saved a moment ago may not be in the list yet: its first question stands in for the title.
  const title = current?.title ?? (sessionId ? turns[0]?.q : undefined) ?? 'New chat'
  const fresh = !sessionId && !turns.length // an empty new chat

  // A new question scrolls to its top, so its first results show under it as they arrive; so does the latest one
  // when a chat opens.
  useLayoutEffect(() => {
    if (lastId === undefined) return
    const el = turnRefs.current.get(lastId),
      box = threadRef.current
    if (el && box) box.scrollTop = el.offsetTop - SCROLL_MARGIN
  }, [lastId])

  return (
    <aside className="notes ask" aria-label="Ask">
      <header className="notesHead">
        <div className="notesTitle">
          <ChatPicker
            title={title}
            sessions={sessions}
            sessionsState={chat.sessionsState}
            sessionId={sessionId}
            onOpenChat={chat.open}
            onReloadSessions={chat.reloadSessions}
          />
          <div className="notesNav">
            <button
              className="iconBtn sm"
              onClick={() => chat.open(undefined)}
              disabled={fresh}
              aria-label="New chat"
              title="New chat"
            >
              <ComposeIcon />
            </button>
            {current && (
              <Menu
                label={`Actions for chat ${current.title}`}
                items={[
                  { label: 'Rename', onSelect: () => onRename(current) },
                  { label: 'Delete', danger: true, onSelect: () => onDelete(current) },
                ]}
              />
            )}
            <button className="iconBtn sm" onClick={onClose} aria-label="Hide Ask" title="Hide Ask">
              <CloseIcon />
            </button>
          </div>
        </div>
      </header>

      <div ref={threadRef} className="notesBody askThread" aria-live="polite" aria-busy={thread === 'loading'}>
        {thread === 'failed' && (
          <div className="askError" role="alert">
            <span>Couldn't load this chat.</span>
            <button className="pill" onClick={chat.reloadThread}>
              <RetryIcon />
              Try again
            </button>
          </div>
        )}
        {thread === 'loading' && !turns.length && <ChatSkeleton />}
        {!turns.length
          ? !sessionId && (
              <EmptyChat
                inDoc={inDoc}
                noDocuments={!inDoc && documents === 0}
                recent={sessions.slice(0, RECENT_CHATS)}
                onOpenChat={chat.open}
              />
            )
          : turns.map(t => (
              <section
                key={t.key}
                className="askTurn"
                ref={el => {
                  if (el) turnRefs.current.set(t.key, el)
                  else turnRefs.current.delete(t.key)
                }}
              >
                <TurnView t={t} projectId={projectId} onRetry={chat.retry} onOpen={onOpen} />
              </section>
            ))}
      </div>

      <Composer
        doc={doc}
        scope={scope}
        onScope={onScope}
        onAsk={q => chat.ask(q, inDoc ? doc : undefined)}
        focusKey={`${focusKey}:${sessionId === undefined}`}
      />
    </aside>
  )
}

/** A chat loading: a question and its passages, as placeholders. */
function ChatSkeleton() {
  return (
    <section className="askTurn skeleton" aria-hidden="true">
      <p className="askQ skeleton" />
      <div className="askLoading">
        {[0, 1].map(i => (
          <div key={i} className="passage skeleton">
            <span />
            <span />
            <span />
          </div>
        ))}
      </div>
    </section>
  )
}

/** A new chat with nothing asked yet: what Ask does, and the latest chats to go back to. */
function EmptyChat({
  inDoc,
  noDocuments,
  recent,
  onOpenChat,
}: {
  inDoc: boolean
  noDocuments: boolean
  recent: Session[]
  onOpenChat: (id: string) => void
}) {
  return (
    <div className="notesEmpty askEmpty">
      <span className="emptyIcon">
        <SearchIcon />
      </span>
      <strong>Ask about {inDoc ? 'this document' : 'your documents'}</strong>
      <p>Finds the passages that answer your question, by meaning and by keyword, best first. Click one to open it.</p>
      {noDocuments && <p>Add documents to this project first.</p>}
      {recent.length > 0 && (
        <div className="askRecent">
          <span className="askRecentHead">Recent chats</span>
          {recent.map(s => (
            <button key={s.id} className="askRecentItem" onClick={() => onOpenChat(s.id)}>
              <span className="askRecentTitle">{s.title}</span>
              <span className="askRecentWhen">{ago(s.active)}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

/**
 * The question box: Enter asks, Shift+Enter adds a line. Under it, where to search (with a document open) and Send.
 * `focusKey` changing moves the focus here.
 */
function Composer({
  doc,
  scope,
  onScope,
  onAsk,
  focusKey,
}: {
  doc?: Doc
  scope: Scope
  onScope: (s: Scope) => void
  onAsk: (q: string) => void
  focusKey: string
}) {
  const [draft, setDraft] = useState('')
  const inputRef = useRef<HTMLTextAreaElement>(null)
  const inDoc = !!doc && scope === 'document'
  useEffect(() => {
    inputRef.current?.focus({ preventScroll: true })
  }, [focusKey])

  function submit() {
    const q = draft.trim()
    if (!q) return
    onAsk(q)
    setDraft('')
  }

  return (
    <form
      className="askComposer"
      onSubmit={e => {
        e.preventDefault()
        submit()
      }}
    >
      <textarea
        ref={inputRef}
        value={draft}
        rows={1}
        maxLength={2000}
        aria-label="Question"
        placeholder={inDoc ? 'Ask this document…' : 'Ask your documents…'}
        onChange={e => setDraft(e.target.value)}
        onKeyDown={e => {
          if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault()
            submit()
          } else if (e.key === 'Escape') e.currentTarget.blur()
        }}
      />
      <div className="askTools">
        {doc ? (
          <div className="segmented sm" role="radiogroup" aria-label="Search in">
            <button
              type="button"
              role="radio"
              aria-checked={scope === 'document'}
              onClick={() => onScope('document')}
              title={`Only ${documentName(doc.name)}`}
            >
              This document
            </button>
            <button
              type="button"
              role="radio"
              aria-checked={scope === 'project'}
              onClick={() => onScope('project')}
              title="Every document in the project"
            >
              All
            </button>
          </div>
        ) : (
          <span className="askScope">All documents</span>
        )}
        <button className="askSend" type="submit" disabled={!draft.trim()} aria-label="Ask" title="Ask  ↵">
          <ArrowUpIcon />
        </button>
      </div>
    </form>
  )
}
