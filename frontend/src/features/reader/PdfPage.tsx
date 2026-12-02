import { memo, useEffect, useRef, useState } from 'react'
import { TextLayer, type PDFDocumentProxy, type RenderTask } from 'pdfjs-dist/legacy/build/pdf.mjs'
import 'pdfjs-dist/web/pdf_viewer.css' // the text layer's styles
import type { Annotation, Block, Place, Rect } from '../../lib/api'
import { annotationAt, blockAt } from '../../lib/annotate'

type Props = {
  pdf: PDFDocumentProxy
  pageNo: number
  scale: number
  placeholder: { w: number; h: number } // unscaled size used until this page loads
  blocks: Block[]
  showBlocks: boolean
  /** Ids of the selected blocks. */
  selected: Set<string>
  /** A click on a block (or on nothing, to clear); `add` when Shift is held, to select several. */
  onPickBlock: (b: Block | undefined, add: boolean) => void
  /** Annotations with an anchor on this page. */
  marks: Annotation[]
  activeId?: string
  hotId?: string
  flashId?: string
  /** Where the value shown from the Extract panel is on this page; `targetKey` changes to flare it again. */
  targets: Place[]
  /** The blocks that value came from, outlined so it's clear which block it is. */
  targetBlocks: Place[]
  targetKey?: number
  onMark: (a: Annotation) => void
  onHover: (id: string | undefined) => void
  /** An Alt-drag rectangle on this page, in page fractions. */
  onRegion: (page: number, rect: Rect) => void
  /** The selection toolbar, when it belongs on this page. */
  children?: React.ReactNode
}

/**
 * One page: canvas, text layer, highlights and block outlines. Only pages near the view are drawn; far-away
 * ones are released and keep just their size. Memoised: give it stable callbacks, and per-page values, so a
 * hover or a click re-renders only the pages it touches.
 */
