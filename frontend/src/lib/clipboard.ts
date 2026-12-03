/**
 * Puts `text` on the clipboard; throws if the browser refuses. navigator.clipboard exists only on https and localhost,
 * and the app is also opened over plain http (e.g. by machine name), so otherwise it runs the browser's copy command and
 * fills in the copy event, which works anywhere during a click. Captured on window first, so the selected block's own
 * ⌘C handler doesn't replace the text.
 */
export async function writeClipboard(text: string) {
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
