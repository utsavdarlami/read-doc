import { useState } from 'react'
import { Field, Problem } from '../../components/Form'
import { serverSays, useAction } from '../../hooks/useAction'
import { joinAsGuest, NAME_PATTERN, PASSWORD_MIN, type GuestOffer, type User } from '../../lib/api'
import { plural } from '../../lib/format'

type Props = { offer: GuestOffer; onSignedIn: (user: User) => void; onBack: () => void }

/** A visitor makes themselves a guest account: they pick a name and a password, and are in. */
export function GuestForm({ offer, onSignedIn, onBack }: Props) {
  const [name, setName] = useState('')
  const [password, setPassword] = useState('')
  const { busy, error, run } = useAction(() => {})
  const ready = new RegExp(`^${NAME_PATTERN}$`).test(name) && password.length >= PASSWORD_MIN
  return (
    <form
      onSubmit={e => {
        e.preventDefault()
        if (ready && !busy)
          run(async () => onSignedIn(await joinAsGuest(name, password)), serverSays("Couldn't start. Try again."))
      }}
    >
      <h1>Continue as guest</h1>
      <p className="signInLead">
        A library of your own for {plural(offer.days, 'day')}
        {offer.samples > 0 && `, with ${plural(offer.samples, 'sample document')} to try`}. You can add{' '}
        {plural(offer.pages, 'page')} of your own documents.
      </p>
      <Field
        label="Pick a name"
        value={name}
        onChange={e => setName(e.target.value)}
        pattern={NAME_PATTERN}
        maxLength={40}
        autoComplete="username"
        autoCapitalize="none"
        hint="2 or more letters, digits, '.', '_' or '-'."
        required
        autoFocus
      />
      <Field
        label="Pick a password"
        type="password"
        value={password}
        onChange={e => setPassword(e.target.value)}
        minLength={PASSWORD_MIN}
        autoComplete="new-password"
        hint={`At least ${PASSWORD_MIN} characters. You need both to come back.`}
        required
      />
      <Problem error={error} />
      <button type="submit" className="pill primary signInSubmit" disabled={busy || !ready}>
        {busy ? 'Setting up your library…' : 'Start reading'}
      </button>
      <button type="button" className="pill signInOther" onClick={onBack} disabled={busy}>
        Back to sign in
      </button>
      <p className="signInHint">
        Other visitors can't see your library. It is deleted after {plural(offer.days, 'day')}, with everything in it.
        Whoever runs this server sees your name, your IP address and how many pages you use.
      </p>
    </form>
  )
}
