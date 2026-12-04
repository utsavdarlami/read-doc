import { useEffect, type RefObject } from 'react'
import type { PDFDocumentProxy } from 'pdfjs-dist/legacy/build/pdf.mjs'
import { finished, type Block, type Pdf, type Rect } from '../../lib/api'
import { annotationY } from '../../lib/annotate'
import { routeUrl } from '../../lib/route'
import { useLatest } from '../../hooks/useLatest'

type Args = {
  /** Blocks to open: the one named in the URL, or a passage's. Cleared once handled. */
  seek: string[] | undefined
  setSeek: (ids: undefined) => void
  /** The line to scroll to when its block is opened: in a long table it can be far below the block's top. */
  line?: { blockId: string; page: number; box: Rect }
  projectId: string | undefined
  /** The document the URL names, and the same document once its list has loaded. */
  documentId: string | undefined
  open: Pdf | undefined
  doc: PDFDocumentProxy | undefined
  blockById: Map<string, Block>
  pagesLoaded: number
  readerRef: RefObject<HTMLElement | null>
  /** The selected blocks; the last one goes into the URL. */
  picked: Block[]
  select: (blocks: Block[]) => void
  onMissing: () => void
}

/**
 * Links to blocks, both ways: blocks named by the URL or by a passage are scrolled to and selected once their page is
 * in, and the selected block goes into the URL (replacing the history entry), so the address links to it.
 */
export function useBlockLinks({
  seek,
  setSeek,
  line,
  projectId,
  documentId,
  open,
  doc,
  blockById,
  pagesLoaded,
  readerRef,
  picked,
  select,
  onMissing,
}: Args) {
  const callbacks = useLatest({ setSeek, select, onMissing })
  useEffect(() => {
    const reader = readerRef.current
    if (!seek || !doc || !open || !reader) return
    const b = blockById.get(seek[0])
    if (!b) {
      // A finished document sends all its blocks in the first reply, so by now a missing block is really missing.
      if (finished(open) && pagesLoaded) {
        callbacks.current.setSeek(undefined)
        callbacks.current.onMissing()
      }
      return
    }
    callbacks.current.setSeek(undefined)
    const at = line?.blockId === b.id ? line : b
    reader.scrollTo({ top: annotationY(reader, { page: at.page, top: at.box[1] }) - reader.clientHeight / 3 })
    callbacks.current.select(seek.flatMap(id => blockById.get(id) ?? []))
  }, [seek, line, doc, open, blockById, pagesLoaded, readerRef, callbacks])

  useEffect(() => {
    if (seek || documentId === undefined) return
    const url = routeUrl({ projectId, documentId, blockId: picked.at(-1)?.id })
    if (url !== location.pathname + location.hash) history.replaceState(null, '', url)
  }, [seek, picked, projectId, documentId])
}
