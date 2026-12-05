import * as api from '../lib/api'
import type { Project } from '../lib/api'
import { documentName } from '../lib/format'
import type { AskState } from '../features/ask/useAsk'
import type { useDocuments } from '../features/library/useDocuments'
import type { useUploads } from '../features/library/useUploads'
import type { Go } from '../hooks/useRoute'
import type { DialogActions } from './AppDialogs'

/**
 * What the app's dialogs do once confirmed: create, rename and delete projects, documents and chats, then bring the
 * lists and the address bar in step. Each throws on failure, so the dialog can show it.
 */
export function useDialogActions({
  setProjects,
  docs,
  uploads,
  ask,
  rewatch,
  go,
  projectId,
  openId,
  refreshPages,
  info,
}: {
  setProjects: (update: (ps: Project[]) => Project[]) => void
  docs: Pick<ReturnType<typeof useDocuments>, 'replace' | 'remove'>
  uploads: Pick<ReturnType<typeof useUploads>, 'forgetProject'>
  ask: Pick<AskState, 'rename' | 'remove'>
  /** Follows the open document's pages again, as a re-parse sends new ones. */
  rewatch: () => void
  go: Go
  projectId: string | undefined
  openId: string | undefined
  refreshPages: () => void
  info: (text: string) => void
}): DialogActions {
  return {
    async createProject(name) {
      const p = await api.createProject(name)
      setProjects(ps => [...ps, p])
      go({ projectId: p.id })
    },
    async renameProject(project, name) {
      const p = await api.renameProject(project.id, name)
      setProjects(ps => ps.map(x => (x.id === p.id ? { ...x, ...p } : x))) // the reply has no counts; keep them
    },
    async deleteProject(project) {
      await api.deleteProject(project.id)
      setProjects(ps => ps.filter(p => p.id !== project.id))
      uploads.forgetProject(project.id)
      if (project.id === projectId) go({}, true)
      info(`Deleted ${project.name}.`)
    },
    async renamePdf(pdf, name) {
      docs.replace(await api.renamePdf(pdf.id, name))
    },
    async reparsePdf(pdf) {
      docs.replace(await api.reparsePdf(pdf.id).finally(refreshPages))
      if (pdf.id === openId) rewatch() // follow the new pages as they arrive
      info(`Re-parsing ${documentName(pdf.name)}.`)
    },
    async deletePdf(pdf) {
      await api.deletePdf(pdf.id)
      docs.remove(pdf.id)
      if (openId === pdf.id) go({ projectId }, true)
      info(`Deleted ${documentName(pdf.name)}.`)
    },
    renameChat: (chat, title) => ask.rename(chat.id, title),
    deleteChat: chat => ask.remove(chat.id),
  }
}
