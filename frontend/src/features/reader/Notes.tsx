import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { COLORS, type Annotation, type Block, type Color } from '../../lib/api'
import { labelOf } from '../../lib/format'
import { annotationY } from '../../lib/annotate'
import { ChevronDownIcon, ChevronUpIcon, CloseIcon, NoteIcon, TrashIcon, UnderlineIcon } from '../../components/icons'

export type Mode = 'margin' | 'list' | 'outline'
type Filter = 'all' | 'notes' | Color
type Change = Partial<Pick<Annotation, 'kind' | 'color' | 'note'>>

type Props = {
  /** In reading order. */
  annotations: Annotation[]
  /** In reading order. */
  blocks: Map<string, Block>
  /** Still finding blocks, so more sections may come. */
  segmenting: boolean
  readerRef: React.RefObject<HTMLElement | null>
  mode: Mode
  onMode: (m: Mode) => void
  activeId?: string
  hotId?: string
  editId?: string
  onActivate: (a: Annotation, jump: boolean) => void
  onHover: (id: string | undefined) => void
  onEdit: (id: string | undefined) => void
  onChange: (a: Annotation, fields: Change) => void
  onDelete: (a: Annotation) => void
  onStep: (dir: 1 | -1) => void
  onClose: () => void
}

const GAP = 8
const MODES = [
  ['margin', 'Margin', 'Each note beside its passage'],
  ['list', 'List', 'All notes in reading order'],
  ['outline', 'Outline', 'Sections of the document'],
] as const

/**
 * The notes beside the document. Margin mode lines each card up with its passage and scrolls with the document;
 * List mode shows them all in reading order, with filters.
 */
export function NotesPanel(props: Props) {
  const { annotations, readerRef, mode, onMode, activeId, onStep, onClose } = props
  const [filter, setFilter] = useState<Filter>('all')
  const headRef = useRef<HTMLElement>(null)
  const bodyRef = useRef<HTMLDivElement>(null)
  const innerRef = useRef<HTMLDivElement>(null)
  const cards = useRef(new Map<string, HTMLElement>())
  const [tops, setTops] = useState(new Map<string, number>())
  const index = annotations.findIndex(a => a.id === activeId)

  // Margin mode: place each card level with its passage, pushing it down if it would overlap the one above.
  useLayoutEffect(() => {
    const reader = readerRef.current,
      body = bodyRef.current,
      inner = innerRef.current
    if (mode !== 'margin' || !reader || !body || !inner) return
    function layout() {
      // The body starts below the header, so shift cards up by its height to stay level with the document.
      const offset = headRef.current!.offsetHeight
      const next = new Map<string, number>()
      let bottom = 0
      for (const a of annotations) {
        const top = Math.max(annotationY(reader!, a) - offset, bottom)
        next.set(a.id, top)
        bottom = top + (cards.current.get(a.id)?.offsetHeight ?? 0) + GAP
      }
      inner!.style.height = `${Math.max(reader!.scrollHeight, bottom)}px`
      body!.scrollTop = reader!.scrollTop
      setTops(prev => ([...next].every(([id, t]) => prev.get(id) === t) && prev.size === next.size ? prev : next))
    }
    layout()
    const ro = new ResizeObserver(layout) // zoom, pages loading, cards growing while you type
    reader.querySelectorAll('.page').forEach(el => ro.observe(el))
    cards.current.forEach(el => ro.observe(el))
    return () => ro.disconnect()
  }, [annotations, mode, readerRef])

  // Margin mode scrolls with the document, both ways: wheel over either one, or tab into a card.
  useEffect(() => {
    const reader = readerRef.current,
      body = bodyRef.current
    if (mode !== 'margin' || !reader || !body) return
    const follow = (from: HTMLElement, to: HTMLElement) => () => {
      if (to.scrollTop !== from.scrollTop) to.scrollTop = from.scrollTop
    }
    const a = follow(reader, body),
      b = follow(body, reader)
    reader.addEventListener('scroll', a)
    body.addEventListener('scroll', b)
    return () => {
      reader.removeEventListener('scroll', a)
      body.removeEventListener('scroll', b)
    }
  }, [mode, readerRef])

  // List mode: keep the active card in view.
  useEffect(() => {
    if (mode === 'list' && activeId !== undefined) cards.current.get(activeId)?.scrollIntoView({ block: 'nearest' })
  }, [mode, activeId])

  const shown =
    mode === 'list'
      ? annotations.filter(a => filter === 'all' || (filter === 'notes' ? a.note : a.color === filter))
      : annotations
  const count = annotations.length

  return (
    <aside className={'notes ' + mode} aria-label="Notes">
      <header ref={headRef} className="notesHead">
        <div className="notesTitle">
          <div className="segmented" role="radiogroup" aria-label="Layout">
            {MODES.map(([m, label, title]) => (
              <button key={m} role="radio" aria-checked={mode === m} onClick={() => onMode(m)} title={title}>
                {label}
              </button>
            ))}
          </div>
          {mode !== 'outline' && (
            <>
              <span className="notesCount" aria-live="polite">
                {index >= 0 ? `${index + 1} of ${count}` : count ? `${count} ${count === 1 ? 'note' : 'notes'}` : ''}
              </span>
            </>
          )}
          <div className="notesNav">
            {mode !== 'outline' && (
              <>
                <button
                  className="iconBtn sm"
                  onClick={() => onStep(-1)}
                  disabled={!count}
                  aria-label="Previous note"
                  title="Previous note  ["
                >
                  <ChevronUpIcon />
                </button>
                <button
                  className="iconBtn sm"
                  onClick={() => onStep(1)}
                  disabled={!count}
                  aria-label="Next note"
                  title="Next note  ]"
                >
                  <ChevronDownIcon />
                </button>
              </>
            )}
            <button className="iconBtn sm" onClick={onClose} aria-label="Hide notes" title="Hide notes">
              <CloseIcon />
            </button>
          </div>
        </div>
        {mode === 'list' && count > 0 && (
          <div className="filters" role="radiogroup" aria-label="Filter">
            <button role="radio" aria-checked={filter === 'all'} onClick={() => setFilter('all')}>
              All
            </button>
            {COLORS.map(c => (
              <button
                key={c}
                role="radio"
                aria-checked={filter === c}
                onClick={() => setFilter(c)}
                aria-label={`Only ${c}`}
                title={`Only ${c}`}
              >
                <span className="noteDot" data-color={c} />
              </button>
            ))}
            <button role="radio" aria-checked={filter === 'notes'} onClick={() => setFilter('notes')}>
              With notes
            </button>
          </div>
        )}
      </header>

      <div ref={bodyRef} className="notesBody">
        {mode === 'outline' ? (
          <Outline blocks={props.blocks} segmenting={props.segmenting} readerRef={readerRef} />
        ) : !count ? (
          <div className="notesEmpty">
            <span className="emptyIcon">
              <NoteIcon />
            </span>
            <strong>No notes yet</strong>
            <p>
              Select text, or click a block, then pick a colour or <em>Note</em>.
            </p>
            <p>
              <kbd>Shift</kbd>-click adds more blocks. <kbd>Alt</kbd>-drag marks part of a figure.
            </p>
          </div>
        ) : !shown.length ? (
          <div className="notesEmpty">
            <p>Nothing matches this filter.</p>
            <button className="pill sm" onClick={() => setFilter('all')}>
              Show all notes
            </button>
          </div>
        ) : (
          <div ref={innerRef} className="notesInner">
            {shown.map(a => (
              <NoteCard
                key={a.id}
                {...props}
                a={a}
                style={mode === 'margin' ? { top: tops.get(a.id) ?? 0 } : undefined} // laid out before paint
                cardRef={el => {
                  if (el) cards.current.set(a.id, el)
                  else cards.current.delete(a.id)
                }}
              />
            ))}
          </div>
        )}
      </div>
    </aside>
  )
}

