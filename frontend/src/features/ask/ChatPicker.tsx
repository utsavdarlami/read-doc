import { useEffect, useRef, useState } from 'react'
import type { Session } from '../../lib/api'
import { agoPhrase } from '../../lib/format'
import { CheckIcon, ChevronDownIcon, ComposeIcon } from '../../components/icons'
import type { Loading } from './useAsk'

type Props = {
  /** The open chat's title, or "New chat". */
  title: string
  sessions: Session[]
  sessionsState: Loading
  /** The open chat; undefined for a new one. */
  sessionId?: string
  onOpenChat: (id: string | undefined) => void
  onReloadSessions: () => void
}

/**
 * The open chat's title; click it for the project's chats, latest first, and New chat. Arrow keys move through the
 * list; Esc or a click outside closes it.
 */
export function ChatPicker({ title, sessions, sessionsState, sessionId, onOpenChat, onReloadSessions }: Props) {
  const [open, setOpen] = useState(false)
  const trigger = useRef<HTMLButtonElement>(null)
  const list = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    const items = list.current?.querySelectorAll<HTMLElement>('[role=menuitemradio]')
    ;([...(items ?? [])].find(el => el.getAttribute('aria-checked') === 'true') ?? items?.[0])?.focus()
    const outside = (e: PointerEvent) => {
      if (!list.current?.contains(e.target as Node) && !trigger.current?.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener('pointerdown', outside)
    return () => document.removeEventListener('pointerdown', outside)
  }, [open])

  function choose(id: string | undefined) {
    setOpen(false)
    trigger.current?.focus()
    onOpenChat(id)
  }
  function onKeyDown(e: React.KeyboardEvent) {
    const els = [...list.current!.querySelectorAll<HTMLElement>('[role=menuitemradio], .chatListRetry')]
    const i = els.indexOf(document.activeElement as HTMLElement)
    const go = (n: number) => {
      e.preventDefault()
      els[(n + els.length) % els.length]?.focus()
    }
    if (e.key === 'ArrowDown') go(i + 1)
    else if (e.key === 'ArrowUp') go(i - 1)
    else if (e.key === 'Home') go(0)
    else if (e.key === 'End') go(els.length - 1)
    else if (e.key === 'Escape') {
      e.preventDefault()
      setOpen(false)
      trigger.current?.focus()
    } else if (e.key === 'Tab') setOpen(false)
  }

  return (
    <>
      <button
        ref={trigger}
        className="chatPicker"
        onClick={() => setOpen(o => !o)}
        aria-haspopup="menu"
        aria-expanded={open}
        title="Chats"
      >
        <span className="chatPickerTitle">{title}</span>
        <ChevronDownIcon />
      </button>
      {open && (
        <div ref={list} className="chatList" role="menu" aria-label="Chats" onKeyDown={onKeyDown}>
          <button
            role="menuitemradio"
            aria-checked={!sessionId}
            tabIndex={-1}
            className="chatItem chatNew"
            onClick={() => choose(undefined)}
          >
            <ComposeIcon />
            <span className="chatItemTitle">New chat</span>
          </button>
          {sessions.length > 0 && (
            <div className="chatListHead" role="presentation">
              Chats
            </div>
          )}
          <div className="chatListScroll" role="presentation">
            {sessions.map(s => (
              <button
                key={s.id}
                role="menuitemradio"
                aria-checked={s.id === sessionId}
                tabIndex={-1}
                className="chatItem"
                onClick={() => choose(s.id)}
              >
                <span className="chatItemText">
                  <span className="chatItemTitle">{s.title}</span>
                  <span className="chatItemMeta">
                    {s.asks} {s.asks === 1 ? 'question' : 'questions'} · {agoPhrase(s.active)}
                  </span>
                </span>
                {s.id === sessionId && <CheckIcon />}
              </button>
            ))}
          </div>
          {sessionsState === 'loading' &&
            !sessions.length &&
            [0, 1, 2].map(i => (
              <div key={i} className="chatItem skeleton" aria-hidden="true">
                <span />
                <span />
              </div>
            ))}
          {sessionsState === 'failed' && (
            <p className="chatListNote error">
              Couldn't load your chats.{' '}
              <button className="chatListRetry" onClick={onReloadSessions}>
                Try again
              </button>
            </p>
          )}
          {sessionsState === 'ok' && !sessions.length && <p className="chatListNote">Chats you start show here.</p>}
        </div>
      )}
    </>
  )
}
