import type { Pdf, Project, Session } from '../lib/api'
import { documentName, plural } from '../lib/format'
import { serverSays } from '../hooks/useAction'
import { ConfirmDialog, NameDialog } from '../components/Dialogs'

/** The dialog on screen, if any. */
export type Dialog =
  | { kind: 'newProject' }
  | { kind: 'renameProject' | 'deleteProject'; project: Project }
  | { kind: 'renamePdf' | 'reparsePdf' | 'deletePdf'; pdf: Pdf }
  | { kind: 'renameChat' | 'deleteChat'; chat: Session }

/** What the dialogs do. Each throws on failure; the dialog then shows the error and stays open. */
export type DialogActions = {
  createProject: (name: string) => Promise<void>
  renameProject: (project: Project, name: string) => Promise<void>
  deleteProject: (project: Project) => Promise<void>
  renamePdf: (pdf: Pdf, name: string) => Promise<void>
  reparsePdf: (pdf: Pdf) => Promise<void>
  deletePdf: (pdf: Pdf) => Promise<void>
  renameChat: (chat: Session, title: string) => Promise<void>
  deleteChat: (chat: Session) => Promise<void>
}

const backendHint = 'Check that the backend is running, then try again.'

/**
 * The app's dialogs: naming, renaming and deleting projects, documents and chats. `documentsInOpenProject` is the
 * current count for the open project (its project row may be older). `pagesLeft`: this month, for someone with a limit.
 */
export function AppDialogs({
  dialog,
  actions,
  onClose,
  openProjectId,
  documentsInOpenProject,
  pagesLeft,
}: {
  dialog?: Dialog
  actions: DialogActions
  onClose: () => void
  openProjectId?: string
  documentsInOpenProject: number
  pagesLeft?: number
}) {
  switch (dialog?.kind) {
    case 'newProject':
      return (
        <NameDialog
          title="New project"
          description="A project groups the documents you work on together."
          submitLabel="Create project"
          busyLabel="Creating…"
          failure={`Couldn't create the project. ${backendHint}`}
          onSubmit={actions.createProject}
          onClose={onClose}
        />
      )
    case 'renameProject': {
      const { project } = dialog
      return (
        <NameDialog
          title="Rename project"
          description="The new name shows in the project picker."
          initial={project.name}
          submitLabel="Rename"
          busyLabel="Renaming…"
          failure={`Couldn't rename the project. ${backendHint}`}
          onSubmit={name => actions.renameProject(project, name)}
          onClose={onClose}
        />
      )
    }
    case 'deleteProject': {
      const { project } = dialog
      const n = project.id === openProjectId ? documentsInOpenProject : project.documents
      return (
        <ConfirmDialog
          title={`Delete “${project.name}”?`}
          confirmLabel="Delete project"
          busyLabel="Deleting…"
          failure={`Couldn't delete the project. ${backendHint}`}
          onConfirm={() => actions.deleteProject(project)}
          onClose={onClose}
        >
          {n ? (
            <p>
              This deletes the project and its {n} {n === 1 ? 'document' : 'documents'}, including their blocks. This
              can't be undone.
            </p>
          ) : (
            <p>This deletes the project. This can't be undone.</p>
          )}
        </ConfirmDialog>
      )
    }
    case 'renamePdf': {
      const { pdf } = dialog
      return (
        <NameDialog
          title="Rename document"
          description="Only the name shown here changes; the file stays as it is."
          initial={documentName(pdf.name)}
          submitLabel="Rename"
          busyLabel="Renaming…"
          failure={`Couldn't rename the document. ${backendHint}`}
          onSubmit={name => actions.renamePdf(pdf, name)}
          onClose={onClose}
        />
      )
    }
    case 'reparsePdf': {
      const { pdf } = dialog
      return (
        <ConfirmDialog
          title={`Re-parse “${documentName(pdf.name)}”?`}
          confirmLabel="Re-parse"
          busyLabel="Starting…"
          failure={serverSays(`Couldn't start re-parsing the document. ${backendHint}`)}
          onConfirm={() => actions.reparsePdf(pdf)}
          onClose={onClose}
          danger={false}
        >
          <p>
            This finds the document's blocks again with the current parser, which keeps table cells and reads garbled
            text with OCR. Pages stay readable while it runs, and search updates when it finishes. Notes and extracted
            values stay; one on a block that changes may point at the wrong text. Run extractions again afterwards.
          </p>
          {pagesLeft !== undefined && (
            <p>
              It uses {plural(pdf.pages, 'page')} of the {pagesLeft.toLocaleString()} you have left this month.
            </p>
          )}
        </ConfirmDialog>
      )
    }
    case 'deletePdf': {
      const { pdf } = dialog
      return (
        <ConfirmDialog
          title={`Delete “${documentName(pdf.name)}”?`}
          confirmLabel="Delete document"
          busyLabel="Deleting…"
          failure={`Couldn't delete the document. ${backendHint}`}
          onConfirm={() => actions.deletePdf(pdf)}
          onClose={onClose}
        >
          <p>This removes the document and its blocks from the project. This can't be undone.</p>
        </ConfirmDialog>
      )
    }
    case 'renameChat': {
      const { chat } = dialog
      return (
        <NameDialog
          title="Rename chat"
          description="The name shows in the list of chats."
          initial={chat.title}
          submitLabel="Rename"
          busyLabel="Renaming…"
          failure={`Couldn't rename the chat. ${backendHint}`}
          onSubmit={title => actions.renameChat(chat, title)}
          onClose={onClose}
        />
      )
    }
    case 'deleteChat': {
      const { chat } = dialog
      const one = chat.asks === 1
      return (
        <ConfirmDialog
          title={`Delete “${chat.title}”?`}
          confirmLabel="Delete chat"
          busyLabel="Deleting…"
          failure={`Couldn't delete the chat. ${backendHint}`}
          onConfirm={() => actions.deleteChat(chat)}
          onClose={onClose}
        >
          <p>
            This deletes the chat and its {one ? 'question' : `${chat.asks} questions`}, with the passages found for{' '}
            {one ? 'it' : 'them'}. Your documents and notes stay. This can't be undone.
          </p>
        </ConfirmDialog>
      )
    }
    default:
      return null
  }
}
