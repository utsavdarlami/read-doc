import { useEffect, useId, useState } from 'react'
import { BrandMark } from '../../components/icons'
import { serverSays, useAction } from '../../hooks/useAction'
import { useTheme } from '../../hooks/useTheme'
import { getGuestOffer, signIn, type GuestOffer, type User } from '../../lib/api'
import { GuestForm } from './GuestForm'
import { PrivacyDialog } from './PrivacyDialog'

type Props = {
  /** checking: asking the server who this is; offline: it can't be reached; ended: a session just ran out;
   * deleted: they just deleted their account. */
  state: 'checking' | 'offline' | 'out' | 'ended' | 'deleted'
  onRetry: () => void
  onSignedIn: (user: User) => void
  /** The admin site signs in its own way, and says so. */
  admin?: { signIn: typeof signIn }
}

/** The sign-in screen. Whoever runs the server adds people (src/admin), and can let visitors in as guests. */
export function SignIn({ state, onRetry, onSignedIn, admin }: Props) {
  useTheme() // the chosen theme, before the app (which owns the toggle) is up
  const [login, setLogin] = useState('')
  const [password, setPassword] = useState('')
  const { busy, error, run } = useAction(() => {})
  const loginId = useId()
  const passwordId = useId()
  const errorId = useId()
  const [offer, setOffer] = useState<GuestOffer>() // until it's known, and if it can't be asked, there's no guest button
  const [asGuest, setAsGuest] = useState(false)
  const [privacy, setPrivacy] = useState(false)

  const asks = !admin && state !== 'checking' && state !== 'offline'
  useEffect(() => {
    if (!asks) return
    let live = true
    getGuestOffer().then(
      o => live && setOffer(o),
      () => {},
    )
    return () => {
      live = false
    }
  }, [asks])

  if (state === 'checking') return <main className="signIn" aria-busy="true" />

  return (
    <main className="signIn">
      <div className="signInCard">
        <div className="signInBrand">
          <BrandMark />
          Document Reader{admin && ' admin'}
        </div>
        {state === 'offline' ? (
          <>
            <h1>Can't reach the server</h1>
            <p className="signInLead">Check your connection, or try again in a moment.</p>
            <button className="pill primary signInSubmit" onClick={onRetry} autoFocus>
              Try again
            </button>
          </>
        ) : asGuest && offer ? (
          <GuestForm offer={offer} onSignedIn={onSignedIn} onBack={() => setAsGuest(false)} />
        ) : (
          <form
            onSubmit={e => {
              e.preventDefault()
              if (!login.trim() || !password || busy) return
              run(
                async () => onSignedIn(await (admin?.signIn ?? signIn)(login.trim(), password)),
                serverSays("Couldn't sign in. Try again."),
              )
            }}
          >
            <h1>Sign in</h1>
            <p className="signInLead">
              {state === 'ended'
                ? 'Your session ended. Sign in again to carry on where you were.'
                : state === 'deleted'
                  ? 'Your account and everything in it are deleted.'
                  : admin
                    ? 'To manage the people who use this server.'
                    : 'To your library.'}
            </p>
            <div className="field">
              <label htmlFor={loginId}>Name or email</label>
              <input
                id={loginId}
                value={login}
                onChange={e => setLogin(e.target.value)}
                autoComplete="username"
                autoCapitalize="none"
                spellCheck={false}
                required
                autoFocus
                aria-invalid={!!error || undefined}
                aria-describedby={error ? errorId : undefined}
              />
            </div>
            <div className="field">
              <label htmlFor={passwordId}>Password</label>
              <input
                id={passwordId}
                type="password"
                value={password}
                onChange={e => setPassword(e.target.value)}
                autoComplete="current-password"
                required
                aria-invalid={!!error || undefined}
                aria-describedby={error ? errorId : undefined}
              />
            </div>
            {error && (
              <p id={errorId} className="formError" role="alert">
                {error}
              </p>
            )}
            <button type="submit" className="pill primary signInSubmit" disabled={busy || !login.trim() || !password}>
              {busy ? 'Signing in…' : 'Sign in'}
            </button>
            {offer?.open ? (
              <>
                <p className="signInOr">No account?</p>
                <button type="button" className="pill signInOther" onClick={() => setAsGuest(true)}>
                  Continue as guest
                </button>
              </>
            ) : (
              offer && <p className="signInHint">No account yet? Ask whoever runs this server to add you.</p>
            )}
          </form>
        )}
        {asks && (
          <p className="signInPrivacy">
            Your documents are stored on this server, and other users can't see them.{' '}
            <button type="button" className="linkBtn" onClick={() => setPrivacy(true)}>
              Privacy
            </button>
          </p>
        )}
      </div>
      {privacy && <PrivacyDialog offer={offer} onClose={() => setPrivacy(false)} />}
    </main>
  )
}
