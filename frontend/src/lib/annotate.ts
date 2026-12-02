// Turning what the reader selected (text, blocks or a dragged region) into annotation anchors, and finding them again.
import type { Anchor, Annotation, Block, Rect } from './api'

/** Something selected but not yet annotated. The toolbar sits at (x, y) on `page`, as page fractions. */
export type Pending = { anchors: Anchor[]; quote: string; page: number; x: number; y: number; below: boolean }

const area = ([x0, y0, x1, y1]: Rect) => (x1 - x0) * (y1 - y0)
const contains = ([x0, y0, x1, y1]: Rect, x: number, y: number, pad = 0) =>
  x >= x0 - pad && x <= x1 + pad && y >= y0 - pad && y <= y1 + pad
const clamp = (v: number) => Math.min(1, Math.max(0, v))
const round = (v: number) => Math.round(clamp(v) * 10000) / 10000

/** The smallest block containing point (x, y), in page fractions, so a caption inside a figure still wins. */
export function blockAt(blocks: Block[], x: number, y: number) {
  return blocks.filter(b => contains(b.box, x, y)).sort((a, b) => area(a.box) - area(b.box))[0]
}

/** The annotation drawn under point (x, y) on `page`; the topmost (latest) wins. */
export function annotationAt(annotations: Annotation[], page: number, x: number, y: number) {
  return annotations.findLast(a =>
    a.anchors.some(an => an.page === page && an.rects.some(r => contains(r, x, y, 0.002))),
  )
}

/** Joins the pieces of each line (pdf.js puts every run of text in its own span) into one rect per line. */
function mergeLines(rects: DOMRect[]) {
  const lines: { left: number; top: number; right: number; bottom: number }[] = []
  for (const r of [...rects].sort((a, b) => a.top - b.top || a.left - b.left)) {
    const h = r.bottom - r.top
    const line = lines.find(
      l =>
        Math.abs((l.top + l.bottom) / 2 - (r.top + r.bottom) / 2) < h / 2 &&
        r.left <= l.right + h &&
        r.right >= l.left - h,
    )
    if (line) {
      line.left = Math.min(line.left, r.left)
      line.right = Math.max(line.right, r.right)
      line.top = Math.min(line.top, r.top)
      line.bottom = Math.max(line.bottom, r.bottom)
    } else lines.push({ left: r.left, top: r.top, right: r.right, bottom: r.bottom })
  }
  return lines
}

/** Groups rects into one anchor per page and block, in reading order. */
function toAnchors(rects: { page: number; rect: Rect }[], byPage: Map<number, Block[]>): Anchor[] {
  const anchors = new Map<string, Anchor>()
  for (const { page, rect } of rects) {
    const block = blockAt(byPage.get(page) ?? [], (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2)
    const key = `${page}:${block?.id ?? ''}`
    if (!anchors.has(key)) anchors.set(key, { page, block_id: block?.id ?? null, rects: [] })
    anchors.get(key)!.rects.push(rect)
  }
  return [...anchors.values()]
}

/** Where the toolbar goes: centred above the first line, or below it when that line is at the very top of the page. */
function toolbarSpot(anchors: Anchor[]) {
  const page = Math.min(...anchors.map(a => a.page))
  const rects = anchors.filter(a => a.page === page).flatMap(a => a.rects)
  const top = Math.min(...rects.map(r => r[1]))
  const first = rects.filter(r => r[1] - top < 0.01)
  const x = (Math.min(...first.map(r => r[0])) + Math.max(...first.map(r => r[2]))) / 2
  const below = top < 0.06
  return { page, x, y: below ? Math.max(...first.map(r => r[3])) : top, below }
}

/** The text selected in the reader as a pending annotation, or undefined if it isn't on any page. */
export function textSelection(range: Range, reader: HTMLElement, byPage: Map<number, Block[]>): Pending | undefined {
  const all = [...range.getClientRects()].filter(r => r.width > 1 && r.height > 1)
  // Elements wholly inside the range (a text layer, a whole page) add their own big boxes; keep line-sized ones.
  const heights = all.map(r => r.height).sort((a, b) => a - b)
  const lineH = heights[Math.floor(heights.length / 2)]
  const pages = [...reader.querySelectorAll<HTMLElement>('.page')].map(el => ({ el, box: el.getBoundingClientRect() }))
  const rects: { page: number; rect: Rect }[] = []
  for (const r of mergeLines(all.filter(r => r.height < lineH * 2.5))) {
    const cx = (r.left + r.right) / 2,
      cy = (r.top + r.bottom) / 2
    const hit = pages.find(({ box }) => cx >= box.left && cx <= box.right && cy >= box.top && cy <= box.bottom)
    if (!hit) continue
    const { box } = hit
    rects.push({
      page: Number(hit.el.dataset.page),
      rect: [
        round((r.left - box.left) / box.width),
        round((r.top - box.top) / box.height),
        round((r.right - box.left) / box.width),
        round((r.bottom - box.top) / box.height),
      ],
    })
  }
  if (!rects.length) return
  const anchors = toAnchors(rects, byPage)
  return { anchors, quote: quoteOf(range), ...toolbarSpot(anchors) }
}

/** The selected text with a space at each line and page break (pdf.js marks them with <br> and one layer per page). */
function quoteOf(range: Range) {
  const walk = document.createTreeWalker(range.cloneContents(), NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT)
  let text = ''
  while (walk.nextNode()) {
    const n = walk.currentNode
    if (n.nodeType === Node.TEXT_NODE) text += n.textContent
    else if (n.nodeName === 'BR' || (n as Element).classList.contains('textLayer')) text += ' '
  }
  return text.replace(/\s+/g, ' ').trim().slice(0, 2000)
}

/** Whole blocks (figures, tables, paragraphs) as a pending annotation. */
export function blockSelection(blocks: Block[]): Pending {
  const anchors = blocks.map(b => ({ page: b.page, block_id: b.id, rects: [b.box] }))
  // A paragraph split across columns comes as two blocks with the same text; quote it once.
  const quote = [...new Set(blocks.map(b => b.text).filter(Boolean))].join('\n').slice(0, 2000)
  return { anchors, quote, ...toolbarSpot(anchors) }
}

/** A dragged rectangle (part of a figure, say) as a pending annotation. */
export function regionSelection(page: number, rect: Rect, blocks: Block[]): Pending {
  const block = blockAt(blocks, (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2)
  const anchors = [{ page, block_id: block?.id ?? null, rects: [rect.map(round) as Rect] }]
  return { anchors, quote: '', ...toolbarSpot(anchors) }
}

/** Where an annotation (or anything with a page and a top fraction) starts, in the reader's scroll coordinates. */
export function annotationY(reader: HTMLElement, a: { page: number; top: number }) {
  const page = reader.querySelector<HTMLElement>(`.page[data-page="${a.page}"]`)
  return page ? page.offsetTop + a.top * page.offsetHeight : 0
}

// Ties keep their order: Array.sort is stable, and the server lists annotations oldest first.
export const byReadingOrder = (a: Annotation, b: Annotation) => a.page - b.page || a.top - b.top