type CardProps = Props & { a: Annotation; style?: React.CSSProperties; cardRef: (el: HTMLElement | null) => void }

function NoteCard({
  a,
  blocks,
  mode,
  activeId,
  hotId,
  editId,
  onActivate,
  onHover,
  onEdit,
  onChange,
  onDelete,
  style,
  cardRef,
}: CardProps) {
  const active = a.id === activeId,
    editing = a.id === editId
  const pages = [...new Set(a.anchors.map(x => x.page))].sort((x, y) => x - y)
  const where = pages.length > 1 ? `Pages ${pages[0]}–${pages.at(-1)}` : `Page ${pages[0]}`
  const block = blocks.get(a.anchors[0].block_id ?? '')
  const whole = block && a.anchors[0].rects[0].every((v, i) => Math.abs(v - block.box[i]) < 0.001)
  const what = a.quote
    ? null
    : !block
      ? 'Region'
      : whole
        ? labelOf(block.label)
        : `Part of ${labelOf(block.label).toLowerCase()}`

  return (
    <article
      ref={cardRef}
      style={style}
      data-color={a.color}
      className={'noteCard' + (active ? ' active' : '') + (a.id === hotId ? ' hot' : '')}
      onMouseEnter={() => onHover(a.id)}
      onMouseLeave={() => onHover(undefined)}
      onClick={e => {
        if (!(e.target as HTMLElement).closest('button, textarea')) onActivate(a, mode === 'list')
      }}
    >
      <header className="noteHead">
        <span className="noteDot" data-color={a.color} />
        <span className="noteWhere">
          {where}
          {a.kind === 'underline' && ' · Underline'}
        </span>
      </header>
      {what ? <p className="noteQuote none">{what}</p> : <blockquote className="noteQuote">{a.quote}</blockquote>}
      {editing ? (
        <NoteEditor
          a={a}
          onDone={note => {
            onEdit(undefined)
            if (note !== a.note) onChange(a, { note })
          }}
        />
      ) : a.note ? (
        <p className="noteText" onClick={() => onEdit(a.id)}>
          {a.note}
        </p>
      ) : (
        active && (
          <button className="addNote" onClick={() => onEdit(a.id)}>
            Add a note…
          </button>
        )
      )}
      {active && (
        <footer className="noteTools">
          {COLORS.map(c => (
            <button
              key={c}
              className="swatch sm"
              data-color={c}
              aria-pressed={a.color === c}
              onClick={() => onChange(a, { color: c })}
              aria-label={`Colour ${c}`}
              title={`Colour ${c}`}
            />
          ))}
          <span className="barSep" aria-hidden="true" />
          <button
            className="iconBtn sm"
            aria-pressed={a.kind === 'underline'}
            aria-label="Underline"
            title="Underline"
            onClick={() => onChange(a, { kind: a.kind === 'underline' ? 'highlight' : 'underline' })}
          >
            <UnderlineIcon />
          </button>
          <button className="iconBtn sm danger" onClick={() => onDelete(a)} aria-label="Delete" title="Delete">
            <TrashIcon />
          </button>
        </footer>
      )}
    </article>
  )
}

