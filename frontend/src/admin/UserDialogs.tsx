// The admin site's dialogs: one user's details, adding someone, and setting their password. The last two show the server's
// own reason when it refuses ("Someone already has that email.").
import { useState } from 'react'
import { Modal } from '../components/Dialogs'
import { Buttons, Field, Problem } from '../components/Form'
import { serverSays, useAction } from '../hooks/useAction'
import { NAME_PATTERN, PASSWORD_MIN } from '../lib/api'
import * as admin from '../lib/api/admin'
import type { Person } from '../lib/api/admin'
import { agoPhrase, fileSize, longDate, plural } from '../lib/format'
import { MB, placeOf } from './visits'

// Keep both in step with the backend's features/accounts/routes.py.
const PAGE_LIMIT_MAX = 1_000_000
const STORAGE_LIMIT_MAX = 10_000_000 // MB

/** One user: their account, how much they use the server, and where from. */
const VISITS_SHOWN = 8 // the latest; someone on the move collects many

export function PersonDialog({ person: p, onClose }: { person: Person; onClose: () => void }) {
  const facts: [string, string][] = [
    p.guest_until ? ['Guest until', longDate(p.guest_until)] : ['Email', p.email],
    ['Joined', longDate(p.created)],
    ['Last here', p.seen ? agoPhrase(p.seen) : 'Not yet'],
    [
      p.guest_until ? 'Pages' : 'This month',
      p.page_limit === null
        ? `${plural(p.pages, 'page')}, no limit`
        : `${p.pages.toLocaleString()} of ${plural(p.page_limit, 'page')}`,
    ],
    ['Library', `${plural(p.projects, 'project')}, ${plural(p.documents, 'document')}`],
    [
      'Storage',
      p.storage_limit === null
        ? `${fileSize(p.bytes)}, no limit`
        : `${fileSize(p.bytes)} of ${fileSize(p.storage_limit * MB)}`,
    ],
  ]
  if (p.suspended) facts.push(['Suspended', `Since ${longDate(p.suspended)}`])
  const more = p.visits.length - VISITS_SHOWN
  return (
    <Modal
      title={p.name}
      onClose={onClose}
      busy={false}
      onSubmit={onClose}
      actions={
        <button type="submit" className="pill primary" data-autofocus>
          Done
        </button>
      }
    >
      <dl className="setPanel setFacts">
        {facts.map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd className="num">{value}</dd>
          </div>
        ))}
      </dl>
      <h3 className="visitsHead">Where from</h3>
      {p.visits.length ? (
        <ul className="setPanel visits">
          {p.visits.slice(0, VISITS_SHOWN).map(v => (
            <li key={v.ip}>
              <span>{placeOf(v)}</span>
              <span className="setRowMeta">{agoPhrase(v.last)}</span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="visitsNote">Nothing in the last 30 days.</p>
      )}
      <p className="visitsNote">{more > 0 && `And ${more} more. `}IP addresses are deleted after 30 days.</p>
    </Modal>
  )
}

/** An admin adds someone: they sign in with the name or email and this password, and can change it later. */
export function AddPersonDialog({ onAdded, onClose }: { onAdded: (p: Person) => void; onClose: () => void }) {
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [isAdmin, setAdmin] = useState(false)
  const { busy, error, run } = useAction(onClose)
  const ready = new RegExp(`^${NAME_PATTERN}$`).test(name) && email.includes('@') && password.length >= PASSWORD_MIN
  return (
    <Modal
      title="Add a user"
      description="They get their own empty library. Send them the password some private way; they can change it in Settings."
      onClose={onClose}
      busy={busy}
      onSubmit={() => {
        if (ready && !busy)
          run(
            async () => onAdded(await admin.addPerson({ name, email: email.trim(), password, admin: isAdmin })),
            serverSays("Couldn't add them."),
          )
      }}
      actions={<Buttons busy={busy} ready={ready} label="Add user" busyLabel="Adding…" onClose={onClose} />}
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
          <input type="checkbox" checked={isAdmin} onChange={e => setAdmin(e.target.checked)} />
          <span>
            Admin
            <span className="fieldHint">
              Can do everything on this site. Leave it off unless they run this server with you.
            </span>
          </span>
        </label>
        <Problem error={error} />
      </div>
    </Modal>
  )
}

type LimitProps = { person: Person; onDone: (limit: number | null) => void; onClose: () => void }

/** How many pages someone may have processed a month. */
export function PageLimitDialog({ person, ...rest }: LimitProps) {
  return (
    <LimitDialog
      title={`${person.name}'s page limit`}
      description={`Adding, re-parsing and extracting from a document use its number of pages. They've used ${person.pages.toLocaleString()}${person.guest_until ? '' : ' this month'}, which counts towards the new limit.`}
      label={person.guest_until ? 'Pages in all' : 'Pages a month'}
      current={person.page_limit}
      max={PAGE_LIMIT_MAX}
      save={limit => admin.setPageLimit(person.id, limit)}
      {...rest}
    />
  )
}

/** How much space someone's files may take. */
export function StorageLimitDialog({ person, ...rest }: LimitProps) {
  return (
    <LimitDialog
      title={`${person.name}'s storage limit`}
      description={`How much space their documents may take. They use ${fileSize(person.bytes)} now. With a limit below that, nothing is deleted, but they can't add more.`}
      label="Storage in MB"
      hint="1 GB is 1024 MB."
      current={person.storage_limit}
      max={STORAGE_LIMIT_MAX}
      save={mb => admin.setStorageLimit(person.id, mb)}
      {...rest}
    />
  )
}

/** A whole number, or no limit. */
function LimitDialog(props: {
  title: string
  description: string
  label: string
  hint?: string
  current: number | null
  max: number
  save: (limit: number | null) => Promise<void>
  onDone: (limit: number | null) => void
  onClose: () => void
}) {
  const { title, description, label, hint, current, max, save, onDone, onClose } = props
  const [limited, setLimited] = useState(current !== null)
  const [value, setValue] = useState(current === null ? '' : String(current))
  const { busy, error, run } = useAction(onClose)
  const limit = limited ? Number(value) : null
  const ready = !limited || (/^\d+$/.test(value) && Number(value) <= max)
  return (
    <Modal
      title={title}
      description={description}
      onClose={onClose}
      busy={busy}
      onSubmit={() => {
        if (ready && !busy)
          run(async () => {
            await save(limit)
            onDone(limit)
          }, serverSays("Couldn't change the limit."))
      }}
      actions={<Buttons busy={busy} ready={ready} label="Save" busyLabel="Saving…" onClose={onClose} />}
    >
      <div className="formStack">
        <Field
          label={label}
          hint={hint}
          type="number"
          inputMode="numeric"
          min={0}
          max={max}
          step={1}
          value={limited ? value : ''}
          placeholder={limited ? undefined : 'No limit'}
          onChange={e => setValue(e.target.value)}
          disabled={!limited}
          required={limited}
          data-autofocus
        />
        <label className="checkField">
          <input type="checkbox" checked={!limited} onChange={e => setLimited(!e.target.checked)} />
          <span>No limit</span>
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
            await admin.setPassword(person.id, password)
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
