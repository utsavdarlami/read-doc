// Whether visitors can make themselves guest accounts, and how much the guests use.
import { useState } from 'react'
import { serverSays } from '../hooks/useAction'
import type { Notices } from '../hooks/useNotice'
import * as admin from '../lib/api/admin'
import { plural } from '../lib/format'

type Props = { guests: admin.Guests; onChanged: (g: admin.Guests) => void } & Pick<Notices, 'info' | 'fail'>

export function GuestsPanel({ guests: g, onChanged, info, fail }: Props) {
  const [busy, setBusy] = useState(false)
  async function toggle() {
    setBusy(true)
    try {
      const now = await admin.setGuestsOpen(!g.open)
      onChanged(now)
      info(
        now.open ? 'Visitors can start as guests.' : 'No new guests. Those already here stay until their time is up.',
      )
    } catch (e) {
      fail(serverSays("Couldn't change that.")(e), e)
    } finally {
      setBusy(false)
    }
  }
  return (
    <section className="setPanel guestsPanel" aria-labelledby="guests-head">
      <div>
        <h2 id="guests-head">Guests</h2>
        <p>
          {g.open
            ? `Anyone who can open the app can start a guest account, which is deleted after ${plural(g.days, 'day')}.`
            : 'Off: only people you add can sign in.'}
        </p>
        <p className="guestsUse">
          {g.guests.toLocaleString()} of {plural(g.guests_max, 'guest')} · {g.pages_today.toLocaleString()} of{' '}
          {plural(g.pages_day, 'page')} today ·{' '}
          <span title={g.samples.join('\n')}>{plural(g.samples.length, 'sample document')}</span>
        </p>
      </div>
      <button
        className="switch"
        role="switch"
        aria-checked={g.open}
        aria-label="Let visitors in as guests"
        onClick={toggle}
        disabled={busy}
      >
        <i />
      </button>
    </section>
  )
}
