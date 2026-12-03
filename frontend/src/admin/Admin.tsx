import { useEffect, useState } from 'react'
import { BrandMark, MoonIcon, SunIcon } from '../components/icons'
import { Menu } from '../components/Menu'
import { NoticeToast } from '../components/NoticeToast'
import { SignIn } from '../features/account/SignIn'
import { useNotice } from '../hooks/useNotice'
import { useTheme } from '../hooks/useTheme'
import { getMe, SIGNED_OUT, signOut, unreachable, type User } from '../lib/api'
import { signInAdmin } from '../lib/api/admin'
import { Users } from './Users'

type State = { status: 'checking' | 'offline' | 'out' | 'ended' } | { status: 'in'; user: User }

/** The whole site: signing in, then the users. Someone signed in who isn't an admin gets the sign-in screen too. */
export function Admin() {
  const [state, setState] = useState<State>({ status: 'checking' })
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let live = true
    getMe()
      .then(user => live && setState(user.admin ? { status: 'in', user } : { status: 'out' }))
      .catch(e => live && setState({ status: unreachable(e) ? 'offline' : 'out' }))
    return () => {
      live = false
    }
  }, [attempt])

  useEffect(() => {
    const ended = () => setState(s => (s.status === 'in' ? { status: 'ended' } : s))
    addEventListener(SIGNED_OUT, ended)
    return () => removeEventListener(SIGNED_OUT, ended)
  }, [])

  if (state.status !== 'in')
    return (
      <SignIn
        state={state.status}
        admin={{ signIn: signInAdmin }}
        onRetry={() => {
          setState({ status: 'checking' })
          setAttempt(n => n + 1)
        }}
        onSignedIn={user => setState({ status: 'in', user })}
      />
    )
  return <Site user={state.user} onSignedOut={() => setState({ status: 'out' })} />
}

function Site({ user, onSignedOut }: { user: User; onSignedOut: () => void }) {
  const { theme, toggle } = useTheme()
  const { notice, dismiss, info, fail } = useNotice()
  const other = theme === 'ink' ? 'Switch to light theme' : 'Switch to dark theme'
  return (
    <div className="app">
      <div className="main">
        <header className="titlebar">
          <div className="adminBrand">
            <BrandMark />
            Document Reader admin
          </div>
          <div className="actions">
            <button className="iconBtn themeToggle" onClick={toggle} aria-label={other} title={other}>
              {theme === 'ink' ? <SunIcon /> : <MoonIcon />}
            </button>
            <Menu
              label={`Account: ${user.name}`}
              title={`Signed in as ${user.name}`}
              triggerClass="iconBtn accountBtn"
              icon={<span className="avatar">{user.name.slice(0, 1).toUpperCase()}</span>}
              items={[
                {
                  label: 'Sign out',
                  onSelect: () => signOut().then(onSignedOut, e => fail("Couldn't sign out.", e)),
                },
              ]}
            />
          </div>
        </header>
        <Users me={user.id} info={info} fail={fail} />
      </div>
      <div className="floating adminFloating">{notice && <NoticeToast notice={notice} onDismiss={dismiss} />}</div>
    </div>
  )
}
