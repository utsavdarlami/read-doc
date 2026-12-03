import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { MoreIcon } from './icons'

export type MenuItem = { label: string; danger?: boolean; onSelect: () => void }

type Props = {
  /** Accessible name of the trigger, e.g. "Actions for Retrieval documents". */
  label: string
  items: MenuItem[]
  triggerClass?: string
  /** What the trigger shows (default ⋯) and its tooltip. */
  icon?: React.ReactNode
  title?: string
}

const ITEM_HEIGHT = 36 // roughly; used to decide whether to open upwards

/**
 * A "more actions" button with a dropdown menu. Fixed-positioned from the trigger's rect so it isn't clipped by
 * scrolling lists, and a popover so that holds inside an element with a transform too (a project card on hover), which
 * position: fixed would otherwise be measured from. Arrow keys move between items; Esc, Tab, scrolling or a click
 * outside closes it.
 */
export function Menu({
  label,
  items,
  triggerClass = 'iconBtn sm',
  icon = <MoreIcon />,
  title = 'More actions',
}: Props) {
  const [pos, setPos] = useState<React.CSSProperties>()
  const trigger = useRef<HTMLButtonElement>(null)
  const menu = useRef<HTMLDivElement>(null)
  const open = !!pos

  function toggle() {
    if (open) return setPos(undefined)
    const r = trigger.current!.getBoundingClientRect()
    const [above, below] = [r.top - 12, window.innerHeight - r.bottom - 12]
    const up = items.length * ITEM_HEIGHT + 8 > below && above > below
    setPos({
      right: window.innerWidth - r.right,
      maxHeight: up ? above : below, // it scrolls in a window too short for it
      ...(up ? { bottom: window.innerHeight - r.top + 4 } : { top: r.bottom + 4 }),
    })
  }

  function close(refocus: boolean) {
    setPos(undefined)
    if (refocus) trigger.current?.focus()
  }

  useLayoutEffect(() => {
    if (open) menu.current?.showPopover()
  }, [open])

  useEffect(() => {
    if (!open) return
    menu.current?.querySelector<HTMLElement>('[role=menuitem]')?.focus()
    const outside = (e: PointerEvent) => {
      if (!menu.current?.contains(e.target as Node) && !trigger.current?.contains(e.target as Node)) setPos(undefined)
    }
    const dismiss = (e: Event) => {
      if (e.target !== menu.current) setPos(undefined)
    }
    document.addEventListener('pointerdown', outside)
    window.addEventListener('resize', dismiss)
    document.addEventListener('scroll', dismiss, true) // any scroll would leave the menu floating in the wrong place
    return () => {
      document.removeEventListener('pointerdown', outside)
      window.removeEventListener('resize', dismiss)
      document.removeEventListener('scroll', dismiss, true)
    }
  }, [open])

  function onKeyDown(e: React.KeyboardEvent) {
    const els = [...menu.current!.querySelectorAll<HTMLElement>('[role=menuitem]')]
    const i = els.indexOf(document.activeElement as HTMLElement)
    if (e.key === 'ArrowDown') {
      e.preventDefault()
      els[(i + 1) % els.length].focus()
    } else if (e.key === 'ArrowUp') {
      e.preventDefault()
      els[(i - 1 + els.length) % els.length].focus()
    } else if (e.key === 'Home') {
      e.preventDefault()
      els[0].focus()
    } else if (e.key === 'End') {
      e.preventDefault()
      els[els.length - 1].focus()
    } else if (e.key === 'Escape') {
      e.preventDefault()
      close(true)
    } else if (e.key === 'Tab') close(false)
  }

  return (
    <>
      <button
        ref={trigger}
        className={triggerClass + ' menuTrigger'}
        onClick={toggle}
        aria-label={label}
        title={title}
        aria-haspopup="menu"
        aria-expanded={open}
        data-open={open || undefined}
      >
        {icon}
      </button>
      {open && (
        <div
          ref={menu}
          popover="manual"
          className="menu"
          role="menu"
          aria-label={label}
          style={pos}
          onKeyDown={onKeyDown}
        >
          {items.map(item => (
            <button
              key={item.label}
              role="menuitem"
              tabIndex={-1}
              className={item.danger ? 'danger' : undefined}
              onClick={() => {
                close(false)
                item.onSelect()
              }}
            >
              {item.label}
            </button>
          ))}
        </div>
      )}
    </>
  )
}
