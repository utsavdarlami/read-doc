import { useEffect, useRef, useState } from 'react'
import { labelOf, type Block } from './api'
import { CheckIcon, CloseIcon, CopyIcon } from './icons'

/** The selected block: what it is, its text, and its reference to copy into notes. Remount per block (key). */
export function RefCard({ block, onClose }: { block: Block; onClose: () => void }) {
  const [copy, setCopy] = useState<'idle' | 'copied' | 'failed'>('idle')
  const timer = useRef<number>(undefined)
  const ref = `@[${block.id}]`

  useEffect(() => () => clearTimeout(timer.current), [])

  async function copyRef() {
    try {
      await navigator.clipboard.writeText(ref)
      setCopy('copied')
    } catch {
      setCopy('failed') // clipboard blocked by the browser
    }
    clearTimeout(timer.current)
    timer.current = window.setTimeout(() => setCopy('idle'), 1800)
  }

  return (
    <section className="refCard" aria-label="Selected block">
      <div className="refHead">
        <span className="refTag" data-label={block.label}>{labelOf(block.label)}</span>
        <span className="refPage">Page {block.page}</span>
        <button className="iconBtn sm" onClick={onClose} aria-label="Clear selection" title="Clear selection"><CloseIcon /></button>
      </div>
      <p className={'refText' + (block.text ? '' : ' none')}>{block.text || (/picture|chart/.test(block.label) ? "Figures don't have text yet." : 'This block has no text.')}</p>
      <div className="refFoot">
        <span className="refId" title="Paste this into notes to link back to the block">{ref}</span>
        <button className="pill sm" onClick={copyRef} aria-live="polite">
          {copy === 'copied' ? <><CheckIcon /> Copied</> : copy === 'failed' ? "Couldn't copy" : <><CopyIcon /> Copy reference</>}
        </button>
      </div>
    </section>
  )
}
