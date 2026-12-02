import { useEffect, useMemo, useRef, useState } from 'react'
import type { Project } from '../../lib/api'
import { ago, serverTime } from '../../lib/format'
import { useStoredState } from '../../lib/storage'
import { PlusIcon, SearchIcon, UploadIcon } from '../../components/icons'
import { Menu } from '../../components/Menu'
import { plainClick, routeUrl } from '../../lib/route'

type Props = {
  projects: Project[]
  /** 'loading' until the first list arrives; 'offline' when it couldn't be fetched. */
  state: 'loading' | 'ok' | 'offline'
  onOpen: (id: string) => void
  onNew: () => void
  onRetry: () => void
  onRename: (p: Project) => void
  onDelete: (p: Project) => void
}

type Sort = 'active' | 'name' | 'documents'
const SORTS: [Sort, string][] = [
  ['active', 'Last activity'],
  ['name', 'Name'],
  ['documents', 'Most documents'],
]

const count = (n: number, one: string, many = one + 's') => `${n.toLocaleString()} ${n === 1 ? one : many}`

function greeting(hour = new Date().getHours()) {
  return hour < 5 ? 'Good evening' : hour < 12 ? 'Good morning' : hour < 17 ? 'Good afternoon' : 'Good evening'
}

function sorted(projects: Project[], sort: Sort) {
  const by = {
    name: (a: Project, b: Project) => a.name.localeCompare(b.name, undefined, { sensitivity: 'base', numeric: true }),
    documents: (a: Project, b: Project) => b.documents - a.documents,
    active: (a: Project, b: Project) => (b.active ?? '').localeCompare(a.active ?? ''), // projects with no time go last
  }[sort]
  const order = new Map(projects.map((p, i) => [p.id, i])) // the server lists them oldest first
  return [...projects].sort((a, b) => by(a, b) || order.get(a.id)! - order.get(b.id)!)
}

/** "7d" with the full local time on hover; a dash for projects from before times were kept. */
function Activity({ at }: { at: string | null }) {
  if (!at) return <span className="faint">—</span>
  return (
    <time dateTime={serverTime(at).toISOString()} title={serverTime(at).toLocaleString()}>
      {ago(at)}
    </time>
  )
}

