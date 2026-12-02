// Settings, at /settings: your account, your access tokens with how to connect Claude, and (for admins) the people
// who can sign in. Each list has its loading, empty and failed states; changes go through dialogs.
import { useEffect, useState } from 'react'
import { ConfirmDialog } from '../../components/Dialogs'
import { Menu } from '../../components/Menu'
import * as api from '../../lib/api'
import type { Person, Token, User } from '../../lib/api'
import { agoPhrase, serverTime } from '../../lib/format'
import type { Notices } from '../../hooks/useNotice'
import { AddPersonDialog, ChangePasswordDialog, CopyField, NewTokenDialog, SetPasswordDialog } from './AccountDialogs'
import { connectCommands } from './connect'

type Props = { user: User; notices: Pick<Notices, 'info'>; onSignOut: () => void }

type Dialog =
  | { kind: 'password' }
  | { kind: 'newToken' }
  | { kind: 'revoke'; token: Token }
  | { kind: 'addPerson' }
  | { kind: 'setPassword'; person: Person }
  | { kind: 'remove'; person: Person }

/** A list fetched once: undefined while loading, 'failed' if it couldn't be. `reload` tries again. */
function useList<T>(load: (() => Promise<T[]>) | undefined) {
  const [items, setItems] = useState<T[] | 'failed'>()
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    if (!load) return
    let live = true
    load().then(
      xs => live && setItems(xs),
      () => live && setItems('failed'),
    )
    return () => {
      live = false
    }
  }, [load, attempt]) // `load` is a module function, so only `attempt` changes
  return {
    items,
    setItems: (f: (xs: T[]) => T[]) => setItems(xs => (Array.isArray(xs) ? f(xs) : xs)),
    reload: () => {
      setItems(undefined)
      setAttempt(n => n + 1)
    },
  }
}

const plural = (n: number, one: string) => `${n.toLocaleString()} ${one}${n === 1 ? '' : 's'}`
const longDate = (t: string) => serverTime(t).toLocaleDateString(undefined, { dateStyle: 'medium' })

export function Settings({ user, notices, onSignOut }: Props) {
  const { info } = notices
  const tokens = useList(api.listTokens)
  const people = useList(user.admin ? api.listPeople : undefined)
  const [dialog, setDialog] = useState<Dialog>()
  const close = () => setDialog(undefined)
  const commands = connectCommands()

  return (
    <main className="home settings">
      <div className="homeInner settingsInner">
        <header className="homeHero">
          <h1>Settings</h1>
          <p>Your account, and access for Claude and other agents.</p>
        </header>

        <section className="setSection" aria-labelledby="set-account">
          <div className="setHead">
            <div>
              <h2 id="set-account">Account</h2>
            </div>
          </div>
          <dl className="setPanel setFacts">
            <div>
              <dt>Name</dt>
              <dd>{user.name}</dd>
            </div>
            <div>
              <dt>Email</dt>
              <dd>{user.email}</dd>
            </div>
            <div>
              <dt>Role</dt>
              <dd>{user.admin ? 'Admin' : 'Member'}</dd>
            </div>
            <div>
              <dt>Joined</dt>
              <dd className="num">{longDate(user.created)}</dd>
            </div>
          </dl>
          <div className="setActions">
            <button className="pill" onClick={() => setDialog({ kind: 'password' })}>
              Change password
            </button>
            <button className="pill" onClick={onSignOut}>
              Sign out
            </button>
          </div>
        </section>

        <section className="setSection" aria-labelledby="set-tokens">
          <div className="setHead">
            <div>
              <h2 id="set-tokens">Access tokens</h2>
              <p>
                Let Claude read, search and annotate your library through MCP. Each token acts as you; revoke one and
                whatever uses it stops at once.
              </p>
            </div>
            <button className="pill" onClick={() => setDialog({ kind: 'newToken' })}>
              New token
            </button>
          </div>
          <TokenList
            tokens={tokens.items}
            onRetry={tokens.reload}
            onNew={() => setDialog({ kind: 'newToken' })}
            onRevoke={token => setDialog({ kind: 'revoke', token })}
          />
          <div className="setGuide">
            <h3>Connect Claude Code</h3>
            <p>Make a token, then run this with it in place of the placeholder:</p>
            <CopyField label="the command" text={commands.http} wrap />
            <p>
              The same address, <code>{commands.url}</code>, works for the Claude Agent SDK and any MCP client that can
              send an <code>Authorization: Bearer</code> header. Claude cites passages by block ids such as{' '}
              <code>k3x9p2qa7m:5:3</code>; each opens at <code>/projects/…/documents/k3x9p2qa7m#k3x9p2qa7m:5:3</code>.
            </p>
            <p>
              It can list, read and search your documents, find similar passages, read your notes and Ask chats, and
              highlight or annotate blocks. It sees only your library.
            </p>
          </div>
        </section>

        {user.admin && (
          <section className="setSection" aria-labelledby="set-people">
            <div className="setHead">
              <div>
                <h2 id="set-people">People</h2>
                <p>Who can sign in. Each has their own library, which nobody else can see. There's no sign-up page.</p>
              </div>
              <button className="pill" onClick={() => setDialog({ kind: 'addPerson' })}>
                Add person
              </button>
            </div>
            <PeopleList
              people={people.items}
              me={user.id}
              onRetry={people.reload}
              onSetPassword={person => setDialog({ kind: 'setPassword', person })}
              onRemove={person => setDialog({ kind: 'remove', person })}
            />
          </section>
        )}
      </div>

      {dialog?.kind === 'password' && (
        <ChangePasswordDialog onDone={() => info('Password changed. Other sessions are signed out.')} onClose={close} />
      )}
      {dialog?.kind === 'newToken' && (
        <NewTokenDialog onMade={t => tokens.setItems(ts => [t, ...ts])} onClose={close} />
      )}
      {dialog?.kind === 'revoke' && (
        <ConfirmDialog
          title={`Revoke "${dialog.token.name}"?`}
          confirmLabel="Revoke"
          busyLabel="Revoking…"
          failure="Couldn't revoke the token."
          onClose={close}
          onConfirm={async () => {
            await api.revokeToken(dialog.token.id)
            tokens.setItems(ts => ts.filter(t => t.id !== dialog.token.id))
            info(`Revoked ${dialog.token.name}.`)
          }}
        >
          Whatever uses it can't reach your library any more. This can't be undone.
        </ConfirmDialog>
      )}
      {dialog?.kind === 'addPerson' && (
        <AddPersonDialog
          onAdded={p => {
            people.setItems(ps => [...ps, p])
            info(`Added ${p.name}.`)
          }}
          onClose={close}
        />
      )}
      {dialog?.kind === 'setPassword' && (
        <SetPasswordDialog
          person={dialog.person}
          onDone={() => info(`Set ${dialog.person.name}'s password.`)}
          onClose={close}
        />
      )}
      {dialog?.kind === 'remove' && (
        <ConfirmDialog
          title={`Remove ${dialog.person.name}?`}
          confirmLabel="Remove"
          busyLabel="Removing…"
          failure={`Couldn't remove ${dialog.person.name}.`}
          onClose={close}
          onConfirm={async () => {
            await api.removePerson(dialog.person.id)
            people.setItems(ps => ps.filter(p => p.id !== dialog.person.id))
            info(`Removed ${dialog.person.name}.`)
          }}
        >
          Their whole library goes with them: {plural(dialog.person.projects, 'project')},{' '}
          {plural(dialog.person.documents, 'document')}, and every note and chat. This can't be undone.
        </ConfirmDialog>
      )}
    </main>
  )
}

