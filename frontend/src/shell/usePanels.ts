import { useStoredState } from '../lib/storage'

/** The width below which a side panel covers the paper instead of sitting beside it. Keep in step with responsive.css. */
export const PANEL_COVERS_PAPER = '(max-width: 1100px)'

/**
 * Which panel sits beside the paper: notes, Ask or Extract, one at a time; opening one hides the others. Each one's
 * open state is remembered per browser. Extract needs an open document, Ask a known project, notes a loaded document.
 */
export function usePanels({
  projectKnown,
  hasOpen,
  hasDoc,
}: {
  projectKnown: boolean
  hasOpen: boolean
  hasDoc: boolean
}) {
  const [notesOpen, setNotesOpen] = useStoredState('notesOpen', raw => raw !== 'false')
  const [askOpen, setAskOpen] = useStoredState('askOpen', raw => raw === 'true')
  const [extractOpen, setExtractOpen] = useStoredState('extractOpen', raw => raw === 'true')

  const extractShown = extractOpen && projectKnown && hasOpen
  const askShown = askOpen && projectKnown && !extractShown
  const notesShown = hasDoc && notesOpen && !askShown && !extractShown

  const showNotes = () => {
    setNotesOpen(true)
    setAskOpen(false)
    setExtractOpen(false)
  }
  const showAsk = (on: boolean) => {
    setAskOpen(on)
    if (on) setExtractOpen(false)
  }
  const showExtract = (on: boolean) => {
    setExtractOpen(on)
    if (on) setAskOpen(false)
  }

  return {
    notesShown,
    askShown,
    extractShown,
    panelShown: notesShown || askShown || extractShown,
    showNotes,
    showAsk,
    showExtract,
    /** The titlebar's notes button: brings notes back over Ask or Extract, otherwise opens or closes them. */
    toggleNotes: () => (askShown || extractShown ? showNotes() : setNotesOpen(v => !v)),
    closeNotes: () => setNotesOpen(false),
    closeAsk: () => setAskOpen(false),
    closeExtract: () => setExtractOpen(false),
  }
}

export type Panels = ReturnType<typeof usePanels>
