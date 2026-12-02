import { useEffect, useMemo, useState, type RefObject } from 'react'
import * as api from '../../lib/api'
import type { Annotation, AnnotationChange, Color, NewAnnotation } from '../../lib/api'
import { annotationY, byReadingOrder } from '../../lib/annotate'
import { useLatest } from '../../hooks/useLatest'
import { useResetOnChange } from '../../hooks/useResetOnChange'
import { tryAgain, type Notices } from '../../hooks/useNotice'

const FLASH_MS = 1200 // how long a highlight flashes after a jump to it

/**
 * The open document's highlights and underlines, in reading order: loading them, saving changes at once (with Retry
 * when that fails), deleting with Undo, and stepping through them. Also which one is active, hovered, being edited
 * or flashing, and the colour used last. `key` names what's open; a new one starts empty.
 */
export function useAnnotations(
  pdfId: string | undefined,
  key: string,
  readerRef: RefObject<HTMLElement | null>,
  notices: Notices,
) {
  const { fail, info } = notices
  const [annotations, setAnnotations] = useState<Annotation[]>([])
  const [attempt, setAttempt] = useState(0)
  const [activeId, setActiveId] = useState<string>()
  const [hotId, setHotId] = useState<string>() // hovered, on the page or in the panel
  const [editId, setEditId] = useState<string>()
  const [flashId, setFlashId] = useState<string>()
  const [lastColor, setLastColor] = useState<Color>('yellow')
  const openId = useLatest(pdfId) // the document shown now, read when a save finishes
  const notify = useLatest(fail)

  useResetOnChange(key, () => {
    setAnnotations([])
    setActiveId(undefined)
    setEditId(undefined)
  })

  useEffect(() => {
    if (!pdfId) return
    let cancelled = false
    api
      .listAnnotations(pdfId)
      .then(as => {
        if (!cancelled) setAnnotations(as)
      })
      .catch(e => {
        if (!cancelled) notify.current("Couldn't load this document's notes.", e, tryAgain(setAttempt))
      })
    return () => {
      cancelled = true
    }
  }, [pdfId, attempt, notify])

  useEffect(() => {
    if (flashId === undefined) return
    const t = setTimeout(() => setFlashId(undefined), FLASH_MS)
    return () => clearTimeout(t)
  }, [flashId])

  /** Adds `a` in reading order, if its document is still the open one. */
  const add = (a: Annotation) => {
    if (a.pdf_id === openId.current) setAnnotations(as => [...as, a].sort(byReadingOrder))
  }

  /** Saves a new annotation on the open document. Returns it, or undefined if saving failed (a notice says so). */
  async function create(fields: NewAnnotation) {
    if (!pdfId) return
    try {
      const a = await api.createAnnotation(pdfId, fields)
      add(a)
      setLastColor(fields.color)
      return a
    } catch (e) {
      fail("Couldn't save the highlight.", e)
    }
  }

  /** Applies the change at once and saves it; if saving fails, the change stays on screen with a Retry. */
  async function change(a: Annotation, fields: AnnotationChange) {
    setAnnotations(as => as.map(x => (x.id === a.id ? { ...x, ...fields } : x)))
    if (fields.color) setLastColor(fields.color)
    try {
      await api.updateAnnotation(a.id, fields)
    } catch (e) {
      fail(fields.note !== undefined ? "Couldn't save your note." : "Couldn't save your change.", e, {
        label: 'Retry',
        run: () => change(a, fields),
      })
    }
  }

  /** Deletes at once, with Undo; puts it back if the server refuses. */
  async function remove(a: Annotation) {
    setAnnotations(as => as.filter(x => x.id !== a.id))
    if (activeId === a.id) setActiveId(undefined)
    try {
      await api.deleteAnnotation(a.id)
      info(a.note ? 'Deleted the note.' : `Deleted the ${a.kind}.`, { label: 'Undo', run: () => restore(a) })
    } catch (e) {
      add(a)
      fail("Couldn't delete it.", e)
    }
  }

  async function restore({ pdf_id, kind, color, note, quote, anchors }: Annotation) {
    try {
      add(await api.createAnnotation(pdf_id, { kind, color, note, quote, anchors }))
    } catch (e) {
      fail("Couldn't bring it back.", e)
    }
  }

  /** Scrolls the document so the annotation sits a third of the way down, and makes it the active one. */
  function jump(a: Annotation) {
    const reader = readerRef.current
    if (!reader) return
    const smooth = !matchMedia('(prefers-reduced-motion: reduce)').matches
    reader.scrollTo({ top: annotationY(reader, a) - reader.clientHeight / 3, behavior: smooth ? 'smooth' : 'auto' })
    setActiveId(a.id)
    setFlashId(a.id)
  }

  /** Jumps to the next or previous annotation: from the active one, or else from where you are reading. */
  function step(dir: 1 | -1) {
    const reader = readerRef.current
    if (!annotations.length || !reader) return
    const n = annotations.length
    let i = annotations.findIndex(a => a.id === activeId)
    if (i >= 0) i = (i + dir + n) % n
    else {
      const y = reader.scrollTop // the top of the view: the first one below it, or the last one above it
      i =
        dir > 0
          ? annotations.findIndex(a => annotationY(reader, a) >= y)
          : annotations.findLastIndex(a => annotationY(reader, a) < y)
      if (i < 0) i = dir > 0 ? 0 : n - 1
    }
    jump(annotations[i])
  }

  const byPage = useMemo(() => {
    const m = new Map<number, Annotation[]>()
    for (const a of annotations)
      for (const page of new Set(a.anchors.map(x => x.page))) m.set(page, [...(m.get(page) ?? []), a])
    return m
  }, [annotations])

  return {
    annotations,
    byPage,
    lastColor,
    activeId,
    setActiveId,
    hotId,
    setHotId,
    editId,
    setEditId,
    flashId,
    create,
    change,
    remove,
    jump,
    step,
  }
}

export type Annotations = ReturnType<typeof useAnnotations>
