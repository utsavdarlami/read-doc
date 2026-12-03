// What an admin sees of one person: their account, how much they use the server, and where from. Never what they read.
import { Modal } from '../../components/Dialogs'
import type { Person } from '../../lib/api'
import { agoPhrase, fileSize, longDate, plural } from '../../lib/format'

const VISITS_SHOWN = 8 // the latest; someone on the move collects many

export function PersonDialog({ person: p, onClose }: { person: Person; onClose: () => void }) {
  const facts: [string, string][] = [
    ['Email', p.email],
    ['Joined', longDate(p.created)],
    ['Last here', p.seen ? agoPhrase(p.seen) : 'Not yet'],
    ['Processed', `${plural(p.pages, 'page')} in the last 30 days`],
    ['Library', `${plural(p.projects, 'project')}, ${plural(p.documents, 'document')}, ${fileSize(p.bytes)}`],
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
              <span>{v.ip === 'local' ? 'This server or its private network' : v.ip}</span>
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
