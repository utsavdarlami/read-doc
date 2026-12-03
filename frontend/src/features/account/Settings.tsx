// Settings, at /settings: your account, and your access tokens with how to connect Claude. Managing the people who can
// sign in is the admin site's (src/admin), not the app's.
import { useEffect, useState } from 'react'
import { ConfirmDialog } from '../../components/Dialogs'
import { Failed, Skeleton } from '../../components/ListStates'
import * as api from '../../lib/api'
import type { MonthPages, Token, User } from '../../lib/api'
import { agoPhrase, fileSize, longDate, monthStart, pagesLeft, plural } from '../../lib/format'
import { useList } from '../../hooks/useList'
import type { Notices } from '../../hooks/useNotice'
import { ChangePasswordDialog, CopyField, DeleteAccountDialog, NewTokenDialog } from './AccountDialogs'
import { connectCommands } from './connect'

type Props = {
  user: User
  pages?: MonthPages
  notices: Pick<Notices, 'info'>
  onSignOut: () => void
  onDeleted: () => void
}

type Dialog = { kind: 'newToken' } | { kind: 'revoke'; token: Token }

export function Settings({ user, pages, notices, onSignOut, onDeleted }: Props) {
  const { info } = notices
  const [changing, setChanging] = useState(false) // the password
  const [deleting, setDeleting] = useState(false) // the account

  const [storage, setStorage] = useState<api.Storage>() // the row is left out until it's known
  useEffect(() => {
    api.getStorage().then(setStorage, () => {})
  }, [])

  const guest = user.guest_until !== null

  return (
    <main className="home settings">
      <div className="homeInner settingsInner">
        <header className="homeHero">
          <h1>Settings</h1>
          <p>{guest ? 'Your guest account.' : 'Your account, and access for Claude and other agents.'}</p>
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
            {user.guest_until ? (
              <div>
                <dt>Guest until</dt>
                <dd className="num">
                  {longDate(user.guest_until)}
                  <span className="factNote">
                    Your account is deleted then, with your documents, notes and chats. Until then, your name and
                    password sign you in from anywhere.
                  </span>
                </dd>
              </div>
            ) : (
              <div>
                <dt>Email</dt>
                <dd>{user.email}</dd>
              </div>
            )}
            <div>
              <dt>Joined</dt>
              <dd className="num">{longDate(user.created)}</dd>
            </div>
            {pages && (
              <div>
                <dt>Pages</dt>
                <dd className="num">
                  {pages.limit === null
                    ? `${plural(pages.used, 'page')} processed this month, no limit`
                    : `${pagesLeft(pages)!.toLocaleString()} of ${pages.limit.toLocaleString()} left${pages.resets ? ` until ${monthStart(pages.resets)}` : ''}`}
                  <span className="factNote">
                    Adding, re-parsing and extracting from a document use its number of pages. Reading and searching are
                    free.
                  </span>
                </dd>
              </div>
            )}
            {storage && (
              <div>
                <dt>Storage</dt>
                <dd className="num">
                  {storage.limit === null
                    ? `${fileSize(storage.used)} used, no limit`
                    : `${fileSize(storage.used)} of ${fileSize(storage.limit)} used`}
                  {storage.limit !== null && (
                    <span className="factNote">Deleting documents makes room for new ones.</span>
                  )}
                </dd>
              </div>
            )}
          </dl>
          <div className="setActions">
            <button className="pill" onClick={() => setChanging(true)}>
              Change password
            </button>
            <button className="pill" onClick={onSignOut}>
              Sign out
            </button>
          </div>
        </section>

        {!guest && <Tokens info={info} />}

        {!user.admin && (
          <section className="setSection" aria-labelledby="set-delete">
            <div className="setHead">
              <div>
                <h2 id="set-delete">Delete account</h2>
                <p>Your account and everything in it, right away and for good.</p>
              </div>
              <button className="pill" onClick={() => setDeleting(true)}>
                Delete account…
              </button>
            </div>
          </section>
        )}
      </div>

      {deleting && <DeleteAccountDialog onDeleted={onDeleted} onClose={() => setDeleting(false)} />}
      {changing && (
        <ChangePasswordDialog
          onDone={() => info('Password changed. Other sessions are signed out.')}
          onClose={() => setChanging(false)}
        />
      )}
    </main>
  )
}

/** Access tokens, and how to connect Claude with one. Not for guests. */
function Tokens({ info }: Pick<Notices, 'info'>) {
  const tokens = useList(api.listTokens)
  const [dialog, setDialog] = useState<Dialog>()
  const close = () => setDialog(undefined)
  const commands = connectCommands()
  return (
    <>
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
    </>
  )
}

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
