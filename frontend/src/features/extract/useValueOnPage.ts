import { useState, type RefObject } from 'react'
import type { Block, FieldValue, Place } from '../../lib/api'
import type { Notices } from '../../hooks/useNotice'
import { useResetOnChange } from '../../hooks/useResetOnChange'
import { PANEL_COVERS_PAPER } from '../../shell/usePanels'
import type { useSelection } from '../reader/useSelection'
import { kindOf, title } from './fields'
import type { ExtractState } from './useExtract'

/** The extracted value shown on the page; `n` counts showings, so showing one again flares it again. */
export type ShownValue = { path: string; places: Place[]; blocks: Place[]; n: number }

/**
 * Extracted values and the page, both ways: showing a value where it is on the paper, and setting a value from the
 * selected text ("Use as" in the selection bar). The shown value is dropped when `resetKey` (document and schema)
 * changes.
 */
export function useValueOnPage({
  resetKey,
  extract,
  blockById,
  selection,
  readerRef,
  notices: { info, fail },
  extractShown,
  closeExtract,
}: {
  resetKey: string
  extract: ExtractState
  blockById: Map<string, Block>
  selection: Pick<ReturnType<typeof useSelection>, 'pending' | 'clear'>
  readerRef: RefObject<HTMLElement | null>
  notices: Pick<Notices, 'info' | 'fail'>
  extractShown: boolean
  closeExtract: () => void
}) {
  const [shown, setShown] = useState<ShownValue>()
  useResetOnChange(resetKey, () => setShown(undefined))

  /**
   * Shows an extracted value on the page: its own highlight over exactly where it is (its cell, or its part of its
   * block), and an outline round the blocks it came from, scrolled into view. A value served without places falls
   * back to its blocks. On narrow screens the panel covers the paper, so it closes.
   */
  function openValue(path: string, value: FieldValue) {
    const blocks: Place[] = [...new Set(value.source.map(s => s.block))].flatMap(id => {
      const b = blockById.get(id)
      return b ? [{ page: b.page, box: b.box }] : []
    })
    const places = value.places?.length ? value.places : blocks
    if (!places.length) return info("This value's block isn't in the document any more. Run the extraction again.")
    selection.clear()
    setShown(v => ({ path, places, blocks, n: (v?.n ?? 0) + 1 }))
    const reader = readerRef.current
    const page = reader?.querySelector<HTMLElement>(`.page[data-page="${places[0].page}"]`)
    if (reader && page) {
      const [x0, y0] = places[0].box
      reader.scrollTo({
        top: page.offsetTop + y0 * page.offsetHeight - reader.clientHeight / 3,
        left: page.offsetLeft + x0 * page.offsetWidth - reader.clientWidth / 3, // when zoomed wider than the view
        behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth',
      })
    }
    if (matchMedia(PANEL_COVERS_PAPER).matches) closeExtract()
  }

  /** "Use as" in the selection bar: the selected text becomes the field's value, cited to its blocks. */
  async function setFromSelection(path: string) {
    const { pending } = selection
    if (!pending) return
    selection.clear()
    const blocks = [...new Set(pending.anchors.map(a => a.block_id).filter((b): b is string => !!b))]
    const places = pending.anchors.flatMap(a => a.rects.map(box => ({ page: a.page, box }))) // pdf.js's rectangles
    try {
      await extract.edit(path, {
        text: pending.quote,
        source: blocks.map(block => ({ block, cell: null })),
        places: places.slice(0, 100),
      })
      info(`${title(path)} set from the selection.`)
    } catch (e) {
      fail(`Couldn't set ${title(path)}.`, e)
    }
  }

  /** The fields "Use as" offers: plain ones, while Extract is shown with a schema that has been run. */
  const asFields =
    extractShown && extract.schema && extract.extraction
      ? Object.entries(extract.schema.json.properties)
          .filter(([, p]) => ['text', 'number', 'date'].includes(kindOf(p)))
          .map(([key]) => ({ path: key, label: title(key) }))
      : []

  return { shown, openValue, setFromSelection, asFields, clear: () => setShown(undefined) }
}
