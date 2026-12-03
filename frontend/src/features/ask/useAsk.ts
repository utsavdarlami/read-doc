import { useEffect, useRef, useState } from 'react'
import * as api from '../../lib/api'
import { ApiError, unreachable, type Session } from '../../lib/api'
import { documentName } from '../../lib/format'
import { store, stored } from '../../lib/storage'

export type Scope = 'document' | 'project'

/**
 * One question in the open chat. `ask` is the saved question with its passages, once the server has it; `busy` while
 * a search runs; `error` when the last one failed. `pdfId` is set when it was asked of one document.
 */
export type Turn = {
  key: string
  q: string
  pdfId?: string
  pdfName?: string
  ask?: api.Ask
  busy: boolean
  error?: string
}
export type Loading = 'loading' | 'ok' | 'failed'

let turnCount = 0 // keys for questions not saved yet

const fromAsk = (a: api.Ask): Turn => ({
  key: a.id,
  q: a.q,
  pdfId: a.pdf_id ?? undefined,
  pdfName: a.pdf_name ? documentName(a.pdf_name) : undefined,
  ask: a,
  busy: false,
})

// The chat open in each project, remembered per browser: a chat id, or 'new'.
const chatKey = (projectId: string) => `askChat:${projectId}`
const lastChat = (projectId: string) => stored(chatKey(projectId))
const rememberChat = (projectId: string, id: string | undefined) => store(chatKey(projectId), id ?? 'new')

/**
 * The Ask chats of one project, saved on the server. A project opens on the chat used last (or the latest). A new
 * chat is saved with its first question, titled after it; ask() adds a question to the open chat, retry() searches
 * for one again. Requests still running for another chat or project are dropped when it changes (the server may
 * still save a question that was on its way).
 */
export function useAsk(projectId: string | undefined) {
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

  const stopAll = () => {
    running.current.forEach(c => c.abort())
    running.current.clear()
    threadLoad.current?.abort()
  }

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
    api
      .listAsks(id, ctrl.signal)
      .then(asks => {
        setTurns(asks.map(fromAsk))
        setThread('ok')
      })
      .catch(() => {
        if (!ctrl.signal.aborted) setThread('failed')
      })
  }

  const refreshSessions = (pid: string) =>
    api
      .listSessions(pid)
      .then(list => {
        if (projectRef.current === pid) setSessions(list)
      })
      .catch(() => {
        /* the list stays as it was */
      })

  useEffect(() => {
    projectRef.current = projectId
    sessionRef.current = undefined
    setSessions([])
    setSessionId(undefined)
    setTurns([])
    setThread('ok')
    setSessionsState('loading')
    return stopAll
  }, [projectId])
  useEffect(() => {
    if (projectId === undefined) return
    setSessionsState('loading')
    const ctrl = new AbortController()
    api
      .listSessions(projectId, ctrl.signal)
      .then(list => {
        setSessions(list)
        setSessionsState('ok')
        const last = lastChat(projectId)
        if (sessionRef.current === undefined && !running.current.size)
          // unless a question was asked meanwhile
          open(last === 'new' ? undefined : (list.find(s => s.id === last)?.id ?? list[0]?.id))
      })
      .catch(() => {
        if (!ctrl.signal.aborted) setSessionsState('failed')
      })
    return () => ctrl.abort()
    // eslint-disable-next-line react-hooks/exhaustive-deps -- open() only reads refs and setters
  }, [projectId, sessionsAttempt])

  const patch = (key: string, p: Partial<Turn>) => setTurns(ts => ts.map(x => (x.key === key ? { ...x, ...p } : x)))

  /** Searches for `t`: saves it in the open chat if it isn't saved yet (starting the chat if needed), or replaces its passages. */
  function run(t: Turn) {
    const pid = projectRef.current
    if (pid === undefined) return
    running.current.get(t.key)?.abort()
    const ctrl = new AbortController()
    running.current.set(t.key, ctrl)
    patch(t.key, { busy: true, error: undefined })
    const save = (sessionId: string | undefined) =>
      api.createAsk(pid, t.q, { pdfId: t.pdfId, sessionId, signal: ctrl.signal })
    let req: Promise<api.Ask>
    if (t.ask) req = api.rerunAsk(t.ask.id, ctrl.signal)
    else if (sessionRef.current || !creating.current) {
      req = save(sessionRef.current)
      if (!sessionRef.current)
        creating.current = req.then(
          a => a.session_id,
          () => undefined,
        )
    } else req = creating.current.then(save) // a second question before the new chat is saved goes in the same chat
    req
      .then(ask => {
        if (ctrl.signal.aborted) return
        setTurns(ts =>
          ts.map(x =>
            x.key === t.key
              ? { ...x, ask, busy: false, pdfName: ask.pdf_name ? documentName(ask.pdf_name) : undefined }
              : x,
          ),
        )
        if (sessionRef.current !== ask.session_id) {
          // the new chat is saved now
          sessionRef.current = ask.session_id
          setSessionId(ask.session_id)
          rememberChat(pid, ask.session_id)
        }
        refreshSessions(pid)
      })
      .catch(e => {
        if (ctrl.signal.aborted) return
        patch(t.key, {
          busy: false,
          error: unreachable(e)
            ? "Can't reach the server."
            : e instanceof ApiError && e.status === 429
              ? e.message
              : t.ask
                ? "Couldn't search again."
                : "Search didn't work.",
        })
      })
      .finally(() => {
        if (running.current.get(t.key) === ctrl) running.current.delete(t.key)
      })
  }

  return {
    sessions,
    sessionsState,
    sessionId,
    turns,
    thread,
    reloadSessions: () => setSessionsAttempt(n => n + 1),
    reloadThread: () => open(sessionRef.current),
    open,
    ask(q: string, pdf?: { id: string; name: string }) {
      const t: Turn = {
        key: `new-${++turnCount}`,
        q,
        pdfId: pdf?.id,
        pdfName: pdf && documentName(pdf.name),
        busy: true,
      }
      setTurns(ts => [...ts, t])
      run(t)
    },
    retry: run,
    async rename(id: string, title: string) {
      const s = await api.renameSession(id, title)
      setSessions(ss => ss.map(x => (x.id === id ? s : x)))
    },
    /** Deletes a chat; if it was open, a new chat opens. */
    async remove(id: string) {
      await api.deleteSession(id)
      setSessions(ss => ss.filter(x => x.id !== id))
      if (sessionRef.current === id) open(undefined)
    },
  }
}

/** What useAsk gives the panel: the chats, the open one with its questions, and what can be done with them. */
export type AskState = ReturnType<typeof useAsk>
