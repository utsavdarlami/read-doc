import { finished, documentName, status, type Pdf, type Project } from './api'
import { CloseIcon, PlusIcon, RetryIcon } from './icons'
import { Menu } from './Menu'
import { plainClick, routeUrl } from './route'

/** A file being sent to the server. `error` is set when the upload failed; `retryable` says whether trying again can help. */
export type Upload = { key: string; projectId: number; file: File; error?: string; retryable?: boolean }

type Props = {
  projects: Project[]
  projectId?: number
  pdfs: Pdf[]
  /** Whether `pdfs` has loaded; an empty list only means "no documents" once it has. */
  pdfsState: 'loading' | 'ok' | 'failed'
  uploads: Upload[]
  openId?: number
  onPickProject: (id: number) => void
  onNewProject: () => void
  onOpen: (id: number) => void
  onUpload: () => void
  onRetryUpload: (u: Upload) => void
  onRemoveUpload: (u: Upload) => void
  onRetrySegment: (p: Pdf) => void
  onRenameProject: (p: Project) => void
  onDeleteProject: (p: Project) => void
  onRenamePdf: (p: Pdf) => void
  onDeletePdf: (p: Pdf) => void
}

// Named .library, not .sidebar: pdf.js's pdf_viewer.css already styles .sidebar.
export function Library({
  projects, projectId, pdfs, pdfsState, uploads, openId,
  onPickProject, onNewProject, onOpen, onUpload, onRetryUpload, onRemoveUpload, onRetrySegment,
  onRenameProject, onDeleteProject, onRenamePdf, onDeletePdf,
}: Props) {
  const mine = uploads.filter(u => u.projectId === projectId)
  const project = projects.find(p => p.id === projectId)

  return (
    <aside className="library">
      <div className="projectPicker">
        <div className="select">
          <select value={projectId ?? ''} onChange={e => onPickProject(Number(e.target.value))} aria-label="Project" disabled={!projects.length}>
            {!projects.length && <option value="">No projects</option>}
            {projects.length > 0 && projectId === undefined && <option value="" disabled>Choose a project</option>}
            {projects.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
        </div>
        {project && (
          <Menu label={`Actions for project ${project.name}`} triggerClass="iconBtn" items={[
            { label: 'Rename project', onSelect: () => onRenameProject(project) },
            { label: 'Delete project', danger: true, onSelect: () => onDeleteProject(project) },
          ]} />
        )}
        <button className="iconBtn" onClick={onNewProject} aria-label="New project" title="New project"><PlusIcon /></button>
      </div>

      {projectId && <div className="listHead"><span>Documents</span>{pdfsState === 'ok' && <span>{pdfs.length}</span>}</div>}

      <ul className="pdfList">
        {projectId && pdfsState === 'ok' && !pdfs.length && !mine.length && <li className="none">No documents yet.</li>}
        {projectId && pdfsState === 'failed' && <li className="none error">Couldn't load documents.</li>}

        {pdfs.map(p => {
          const on = p.id === openId
          return (
            <li key={p.id} className={'row' + (on ? ' on' : '')}>
              <a className="rowMain" href={routeUrl({ projectId: p.project_id, documentId: p.id })} aria-current={on || undefined} title={p.name}
                onClick={e => { if (plainClick(e)) { e.preventDefault(); onOpen(p.id) } }}>
                <span className="name">{documentName(p.name)}</span>
                <span className={'status' + (p.error ? ' error' : '')}>{status(p)}</span>
                {!finished(p) && (
                  <span className="meter" role="progressbar" aria-label="Pages segmented" aria-valuemin={0} aria-valuemax={p.pages} aria-valuenow={p.done}>
                    <i style={{ width: `${Math.max(4, (p.done / p.pages) * 100)}%` }} />
                  </span>
                )}
              </a>
              <div className="rowActions">
                {p.error && (
                  <button className="iconBtn sm" onClick={() => onRetrySegment(p)} aria-label={`Retry finding blocks in ${documentName(p.name)}`} title="Retry"><RetryIcon /></button>
                )}
                <span className="rowMenu">
                  <Menu label={`Actions for ${documentName(p.name)}`} items={[
                    { label: 'Rename', onSelect: () => onRenamePdf(p) },
                    { label: 'Delete', danger: true, onSelect: () => onDeletePdf(p) },
                  ]} />
                </span>
              </div>
            </li>
          )
        })}

        {mine.map(u => (
          <li key={u.key} className="row pending">
            <div className="rowMain">
              <span className="name">{documentName(u.file.name)}</span>
              {u.error ? <span className="status error">{u.error}</span> : <>
                <span className="status">Uploading…</span>
                <span className="meter indeterminate" role="progressbar" aria-label={`Uploading ${u.file.name}`}><i /></span>
              </>}
            </div>
            {u.error && (
              <div className="rowActions">
                {u.retryable && (
                  <button className="iconBtn sm" onClick={() => onRetryUpload(u)} aria-label={`Retry uploading ${u.file.name}`} title="Retry"><RetryIcon /></button>
                )}
                <button className="iconBtn sm" onClick={() => onRemoveUpload(u)} aria-label={`Remove ${u.file.name}`} title="Remove"><CloseIcon /></button>
              </div>
            )}
          </li>
        ))}
      </ul>

      {projectId && (
        <button className="dropTarget" onClick={onUpload}>
          <strong>Upload PDFs</strong>
          <span>or drop them anywhere</span>
        </button>
      )}
    </aside>
  )
}
