// The Settings page's dialogs: changing a password, making an access token, and an admin adding someone or setting
// their password. Each shows the server's own reason when it refuses ("Someone already has that email.").
import { useId, useState } from 'react'
import { Modal } from '../../components/Dialogs'
import { CheckIcon, CopyIcon } from '../../components/icons'
import { serverSays, useAction } from '../../hooks/useAction'
import * as api from '../../lib/api'
import { PASSWORD_MIN, type Person, type Token } from '../../lib/api'
import { connectCommands } from './connect'

const NAME_PATTERN = '[A-Za-z0-9][A-Za-z0-9._\\-]{1,39}' // keep in step with the backend's app/api/auth.py

/** A labelled input, with an optional hint under it. */
function Field(props: React.InputHTMLAttributes<HTMLInputElement> & { label: string; hint?: string }) {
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

function Buttons({ busy, ready, label, busyLabel, onClose }: Record<'busy' | 'ready', boolean> & Labels) {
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

const Problem = ({ error }: { error?: string }) =>
  error ? (
    <p className="formError" role="alert">
      {error}
    </p>
  ) : null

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
  const [copied, setCopied] = useState(false)
  return (
    <div className="copyField">
      <code className={wrap ? 'wrap' : undefined} aria-label={label} tabIndex={0}>
        {text}
      </code>
      <button
        type="button"
        className="pill sm"
        onClick={() =>
          navigator.clipboard?.writeText(text).then(
            () => {
              setCopied(true)
              setTimeout(() => setCopied(false), 1500)
            },
            () => {},
          )
        }
        aria-label={`Copy ${label}`}
      >
        {copied ? <CheckIcon /> : <CopyIcon />}
        {copied ? 'Copied' : 'Copy'}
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

/** An admin adds someone: they sign in with the name or email and this password, and can change it later. */
export function AddPersonDialog({ onAdded, onClose }: { onAdded: (p: Person) => void; onClose: () => void }) {
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [admin, setAdmin] = useState(false)
  const { busy, error, run } = useAction(onClose)
  const ready = new RegExp(`^${NAME_PATTERN}$`).test(name) && email.includes('@') && password.length >= PASSWORD_MIN
  return (
    <Modal
      title="Add a person"
      description="They get their own empty library. Send them the password some private way; they can change it in Settings."
      onClose={onClose}
      busy={busy}
      onSubmit={() => {
        if (ready && !busy)
          run(
            async () => onAdded(await api.addPerson({ name, email: email.trim(), password, admin })),
            serverSays("Couldn't add them."),
          )
      }}
      actions={<Buttons busy={busy} ready={ready} label="Add person" busyLabel="Adding…" onClose={onClose} />}
    >
      <div className="formStack">
        <Field
          label="Name"
          value={name}
          onChange={e => setName(e.target.value)}
          pattern={NAME_PATTERN}
          maxLength={40}
          autoComplete="off"
          autoCapitalize="none"
          hint="What they sign in with: letters, digits, '.', '_' or '-'."
          data-autofocus
          required
        />
        <Field
          label="Email"
          type="email"
          value={email}
          onChange={e => setEmail(e.target.value)}
          maxLength={254}
          autoComplete="off"
          hint="They can sign in with this too."
          required
        />
        <Field
          label="Password"
          type="text"
          value={password}
          onChange={e => setPassword(e.target.value)}
          minLength={PASSWORD_MIN}
          autoComplete="off"
          hint={`At least ${PASSWORD_MIN} characters.`}
          required
        />
        <label className="checkField">
          <input type="checkbox" checked={admin} onChange={e => setAdmin(e.target.checked)} />
          <span>
            Admin
            <span className="fieldHint">Can add and remove people, and see the processing status.</span>
          </span>
        </label>
        <Problem error={error} />
      </div>
    </Modal>
  )
}

/** An admin sets someone's password (they forgot theirs). They are signed out everywhere. */
export function SetPasswordDialog({
  person,
  onDone,
  onClose,
}: {
  person: Person
  onDone: () => void
  onClose: () => void
}) {
  const [password, setPassword] = useState('')
  const { busy, error, run } = useAction(onClose)
  const ready = password.length >= PASSWORD_MIN
  return (
    <Modal
      title={`Set ${person.name}'s password`}
      description="They're signed out everywhere and sign in again with this one. Their access tokens keep working."
      onClose={onClose}
      busy={busy}
      onSubmit={() => {
        if (ready && !busy)
          run(async () => {
            await api.setPassword(person.id, password)
            onDone()
          }, serverSays("Couldn't set the password."))
      }}
      actions={<Buttons busy={busy} ready={ready} label="Set password" busyLabel="Setting…" onClose={onClose} />}
    >
      <div className="formStack">
        <Field
          label="New password"
          type="text"
          value={password}
          onChange={e => setPassword(e.target.value)}
          minLength={PASSWORD_MIN}
          autoComplete="off"
          hint={`At least ${PASSWORD_MIN} characters.`}
          data-autofocus
          required
        />
        <Problem error={error} />
      </div>
    </Modal>
  )
}
