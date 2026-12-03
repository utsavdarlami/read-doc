// The Settings page's dialogs: changing a password, making an access token and deleting the account. Each shows the server's own reason when it
// refuses.
import { useState } from 'react'
import { Modal } from '../../components/Dialogs'
import { Buttons, Field, Problem } from '../../components/Form'
import { CheckIcon, CopyIcon } from '../../components/icons'
import { serverSays, useAction } from '../../hooks/useAction'
import * as api from '../../lib/api'
import { PASSWORD_MIN, type Token } from '../../lib/api'
import { writeClipboard } from '../../lib/clipboard'
import { connectCommands } from './connect'

/** Deleting your account: the password again, as there is no way back. */
export function DeleteAccountDialog({ onDeleted, onClose }: { onDeleted: () => void; onClose: () => void }) {
  const [password, setPassword] = useState('')
  const { busy, error, run } = useAction(() => {}) // once it's done, the whole app is gone, and this with it
  return (
    <Modal
      title="Delete your account?"
      description="Your projects, documents, notes, chats and extracted values are deleted now, and any access tokens stop working. This can't be undone."
      danger
      onClose={onClose}
      busy={busy}
      onSubmit={() => {
        if (password && !busy)
          run(async () => {
            await api.deleteAccount(password)
            onDeleted()
          }, serverSays("Couldn't delete your account. Try again."))
      }}
      actions={
        <>
          <button type="button" className="pill" onClick={onClose} disabled={busy}>
            Cancel
          </button>
          <button type="submit" className="pill danger" disabled={!password || busy}>
            {busy ? 'Deleting…' : 'Delete account'}
          </button>
        </>
      }
    >
      <div className="formStack">
        <Field
          label="Your password"
          type="password"
          autoComplete="current-password"
          value={password}
          onChange={e => setPassword(e.target.value)}
          data-autofocus
          required
        />
        <Problem error={error} />
      </div>
    </Modal>
  )
}

/** Your own password: the current one, then the new one twice. Other sessions end; this one stays. */
export function ChangePasswordDialog({ onDone, onClose }: { onDone: () => void; onClose: () => void }) {
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [again, setAgain] = useState('')
  const { busy, error, run } = useAction(onClose)
  const mismatch = again.length > 0 && again !== next
  const ready = !!current && next.length >= PASSWORD_MIN && next === again
  return (
    <Modal
      title="Change password"
      description="You stay signed in here; everywhere else signs out. Access tokens keep working."
      onClose={onClose}
      busy={busy}
      onSubmit={() => {
        if (ready && !busy)
          run(async () => {
            await api.changePassword(current, next)
            onDone()
          }, serverSays("Couldn't change your password."))
      }}
      actions={<Buttons busy={busy} ready={ready} label="Change password" busyLabel="Changing…" onClose={onClose} />}
    >
      <div className="formStack">
        <input type="text" autoComplete="username" value={''} hidden readOnly />
        <Field
          label="Current password"
          type="password"
          autoComplete="current-password"
          value={current}
          onChange={e => setCurrent(e.target.value)}
          data-autofocus
          required
        />
        <Field
          label="New password"
          type="password"
          autoComplete="new-password"
          value={next}
          onChange={e => setNext(e.target.value)}
          minLength={PASSWORD_MIN}
          hint={`At least ${PASSWORD_MIN} characters.`}
          required
        />
        <Field
          label="New password again"
          type="password"
          autoComplete="new-password"
          value={again}
          onChange={e => setAgain(e.target.value)}
          aria-invalid={mismatch || undefined}
          hint={mismatch ? "The two don't match yet." : undefined}
          required
        />
        <Problem error={error} />
      </div>
    </Modal>
  )
}

/** A text to copy, shown whole, with a Copy button. Selecting it is the fallback where the clipboard is blocked. */
export function CopyField({ label, text, wrap }: { label: string; text: string; wrap?: boolean }) {
  const [copied, setCopied] = useState<boolean>() // false: the browser refused
  const flash = (ok: boolean) => {
    setCopied(ok)
    setTimeout(() => setCopied(undefined), 1500)
  }
  return (
    <div className="copyField">
      <code className={wrap ? 'wrap' : undefined} aria-label={label} tabIndex={0}>
        {text}
      </code>
      <button
        type="button"
        className="pill sm"
        onClick={() =>
          writeClipboard(text).then(
            () => flash(true),
            () => flash(false),
          )
        }
        aria-label={`Copy ${label}`}
      >
        {copied ? <CheckIcon /> : <CopyIcon />}
        {copied ? 'Copied' : copied === false ? "Couldn't copy" : 'Copy'}
      </button>
    </div>
  )
}

/** Names a new access token, then shows its secret, the only time it is ever shown, with the command to use it. */
export function NewTokenDialog({ onMade, onClose }: { onMade: (t: Token) => void; onClose: () => void }) {
  const [name, setName] = useState('')
  const [secret, setSecret] = useState<string>()
  const { busy, error, run } = useAction(() => {})
  if (secret)
    return (
      <Modal
        title="Copy your token now"
        description="It won't be shown again. Anyone with it can read and change your library, so keep it private."
        wide
        onClose={onClose}
        busy={false}
        onSubmit={onClose}
        actions={
          <button type="submit" className="pill primary" data-autofocus>
            Done
          </button>
        }
      >
        <div className="copyStack">
          <span className="copyLabel">Token</span>
          <CopyField label="the token" text={secret} />
          <span className="copyLabel">Connect Claude Code</span>
          <CopyField label="the command" text={connectCommands(secret).http} wrap />
        </div>
      </Modal>
    )
  const trimmed = name.trim()
  return (
    <Modal
      title="New access token"
      description="For Claude and other agents that work with your library through MCP."
      onClose={onClose}
      busy={busy}
      onSubmit={() => {
        if (trimmed && !busy)
          run(async () => {
            const made = await api.createToken(trimmed)
            const { secret, ...token } = made
            onMade(token)
            setSecret(secret)
          }, serverSays("Couldn't make the token."))
      }}
      actions={<Buttons busy={busy} ready={!!trimmed} label="Make token" busyLabel="Making…" onClose={onClose} />}
    >
      <div className="formStack">
        <Field
          label="Name"
          value={name}
          onChange={e => setName(e.target.value)}
          maxLength={100}
          placeholder="Claude Code on my laptop"
          hint="Say where it's used, so you know which to revoke."
          autoComplete="off"
          data-autofocus
          required
        />
        <Problem error={error} />
      </div>
    </Modal>
  )
}
