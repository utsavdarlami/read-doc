import { useState } from 'react'
import * as api from '../../lib/api'
import { ApiError, type Pdf } from '../../lib/api'
import { isDocumentFile } from '../../lib/files'
import type { Upload } from './Library'

let uploadCount = 0 // keys for upload rows

/**
 * Files on their way to the server, each shown in the sidebar until stored; a failed one stays with its error.
 * `onStored` gets each document once the server has it.
 */
export function useUploads(onStored: (pdf: Pdf, projectId: string) => void, info: (text: string) => void) {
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
      const pdf = await api.uploadPdf(u.projectId, u.file)
      setUploads(us => us.filter(x => x.key !== u.key))
      onStored(pdf, u.projectId)
    } catch (e) {
      const unreadable = e instanceof ApiError && e.status === 422
      const error = unreadable
        ? 'Not a readable PDF or image'
        : api.unreachable(e)
          ? "Upload failed: can't reach the server"
          : 'Upload failed'
      setUploads(us => us.map(x => (x.key === u.key ? { ...x, error, retryable: !unreadable } : x)))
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
