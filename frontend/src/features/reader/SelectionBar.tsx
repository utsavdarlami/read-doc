import { useLayoutEffect, useRef } from 'react'
import { COLORS, type Color } from '../../lib/api'
import type { Pending } from '../../lib/annotate'
import { NoteIcon, UnderlineIcon } from '../../components/icons'

/** The longest selection offered as a value: a word, a number, a name or an address, not a paragraph or a table. */
const USE_AS_MAX = 300

/** Fields the selection can fill, when the Extract panel is open: "Use as" sets the field to the selected text. */
export type UseAs = { fields: { path: string; label: string }[]; onPick: (path: string) => void }

type Props = {
  pending: Pending
  onHighlight: (color: Color) => void
  onUnderline: () => void
  onNote: () => void
  useAs?: UseAs
}

const GAP = 8 // px kept between the bar and the edges of the paper you can see
const MIN_WIDTH = 180 // a panel over nearly all of the paper doesn't squeeze it further

/** Moves the bar sideways into the part of the paper you can see: on narrow screens the side panel covers the rest. */
function keepInView(bar: HTMLElement) {
  const reader = bar.closest('.reader')!.getBoundingClientRect()
  const panel = document.querySelector('.notes')?.getBoundingClientRect()
  const left = reader.left + GAP
  const right = Math.min(reader.right, panel?.left ?? Infinity) - GAP
  bar.style.translate = ''
  bar.style.maxWidth = `${Math.max(MIN_WIDTH, right - left)}px` // it wraps
  const at = bar.getBoundingClientRect()
  const shift = Math.max(left - at.left, Math.min(0, right - at.right))
  if (shift) bar.style.translate = `${shift}px 0`
}

/** Floats over the selection on its page: a colour highlights, then underline, then a note; with Extract open, "Use as". */
export function SelectionBar({ pending: { x, y, below, quote }, onHighlight, onUnderline, onNote, useAs }: Props) {
  const bar = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => keepInView(bar.current!)) // every render: the selection, the panel or "Use as" may have changed

  return (
    <div
      ref={bar}
      className={'selectionBar' + (below ? ' below' : '')}
      // Kept off the page edges so it never sticks out of the page.
      style={{ left: `${Math.min(0.85, Math.max(0.15, x)) * 100}%`, top: `${y * 100}%` }}
      role="toolbar"
      aria-label="Annotate selection"
      onMouseDown={e => e.preventDefault()} // keep the text selection
    >
      {COLORS.map(c => (
        <button
          key={c}
          className="swatch"
          data-color={c}
          onClick={() => onHighlight(c)}
          aria-label={`Highlight ${c}`}
          title={`Highlight ${c}`}
        />
      ))}
      <span className="barSep" aria-hidden="true" />
      <button className="iconBtn sm" onClick={onUnderline} aria-label="Underline" title="Underline">
        <UnderlineIcon />
      </button>
      <button className="barNote" onClick={onNote} title="Highlight and write a note">
        <NoteIcon />
        Note
      </button>
      {useAs && quote && quote.length <= USE_AS_MAX && (
        <>
          <span className="barSep" aria-hidden="true" />
          <div className="select barUseAs">
            <select
              value=""
              onChange={e => e.target.value && useAs.onPick(e.target.value)}
              aria-label="Use the selection as the value of a field"
              title="Use the selection as an extracted value"
            >
              <option value="" disabled>
                Use as…
              </option>
              {useAs.fields.map(f => (
                <option key={f.path} value={f.path}>
                  {f.label}
                </option>
              ))}
            </select>
          </div>
        </>
      )}
    </div>
  )
}
