import { useMemo } from 'react'
import type { PDFDocumentProxy } from 'pdfjs-dist/legacy/build/pdf.mjs'
import type { Annotation, Block, Color, Place, Rect } from '../../lib/api'
import type { ReaderMessage } from './readerMessage'
import { UploadIcon } from '../../components/icons'
import { PdfPage } from './PdfPage'
import { SelectionBar, type UseAs } from './SelectionBar'
import type { Selection } from './useSelection'

type MessageActions = { onRetry: () => void; onHome: () => void; onProject: () => void; onUpload: () => void }

/** The reading area: a message, or the open document's pages. Text selected in it is picked up on mouse up. */
export function Reader({
  readerRef,
  onMouseUp,
  message,
  actions,
  children,
}: {
  readerRef: React.RefObject<HTMLElement | null>
  onMouseUp: () => void
  message?: ReaderMessage
  actions: MessageActions
  children?: React.ReactNode
}) {
  return (
    <main className="reader" ref={readerRef} onMouseUp={onMouseUp}>
      {message && <Message message={message} {...actions} />}
      {children}
    </main>
  )
}

function Message({ message, onRetry, onHome, onProject, onUpload }: { message: ReaderMessage } & MessageActions) {
  switch (message.kind) {
    case 'opening':
      return <div className="pageSkeleton" role="status" aria-label={`Opening ${message.name ?? 'document'}…`} />
    case 'offline':
      return (
        <div className="empty">
          <h1>Can't reach the server</h1>
          <p>Document Reader stores your projects on its backend. Start the backend, then try again.</p>
          <button className="pill primary" onClick={onRetry}>
            Try again
          </button>
        </div>
      )
    case 'noProject':
      return (
        <div className="empty">
          <h1>Project not found</h1>
          <p>There's no project with id {message.projectId}. It may have been deleted, or the link is wrong.</p>
          <button className="pill primary" onClick={onHome}>
            Go to your projects
          </button>
        </div>
      )
    case 'noDocument':
      return (
        <div className="empty">
          <h1>Document not found</h1>
          <p>
            {message.project?.name} has no document with id {message.documentId}. It may have been deleted, or moved to
            another project.
          </p>
          <button className="pill primary" onClick={onProject}>
            Back to {message.project?.name}
          </button>
        </div>
      )
    case 'pick':
      return (
        <div className="empty">
          <span className="emptyIcon">
            <UploadIcon />
          </span>
          <h1>Open a document</h1>
          <p>
            Pick one in the sidebar, or drop PDFs or images anywhere. Each document is segmented once, on upload, and
            its blocks are stored; text in images is read with OCR.
          </p>
          <button className="pill primary" onClick={onUpload}>
            Add documents
          </button>
        </div>
      )
  }
}

// Shared empty values, so memoised pages without blocks, highlights or a selection see the same props each render.
const NO_BLOCKS: Block[] = []
const NO_MARKS: Annotation[] = []
const NO_IDS = new Set<string>()
const NO_PLACES: Place[] = []

/** Callbacks that never change identity, so memoised pages don't re-render for them. */
export type PageHandlers = {
  onPickBlock: (b: Block | undefined, add: boolean) => void
  onMark: (a: Annotation) => void
  onRegion: (page: number, rect: Rect) => void
  onHover: (id: number | undefined) => void
}

type PagesProps = {
  doc: PDFDocumentProxy
  pageNos: number[]
  scale: number
  /** The first page's unscaled size, for pages not drawn yet. */
  base: { w: number; h: number }
  blocksByPage: Map<number, Block[]>
  showBlocks: boolean
  selection: { ids: Set<string>; pages: Set<number>; pending?: Selection }
  marks: { byPage: Map<number, Annotation[]>; activeId?: number; hotId?: number; flashId?: number }
  /** The extracted value shown from the Extract panel and the blocks it came from; `n` counts showings, so showing
   * it again flares again. */
  target?: { places: Place[]; blocks: Place[]; n: number }
  handlers: PageHandlers
  toolbar: {
    lastColor: Color
    annotate: (kind: Annotation['kind'], color: Color, withNote?: boolean) => void
    useAs?: UseAs
  }
}

/** Every page of the document, with the selection toolbar on the page where the selection starts. */
export function Pages({
  doc,
  pageNos,
  scale,
  base,
  blocksByPage,
  showBlocks,
  selection,
  marks,
  target,
  handlers,
  toolbar,
}: PagesProps) {
  const { pending } = selection
  const targets = useMemo(() => Map.groupBy(target?.places ?? [], p => p.page), [target])
  const targetBlocks = useMemo(() => Map.groupBy(target?.blocks ?? [], p => p.page), [target])
  return pageNos.map(n => {
    const onPage = marks.byPage.get(n) ?? NO_MARKS
    // Only the pages showing the active, hovered or flashing highlight get its id, so only they re-render.
    const here = (id?: number) => (id !== undefined && onPage.some(m => m.id === id) ? id : undefined)
    return (
      <PdfPage
        key={n}
        pdf={doc}
        pageNo={n}
        scale={scale}
        placeholder={base}
        blocks={blocksByPage.get(n) ?? NO_BLOCKS}
        showBlocks={showBlocks}
        selected={selection.pages.has(n) ? selection.ids : NO_IDS}
        marks={onPage}
        activeId={here(marks.activeId)}
        hotId={here(marks.hotId)}
        flashId={here(marks.flashId)}
        targets={targets.get(n) ?? NO_PLACES}
        targetBlocks={targetBlocks.get(n) ?? NO_PLACES}
        targetKey={targets.has(n) || targetBlocks.has(n) ? target?.n : undefined}
        {...handlers}
      >
        {pending?.page === n && (
          <SelectionBar
            pending={pending}
            onHighlight={c => toolbar.annotate('highlight', c)}
            onUnderline={() => toolbar.annotate('underline', toolbar.lastColor)}
            onNote={() => toolbar.annotate('highlight', toolbar.lastColor, true)}
            useAs={toolbar.useAs}
          />
        )}
      </PdfPage>
    )
  })
}
