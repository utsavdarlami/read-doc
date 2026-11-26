import { COLORS, type Color } from '../../lib/api'
import type { Pending } from '../../lib/annotate'
import { NoteIcon, UnderlineIcon } from '../../components/icons'

type Props = {
  pending: Pending
  onHighlight: (color: Color) => void
  onUnderline: () => void
  onNote: () => void
}

/** Floats over the selection on its page: a colour highlights, then underline, then a note. */
export function SelectionBar({ pending: { x, y, below }, onHighlight, onUnderline, onNote }: Props) {
  return (
    <div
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
    </div>
  )
}
