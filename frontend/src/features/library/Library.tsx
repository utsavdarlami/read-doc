import { finished, type MonthPages, type Pdf, type Project } from '../../lib/api'
import { documentName, status } from '../../lib/format'
import { BrandMark, CloseIcon, HomeIcon, PlusIcon, RetryIcon } from '../../components/icons'
import { Menu } from '../../components/Menu'
import { plainClick, routeUrl } from '../../lib/route'
import { PagesLeft } from './PagesLeft'

/** A file being sent to the server. `error` is set when the upload failed; `retryable` says whether trying again can help. */
export type Upload = { key: string; projectId: string; file: File; error?: string; retryable?: boolean }

type Props = {
  projects: Project[]
  /** The open project, if any; it expands to list its documents. */
  projectId?: string
  pdfs: Pdf[]
  /** Whether `pdfs` has loaded; an empty list only means "no documents" once it has. */
  pdfsState: 'loading' | 'ok' | 'failed'
  onRetryDocuments: () => void
  uploads: Upload[]
  /** This month's pages, once known. */
  pages?: MonthPages
  /** When a guest's library is deleted; null for everyone else. */
  guestUntil: string | null
  openId?: string
  isHome: boolean
  onHome: () => void
  onPickProject: (id: string) => void
  onNewProject: () => void
  onOpen: (id: string) => void
  onUpload: () => void
  onRetryUpload: (u: Upload) => void
  onRemoveUpload: (u: Upload) => void
  onRetrySegment: (p: Pdf) => void
  onRenameProject: (p: Project) => void
  onDeleteProject: (p: Project) => void
  onRenamePdf: (p: Pdf) => void
  onReparsePdf: (p: Pdf) => void
  onDeletePdf: (p: Pdf) => void
}

/** A link the app follows itself on a plain click; other clicks (new tab, new window) are the browser's. */
function NavLink({
  href,
  onGo,
  className,
  current,
  title,
  children,
}: {
  href: string
  onGo: () => void
  className: string
  current?: boolean
  title?: string
  children: React.ReactNode
}) {
  return (
    <a
      className={className}
      href={href}
      aria-current={current ? 'page' : undefined}
      title={title}
      onClick={e => {
        if (plainClick(e)) {
          e.preventDefault()
          onGo()
        }
      }}
    >
      {children}
    </a>
  )
}

/**
 * The app's sidebar, on every page: the brand, Home, then each project. The open project expands to list its
 * documents and uploads. Named .library, not .sidebar: pdf.js's pdf_viewer.css already styles .sidebar.
 */
