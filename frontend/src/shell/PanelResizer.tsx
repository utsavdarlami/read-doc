import { useLayoutEffect, useRef, useState } from 'react'
import { store, stored } from '../lib/storage'

const KEY = 'panelWidth'
const STEP = 32 // px, for the arrow keys
const WIDEST = 10_000 // more than there is: the CSS limits make it the most that fits

/** The width asked for, as a CSS variable: shell.css keeps it within limits, also when the window changes. */
function ask(width?: number) {
  const { style } = document.documentElement
  if (width === undefined) style.removeProperty('--panel-w')
  else style.setProperty('--panel-w', `${Math.max(0, Math.round(width))}px`)
}

/**
 * The edge between the paper and the panel beside it (Notes, Ask or Extract, which share one width): drag it, or use
 * the arrow keys; double-click for the usual width. Remembered per browser. Goes right before the panel. The width is
 * set outside React, so dragging doesn't redraw the app.
 */
export function PanelResizer() {
  const ref = useRef<HTMLDivElement>(null)
  const grab = useRef<number>(undefined) // while dragging: from the pointer to the panel's edge
  const [share, setShare] = useState(0) // of the space for paper and panel, in %: what screen readers say

  const panel = () => ref.current!.nextElementSibling as HTMLElement
  const measure = () => setShare(Math.round((100 * panel().offsetWidth) / ref.current!.parentElement!.offsetWidth))

  useLayoutEffect(() => {
    const width = Number(stored(KEY))
    if (width > 0) ask(width)
    measure()
  }, [])

  /** Remembers the width as it came out, within the limits. */
  function keep() {
    store(KEY, String(panel().offsetWidth))
    measure()
  }

  function reset() {
    ask()
    store(KEY, '')
    measure()
  }

  return (
    <div
      ref={ref}
      className="panelResizer"
      role="separator"
      aria-orientation="vertical"
      aria-label="Panel width"
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={share}
      tabIndex={0}
      title="Drag to resize, double-click to reset"
      onPointerDown={e => {
        if (e.button !== 0) return
        e.currentTarget.setPointerCapture(e.pointerId)
        grab.current = e.clientX - panel().getBoundingClientRect().left
      }}
      onPointerMove={e => {
        if (grab.current !== undefined) ask(panel().getBoundingClientRect().right - (e.clientX - grab.current))
      }}
      onLostPointerCapture={() => {
        if (grab.current === undefined) return
        grab.current = undefined
        keep()
      }}
      onDoubleClick={reset}
      onKeyDown={e => {
        const now = panel().offsetWidth
        const width = { ArrowLeft: now + STEP, ArrowRight: now - STEP, Home: 0, End: WIDEST }[e.key]
        if (width === undefined) return
        e.preventDefault()
        e.stopPropagation() // not the app's own shortcut
        ask(width)
        keep()
      }}
    />
  )
}
