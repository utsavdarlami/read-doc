import { useEffect, useRef, useState } from 'react'
import type { Block } from '../../lib/api'
import { labelOf } from '../../lib/format'
import { CheckIcon, CloseIcon, CopyIcon } from '../../components/icons'

type What = 'text' | 'ref'

/**
 * Puts `text` on the clipboard. navigator.clipboard exists only on https and localhost, and the app is also opened over
 * plain http (e.g. by machine name), so otherwise it runs the browser's copy command and fills in the copy event,
 * which works anywhere during a click. Captured on window first, so the card's own ⌘C handler doesn't replace the text.
 */
async function writeClipboard(text: string) {
  if (navigator.clipboard && isSecureContext) return navigator.clipboard.writeText(text)
  const fill = (e: ClipboardEvent) => {
    e.stopImmediatePropagation()
    e.preventDefault()
    e.clipboardData?.setData('text/plain', text)
  }
  addEventListener('copy', fill, { capture: true, once: true })
  try {
    if (!document.execCommand('copy')) throw new Error('copy was refused')
  } finally {
    removeEventListener('copy', fill, { capture: true })
  }
}
type Copy = { what: What; ok: boolean }

/**
 * The selected block: what it is, its text, and buttons to copy the text or its reference (to paste into notes).
 * ⌘/Ctrl+C copies the text too, unless some text is selected, which copies as usual. Remount per block (key).
 */
export function RefCard({ block, onClose }: { block: Block; onClose: () => void }) {
  const [copy, setCopy] = useState<Copy>()
  const timer = useRef<number>(undefined)
  const ref = `@[${block.id}]`

  function flash(c: Copy) {
    setCopy(c)
    clearTimeout(timer.current)
    timer.current = window.setTimeout(() => setCopy(undefined), 1800)
  }
  useEffect(() => () => clearTimeout(timer.current), [])

  async function copyOut(what: What) {
    try {
      await writeClipboard(what === 'text' ? block.text : ref)
      flash({ what, ok: true })
    } catch {
      flash({ what, ok: false }) // clipboard blocked by the browser
    }
  }

  // ⌘/Ctrl+C with nothing selected copies the block's text. A real text selection, or a field being edited, keeps the native copy.
  useEffect(() => {
    if (!block.text) return
    function onCopy(e: ClipboardEvent) {
      const sel = getSelection()
      if (
        (sel && !sel.isCollapsed) ||
        (e.target as HTMLElement | null)?.closest?.('input, textarea, [contenteditable]')
      )
        return
      e.preventDefault()
      e.clipboardData?.setData('text/plain', block.text)
      flash({ what: 'text', ok: true })
    }
    document.addEventListener('copy', onCopy)
    return () => document.removeEventListener('copy', onCopy)
  }, [block.text])

  const label = (what: What, idle: string) =>
    // Labels sit in spans: a bare text node swapped in beside the icon can be laid out at zero width (Firefox).
    copy?.what !== what ? (
      <>
        <CopyIcon />
        <span>{idle}</span>
      </>
    ) : copy.ok ? (
      <>
        <CheckIcon />
        <span>Copied</span>
      </>
    ) : (
      <span>Couldn't copy</span>
    )

  return (
    <section className="refCard" aria-label="Selected block">
      <div className="refHead">
        <span className="tag refTag" data-label={block.label}>
          {labelOf(block.label)}
        </span>
        <span className="refPage">Page {block.page}</span>
        <button className="iconBtn sm" onClick={onClose} aria-label="Clear selection" title="Clear selection">
          <CloseIcon />
        </button>
      </div>
      <p className={'refText' + (block.text ? '' : ' none')}>
        {block.text || (/picture|chart/.test(block.label) ? "Figures don't have text yet." : 'This block has no text.')}
      </p>
      <div className="refFoot">
        <span className="refId" title="Paste this into notes to link back to the block">
          {ref}
        </span>
        <div className="refActions" aria-live="polite">
          {block.text && (
            <button className="pill sm" onClick={() => copyOut('text')} title="Copy the block's text (⌘C / Ctrl+C)">
              {label('text', 'Copy text')}
            </button>
          )}
          <button className="pill sm" onClick={() => copyOut('ref')} title="Copy a reference to paste into notes">
            {label('ref', 'Copy reference')}
          </button>
        </div>
      </div>
    </section>
  )
}
