import { call, json } from './client'

/**
 * `documents` and `notes` count what's in the project (notes = all highlights and underlines). `created` and `active`
 * (the latest creation, upload or annotation) are UTC "YYYY-MM-DD HH:MM:SS", or null for projects older than the field.
 */
export type Project = {
  id: number
  name: string
  documents: number
  notes: number
  created: string | null
  active: string | null
}

export const listProjects = () => call<Project[]>('/projects')
export const createProject = (name: string) => call<Project>('/projects', json('POST', { name }))
export const renameProject = (id: number, name: string) => call<Project>(`/projects/${id}`, json('PATCH', { name }))
/** Deletes the project with all its documents and chats. */
export const deleteProject = (id: number) => call<void>(`/projects/${id}`, { method: 'DELETE' })
