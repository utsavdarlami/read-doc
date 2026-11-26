import { useEffect, useMemo, useState, type RefObject } from 'react'
import type { Block, Rect } from '../../lib/api'
import { blockSelection, regionSelection, textSelection, type Pending } from '../../lib/annotate'
import { useResetOnChange } from '../../hooks/useResetOnChange'

/** What the selection toolbar acts on. A text selection goes away when the browser's selection does. */
export type Selection = Pending & { fromText: boolean }

/**
 * What's selected in the open document: clicked blocks (Shift-click adds more, even across pages), dragged text, or
 * an Alt-dragged region; and what the selection toolbar would annotate. `key` names what's open.
 */
export function useSelection(readerRef: RefObject<HTMLElement | null>, byPage: Map<number, Block[]>, key: string) {
  const [picked, setPicked] = useState<Block[]>([]) // clicked blocks
  const [pending, setPending] = useState<Selection>()

  useResetOnChange(key, () => {
    setPicked([])
    setPending(undefined)
  })

  // A text selection's toolbar goes when the selection does.
  useEffect(() => {
    if (!pending?.fromText) return
    const onChange = () => {
      if (getSelection()?.isCollapsed) setPending(undefined)
    }
    document.addEventListener('selectionchange', onChange)
    return () => document.removeEventListener('selectionchange', onChange)
  }, [pending])

  function clear() {
    setPicked([])
    setPending(undefined)
    if (pending?.fromText) getSelection()?.removeAllRanges()
  }

  /** Takes the browser's text selection in the reader, if any. */
  function selectText() {
    const sel = getSelection()
    if (!sel || sel.isCollapsed || !sel.rangeCount || !readerRef.current) return
    const p = textSelection(sel.getRangeAt(0), readerRef.current, byPage)
    if (p) {
      setPicked([])
      setPending({ ...p, fromText: true })
    }
  }

  /** Selects these blocks, in place of anything selected. */
  function selectBlocks(blocks: Block[]) {
    setPicked(blocks)
    setPending(blocks.length ? { ...blockSelection(blocks), fromText: false } : undefined)
  }

  /** A click on a block: selects it, or with `add` (Shift) toggles it in the selection. */
  function pickBlock(b: Block, add: boolean) {
    selectBlocks(!add ? [b] : picked.some(x => x.id === b.id) ? picked.filter(x => x.id !== b.id) : [...picked, b])
  }

  function selectRegion(page: number, rect: Rect) {
    setPicked([])
    setPending({ ...regionSelection(page, rect, byPage.get(page) ?? []), fromText: false })
  }

  const pickedIds = useMemo(() => new Set(picked.map(b => b.id)), [picked])
  const pickedPages = useMemo(() => new Set(picked.map(b => b.page)), [picked])

  return { picked, pending, pickedIds, pickedPages, clear, selectText, selectBlocks, pickBlock, selectRegion }
}
