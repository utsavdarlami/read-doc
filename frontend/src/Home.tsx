import type { Project } from './api'
import { PlusIcon } from './icons'
import { Menu } from './Menu'
import { plainClick, routeUrl } from './route'

type Props = {
  projects: Project[]
  /** 'loading' until the first list arrives; 'offline' when it couldn't be fetched. */
  state: 'loading' | 'ok' | 'offline'
  onOpen: (id: number) => void
  onNew: () => void
  onRetry: () => void
  onRename: (p: Project) => void
  onDelete: (p: Project) => void
}

const count = (n: number, one: string, many = one + 's') => `${n} ${n === 1 ? one : many}`

/** The app's front page at "/": every project as a card, with what's in it. */
export function Home({ projects, state, onOpen, onNew, onRetry, onRename, onDelete }: Props) {
  if (state === 'offline') return (
    <main className="home">
      <div className="empty">
        <h1>Can't reach the server</h1>
        <p>Document Reader stores your projects on its backend. Start the backend, then try again.</p>
        <button className="pill primary" onClick={onRetry}>Try again</button>
      </div>
    </main>
  )
  if (state === 'ok' && !projects.length) return (
    <main className="home">
      <div className="empty">
        <h1>Create your first project</h1>
        <p>A project is a collection of documents you work on together. Upload PDFs into it, then highlight and take notes.</p>
        <button className="pill primary" onClick={onNew}><PlusIcon /> New project</button>
      </div>
    </main>
  )

  const documents = projects.reduce((n, p) => n + p.documents, 0)
  return (
    <main className="home">
      <div className="homeInner">
        <header className="homeHead">
          <div>
            <h1>Projects</h1>
            <p aria-live="polite">{state === 'ok' ? `${count(projects.length, 'project')} · ${count(documents, 'document')}` : 'Loading…'}</p>
          </div>
          <button className="pill primary" onClick={onNew} disabled={state !== 'ok'}><PlusIcon /> New project</button>
        </header>

        <ul className="projectGrid" aria-busy={state === 'loading'}>
          {state === 'loading'
            ? [0, 1, 2].map(i => <li key={i} className="projectCard skeleton" aria-hidden="true"><i /><b /><b /></li>)
            : projects.map(p => (
              <li key={p.id} className="projectCard">
                <a className="cardLink" href={routeUrl({ projectId: p.id })}
                  onClick={e => { if (plainClick(e)) { e.preventDefault(); onOpen(p.id) } }}>
                  <span className="cardMark" aria-hidden="true">{p.name.trim().charAt(0).toUpperCase()}</span>
                  <span className="cardName">{p.name}</span>
                  <span className="cardMeta">{p.documents ? `${count(p.documents, 'document')} · ${count(p.notes, 'note')}` : 'No documents yet'}</span>
                </a>
                <div className="cardMenu">
                  <Menu label={`Actions for project ${p.name}`} items={[
                    { label: 'Rename project', onSelect: () => onRename(p) },
                    { label: 'Delete project', danger: true, onSelect: () => onDelete(p) },
                  ]} />
                </div>
              </li>
            ))}
        </ul>
      </div>
    </main>
  )
}
