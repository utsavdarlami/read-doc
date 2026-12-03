// Who is using the app. Until someone is signed in, the sign-in screen stands in for the whole app; each user gets
// a fresh App (keyed by their id), so nothing of one person's library lingers on screen for the next.
import { useEffect, useState } from 'react'
import App from '../../App'
import { getMe, SIGNED_OUT, unreachable, type User } from '../../lib/api'
import { SignIn } from './SignIn'

type State =
  | { status: 'checking' }
  | { status: 'offline' }
  | { status: 'out' }
  /** They were signed in a moment ago: the session expired or was ended elsewhere. */
  | { status: 'ended' }
  /** They just deleted their account. */
  | { status: 'deleted' }
  | { status: 'in'; user: User }

export function Session() {
  const [state, setState] = useState<State>({ status: 'checking' })
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let live = true
    getMe()
      .then(user => live && setState({ status: 'in', user }))
      .catch(e => live && setState(unreachable(e) ? { status: 'offline' } : { status: 'out' }))
    return () => {
      live = false
    }
  }, [attempt])

  // Any request answered 401 means the session is over: back to signing in, where you were.
  useEffect(() => {
    const ended = () => setState(s => (s.status === 'in' ? { status: 'ended' } : s))
    addEventListener(SIGNED_OUT, ended)
    return () => removeEventListener(SIGNED_OUT, ended)
  }, [])

  if (state.status === 'in')
    return (
      <App
        key={state.user.id}
        user={state.user}
        onSignedOut={deleted => setState({ status: deleted ? 'deleted' : 'out' })}
      />
    )
  return (
    <SignIn
      state={state.status}
      onRetry={() => {
        setState({ status: 'checking' })
        setAttempt(n => n + 1)
      }}
      onSignedIn={user => setState({ status: 'in', user })}
    />
  )
}
