import { finished, type Block, type Pdf } from '../lib/api'
import { status } from '../lib/format'
import type { Notice } from '../hooks/useNotice'
import { CloseIcon } from '../components/icons'
import { RefCard } from '../features/reader/RefCard'

type Props = {
  notice?: Notice
  onDismiss: () => void
  /** The open document: its segmentation progress or error shows here. */
  open?: Pdf
  onRetrySegment: (pdf: Pdf) => void
  /** The last selected block, shown as a reference card. */
  block?: Block
  onCloseBlock: () => void
  /** The zoom control, while a document is drawn. */
  zoom?: { scale: number; step: (dir: 1 | -1) => void }
  /** The page being read and the document's page count, shown beside zoom. */
  page?: { current: number; total: number }
}

/** Cards floating over the bottom of the paper: notices, segmentation progress, the selected block, and zoom. */
export function FloatingBar({ notice, onDismiss, open, onRetrySegment, block, onCloseBlock, zoom, page }: Props) {
  return (
    <div className="floating">
      {notice && (
        <div className={'toast notice ' + notice.kind} role={notice.kind === 'error' ? 'alert' : 'status'}>
          <span>{notice.text}</span>
          {notice.action && (
            <button
              className="toastAction"
              onClick={() => {
                notice.action!.run()
                onDismiss()
              }}
            >
              {notice.action.label}
            </button>
          )}
          <button className="toastClose" onClick={onDismiss} aria-label="Dismiss">
            <CloseIcon />
          </button>
        </div>
      )}
      {open && !finished(open) && <div className="toast">{status(open)} pages</div>}
      {open?.error && (
        <div className="toast notice error" role="alert" title={open.error}>
          <span>
            {open.done
              ? `Finding blocks stopped after page ${open.done} of ${open.pages}.`
              : "Couldn't find blocks in this document."}
          </span>
          <button className="toastAction" onClick={() => onRetrySegment(open)}>
            Retry
          </button>
        </div>
      )}
      {block && <RefCard key={block.id} block={block} onClose={onCloseBlock} />}
      {zoom && (
        <div className="zoom">
          {page && (
            <span className="pageCount" aria-label={`Page ${page.current} of ${page.total}`}>
              {page.current}
              <span className="pageTotal"> / {page.total}</span>
            </span>
          )}
          <button onClick={() => zoom.step(-1)} aria-label="Zoom out">
            −
          </button>
          <span>{Math.round(zoom.scale * 100)}%</span>
          <button onClick={() => zoom.step(1)} aria-label="Zoom in">
            +
          </button>
        </div>
      )}
    </div>
  )
}
