import type { Pdf, Project, User } from '../lib/api'
import { documentName } from '../lib/format'
import { plainClick, routeUrl } from '../lib/route'
import type { Go } from '../hooks/useRoute'
import type { Theme } from '../hooks/useTheme'
import { MoonIcon, SidebarIcon, SunIcon } from '../components/icons'
import { Menu } from '../components/Menu'

/** A panel or layer that can be shown or hidden. */
export type Toggle = { on: boolean; toggle: () => void }

type Props = {
  library: Toggle
  /** Where you are: Home, a project, or a document in it. */
  place: { isHome: boolean; settings?: boolean; project?: Project; doc?: Pdf }
  go: Go
  /** Shown only when there's something to show them for. */
  ask?: Toggle
  extract?: Toggle
  notes?: Toggle & { count: number }
  blocks?: Toggle
  theme: { theme: Theme; toggle: () => void }
  account: { user: User; onSettings: () => void; onSignOut: () => void }
}

/** The bar above the page: the sidebar toggle, breadcrumbs, and the view toggles on the right. */
export function Titlebar({ library, place, go, ask, extract, notes, blocks, theme, account }: Props) {
  const dark = theme.theme === 'ink'
  return (
    <header className="titlebar">
      <button
        className="iconBtn ghost sidebarToggle"
        onClick={library.toggle}
        aria-pressed={library.on}
        aria-label={library.on ? 'Hide sidebar' : 'Show sidebar'}
        title={library.on ? 'Hide sidebar' : 'Show sidebar'}
      >
        <SidebarIcon />
      </button>
      <Breadcrumbs {...place} go={go} />
      <div className="actions">
        {ask && (
          <button
            className={'pill' + (ask.on ? ' on' : '')}
            onClick={ask.toggle}
            aria-pressed={ask.on}
            title={ask.on ? 'Hide Ask' : 'Find passages that answer a question  /'}
          >
            Ask
          </button>
        )}
        {extract && (
          <button
            className={'pill' + (extract.on ? ' on' : '')}
            onClick={extract.toggle}
            aria-pressed={extract.on}
            title={extract.on ? 'Hide Extract' : 'Pull values out of this document with a schema'}
          >
            Extract
          </button>
        )}
        {notes && (
          <button
            className={'pill' + (notes.on ? ' on' : '')}
            onClick={notes.toggle}
            aria-pressed={notes.on}
            title={notes.on ? 'Hide notes' : 'Show notes'}
          >
            Notes{notes.count > 0 && <span className="pillCount">{notes.count}</span>}
          </button>
        )}
        {blocks && (
          <button
            className={'pill' + (blocks.on ? ' on' : '')}
            onClick={blocks.toggle}
            title="Show the parts found on each page (turn off to select text)"
          >
            Blocks
          </button>
        )}
        {/* The icon shows the theme you switch to. */}
        <button
          className="iconBtn themeToggle"
          onClick={theme.toggle}
          aria-label={dark ? 'Switch to light theme' : 'Switch to dark theme'}
          title={dark ? 'Switch to light theme' : 'Switch to dark theme'}
        >
          {dark ? <SunIcon /> : <MoonIcon />}
        </button>
        <Menu
          label={`Account: ${account.user.name}`}
          title={`Signed in as ${account.user.name}`}
          triggerClass="iconBtn accountBtn"
          icon={<span className="avatar">{account.user.name.slice(0, 1).toUpperCase()}</span>}
          items={[
            { label: 'Settings', onSelect: account.onSettings },
            { label: 'Sign out', onSelect: account.onSignOut },
          ]}
        />
      </div>
    </header>
  )
}

/** Home / project / document. Every level but the last is a link (a real href, so it opens in a new tab too). */
function Breadcrumbs({ isHome, settings, project, doc, go }: Props['place'] & { go: Go }) {
  const link = (href: string, open: () => void, text: string) => (
    <a
      className="crumbLink"
      href={href}
      onClick={e => {
        if (plainClick(e)) {
          e.preventDefault()
          open()
        }
      }}
    >
      {text}
    </a>
  )
  return (
    <nav className="crumbs" aria-label="Breadcrumb">
      {isHome ? (
        <span className="current">Home</span>
      ) : (
        <>
          {link('/', () => go({}), 'Home')}
          {settings && (
            <>
              <span className="sep">/</span>
              <span className="current">Settings</span>
            </>
          )}
          {project && (
            <>
              <span className="sep">/</span>
              {doc ? (
                link(routeUrl({ projectId: project.id }), () => go({ projectId: project.id }), project.name)
              ) : (
                <span className="current">{project.name}</span>
              )}
            </>
          )}
        </>
      )}
      {doc && (
        <>
          <span className="sep">/</span>
          <span className="current">{documentName(doc.name)}</span>
        </>
      )}
    </nav>
  )
}
