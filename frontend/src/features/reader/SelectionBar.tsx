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

/** Floats over the selection on its page: a colour highlights, then underline, then a note; with Extract open, "Use as". */
export function SelectionBar({ pending: { x, y, below, quote }, onHighlight, onUnderline, onNote, useAs }: Props) {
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
