import { useState } from 'react'
import * as api from '../../lib/api'
import { ApiError, type Pdf } from '../../lib/api'
import { isDocumentFile, tooBig, UPLOAD_MB } from '../../lib/files'
import type { Upload } from './Library'

let uploadCount = 0 // keys for upload rows

/** Why an upload failed, for its row, and whether trying the same file again can help. */
function failure(e: unknown): { error: string; retryable: boolean } {
  if (api.unreachable(e)) return { error: "Upload failed: can't reach the server", retryable: true }
  const status = e instanceof ApiError ? e.status : 0
  if (status === 422) return { error: 'Not a readable PDF or image', retryable: false }
  // Over a limit (backend/app/limits.py): the server's message says which. 413 is about the file, 429 about right now.
  if (status === 413 || status === 429) return { error: (e as ApiError).message, retryable: status === 429 }
  return { error: 'Upload failed', retryable: true }
}

/**
 * Files on their way to the server, each shown in the sidebar until stored; a failed one stays with its error.
 * `onStored` gets each document once the server has it; `onRefused` runs when a limit kept one out.
 */
export function useUploads(
  onStored: (pdf: Pdf, projectId: string) => void,
  onRefused: () => void,
  info: (text: string) => void,
) {
  const [uploads, setUploads] = useState<Upload[]>([])

  /** Uploads `files` into the project; files that aren't documents are skipped, with a notice. */
  function upload(projectId: string | undefined, files: File[]) {
    const docs = files.filter(isDocumentFile)
    const skipped = files.length - docs.length
    if (skipped)
      info(
        `Skipped ${skipped} ${skipped === 1 ? 'file' : 'files'}: only PDFs and PNG, JPEG or WebP images can be added.`,
      )
    if (!projectId) return
    // A counter, not crypto.randomUUID: that exists only on https or localhost, and the app is also served over plain http.
    for (const file of docs) send({ key: `upload-${++uploadCount}`, projectId, file })
  }

  /** Uploads one file, showing it in the list as pending until the server has stored it. */
  async function send(u: Upload) {
    const pending = { key: u.key, projectId: u.projectId, file: u.file }
    setUploads(us => (us.some(x => x.key === u.key) ? us.map(x => (x.key === u.key ? pending : x)) : [...us, pending]))
    try {
      if (tooBig(u.file)) throw new ApiError(413, `This file is over ${UPLOAD_MB} MB, the most a document can be.`)
      const pdf = await api.uploadPdf(u.projectId, u.file)
      setUploads(us => us.filter(x => x.key !== u.key))
      onStored(pdf, u.projectId)
    } catch (e) {
      const failed = failure(e)
      setUploads(us => us.map(x => (x.key === u.key ? { ...x, ...failed } : x)))
      if (e instanceof ApiError && e.status === 429) onRefused()
    }
  }

  return {
    uploads,
    upload,
    retry: send,
    remove: (u: Upload) => setUploads(us => us.filter(x => x.key !== u.key)),
    /** Drops the uploads of a deleted project. */
    forgetProject: (projectId: string) => setUploads(us => us.filter(u => u.projectId !== projectId)),
  }
}