/** Rows that pulse in the list's shape while it loads. */
const Skeleton = () => (
  <ul className="setPanel setRows" aria-busy="true">
    {[0, 1].map(i => (
      <li key={i} className="setRow skeleton" aria-hidden="true">
        <i />
        <b />
      </li>
    ))}
  </ul>
)

const Failed = ({ what, onRetry }: { what: string; onRetry: () => void }) => (
  <div className="setPanel setEmpty">
    <p>Couldn't load {what}.</p>
    <button className="pill sm" onClick={onRetry}>
      Try again
    </button>
  </div>
)

function TokenList(props: {
  tokens: Token[] | 'failed' | undefined
  onRetry: () => void
  onNew: () => void
  onRevoke: (t: Token) => void
}) {
  const { tokens, onRetry, onNew, onRevoke } = props
  if (tokens === undefined) return <Skeleton />
  if (tokens === 'failed') return <Failed what="your tokens" onRetry={onRetry} />
  if (!tokens.length)
    return (
      <div className="setPanel setEmpty">
        <p>No tokens yet. Make one for each place you use Claude.</p>
        <button className="pill sm" onClick={onNew}>
          New token
        </button>
      </div>
    )
  return (
    <ul className="setPanel setRows">
      {tokens.map(t => (
        <li key={t.id} className="setRow">
          <div className="setRowMain">
            <span className="setRowName">{t.name}</span>
            <span className="setRowMeta">
              Made {agoPhrase(t.created)} · {t.used ? `last used ${agoPhrase(t.used)}` : 'never used'}
            </span>
          </div>
          <button className="pill sm" onClick={() => onRevoke(t)} aria-label={`Revoke ${t.name}`}>
            Revoke
          </button>
        </li>
      ))}
    </ul>
  )
}

function PeopleList(props: {
  people: Person[] | 'failed' | undefined
  me: string
  onRetry: () => void
  onSetPassword: (p: Person) => void
  onRemove: (p: Person) => void
}) {
  const { people, me, onRetry, onSetPassword, onRemove } = props
  if (people === undefined) return <Skeleton />
  if (people === 'failed') return <Failed what="people" onRetry={onRetry} />
  return (
    <ul className="setPanel setRows">
      {people.map(p => (
        <li key={p.id} className="setRow">
          <span className="projectMark xs" aria-hidden="true">
            {p.name.slice(0, 1).toUpperCase()}
          </span>
          <div className="setRowMain">
            <span className="setRowName">
              {p.name}
              {p.id === me && <span className="tag">You</span>}
              {p.admin && <span className="tag">Admin</span>}
            </span>
            <span className="setRowMeta">
              {p.email} · {plural(p.projects, 'project')}, {plural(p.documents, 'document')} · joined{' '}
              {longDate(p.created)}
            </span>
          </div>
          {p.id !== me ? (
            <Menu
              label={`Actions for ${p.name}`}
              items={[
                { label: 'Set password…', onSelect: () => onSetPassword(p) },
                { label: 'Remove…', danger: true, onSelect: () => onRemove(p) },
              ]}
            />
          ) : (
            <span className="menuSpacer" />
          )}
        </li>
      ))}
    </ul>
  )
}