export const PdfPage = memo(function PdfPage({
  pdf,
  pageNo,
  scale,
  placeholder,
  blocks,
  showBlocks,
  selected,
  onPickBlock,
  marks,
  activeId,
  hotId,
  flashId,
  targets,
  targetBlocks,
  targetKey,
  onMark,
  onHover,
  onRegion,
  children,
}: Props) {
  const wrapRef = useRef<HTMLDivElement>(null)
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const textRef = useRef<HTMLDivElement>(null)
  const [size, setSize] = useState(placeholder)
  const [near, setNear] = useState(false)
  const [drag, setDrag] = useState<Rect>()
  const dragged = useRef(false) // swallow the click that ends a drag
  const hovered = useRef<string>(undefined)
  const drawn = useRef(false)

  // Draw once within 1.5 screens of the view; release once more than 4 screens away. The gap between the two
  // keeps a page near the edge from being drawn and dropped over and over while you scroll.
  useEffect(() => {
    const el = wrapRef.current!
    const root = el.closest('.reader') // the scrolling element; margins are measured from it, not the window
    const draw = new IntersectionObserver(
      ([e]) => {
        if (e.isIntersecting) setNear(true)
      },
      { root, rootMargin: '150% 0px' },
    )
    const keep = new IntersectionObserver(
      ([e]) => {
        if (!e.isIntersecting) setNear(false)
      },
      { root, rootMargin: '400% 0px' },
    )
    draw.observe(el)
    keep.observe(el)
    return () => {
      draw.disconnect()
      keep.disconnect()
    }
  }, [])

  // Release a page that has moved far away: its pixels, its text spans and pdf.js's parsed page data.
  useEffect(() => {
    if (near || !drawn.current) return
    drawn.current = false
    const canvas = canvasRef.current!
    canvas.width = canvas.height = 0
    textRef.current!.replaceChildren()
    pdf
      .getPage(pageNo)
      .then(page => page.cleanup())
      .catch(() => {})
  }, [near, pdf, pageNo])

  useEffect(() => {
    if (!near) return
    let cancelled = false
    let task: RenderTask | undefined
    let text: TextLayer | undefined
    pdf.getPage(pageNo).then(page => {
      if (cancelled) return
      const vp = page.getViewport({ scale })
      const dpr = window.devicePixelRatio || 1
      const canvas = canvasRef.current!
      drawn.current = true
      canvas.width = Math.floor(vp.width * dpr)
      canvas.height = Math.floor(vp.height * dpr)
      setSize({ w: vp.width / scale, h: vp.height / scale })
      task = page.render({ canvas, viewport: vp, transform: dpr === 1 ? undefined : [dpr, 0, 0, dpr, 0, 0] })
      task.promise.catch(() => {}) // rejects on cancel
      textRef.current!.replaceChildren()
      text = new TextLayer({ textContentSource: page.streamTextContent(), container: textRef.current!, viewport: vp })
      text.render().catch(() => {})
    })
    return () => {
      cancelled = true
      task?.cancel()
      text?.cancel()
    }
  }, [pdf, pageNo, scale, near])

  const at = (e: { clientX: number; clientY: number }) => {
    const r = wrapRef.current!.getBoundingClientRect()
    return [
      Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)),
      Math.min(1, Math.max(0, (e.clientY - r.top) / r.height)),
    ]
  }

  // Highlights and outlines ignore the pointer so drags select text; a plain click (no selection) is hit-tested:
  // a highlight first, then the block under it.
  function click(e: React.MouseEvent) {
    if (dragged.current) {
      dragged.current = false
      return
    }
    if (!getSelection()?.isCollapsed || (e.target as HTMLElement).closest('.selectionBar')) return
    const [x, y] = at(e)
    const mark = annotationAt(marks, pageNo, x, y)
    if (mark) return onMark(mark)
    onPickBlock(showBlocks ? blockAt(blocks, x, y) : undefined, e.shiftKey)
  }

  function mouseDown(e: React.MouseEvent) {
    if (e.button !== 0 || (e.target as HTMLElement).closest('.selectionBar')) return
    if (e.shiftKey && showBlocks) {
      e.preventDefault()
      getSelection()?.removeAllRanges()
    } // Shift-click adds a block, not text
    if (!e.altKey) return
    // Alt-drag: draw a rectangle, for part of a figure.
    e.preventDefault()
    getSelection()?.removeAllRanges()
    const [x0, y0] = at(e)
    let rect: Rect = [x0, y0, x0, y0]
    const move = (m: MouseEvent) => {
      const [x, y] = at(m)
      rect = [Math.min(x0, x), Math.min(y0, y), Math.max(x0, x), Math.max(y0, y)]
      setDrag(rect)
    }
    const up = () => {
      removeEventListener('mousemove', move)
      removeEventListener('mouseup', up)
      setDrag(undefined)
      dragged.current = true
      if (rect[2] - rect[0] > 0.01 && rect[3] - rect[1] > 0.01) onRegion(pageNo, rect)
    }
    addEventListener('mousemove', move)
    addEventListener('mouseup', up)
  }

  function mouseMove(e: React.MouseEvent) {
    const [x, y] = at(e)
    const id = annotationAt(marks, pageNo, x, y)?.id
    if (id !== hovered.current) {
      hovered.current = id
      onHover(id)
    }
  }

  const pos = ([x0, y0, x1, y1]: Rect) => ({
    left: `${x0 * 100}%`,
    top: `${y0 * 100}%`,
    width: `${(x1 - x0) * 100}%`,
    height: `${(y1 - y0) * 100}%`,
  })

  return (
    <div
      ref={wrapRef}
      onClick={click}
      onMouseDown={mouseDown}
      onMouseMove={mouseMove}
      onMouseLeave={() => {
        if (hovered.current !== undefined) {
          hovered.current = undefined
          onHover(undefined)
        }
      }}
      className={'page' + (hotId !== undefined && marks.some(m => m.id === hotId) ? ' overMark' : '')}
      data-page={pageNo}
      style={
        {
          width: size.w * scale,
          height: size.h * scale,
          '--scale-factor': scale,
          '--total-scale-factor': scale,
        } as React.CSSProperties
      }
    >
      {/* 0×0 until drawn: an undrawn canvas would otherwise hold a 300×150 bitmap. */}
      <canvas ref={canvasRef} width={0} height={0} style={{ width: '100%', height: '100%' }} />
      {near && (
        <div className="markLayer">
          {marks.flatMap(m =>
            m.anchors
              .filter(a => a.page === pageNo)
              .flatMap(a => a.rects)
              .map((r, i) => (
                <div
                  key={`${m.id}:${i}`}
                  style={pos(r)}
                  data-color={m.color}
                  className={
                    'mark ' +
                    m.kind +
                    (m.id === activeId ? ' active' : '') +
                    (m.id === hotId ? ' hot' : '') +
                    (m.id === flashId ? ' flash' : '')
                  }
                />
              )),
          )}
        </div>
      )}
      <div ref={textRef} className="textLayer" />
      {near && showBlocks && (
        <div className="blockLayer">
          {blocks.map(b => (
            <div
              key={b.id}
              className={'block' + (selected.has(b.id) ? ' selected' : '')}
              data-label={b.label}
              style={pos(b.box)}
            />
          ))}
        </div>
      )}
      {(targets.length > 0 || targetBlocks.length > 0) && (
        <div className="targetLayer" key={targetKey}>
          {targetBlocks.map((t, i) => (
            <div key={`b${i}`} className="valueBlock" style={pos(t.box)} />
          ))}
          {targets.map((t, i) => (
            <div key={i} className="valueTarget" style={pos(t.box)} />
          ))}
        </div>
      )}
      {drag && <div className="regionDrag" style={pos(drag)} />}
      {children}
    </div>
  )
})
