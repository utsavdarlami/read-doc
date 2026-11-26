import type { Project } from '../lib/api'

/** Shown while files are dragged over the window: where they will go, or why they can't. */
export function DropOverlay({ project, hasProjects }: { project?: Project; hasProjects: boolean }) {
  return (
    <div className="dropOverlay" aria-hidden="true">
      <div className="dropCard">
        {project ? (
          <>
            <strong>Drop to upload</strong>
            <span>PDFs and images go into {project.name}</span>
          </>
        ) : (
          <>
            <strong>{hasProjects ? 'Open a project first' : 'Create a project first'}</strong>
            <span>Documents are uploaded into a project.</span>
          </>
        )}
      </div>
    </div>
  )
}
