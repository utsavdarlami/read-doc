// Everyone who can sign in: totals, then a table to sort, with what can be done about each of them in its menu.
import { useState } from 'react'
import { ConfirmDialog } from '../components/Dialogs'
import { Failed, Skeleton } from '../components/ListStates'
import { Menu } from '../components/Menu'
import { useList } from '../hooks/useList'
import type { Notices } from '../hooks/useNotice'
import * as admin from '../lib/api/admin'
import type { Person } from '../lib/api/admin'
import { agoPhrase, fileSize, longDate, plural } from '../lib/format'
import { GuestsPanel } from './Guests'
import { AddPersonDialog, PageLimitDialog, PersonDialog, SetPasswordDialog, StorageLimitDialog } from './UserDialogs'
import { allowance, full, hereThisWeek, MB, overLimit, placeOf } from './visits'

type Props = { me: string } & Pick<Notices, 'info' | 'fail'>

type PersonDialogKind =
  | 'details'
  | 'pageLimit'
  | 'storageLimit'
  | 'resetPages'
  | 'setPassword'
  | 'signOut'
  | 'suspend'
  | 'remove'
/** One item in a list, so it loads, fails and retries as the users do. */
const loadGuests = () => admin.getGuests().then(g => [g])

type Dialog = { kind: 'addPerson' } | { kind: PersonDialogKind; person: Person }

