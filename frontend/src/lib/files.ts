// Which files can be added, and reading them from a drag and drop.

/** What can be uploaded: PDFs, and images (receipts, scans), which the backend stores as one-page PDFs and OCRs. */
export const DOCUMENT_TYPES = 'application/pdf,image/png,image/jpeg,image/webp,.pdf,.png,.jpg,.jpeg,.webp'
const MIME_TYPES = ['application/pdf', 'image/png', 'image/jpeg', 'image/webp']

export const isDocumentFile = (f: File) => MIME_TYPES.includes(f.type) || /\.(pdf|png|jpe?g|webp)$/i.test(f.name)

/** The largest file the server takes (backend/app/limits.py), checked here too so nobody waits for an upload it refuses. */
export const UPLOAD_MB = 50
export const tooBig = (f: File) => f.size > UPLOAD_MB * 1024 * 1024

/** Whether a drag carries files. Some browser and file-manager pairs list them only under `items`, not as 'Files'. */
export const draggingFiles = (dt: DataTransfer) =>
  dt.types.includes('Files') ||
  dt.types.includes('application/x-moz-file') ||
  [...dt.items].some(i => i.kind === 'file')

/** The files in a drop: `files`, or `items` where a browser leaves `files` empty. */
export function droppedFiles(dt: DataTransfer): File[] {
  if (dt.files.length) return [...dt.files]
  return [...dt.items].flatMap(i => {
    const f = i.kind === 'file' ? i.getAsFile() : null
    return f ? [f] : []
  })
}
