import { useEffect, useId, useRef, useState } from 'react'
import { AlertIcon, CloseIcon } from './icons'

type ModalProps = {
  title: string
  /** One line under the title saying what the dialog is for. */
  description?: React.ReactNode
  /** Marks the dialog as destructive: a warning icon beside the title. */
  danger?: boolean
  /** Called for Esc, Cancel, the close button, a backdrop click and after a successful submit; the parent unmounts the dialog. */
  onClose: () => void
  /** While busy, the dialog can't be dismissed. */
  busy: boolean
  onSubmit: () => void
  /** The footer's buttons. */
  actions: React.ReactNode
  children?: React.ReactNode
}

/**
 * A modal that is open while mounted. Built on <dialog>, so focus, Esc and the inert page come from the browser.
 * Header, body and footer sit inside one form; the footer's submit button triggers `onSubmit`.
 */
function Modal({ title, description, danger, onClose, busy, onSubmit, actions, children }: ModalProps) {
  const ref = useRef<HTMLDialogElement>(null)
  const pressedBackdrop = useRef(false)
  const titleId = useId()
  const descId = useId()

  useEffect(() => {
    const d = ref.current!
    if (d.open) return // StrictMode runs this effect twice
    d.showModal()
    // The browser would focus the first focusable element, which is the close button; focus the intended one.
    d.querySelector<HTMLElement>('[data-autofocus]')?.focus()
  }, [])

  return (
    <dialog
      ref={ref}
      className={'modal' + (danger ? ' danger' : '')}
      aria-labelledby={titleId}
      aria-describedby={description ? descId : undefined}
      onClose={onClose}
      onCancel={e => {
        if (busy) e.preventDefault()
      }}
      // Close on a click that starts and ends on the backdrop, not on a text drag that ends outside the panel.
      onMouseDown={e => {
        pressedBackdrop.current = e.target === ref.current
      }}
      onClick={e => {
        if (pressedBackdrop.current && e.target === ref.current && !busy) ref.current!.close()
      }}
    >
      <form
        onSubmit={e => {
          e.preventDefault()
          onSubmit()
        }}
      >
        <header className="modalHead">
          {danger && (
            <span className="modalIcon">
              <AlertIcon />
            </span>
          )}
          <div className="modalTitles">
            <h2 id={titleId}>{title}</h2>
            {description && (
              <div id={descId} className="modalDesc">
                {description}
              </div>
            )}
          </div>
          <button type="button" className="iconBtn sm modalClose" onClick={onClose} disabled={busy} aria-label="Close">
            <CloseIcon />
          </button>
        </header>
        {children && <div className="modalBody">{children}</div>}
        <footer className="modalFoot">
          <span className="modalHint">
            <kbd>Esc</kbd> to cancel
          </span>
          <div className="modalActions">{actions}</div>
        </footer>
      </form>
    </dialog>
  )
}

/** Runs an async action, tracking busy state and an error message; closes the dialog on success. */
function useAction(onClose: () => void) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string>()
  async function run(action: () => Promise<void>, failure: string) {
    setBusy(true)
    setError(undefined)
    try {
      await action()
      onClose()
    } catch {
      setError(failure)
      setBusy(false)
    }
  }
  return { busy, error, run }
}

type NameDialogProps = {
  title: string
  description: string
  initial?: string
  submitLabel: string
  busyLabel: string
  failure: string
  onSubmit: (name: string) => Promise<void>
  onClose: () => void
}

const MAX_NAME = 120

/** Asks for a name: creating or renaming a project or a document. */
export function NameDialog({
  title,
  description,
  initial = '',
  submitLabel,
  busyLabel,
  failure,
  onSubmit,
  onClose,
}: NameDialogProps) {
  const [name, setName] = useState(initial)
  const { busy, error, run } = useAction(onClose)
  const trimmed = name.trim()
  const unchanged = trimmed === initial.trim()
  const fieldId = useId()

  return (
    <Modal
      title={title}
      description={description}
      onClose={onClose}
      busy={busy}
      onSubmit={() => {
        if (trimmed && !unchanged && !busy) run(() => onSubmit(trimmed), failure)
      }}
      actions={
        <>
          <button type="button" className="pill" onClick={onClose} disabled={busy}>
            Cancel
          </button>
          <button type="submit" className="pill primary" disabled={!trimmed || unchanged || busy}>
            {busy ? (
              busyLabel
            ) : (
              <>
                {submitLabel}
                <kbd aria-hidden="true">↵</kbd>
              </>
            )}
          </button>
        </>
      }
    >
      <div className="field">
        <label htmlFor={fieldId}>Name</label>
        <input
          id={fieldId}
          value={name}
          onChange={e => setName(e.target.value)}
          onFocus={e => e.target.select()}
          maxLength={MAX_NAME}
          autoComplete="off"
          spellCheck={false}
          required
          aria-invalid={!!error || undefined}
          data-autofocus
        />
        {(error || name.length > MAX_NAME * 0.75) && (
          <div className="fieldMeta">
            {error ? (
              <span className="formError" role="alert">
                {error}
              </span>
            ) : (
              <span />
            )}
            {name.length > MAX_NAME * 0.75 && (
              <span className="count">
                {name.length}/{MAX_NAME}
              </span>
            )}
          </div>
        )}
      </div>
    </Modal>
  )
}

type ConfirmDialogProps = {
  title: string
  children: React.ReactNode
  confirmLabel: string
  busyLabel: string
  failure: string
  onConfirm: () => Promise<void>
  onClose: () => void
}

/** Confirms a destructive action. Cancel is focused first, so Enter alone never deletes anything. */
export function ConfirmDialog({
  title,
  children,
  confirmLabel,
  busyLabel,
  failure,
  onConfirm,
  onClose,
}: ConfirmDialogProps) {
  const { busy, error, run } = useAction(onClose)
  return (
    <Modal
      title={title}
      description={children}
      danger
      onClose={onClose}
      busy={busy}
      onSubmit={() => {
        if (!busy) run(onConfirm, failure)
      }}
      actions={
        <>
          <button type="button" className="pill" onClick={onClose} disabled={busy} data-autofocus>
            Cancel
          </button>
          <button type="submit" className="pill danger" disabled={busy}>
            {busy ? busyLabel : confirmLabel}
          </button>
        </>
      }
    >
      {error && (
        <p className="formError" role="alert">
          {error}
        </p>
      )}
    </Modal>
  )
}