export function Users({ me, info, fail }: Props) {
  const users = useList(admin.listPeople)
  const guests = useList(loadGuests)
  const [dialog, setDialog] = useState<Dialog>()
  const close = () => setDialog(undefined)

  async function setSuspended(p: Person, suspended: boolean) {
    await admin.setSuspended(p.id, suspended)
    const since = suspended ? new Date().toISOString().slice(0, 19).replace('T', ' ') : null
    users.setItems(ps => ps.map(x => (x.id === p.id ? { ...x, suspended: since } : x)))
    info(suspended ? `Suspended ${p.name}.` : `${p.name} can use the app again.`)
  }

  return (
    <main className="home">
      <div className="homeInner">
        <header className="homeHero adminHero">
          <div>
            <h1>Users</h1>
            <p>Who can sign in, how much they use this server, and where from. Never what they read.</p>
          </div>
          <div className="adminActions">
            <button
              className="pill"
              onClick={() => {
                users.reload()
                guests.reload()
              }}
            >
              Refresh
            </button>
            <button className="pill primary" onClick={() => setDialog({ kind: 'addPerson' })}>
              Add user
            </button>
          </div>
        </header>

        {guests.items === 'failed' ? (
          <Failed what="the guests" onRetry={guests.reload} />
        ) : (
          guests.items && (
            <GuestsPanel guests={guests.items[0]} onChanged={g => guests.setItems(() => [g])} info={info} fail={fail} />
          )
        )}
        {users.items === undefined ? (
          <Skeleton />
        ) : users.items === 'failed' ? (
          <Failed what="the users" onRetry={users.reload} />
        ) : (
          <>
            <Totals users={users.items} />
            <UserTable
              users={users.items}
              me={me}
              onOpen={(kind, person) => setDialog({ kind, person })}
              onUnsuspend={p => setSuspended(p, false).catch(e => fail(`Couldn't let ${p.name} back in.`, e))}
            />
          </>
        )}
      </div>

      {dialog?.kind === 'addPerson' && (
        <AddPersonDialog
          onAdded={p => {
            users.setItems(ps => [...ps, p])
            info(
              `Added ${p.name}, ${p.page_limit === null ? 'with no page limit' : `with ${plural(p.page_limit, 'page')} a month`}.`,
            )
          }}
          onClose={close}
        />
      )}
      {dialog?.kind === 'pageLimit' && (
        <PageLimitDialog
          person={dialog.person}
          onDone={limit => {
            users.setItems(ps => ps.map(p => (p.id === dialog.person.id ? { ...p, page_limit: limit } : p)))
            info(
              limit === null
                ? `${dialog.person.name} has no page limit.`
                : `${dialog.person.name} gets ${allowance(dialog.person, limit)}.`,
            )
          }}
          onClose={close}
        />
      )}
      {dialog?.kind === 'storageLimit' && (
        <StorageLimitDialog
          person={dialog.person}
          onDone={mb => {
            users.setItems(ps => ps.map(p => (p.id === dialog.person.id ? { ...p, storage_limit: mb } : p)))
            info(
              mb === null
                ? `${dialog.person.name} has no storage limit.`
                : `${dialog.person.name} can store ${fileSize(mb * MB)}.`,
            )
          }}
          onClose={close}
        />
      )}
      {dialog?.kind === 'resetPages' && (
        <ConfirmDialog
          title={`Reset ${dialog.person.name}'s pages?`}
          confirmLabel="Reset pages"
          busyLabel="Resetting…"
          failure={`Couldn't reset ${dialog.person.name}'s pages.`}
          danger={false}
          onClose={close}
          onConfirm={async () => {
            await admin.resetPages(dialog.person.id)
            users.setItems(ps => ps.map(p => (p.id === dialog.person.id ? { ...p, pages: 0 } : p)))
            info(`${dialog.person.name} has all ${plural(dialog.person.page_limit ?? 0, 'page')} again.`)
          }}
        >
          They've used {dialog.person.pages.toLocaleString()} of {plural(dialog.person.page_limit ?? 0, 'page')}
          {dialog.person.guest_until ? '' : ' this month'}. This sets it back to 0. Their limit stays the same.
        </ConfirmDialog>
      )}
      {dialog?.kind === 'setPassword' && (
        <SetPasswordDialog
          person={dialog.person}
          onDone={() => info(`Set ${dialog.person.name}'s password.`)}
          onClose={close}
        />
      )}
      {dialog?.kind === 'details' && <PersonDialog person={dialog.person} onClose={close} />}
      {dialog?.kind === 'signOut' && (
        <ConfirmDialog
          title={`Sign ${dialog.person.name} out everywhere?`}
          confirmLabel="Sign out"
          busyLabel="Signing out…"
          failure={`Couldn't sign ${dialog.person.name} out.`}
          onClose={close}
          onConfirm={async () => {
            await admin.signOutPerson(dialog.person.id)
            info(`Signed ${dialog.person.name} out everywhere.`)
          }}
        >
          Every browser is signed out and their access tokens are revoked, so Claude and other agents stop too. They can
          sign in again with their password.
        </ConfirmDialog>
      )}
      {dialog?.kind === 'suspend' && (
        <ConfirmDialog
          title={`Suspend ${dialog.person.name}?`}
          confirmLabel="Suspend"
          busyLabel="Suspending…"
          failure={`Couldn't suspend ${dialog.person.name}.`}
          onClose={close}
          onConfirm={() => setSuspended(dialog.person, true)}
        >
          They can't use the app or their access tokens, and their waiting documents stop. Their library is kept, and
          you can let them back in at any time.
        </ConfirmDialog>
      )}
      {dialog?.kind === 'remove' && (
        <ConfirmDialog
          title={`Remove ${dialog.person.name}?`}
          confirmLabel="Remove"
          busyLabel="Removing…"
          failure={`Couldn't remove ${dialog.person.name}.`}
          onClose={close}
          onConfirm={async () => {
            await admin.removePerson(dialog.person.id)
            users.setItems(ps => ps.filter(p => p.id !== dialog.person.id))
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

function Totals({ users }: { users: Person[] }) {
  const sum = (of: (p: Person) => number) => users.reduce((n, p) => n + of(p), 0)
  const tiles = [
    ['Users', users.length.toLocaleString()],
    ['Here this week', hereThisWeek(users).toLocaleString()],
    ['Pages this month', sum(p => p.pages).toLocaleString()],
    ['Storage', fileSize(sum(p => p.bytes))],
  ]
  return (
    <dl className="setPanel tiles">
      {tiles.map(([label, value]) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  )
}

type SortKey = 'name' | 'seen' | 'pages' | 'bytes'
const COLUMNS: { key: SortKey | 'from'; label: string; number?: boolean }[] = [
  { key: 'name', label: 'User' },
  { key: 'seen', label: 'Last here' },
  { key: 'from', label: 'From' },
  { key: 'pages', label: 'Pages this month', number: true },
  { key: 'bytes', label: 'Storage', number: true },
]

/** Smallest first; someone who was never here comes before everyone who was. */
const compare = (key: SortKey) => (a: Person, b: Person) =>
  key === 'name'
    ? a.name.localeCompare(b.name)
    : key === 'seen'
      ? (a.seen ?? '').localeCompare(b.seen ?? '')
      : a[key] - b[key]

function UserTable(props: {
  users: Person[]
  me: string
  onOpen: (dialog: PersonDialogKind, p: Person) => void
  onUnsuspend: (p: Person) => void
}) {
  const { users, me, onOpen, onUnsuspend } = props
  const [sort, setSort] = useState<{ key: SortKey; down: boolean }>({ key: 'seen', down: true })
  const sorted = [...users].sort(compare(sort.key))
  if (sort.down) sorted.reverse()
  // Names start from A; times and amounts from the most.
  const sortBy = (key: SortKey) => setSort(s => ({ key, down: s.key === key ? !s.down : key !== 'name' }))

  return (
    <div className="setPanel tableScroll">
      <table className="userTable">
        <thead>
          <tr>
            {COLUMNS.map(({ key, label, number }) => (
              <th
                key={key}
                className={number ? 'number' : undefined}
                aria-sort={sort.key !== key ? undefined : sort.down ? 'descending' : 'ascending'}
              >
                {key === 'from' ? (
                  label
                ) : (
                  <button onClick={() => sortBy(key)}>
                    {label}
                    <span aria-hidden="true">{sort.key === key ? (sort.down ? ' ↓' : ' ↑') : ''}</span>
                  </button>
                )}
              </th>
            ))}
            <th>
              <span className="srOnly">Actions</span>
            </th>
          </tr>
        </thead>
        <tbody>
          {sorted.map(p => (
            <tr key={p.id}>
              <td>
                <span className="setRowName">
                  <button className="userName" onClick={() => onOpen('details', p)}>
                    {p.name}
                  </button>
                  {p.id === me && <span className="tag">You</span>}
                  {p.admin && <span className="tag">Admin</span>}
                  {p.guest_until && <span className="tag">Guest</span>}
                  {p.suspended && <span className="tag warn">Suspended</span>}
                </span>
                <span className="setRowMeta">{p.guest_until ? `Until ${longDate(p.guest_until)}` : p.email}</span>
              </td>
              <td>{p.seen ? agoPhrase(p.seen) : 'Never'}</td>
              <td>
                {p.visits.length ? placeOf(p.visits[0]) : '–'}
                {p.visits.length > 1 && <span className="moreVisits"> +{p.visits.length - 1}</span>}
              </td>
              <td className="number">
                <span className={overLimit(p) ? 'usedUp' : undefined}>{p.pages.toLocaleString()}</span>
                <span className="ofLimit">
                  {' '}
                  {p.page_limit === null ? 'no limit' : `of ${p.page_limit.toLocaleString()}`}
                </span>
              </td>
              <td className="number">
                <span className={full(p) ? 'usedUp' : undefined}>{fileSize(p.bytes)}</span>
                <span className="ofLimit">
                  {' '}
                  {p.storage_limit === null ? 'no limit' : `of ${fileSize(p.storage_limit * MB)}`}
                </span>
              </td>
              <td>
                <Menu
                  label={`Actions for ${p.name}`}
                  items={[
                    { label: 'Details…', onSelect: () => onOpen('details', p) },
                    { label: 'Page limit…', onSelect: () => onOpen('pageLimit', p) },
                    { label: 'Storage limit…', onSelect: () => onOpen('storageLimit', p) },
                    ...(p.page_limit === null
                      ? []
                      : [{ label: 'Reset pages…', onSelect: () => onOpen('resetPages', p) }]),
                    ...(p.id === me
                      ? []
                      : [
                          { label: 'Set password…', onSelect: () => onOpen('setPassword', p) },
                          { label: 'Sign out everywhere…', onSelect: () => onOpen('signOut', p) },
                          p.suspended
                            ? { label: 'Let back in', onSelect: () => onUnsuspend(p) }
                            : { label: 'Suspend…', onSelect: () => onOpen('suspend', p) },
                          { label: 'Remove…', danger: true, onSelect: () => onOpen('remove', p) },
                        ]),
                  ]}
                />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
