import { Modal } from '../../components/Dialogs'
import type { GuestOffer } from '../../lib/api'
import { plural } from '../../lib/format'

/** What happens to what people put in, in plain words. Keep it true: it changes when what the server keeps does
 * (backend/app/features/accounts: activity.py for addresses, guests.py for when guests end). */
export function PrivacyDialog({ offer, onClose }: { offer?: GuestOffer; onClose: () => void }) {
  return (
    <Modal
      title="Privacy"
      wide
      onClose={onClose}
      busy={false}
      onSubmit={onClose}
      actions={
        <button type="submit" className="pill primary" data-autofocus>
          Close
        </button>
      }
    >
      <dl className="privacy">
        <dt>Your documents</dt>
        <dd>
          Your documents, notes and questions are stored and processed on one home server. They aren't sent to an
          outside AI service, and other users can't see them.
        </dd>
        <dt>Who could see them</dt>
        <dd>
          The person who runs the server has access to the files on it. Over the internet, your connection passes
          through Cloudflare, which can see what is sent. Please don't upload anything very sensitive.
        </dd>
        <dt>What else is kept</dt>
        <dd>
          Your name, your email if you gave one, how many pages you use and, for about 30 days, the IP addresses you
          connect from. There are no ads or trackers, and the only cookie keeps you signed in.
        </dd>
        <dt>Deleting it</dt>
        <dd>
          You can delete your account in Settings at any time, with everything in it.
          {offer?.open && ` Guest accounts are deleted after ${plural(offer.days, 'day')}.`} There are no backups, so
          keep your own copy of anything you need.
        </dd>
      </dl>
    </Modal>
  )
}