export function Library({
  projects,
  projectId,
  pdfs,
  pdfsState,
  onRetryDocuments,
  uploads,
  pages,
  guestUntil,
  openId,
  isHome,
  onHome,
  onPickProject,
  onNewProject,
  onOpen,
  onUpload,
  onRetryUpload,
  onRemoveUpload,
  onRetrySegment,
  onRenameProject,
  onDeleteProject,
  onRenamePdf,
  onReparsePdf,
  onDeletePdf,
}: Props) {
  const mine = uploads.filter(u => u.projectId === projectId)

  function documents() {
    return (
      <ul className="pdfList" aria-label="Documents">
        {pdfsState === 'loading' &&
          !pdfs.length &&
          [0, 1, 2].map(i => (
            <li key={i} className="row skeleton" aria-hidden="true">
              <span className="rowMain">
                <b />
              </span>
            </li>
          ))}
        {pdfsState === 'ok' && !pdfs.length && !mine.length && <li className="none">No documents yet.</li>}
        {pdfsState === 'failed' && (
          <li className="none error">
            Couldn't load documents.{' '}
            <button className="linkBtn" onClick={onRetryDocuments}>
              Try again
            </button>
          </li>
        )}

        {pdfs.map(p => {
          const on = p.id === openId
          // Finished documents show just their name; the status line is for progress and problems.
          const quiet = finished(p) && !p.error
          return (
            <li key={p.id} className={'row' + (on ? ' on' : '')}>
              <NavLink
                className="rowMain"
                href={routeUrl({ projectId: p.project_id, documentId: p.id })}
                current={on}
                title={`${p.name} · ${status(p)}`}
                onGo={() => onOpen(p.id)}
              >
                <span className="name">{documentName(p.name)}</span>
                {!quiet && <span className={'status' + (p.error ? ' error' : '')}>{status(p)}</span>}
                {!finished(p) && (
                  <span
                    className="meter"
                    role="progressbar"
                    aria-label="Pages segmented"
                    aria-valuemin={0}
                    aria-valuemax={p.pages}
                    aria-valuenow={p.done}
                  >
                    <i style={{ width: `${Math.max(4, (p.done / p.pages) * 100)}%` }} />
                  </span>
                )}
              </NavLink>
              <div className="rowActions">
                {p.error && (
                  <button
                    className="iconBtn sm"
                    onClick={() => onRetrySegment(p)}
                    aria-label={`Retry finding blocks in ${documentName(p.name)}`}
                    title="Retry"
                  >
                    <RetryIcon />
                  </button>
                )}
                <span className="rowMenu">
                  <Menu
                    label={`Actions for ${documentName(p.name)}`}
                    items={[
                      { label: 'Rename', onSelect: () => onRenamePdf(p) },
                      ...(finished(p) ? [{ label: 'Re-parse', onSelect: () => onReparsePdf(p) }] : []),
                      { label: 'Delete', danger: true, onSelect: () => onDeletePdf(p) },
                    ]}
                  />
                </span>
              </div>
            </li>
          )
        })}

        {mine.map(u => (
          <li key={u.key} className="row pending">
            <div className="rowMain">
              <span className="name">{documentName(u.file.name)}</span>
              {u.error ? (
                <span className="status error">{u.error}</span>
              ) : (
                <>
                  <span className="status">Uploading…</span>
                  <span className="meter indeterminate" role="progressbar" aria-label={`Uploading ${u.file.name}`}>
                    <i />
                  </span>
                </>
              )}
            </div>
            {u.error && (
              <div className="rowActions">
                {u.retryable && (
                  <button
                    className="iconBtn sm"
                    onClick={() => onRetryUpload(u)}
                    aria-label={`Retry uploading ${u.file.name}`}
                    title="Retry"
                  >
                    <RetryIcon />
                  </button>
                )}
                <button
                  className="iconBtn sm"
                  onClick={() => onRemoveUpload(u)}
                  aria-label={`Remove ${u.file.name}`}
                  title="Remove"
                >
                  <CloseIcon />
                </button>
              </div>
            )}
          </li>
        ))}

        <li>
          <button
            className="addDocs"
            onClick={onUpload}
            title="PDFs or PNG, JPEG and WebP images. Or drop them anywhere on the page"
          >
            <PlusIcon />
            <span>Add documents</span>
          </button>
        </li>
      </ul>
    )
  }

  return (
    <aside className="library" aria-label="Sidebar">
      <div className="sideHead">
        <NavLink className="brand" href="/" onGo={onHome} title="Home">
          <BrandMark />
          <span>Document Reader</span>
        </NavLink>
        <button className="iconBtn ghost" onClick={onNewProject} aria-label="New project" title="New project">
          <PlusIcon />
        </button>
      </div>

      <nav className="sideNav" aria-label="Main">
        <NavLink className="navItem" href="/" onGo={onHome} current={isHome}>
          <HomeIcon />
          <span>Home</span>
        </NavLink>
      </nav>

      <div className="sideScroll">
        <div className="sideLabel">Projects</div>
        {!projects.length && <p className="sideNone">No projects yet.</p>}
        <ul className="projectNav">
          {projects.map(p => {
            const on = p.id === projectId
            return (
              <li key={p.id} className={on ? 'open' : undefined}>
                <div className="navRow">
                  <NavLink
                    className="navItem"
                    href={routeUrl({ projectId: p.id })}
                    current={on && openId === undefined}
                    onGo={() => onPickProject(p.id)}
                    title={p.name}
                  >
                    <span className="projectMark xs" aria-hidden="true">
                      {p.name.trim().charAt(0).toUpperCase()}
                    </span>
                    <span className="navName">{p.name}</span>
                    <span className="navCount">{on && pdfsState === 'ok' ? pdfs.length : p.documents}</span>
                  </NavLink>
                  <span className="navMenu">
                    <Menu
                      label={`Actions for project ${p.name}`}
                      items={[
                        { label: 'Rename project', onSelect: () => onRenameProject(p) },
                        { label: 'Delete project', danger: true, onSelect: () => onDeleteProject(p) },
                      ]}
                    />
                  </span>
                </div>
                {on && documents()}
              </li>
            )
          })}
        </ul>
      </div>
      <PagesLeft pages={pages} guestUntil={guestUntil} />
    </aside>
  )
}
