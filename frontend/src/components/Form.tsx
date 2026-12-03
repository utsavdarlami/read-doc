// What dialogs with a form share: a labelled field, the Cancel and submit buttons, and why it failed.
import { useId } from 'react'

/** A labelled input, with an optional hint under it. */
export function Field(props: React.InputHTMLAttributes<HTMLInputElement> & { label: string; hint?: string }) {
  const { label, hint, ...input } = props
  const id = useId()
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <input id={id} spellCheck={false} {...input} aria-describedby={hint ? id + 'hint' : undefined} />
      {hint && (
        <div className="fieldMeta">
          <span id={id + 'hint'} className="fieldHint">
            {hint}
          </span>
        </div>
      )}
    </div>
  )
}

export function Buttons({ busy, ready, label, busyLabel, onClose }: Record<'busy' | 'ready', boolean> & Labels) {
  return (
    <>
      <button type="button" className="pill" onClick={onClose} disabled={busy}>
        Cancel
      </button>
      <button type="submit" className="pill primary" disabled={!ready || busy}>
        {busy ? busyLabel : label}
      </button>
    </>
  )
}
type Labels = { label: string; busyLabel: string; onClose: () => void }

export const Problem = ({ error }: { error?: string }) =>
  error ? (
    <p className="formError" role="alert">
      {error}
    </p>
  ) : null