/** Saves when it loses focus; ⌘/Ctrl+Enter or Esc finish too. */
function NoteEditor({ a, onDone }: { a: Annotation; onDone: (note: string) => void }) {
  const [draft, setDraft] = useState(a.note)
  const ref = useRef<HTMLTextAreaElement>(null)
  // Not autoFocus: that focuses before the margin has placed the new card (still at top 0), and the browser
  // scrolls the margin, and the document with it, up to there. The card is already beside its passage, in view.
  useEffect(() => {
    ref.current?.focus({ preventScroll: true })
  }, [])
  return (
    <textarea
      ref={ref}
      className="noteEditor"
      value={draft}
      rows={3}
      maxLength={20000}
      placeholder="Write a note…"
      aria-label="Note"
      onChange={e => setDraft(e.target.value)}
      onBlur={() => onDone(draft.trim())}
      onKeyDown={e => {
        if (e.key === 'Escape' || (e.key === 'Enter' && (e.metaKey || e.ctrlKey))) {
          e.preventDefault()
          e.currentTarget.blur()
        }
      }}
    />
  )
}

/** Where a block starts, in the reader's scroll coordinates. */
const blockY = (reader: HTMLElement, b: Block) => annotationY(reader, { page: b.page, top: b.box[1] })

/**
 * The title and section headings docling found, as it found them (unfiltered, so a stray author name can show up).
 * The section you are reading is marked as you scroll; click one to go there.
 */
function Outline({
  blocks,
  segmenting,
  readerRef,
}: {
  blocks: Map<string, Block>
  segmenting: boolean
  readerRef: Props['readerRef']
}) {
  const heads = useMemo(
    () =>
      [...blocks.values()]
        .filter(b => b.label === 'title' || b.label === 'section_header')
        .sort((a, b) => a.page - b.page),
    [blocks],
  )
  const [current, setCurrent] = useState<string>()
  const items = useRef(new Map<string, HTMLElement>())

  // The current section is the heading closest above a line a quarter of the way down the view. Closest by
  // position, not the last in the list, as docling sometimes puts a heading out of reading order.
  useEffect(() => {
    const reader = readerRef.current
    if (!reader) return
    let frame = 0
    const update = () => {
      frame = 0
      const y = reader.scrollTop + reader.clientHeight / 4
      let best: Block | undefined,
        bestY = -Infinity
      for (const b of heads) {
        const by = blockY(reader, b)
        if (by <= y && by >= bestY) {
          best = b
          bestY = by
        }
      }
      setCurrent(best?.id)
    }
    const onScroll = () => {
      frame ||= requestAnimationFrame(update)
    }
    update()
    reader.addEventListener('scroll', onScroll)
    return () => {
      reader.removeEventListener('scroll', onScroll)
      cancelAnimationFrame(frame)
    }
  }, [heads, readerRef])

  useEffect(() => {
    if (current) items.current.get(current)?.scrollIntoView({ block: 'nearest' })
  }, [current])

  function go(b: Block) {
    const reader = readerRef.current
    if (!reader) return
    const smooth = !matchMedia('(prefers-reduced-motion: reduce)').matches
    reader.scrollTo({ top: blockY(reader, b) - 16, behavior: smooth ? 'smooth' : 'auto' })
  }

  if (!heads.length)
    return (
      <div className="notesEmpty">
        {segmenting ? (
          <p>Finding sections…</p>
        ) : (
          <>
            <strong>No sections found</strong>
            <p>This document has no headings that could be found.</p>
          </>
        )}
      </div>
    )
  return (
    <nav className="outline" aria-label="Sections">
      {heads.map(b => (
        <button
          key={b.id}
          ref={el => {
            if (el) items.current.set(b.id, el)
            else items.current.delete(b.id)
          }}
          className={'outlineItem' + (b.label === 'title' ? ' title' : '')}
          aria-current={b.id === current ? 'location' : undefined}
          onClick={() => go(b)}
        >
          <span className="outlineText">{b.text || labelOf(b.label)}</span>
          <span className="outlinePage">{b.page}</span>
        </button>
      ))}
      {segmenting && <p className="outlineMore">Finding more sections…</p>}
    </nav>
  )
}
