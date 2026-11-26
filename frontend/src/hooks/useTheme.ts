import { useEffect, useState } from 'react'
import { store, stored } from '../lib/storage'

/** Marginalia (light) or Ink (dark). See design/themes.html. */
export type Theme = 'marginalia' | 'ink'

/** The theme: the one chosen last in this browser, or else the system's. Set on <html data-theme>. */
export function useTheme() {
  const [theme, setTheme] = useState<Theme>(() =>
    stored('theme') === 'ink' || stored('theme') === 'marginalia'
      ? (stored('theme') as Theme)
      : matchMedia('(prefers-color-scheme: dark)').matches
        ? 'ink'
        : 'marginalia',
  )

  useEffect(() => {
    document.documentElement.dataset.theme = theme
  }, [theme])

  /** Switches theme and remembers the choice (until then, the system's is followed). */
  const toggle = () =>
    setTheme(t => {
      const next = t === 'ink' ? 'marginalia' : 'ink'
      store('theme', next)
      return next
    })
  return { theme, toggle }
}