/** The app's front page at "/": a greeting, then every project as a card. */
export function Home(props: Props) {
  const { projects, state, onOpen, onNew, onRetry, onRename, onDelete } = props
  const [query, setQuery] = useState('')
  const [sort, setSort] = useStoredState<Sort>('homeSort', raw => SORTS.find(([s]) => s === raw)?.[0] ?? 'active')
  const search = useRef<HTMLInputElement>(null)

  // "/" searches and "N" starts a new project, unless you're typing or a dialog is open.
  const keys = useRef({ onNew })
  useEffect(() => {
    keys.current = { onNew }
  })
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.metaKey || e.ctrlKey || e.altKey || document.querySelector('dialog[open]')) return
      if ((e.target as HTMLElement).closest('input, textarea, select, [contenteditable]')) return
      if (e.key === '/') {
        e.preventDefault()
        search.current?.focus()
      } else if (e.key === 'n' || e.key === 'N') {
        e.preventDefault()
        keys.current.onNew()
      }
    }
    addEventListener('keydown', onKey)
    return () => removeEventListener('keydown', onKey)
  }, [])

  const shown = useMemo(() => {
    const q = query.trim().toLocaleLowerCase()
    return sorted(q ? projects.filter(p => p.name.toLocaleLowerCase().includes(q)) : projects, sort)
  }, [projects, query, sort])
  const totals = useMemo(
    () =>
      projects.reduce((t, p) => ({ documents: t.documents + p.documents, notes: t.notes + p.notes }), {
        documents: 0,
        notes: 0,
      }),
    [projects],
  )

  if (state === 'offline')
    return (
      <main className="home">
        <div className="empty">
          <h1>Can't reach the server</h1>
          <p>Document Reader keeps your projects on its backend. Start the backend, then try again.</p>
          <button className="pill primary" onClick={onRetry}>
            Try again
          </button>
        </div>
      </main>
    )

  const link = (p: Project, className: string, children: React.ReactNode) => (
    <a
      className={className}
      href={routeUrl({ projectId: p.id })}
      onClick={e => {
        if (plainClick(e)) {
          e.preventDefault()
          onOpen(p.id)
        }
      }}
    >
      {children}
    </a>
  )
  const menu = (p: Project) => (
    <Menu
      label={`Actions for project ${p.name}`}
      items={[
        { label: 'Rename project', onSelect: () => onRename(p) },
        { label: 'Delete project', danger: true, onSelect: () => onDelete(p) },
      ]}
    />
  )
  const mark = (p: Project) => (
    <span className="projectMark" aria-hidden="true">
      {p.name.trim().charAt(0).toUpperCase()}
    </span>
  )
  const none = state === 'ok' && !projects.length

  return (
    <main className="home">
      <div className="homeInner">
        <header className="homeHero">
          <h1>{greeting()}.</h1>
          <p aria-live="polite">
            {state === 'loading'
              ? 'Loading your library…'
              : none
                ? 'Start with a project: a set of documents you work on together.'
                : `${count(projects.length, 'project')} · ${count(totals.documents, 'document')} · ${count(totals.notes, 'note')}`}
          </p>
        </header>

        {none ? (
          <div className="homeEmpty">
            <span className="homeEmptyIcon" aria-hidden="true">
              <UploadIcon />
            </span>
            <h2>Create your first project</h2>
            <p>
              Group the documents you read together, a literature review or a month of receipts, then add PDFs or images
              into it.
            </p>
            <button className="pill primary" onClick={onNew}>
              <PlusIcon /> New project <kbd>N</kbd>
            </button>
          </div>
        ) : (
          <>
            <div className="homeBar">
              <label className="searchField">
                <SearchIcon />
                <input
                  ref={search}
                  type="search"
                  value={query}
                  onChange={e => setQuery(e.target.value)}
                  placeholder="Search projects"
                  aria-label="Search projects"
                  onKeyDown={e => {
                    if (e.key === 'Escape') {
                      setQuery('')
                      e.currentTarget.blur()
                    }
                  }}
                />
                {!query && <kbd aria-hidden="true">/</kbd>}
              </label>
              <span className="select sortSelect">
                <select value={sort} onChange={e => setSort(e.target.value as Sort)} aria-label="Sort projects">
                  {SORTS.map(([s, label]) => (
                    <option key={s} value={s}>
                      {label}
                    </option>
                  ))}
                </select>
              </span>
              <span className="barSpacer" />
              <button className="pill primary" onClick={onNew} disabled={state !== 'ok'}>
                <PlusIcon /> New project <kbd>N</kbd>
              </button>
            </div>

            {state === 'ok' && !shown.length ? (
              <div className="noMatch">
                <p>No projects match “{query.trim()}”.</p>
                <button
                  className="pill sm"
                  onClick={() => {
                    setQuery('')
                    search.current?.focus()
                  }}
                >
                  Clear search
                </button>
              </div>
            ) : (
              <ul className="projectGrid" aria-busy={state === 'loading'}>
                {state === 'loading'
                  ? [0, 1, 2].map(i => (
                      <li key={i} className="projectCard skeleton" aria-hidden="true">
                        <i />
                        <b />
                        <b />
                      </li>
                    ))
                  : shown.map(p => (
                      <li key={p.id} className="projectCard">
                        {link(
                          p,
                          'cardLink',
                          <>
                            {mark(p)}
                            <span className="projectName">{p.name}</span>
                            <span className="cardMeta">
                              {p.documents
                                ? `${count(p.documents, 'document')} · ${count(p.notes, 'note')}`
                                : 'No documents yet'}
                            </span>
                            <span className="cardWhen">
                              {p.active ? (
                                <>
                                  Active <Activity at={p.active} />
                                </>
                              ) : (
                                'No activity yet'
                              )}
                            </span>
                          </>,
                        )}
                        <div className="cardMenu">{menu(p)}</div>
                      </li>
                    ))}
              </ul>
            )}
          </>
        )}
      </div>
    </main>
  )
}
