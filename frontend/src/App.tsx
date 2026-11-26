import { useEffect, useMemo, useRef, useState } from 'react'
// The legacy build: same API, plus polyfills for browsers a year or two old (the modern one needs e.g.
// Map.prototype.getOrInsertComputed, and pages with images, like scanned receipts, render blank without it).
import { getDocument, GlobalWorkerOptions, type PDFDocumentProxy } from 'pdfjs-dist/legacy/build/pdf.mjs'
import workerUrl from 'pdfjs-dist/legacy/build/pdf.worker.min.mjs?url'
import 'pdfjs-dist/web/pdf_viewer.css'
import * as api from './lib/api'
import { ApiError, DOCUMENT_TYPES, draggingFiles, droppedFiles, finished, documentName, isDocumentFile, status, type Annotation, type Block, type Color, type Pdf, type Project, type Rect, type Session } from './lib/api'
import { annotationY, blockSelection, byReadingOrder, regionSelection, textSelection, type Pending } from './lib/annotate'
import { CloseIcon, MoonIcon, SidebarIcon, SunIcon } from './components/icons'
import { Home } from './features/home/Home'
import { Library, type Upload } from './features/library/Library'
import { ConfirmDialog, NameDialog } from './components/Dialogs'
import { NotesPanel, type Mode } from './features/reader/Notes'
import { AskPanel, useAsk, type Scope } from './features/ask/Ask'
import { PdfPage } from './features/reader/PdfPage'
import { parseRoute, plainClick, routeUrl, type Route } from './lib/route'
import { RefCard } from './features/reader/RefCard'
import { SelectionBar } from './features/reader/SelectionBar'

GlobalWorkerOptions.workerSrc = workerUrl

let uploadCount = 0 // keys for upload rows

const ZOOMS = [0.5, 0.75, 1, 1.25, 1.5, 1.75, 2, 2.5, 3]
/** The dialog on screen, if any. */
type Dialog =
  | { kind: 'newProject' }
  | { kind: 'renameProject' | 'deleteProject'; project: Project }
  | { kind: 'renamePdf' | 'deletePdf'; pdf: Pdf }
  | { kind: 'renameChat' | 'deleteChat'; chat: Session }

/** A message in the floating bar. Info notices dismiss themselves; errors stay until dismissed or acted on. */
type Notice = { kind: 'info' | 'error'; text: string; action?: { label: string; run: () => void } }
/** What the selection toolbar acts on. A text selection goes away when the browser's selection does. */
type Selection = Pending & { fromText: boolean }

// Shared empty values, so memoised pages without blocks, highlights or a selection see the same props each render.
const NO_BLOCKS: Block[] = []
const NO_MARKS: Annotation[] = []
const NO_IDS = new Set<string>()

const stored = (key: string) => { try { return localStorage.getItem(key) } catch { return null } }
const store = (key: string, value: string) => { try { localStorage.setItem(key, value) } catch { /* private mode */ } }

export default function App() {
  const [projects, setProjects] = useState<Project[]>([])
  const [projectsLoaded, setProjectsLoaded] = useState(false)
  // The open project and document come from the address bar; go() changes them, Back and Forward too.
  const [route, setRoute] = useState(parseRoute)
  const { projectId, documentId: openId } = route
  // Blocks to scroll to and select once their page has loaded: the one named in the URL, or a passage found by Ask.
  const [seek, setSeek] = useState(route.blockId ? [route.blockId] : undefined)
  const [pdfs, setPdfs] = useState<Pdf[]>([])
  const [doc, setDoc] = useState<PDFDocumentProxy>()
  const [base, setBase] = useState({ w: 612, h: 792 })
  const [scale, setScale] = useState(1.25)
  const [byPage, setByPage] = useState(new Map<number, Block[]>()) // blocks, by page number
  const [notice, setNotice] = useState<Notice>()
  const [uploads, setUploads] = useState<Upload[]>([])
  const projectRef = useRef(projectId) // the project shown now, read when an upload finishes
  // Bumping one of these re-runs the matching load after a failure.
  const [projectsAttempt, setProjectsAttempt] = useState(0)
  const [pdfsAttempt, setPdfsAttempt] = useState(0)
  const [docAttempt, setDocAttempt] = useState(0)
  const [watchAttempt, setWatchAttempt] = useState(0)
  const [offline, setOffline] = useState(false) // the project list couldn't be loaded at all
  const [pdfsState, setPdfsState] = useState<'loading' | 'ok' | 'failed'>('loading')
  const [showBlocks, setShowBlocks] = useState(true)
  const fileRef = useRef<HTMLInputElement>(null)
  const [dialog, setDialog] = useState<Dialog>()
  const [dragging, setDragging] = useState(false)
  const dragDepth = useRef(0) // dragenter/dragleave fire for every child crossed; count to know when we really left
  const [picked, setPicked] = useState<Block[]>([]) // clicked blocks; Shift-click adds more
  const [pending, setPending] = useState<Selection>()
  const [annotations, setAnnotations] = useState<Annotation[]>([])
  const [annotationsAttempt, setAnnotationsAttempt] = useState(0)
  const [activeId, setActiveId] = useState<number>()
  const [hotId, setHotId] = useState<number>() // hovered, on the page or in the panel
  const [editId, setEditId] = useState<number>()
  const [flashId, setFlashId] = useState<number>()
  const [lastColor, setLastColor] = useState<Color>('yellow')
  const [notesOpen, setNotesOpen] = useState(() => stored('notesOpen') !== 'false')
  const [notesMode, setNotesMode] = useState<Mode>(() => {
    const m = stored('notesMode')
    return m === 'list' || m === 'outline' ? m : 'margin'
  })
  // Ask shares the notes' place beside the paper; opening one hides the other.
  const [askOpen, setAskOpen] = useState(() => stored('askOpen') === 'true')
  const [askScope, setAskScope] = useState<Scope>(() => stored('askScope') === 'project' ? 'project' : 'document')
  const [askFocus, setAskFocus] = useState(0)
  const ask = useAsk(projectId)
  const readerRef = useRef<HTMLElement>(null)
  const [theme, setTheme] = useState(() =>
    stored('theme') ?? (matchMedia('(prefers-color-scheme: dark)').matches ? 'ink' : 'marginalia'))

  // When the project or document changes, drop what belonged to the old one, before it can show for a frame.
  const [shown, setShown] = useState({ projectId, openId })
  if (shown.projectId !== projectId || shown.openId !== openId) {
    if (shown.projectId !== projectId) { setPdfs([]); setPdfsState('loading') }
    setDoc(undefined); setByPage(new Map()); setPicked([]); setPending(undefined)
    setAnnotations([]); setActiveId(undefined); setEditId(undefined)
    setShown({ projectId, openId })
  }

  /** Opens a project or document, adding it to the history unless `replace`. `also`: more blocks to select with `blockId`. */
  function go(next: Route, replace = false, also: string[] = []) {
    const url = routeUrl(next)
    if (url !== location.pathname + location.hash) history[replace ? 'replaceState' : 'pushState'](null, '', url)
    setSeek(next.blockId ? [...new Set([next.blockId, ...also])] : undefined)
    setRoute(next)
  }
  useEffect(() => {
    const onPop = () => { const r = parseRoute(); setSeek(r.blockId ? [r.blockId] : undefined); setRoute(r) }
    addEventListener('popstate', onPop)
    return () => removeEventListener('popstate', onPop)
  }, [])

  useEffect(() => { document.documentElement.dataset.theme = theme }, [theme])

  // A file dropped where React's handlers don't reach (or missed by them) must never replace the app with the file.
  useEffect(() => {
    const guard = (e: DragEvent) => { if (e.dataTransfer && draggingFiles(e.dataTransfer)) e.preventDefault() }
    addEventListener('dragover', guard)
    addEventListener('drop', guard)
    return () => { removeEventListener('dragover', guard); removeEventListener('drop', guard) }
  }, [])
  const toggleTheme = () => setTheme(t => {
    const next = t === 'ink' ? 'marginalia' : 'ink'
    store('theme', next)
    return next
  })
  /** Shows an error notice; a lost connection gets a hint, and `action` offers a way to fix it. */
  const fail = (text: string, e: unknown, action?: Notice['action']) => setNotice({
    kind: 'error',
    text: e instanceof ApiError && e.status === 0 ? `${text} Check that the backend is running.` : text,
    action,
  })
  const tryAgain = (bump: React.Dispatch<React.SetStateAction<number>>) => ({ label: 'Try again', run: () => bump(n => n + 1) })

  useEffect(() => { projectRef.current = projectId }, [projectId])
  const openRef = useRef(openId) // the document shown now, read when a save finishes
  useEffect(() => { openRef.current = openId }, [openId])
  const addAnnotation = (a: Annotation) => { if (a.pdf_id === openRef.current) setAnnotations(as => [...as, a].sort(byReadingOrder)) }
  useEffect(() => {
    if (notice?.kind !== 'info') return
    const t = setTimeout(() => setNotice(undefined), 5000)
    return () => clearTimeout(t)
  }, [notice])

  // Fetched again on each visit home, so its document and note counts are current.
  const isHome = projectId === undefined
  useEffect(() => {
    api.listProjects()
      .then(ps => { setOffline(false); setProjects(ps); setProjectsLoaded(true) })
      .catch(() => setOffline(true))
  }, [projectsAttempt, isHome])

  // Only ids the server listed are loaded; any other id in the URL shows "not found" instead of failing requests.
  const projectKnown = projects.some(p => p.id === projectId)
  const open = pdfs.find(p => p.id === openId)
  const loadId = open?.id
  // The tab and history entries are named after what's open.
  const tabTitle = [open && documentName(open.name), projects.find(p => p.id === projectId)?.name, 'Document Reader'].filter(Boolean).join(' · ')
  useEffect(() => { document.title = tabTitle }, [tabTitle])

  // Each list request is dropped if the project changes before it answers, so one project's documents never show in another.
  useEffect(() => {
    if (!projectId || !projectKnown) return
    let cancelled = false
    api.listPdfs(projectId)
      .then(ps => { if (!cancelled) { setPdfs(ps); setPdfsState('ok') } })
      .catch(e => { if (!cancelled) { setPdfsState('failed'); fail("Couldn't load this project's documents.", e, tryAgain(setPdfsAttempt)) } })
    return () => { cancelled = true }
  }, [projectId, projectKnown, pdfsAttempt])
  const pickProject = (id: number) => go({ projectId: id })

  // Refresh the sidebar statuses while any PDF in the project is still being segmented.
  useEffect(() => {
    if (!projectId || !projectKnown || pdfs.every(finished)) return
    let cancelled = false
    const t = setTimeout(() => api.listPdfs(projectId)
      .then(ps => { if (!cancelled) setPdfs(ps) })
      .catch(e => { if (!cancelled) fail('Lost touch with the server while documents were being processed.', e, tryAgain(setPdfsAttempt)) }), 3000)
    return () => { cancelled = true; clearTimeout(t) }
  }, [projectId, projectKnown, pdfs, pdfsAttempt])

  // Load the open document's PDF for drawing.
  useEffect(() => {
    if (!loadId) return
    let cancelled = false
    const task = getDocument({ url: api.pdfUrl(loadId) })
    setDoc(undefined); setByPage(new Map()); setPicked([]); setPending(undefined)
    setAnnotations([]); setActiveId(undefined); setEditId(undefined)
    task.promise.then(async d => {
      const vp = (await d.getPage(1)).getViewport({ scale: 1 })
      if (cancelled) return
      setBase({ w: vp.width, h: vp.height })
      setDoc(d)
    }).catch(e => { if (!cancelled) fail("Couldn't open this document.", e, tryAgain(setDocAttempt)) })
    return () => { cancelled = true; task.destroy() }
  }, [loadId, docAttempt])

  // Follow the open document's blocks until segmentation ends. Separate from the PDF so a retry doesn't redraw pages.
  useEffect(() => {
    if (!loadId) return
    const ctrl = new AbortController()
    api.watchBlocks(loadId, (pdf, b) => {
      // Replace only the pages that came back, so the other pages keep their props and don't re-render.
      if (b.length) setByPage(m => new Map([...m, ...Map.groupBy(b, x => x.page)]))
      setPdfs(ps => ps.map(p => p.id === pdf.id ? pdf : p))
    }, ctrl.signal).catch(e => { if (!ctrl.signal.aborted) fail("Couldn't load this document's blocks.", e, tryAgain(setWatchAttempt)) })
    return () => ctrl.abort()
  }, [loadId, watchAttempt])

  useEffect(() => {
    if (!loadId) return
    let cancelled = false
    api.listAnnotations(loadId)
      .then(as => { if (!cancelled) setAnnotations(as) })
      .catch(e => { if (!cancelled) fail("Couldn't load this document's notes.", e, tryAgain(setAnnotationsAttempt)) })
    return () => { cancelled = true }
  }, [loadId, annotationsAttempt])

  useEffect(() => { store('notesOpen', String(notesOpen)) }, [notesOpen])
  useEffect(() => { store('askOpen', String(askOpen)) }, [askOpen])
  useEffect(() => { store('askScope', askScope) }, [askScope])
  const showNotes = () => { setNotesOpen(true); setAskOpen(false) }
  // The sidebar starts hidden on narrow screens, until you choose.
  const [libraryOpen, setLibraryOpen] = useState(() => { const s = stored('libraryOpen'); return s ? s === 'true' : innerWidth > 760 })
  useEffect(() => { store('libraryOpen', String(libraryOpen)) }, [libraryOpen])
  useEffect(() => { store('notesMode', notesMode) }, [notesMode])
  useEffect(() => {
    if (flashId === undefined) return
    const t = setTimeout(() => setFlashId(undefined), 1200)
    return () => clearTimeout(t)
  }, [flashId])

  // A text selection's toolbar goes when the selection does.
  useEffect(() => {
    if (!pending?.fromText) return
    const onChange = () => { if (getSelection()?.isCollapsed) setPending(undefined) }
    document.addEventListener('selectionchange', onChange)
    return () => document.removeEventListener('selectionchange', onChange)
  }, [pending])

  // [ and ] step through annotations; Esc clears the selection and the active note; / asks a question.
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.metaKey || e.ctrlKey || e.altKey || (e.target as HTMLElement).closest('input, textarea, select, [contenteditable], dialog')) return
      if (e.key === '[' || e.key === ']') { e.preventDefault(); step(e.key === ']' ? 1 : -1) }
      else if (e.key === 'Escape') { clearSelection(); setActiveId(undefined) }
      else if (e.key === '/' && projectKnown) { e.preventDefault(); setAskOpen(true); setAskFocus(n => n + 1) }
    }
    addEventListener('keydown', onKey)
    return () => removeEventListener('keydown', onKey)
  })

  function clearSelection() {
    setPicked([]); setPending(undefined)
    if (pending?.fromText) getSelection()?.removeAllRanges()
  }

  function selectText() {
    const sel = getSelection()
    if (!sel || sel.isCollapsed || !sel.rangeCount || !readerRef.current) return
    const p = textSelection(sel.getRangeAt(0), readerRef.current, byPage)
    if (p) { setPicked([]); setPending({ ...p, fromText: true }) }
  }

  function pickBlock(b: Block | undefined, add: boolean) {
    if (!b) { clearSelection(); setActiveId(undefined); return }
    const next = !add ? [b] : picked.some(x => x.id === b.id) ? picked.filter(x => x.id !== b.id) : [...picked, b]
    setPicked(next)
    setPending(next.length ? { ...blockSelection(next), fromText: false } : undefined)
  }

  function markClicked(a: Annotation) {
    clearSelection(); setActiveId(a.id); showNotes()
  }

  function regionDragged(page: number, rect: Rect) {
    setPicked([]); setPending({ ...regionSelection(page, rect, byPage.get(page) ?? []), fromText: false })
  }

  async function annotate(kind: Annotation['kind'], color: Color, withNote = false) {
    if (!pending || !openId) return
    const { anchors, quote } = pending
    clearSelection()
    try {
      const a = await api.createAnnotation(openId, { kind, color, note: '', quote, anchors })
      addAnnotation(a)
      setLastColor(color)
      if (withNote) { setActiveId(a.id); setEditId(a.id); showNotes() }
    } catch (e) {
      fail("Couldn't save the highlight.", e)
    }
  }

  /** Applies the change at once and saves it; if saving fails, the change stays on screen with a Retry. */
  async function changeAnnotation(a: Annotation, fields: Partial<Pick<Annotation, 'kind' | 'color' | 'note'>>) {
    setAnnotations(as => as.map(x => x.id === a.id ? { ...x, ...fields } : x))
    if (fields.color) setLastColor(fields.color)
    try {
      await api.updateAnnotation(a.id, fields)
    } catch (e) {
      fail(fields.note !== undefined ? "Couldn't save your note." : "Couldn't save your change.", e,
        { label: 'Retry', run: () => changeAnnotation(a, fields) })
    }
  }

  async function deleteAnnotation(a: Annotation) {
    setAnnotations(as => as.filter(x => x.id !== a.id))
    if (activeId === a.id) setActiveId(undefined)
    try {
      await api.deleteAnnotation(a.id)
      const { kind, color, note, quote, anchors } = a
      setNotice({ kind: 'info', text: note ? 'Deleted the note.' : `Deleted the ${kind}.`, action: { label: 'Undo', run: async () => {
        try {
          addAnnotation(await api.createAnnotation(a.pdf_id, { kind, color, note, quote, anchors }))
        } catch (e) { fail("Couldn't bring it back.", e) }
      } } })
    } catch (e) {
      addAnnotation(a)
      fail("Couldn't delete it.", e)
    }
  }

  /** Scrolls the document so the annotation sits a third of the way down, and makes it the active one. */
  function jump(a: Annotation) {
    const reader = readerRef.current
    if (!reader) return
    const smooth = !matchMedia('(prefers-reduced-motion: reduce)').matches
    reader.scrollTo({ top: annotationY(reader, a) - reader.clientHeight / 3, behavior: smooth ? 'smooth' : 'auto' })
    setActiveId(a.id); setFlashId(a.id)
  }

  /** The next or previous annotation: from the active one, or else from where you are reading. */
  function step(dir: 1 | -1) {
    const reader = readerRef.current
    if (!annotations.length || !reader) return
    const n = annotations.length
    let i = annotations.findIndex(a => a.id === activeId)
    if (i >= 0) i = (i + dir + n) % n
    else {
      const y = reader.scrollTop // the top of the view: the first one below it, or the last one above it
      i = dir > 0 ? annotations.findIndex(a => annotationY(reader, a) >= y) : annotations.findLastIndex(a => annotationY(reader, a) < y)
      if (i < 0) i = dir > 0 ? 0 : n - 1
    }
    jump(annotations[i])
  }

  async function retrySegment(pdf: Pdf) {
    try {
      const updated = await api.retrySegment(pdf.id)
      setPdfs(ps => ps.map(p => p.id === updated.id ? updated : p))
      if (pdf.id === openId) setWatchAttempt(n => n + 1)
    } catch (e) {
      fail(`Couldn't retry ${documentName(pdf.name)}.`, e)
    }
  }

  // Dialog actions. Each throws on failure; the dialog shows the error and stays open.
  async function createProject(name: string) {
    const p = await api.createProject(name)
    setProjects(ps => [...ps, p]); go({ projectId: p.id })
  }

  async function renameProject(project: Project, name: string) {
    const p = await api.renameProject(project.id, name)
    setProjects(ps => ps.map(x => x.id === p.id ? { ...x, ...p } : x)) // the reply has no counts; keep them
  }

  async function deleteProject(project: Project) {
    await api.deleteProject(project.id)
    const rest = projects.filter(p => p.id !== project.id)
    setProjects(rest)
    setUploads(us => us.filter(u => u.projectId !== project.id))
    go({}, true)
    setNotice({ kind: 'info', text: `Deleted ${project.name}.` })
  }

  async function renamePdf(pdf: Pdf, name: string) {
    const p = await api.renamePdf(pdf.id, name)
    setPdfs(ps => ps.map(x => x.id === p.id ? p : x))
  }

  async function deletePdf(pdf: Pdf) {
    await api.deletePdf(pdf.id)
    setPdfs(ps => ps.filter(x => x.id !== pdf.id))
    if (openId === pdf.id) go({ projectId }, true)
    setNotice({ kind: 'info', text: `Deleted ${documentName(pdf.name)}.` })
  }

  function renderDialog() {
    const close = () => setDialog(undefined)
    switch (dialog?.kind) {
      case 'newProject':
        return <NameDialog title="New project" description="A project groups the documents you work on together." submitLabel="Create project" busyLabel="Creating…"
          failure="Couldn't create the project. Check that the backend is running, then try again."
          onSubmit={createProject} onClose={close} />
      case 'renameProject': {
        const { project } = dialog
        return <NameDialog title="Rename project" description="The new name shows in the project picker." initial={project.name} submitLabel="Rename" busyLabel="Renaming…"
          failure="Couldn't rename the project. Check that the backend is running, then try again."
          onSubmit={name => renameProject(project, name)} onClose={close} />
      }
      case 'deleteProject': {
        const { project } = dialog
        const n = project.id === projectId ? pdfs.length : project.documents
        return <ConfirmDialog title={`Delete “${project.name}”?`} confirmLabel="Delete project" busyLabel="Deleting…"
          failure="Couldn't delete the project. Check that the backend is running, then try again."
          onConfirm={() => deleteProject(project)} onClose={close}>
          {n ? <p>This deletes the project and its {n} {n === 1 ? 'document' : 'documents'}, including their blocks. This can't be undone.</p>
            : <p>This deletes the project. This can't be undone.</p>}
        </ConfirmDialog>
      }
      case 'renamePdf': {
        const { pdf } = dialog
        return <NameDialog title="Rename document" description="Only the name shown here changes; the file stays as it is." initial={documentName(pdf.name)} submitLabel="Rename" busyLabel="Renaming…"
          failure="Couldn't rename the document. Check that the backend is running, then try again."
          onSubmit={name => renamePdf(pdf, name)} onClose={close} />
      }
      case 'deletePdf': {
        const { pdf } = dialog
        return <ConfirmDialog title={`Delete “${documentName(pdf.name)}”?`} confirmLabel="Delete document" busyLabel="Deleting…"
          failure="Couldn't delete the document. Check that the backend is running, then try again."
          onConfirm={() => deletePdf(pdf)} onClose={close}>
          <p>This removes the document and its blocks from the project. This can't be undone.</p>
        </ConfirmDialog>
      }
      case 'renameChat': {
        const { chat } = dialog
        return <NameDialog title="Rename chat" description="The name shows in the list of chats." initial={chat.title} submitLabel="Rename" busyLabel="Renaming…"
          failure="Couldn't rename the chat. Check that the backend is running, then try again."
          onSubmit={title => ask.rename(chat.id, title)} onClose={close} />
      }
      case 'deleteChat': {
        const { chat } = dialog
        return <ConfirmDialog title={`Delete “${chat.title}”?`} confirmLabel="Delete chat" busyLabel="Deleting…"
          failure="Couldn't delete the chat. Check that the backend is running, then try again."
          onConfirm={() => ask.remove(chat.id)} onClose={close}>
          <p>This deletes the chat and its {chat.asks === 1 ? 'question' : `${chat.asks} questions`}, with the passages found for {chat.asks === 1 ? 'it' : 'them'}. Your documents and notes stay. This can't be undone.</p>
        </ConfirmDialog>
      }
    }
  }

  function upload(files: File[]) {
    const docs = files.filter(isDocumentFile)
    const skipped = files.length - docs.length
    if (skipped) setNotice({ kind: 'info', text: `Skipped ${skipped} ${skipped === 1 ? 'file' : 'files'}: only PDFs and PNG, JPEG or WebP images can be added.` })
    if (!projectId) return
    // A counter, not crypto.randomUUID: that exists only on https or localhost, and the app is also served over plain http.
    for (const file of docs) send({ key: `upload-${++uploadCount}`, projectId, file })
  }

  /** Uploads one file, showing it in the list as pending until the server has stored it. */
  async function send(u: Upload) {
    const pending = { key: u.key, projectId: u.projectId, file: u.file }
    setUploads(us => us.some(x => x.key === u.key) ? us.map(x => x.key === u.key ? pending : x) : [...us, pending])
    try {
      const pdf = await api.uploadPdf(u.projectId, u.file)
      setUploads(us => us.filter(x => x.key !== u.key))
      if (projectRef.current === u.projectId) {
        setPdfs(ps => ps.some(p => p.id === pdf.id) ? ps : [...ps, pdf]) // the status refresh may have listed it already
        if (openRef.current === undefined) go({ projectId: u.projectId, documentId: pdf.id })
      }
    } catch (e) {
      const unreadable = e instanceof ApiError && e.status === 422
      const error = unreadable ? 'Not a readable PDF or image' : e instanceof ApiError && e.status === 0 ? "Upload failed: can't reach the server" : 'Upload failed'
      setUploads(us => us.map(x => x.key === u.key ? { ...x, error, retryable: !unreadable } : x))
    }
  }

  const hasFiles = (e: React.DragEvent) => draggingFiles(e.dataTransfer)
  const project = projects.find(p => p.id === projectId)
  const blockById = useMemo(() => new Map([...byPage.values()].flat().map(b => [b.id, b])), [byPage])
  const marksByPage = useMemo(() => {
    const m = new Map<number, Annotation[]>()
    for (const a of annotations) for (const page of new Set(a.anchors.map(x => x.page))) m.set(page, [...m.get(page) ?? [], a])
    return m
  }, [annotations])
  // Blocks named in the URL or by Ask: once the first one's page is in, scroll to it and select them.
  useEffect(() => {
    const reader = readerRef.current
    if (!seek || !doc || !open || !reader) return
    const b = blockById.get(seek[0])
    if (!b) {
      // A finished document sends all its blocks in the first reply, so by now a missing block is really missing.
      if (finished(open) && byPage.size) { setSeek(undefined); setNotice({ kind: 'info', text: "The linked block isn't in this document." }) }
      return
    }
    setSeek(undefined)
    reader.scrollTo({ top: annotationY(reader, { page: b.page, top: b.box[1] }) - reader.clientHeight / 3 })
    const blocks = seek.flatMap(id => blockById.get(id) ?? [])
    setPicked(blocks); setPending({ ...blockSelection(blocks), fromText: false })
  }, [seek, doc, open, blockById, byPage])
  // The selected block goes into the URL, so the address can be copied to link to it. Replaced, not added to history.
  useEffect(() => {
    if (seek || openId === undefined) return
    const url = routeUrl({ projectId, documentId: openId, blockId: picked.at(-1)?.id })
    if (url !== location.pathname + location.hash) history.replaceState(null, '', url)
  }, [seek, picked, projectId, openId])
  const pickedIds = useMemo(() => new Set(picked.map(b => b.id)), [picked])
  const pickedPages = useMemo(() => new Set(picked.map(b => b.page)), [picked])
  const pageNos = useMemo(() => Array.from({ length: doc?.numPages ?? 0 }, (_, i) => i + 1), [doc])
  // Pages are memoised, so they get callbacks that never change and call the latest handlers.
  const handlers = useRef({ pickBlock, markClicked, regionDragged })
  useEffect(() => { handlers.current = { pickBlock, markClicked, regionDragged } })
  const pageHandlers = useMemo(() => ({
    onPickBlock: (b: Block | undefined, add: boolean) => handlers.current.pickBlock(b, add),
    onMark: (a: Annotation) => handlers.current.markClicked(a),
    onRegion: (page: number, rect: Rect) => handlers.current.regionDragged(page, rect),
    onHover: setHotId,
  }), [])
  const askShown = askOpen && projectKnown
  const notesShown = !!doc && notesOpen && !askShown
  /** Opens a passage Ask found, with its blocks selected. On narrow screens the panel covers the paper, so it closes. */
  function openPassage(p: api.Passage) {
    go({ projectId, documentId: p.pdf_id, blockId: p.block_ids[0] }, false, p.block_ids)
    if (matchMedia('(max-width: 1100px)').matches) setAskOpen(false)
  }
  const zoom = (dir: 1 | -1) => setScale(s => ZOOMS[Math.max(0, Math.min(ZOOMS.length - 1, ZOOMS.indexOf(s) + dir))] ?? 1)

  return (
    <div
      className={'app' + (notesShown || askShown ? ' withNotes' : '') + (libraryOpen ? '' : ' noLibrary')}
      onDragEnter={e => { if (hasFiles(e)) { dragDepth.current++; setDragging(true) } }}
      onDragLeave={e => { if (hasFiles(e) && --dragDepth.current <= 0) { dragDepth.current = 0; setDragging(false) } }}
      // dropEffect is left to the browser inside a project: forcing 'copy' refuses drags that only offer 'move',
      // which some file managers do, and then no drop event fires at all.
      onDragOver={e => { if (hasFiles(e)) { e.preventDefault(); if (!project) e.dataTransfer.dropEffect = 'none' } }}
      onDrop={e => { e.preventDefault(); dragDepth.current = 0; setDragging(false); upload(droppedFiles(e.dataTransfer)) }}
    >
      {libraryOpen && <Library
          isHome={isHome} onHome={() => go({})}
          projects={projects} projectId={projectKnown ? projectId : undefined} pdfs={pdfs} pdfsState={pdfsState} uploads={uploads} openId={openId}
          onPickProject={pickProject} onNewProject={() => setDialog({ kind: 'newProject' })} onOpen={id => go({ projectId, documentId: id })}
          onUpload={() => fileRef.current?.click()}
          onRetryUpload={send}
          onRemoveUpload={u => setUploads(us => us.filter(x => x.key !== u.key))}
          onRetrySegment={retrySegment}
          onRenameProject={project => setDialog({ kind: 'renameProject', project })}
          onDeleteProject={project => setDialog({ kind: 'deleteProject', project })}
          onRenamePdf={pdf => setDialog({ kind: 'renamePdf', pdf })}
          onDeletePdf={pdf => setDialog({ kind: 'deletePdf', pdf })}
      />}
      <div className="main">
      <header className="titlebar">
        <button className="iconBtn ghost sidebarToggle" onClick={() => setLibraryOpen(v => !v)} aria-pressed={libraryOpen}
          aria-label={libraryOpen ? 'Hide sidebar' : 'Show sidebar'} title={libraryOpen ? 'Hide sidebar' : 'Show sidebar'}>
          <SidebarIcon />
        </button>
        <nav className="crumbs" aria-label="Breadcrumb">
          {isHome ? <span className="current">Home</span> : <>
            <a className="crumbLink" href="/" onClick={e => { if (plainClick(e)) { e.preventDefault(); go({}) } }}>Home</a>
            {project && <><span className="sep">/</span>{open
              ? <a className="crumbLink" href={routeUrl({ projectId })} onClick={e => { if (plainClick(e)) { e.preventDefault(); go({ projectId }) } }}>{project.name}</a>
              : <span className="current">{project.name}</span>}</>}
          </>}
          {open && <><span className="sep">/</span><span className="current">{documentName(open.name)}</span></>}
        </nav>
        <div className="actions">
          {projectKnown && (
            <button className={'pill' + (askShown ? ' on' : '')} onClick={() => setAskOpen(v => !v)} aria-pressed={askShown}
              title={askShown ? 'Hide Ask' : 'Find passages that answer a question  /'}>
              Ask
            </button>
          )}
          {doc && (
            <button className={'pill' + (notesShown ? ' on' : '')} onClick={() => askShown ? showNotes() : setNotesOpen(v => !v)} aria-pressed={notesShown}
              title={notesShown ? 'Hide notes' : 'Show notes'}>
              Notes{annotations.length > 0 && <span className="pillCount">{annotations.length}</span>}
            </button>
          )}
          {doc && (
            <button className={'pill' + (showBlocks ? ' on' : '')} onClick={() => setShowBlocks(v => !v)}
              title="Show docling layout blocks (turn off to select text)">
              Blocks
            </button>
          )}
          {/* The icon shows the theme you switch to. */}
          <button className="iconBtn themeToggle" onClick={toggleTheme}
            aria-label={theme === 'ink' ? 'Switch to light theme' : 'Switch to dark theme'}
            title={theme === 'ink' ? 'Switch to light theme' : 'Switch to dark theme'}>
            {theme === 'ink' ? <SunIcon /> : <MoonIcon />}
          </button>
        </div>
      </header>

      {isHome ? (
        <Home projects={projects} state={offline ? 'offline' : projectsLoaded ? 'ok' : 'loading'}
          onOpen={id => go({ projectId: id })} onNew={() => setDialog({ kind: 'newProject' })} onRetry={() => setProjectsAttempt(n => n + 1)}
          onRename={project => setDialog({ kind: 'renameProject', project })} onDelete={project => setDialog({ kind: 'deleteProject', project })} />
      ) : <div className="body">

        <main className="reader" ref={readerRef} onMouseUp={selectText}>
          {open && !doc && (
            <div className="empty opening" role="status">Opening {documentName(open.name)}…</div>
          )}
          {!open && projectKnown && openId !== undefined && pdfsState === 'loading' && (
            <div className="empty opening" role="status">Opening document…</div>
          )}
          {!open && (offline || projectsLoaded) && !(projectKnown && openId !== undefined && pdfsState === 'loading') && (
            <div className="empty">
              {offline ? <>
                <h1>Can't reach the server</h1>
                <p>Document Reader stores your projects on its backend. Start the backend, then try again.</p>
                <button className="pill primary" onClick={() => setProjectsAttempt(n => n + 1)}>Try again</button>
              </> : projectId !== undefined && !projectKnown ? <>
                <h1>Project not found</h1>
                <p>There's no project with id {projectId}. It may have been deleted, or the link is wrong.</p>
                <button className="pill primary" onClick={() => go({})}>Go to your projects</button>
              </> : openId !== undefined && pdfsState === 'ok' ? <>
                <h1>Document not found</h1>
                <p>{project?.name} has no document with id {openId}. It may have been deleted, or moved to another project.</p>
                <button className="pill primary" onClick={() => go({ projectId })}>Back to {project?.name}</button>
              </> : <>
                <h1>Open a document</h1>
                <p>Drop PDFs or images anywhere, or use <em>Add documents</em>. Each document is segmented once, on upload, and its blocks are stored; text in images is read with OCR.</p>
              </>}
            </div>
          )}
          {doc && pageNos.map(n => {
            const marks = marksByPage.get(n) ?? NO_MARKS
            // Only the pages showing the active, hovered or flashing highlight get its id, so only they re-render.
            const here = (id?: number) => id !== undefined && marks.some(m => m.id === id) ? id : undefined
            return (
              <PdfPage key={n} pdf={doc} pageNo={n} scale={scale} placeholder={base}
                blocks={byPage.get(n) ?? NO_BLOCKS} showBlocks={showBlocks} selected={pickedPages.has(n) ? pickedIds : NO_IDS}
                marks={marks} activeId={here(activeId)} hotId={here(hotId)} flashId={here(flashId)} {...pageHandlers}>
                {pending?.page === n && (
                  <SelectionBar pending={pending} onHighlight={c => annotate('highlight', c)}
                    onUnderline={() => annotate('underline', lastColor)} onNote={() => annotate('highlight', lastColor, true)} />
                )}
              </PdfPage>
            )
          })}
        </main>
        {askShown && projectId !== undefined && (
          <AskPanel
            projectId={projectId} sessions={ask.sessions} sessionsState={ask.sessionsState} onReloadSessions={ask.reloadSessions}
            sessionId={ask.sessionId} turns={ask.turns} thread={ask.thread} onReloadThread={ask.reloadThread} onOpenChat={ask.open}
            onRename={chat => setDialog({ kind: 'renameChat', chat })} onDelete={chat => setDialog({ kind: 'deleteChat', chat })}
            doc={open && doc ? open : undefined} documents={pdfs.length}
            scope={askScope} onScope={setAskScope} onAsk={ask.ask} onRetry={ask.retry}
            onOpen={openPassage} onClose={() => setAskOpen(false)} focusKey={askFocus}
          />
        )}
        {notesShown && (
          <NotesPanel
            annotations={annotations} blocks={blockById} readerRef={readerRef} segmenting={!!open && !finished(open)}
            mode={notesMode} onMode={setNotesMode} activeId={activeId} hotId={hotId} editId={editId}
            onActivate={(a, toIt) => toIt ? jump(a) : setActiveId(a.id)} onHover={setHotId} onEdit={setEditId}
            onChange={changeAnnotation} onDelete={deleteAnnotation} onStep={step} onClose={() => setNotesOpen(false)}
          />
        )}
      </div>}
      </div>

      {dragging && (
        <div className="dropOverlay" aria-hidden="true">
          <div className="dropCard">
            {project ? <>
              <strong>Drop to upload</strong>
              <span>PDFs and images go into {project.name}</span>
            </> : <>
              <strong>{projects.length ? 'Open a project first' : 'Create a project first'}</strong>
              <span>Documents are uploaded into a project.</span>
            </>}
          </div>
        </div>
      )}

      <input ref={fileRef} type="file" accept={DOCUMENT_TYPES} multiple hidden
        onChange={e => { upload([...e.target.files ?? []]); e.target.value = '' }} />
      {renderDialog()}

      <div className="floating">
        {notice && (
          <div className={'toast notice ' + notice.kind} role={notice.kind === 'error' ? 'alert' : 'status'}>
            <span>{notice.text}</span>
            {notice.action && (
              <button className="toastAction" onClick={() => { notice.action!.run(); setNotice(undefined) }}>{notice.action.label}</button>
            )}
            <button className="toastClose" onClick={() => setNotice(undefined)} aria-label="Dismiss"><CloseIcon /></button>
          </div>
        )}
        {open && !finished(open) && <div className="toast">{status(open)} pages</div>}
        {open?.error && (
          <div className="toast notice error" role="alert" title={open.error}>
            <span>{open.done ? `Finding blocks stopped after page ${open.done} of ${open.pages}.` : "Couldn't find blocks in this document."}</span>
            <button className="toastAction" onClick={() => retrySegment(open)}>Retry</button>
          </div>
        )}
        {picked.length > 0 && <RefCard key={picked.at(-1)!.id} block={picked.at(-1)!} onClose={clearSelection} />}
        {doc && (
          <div className="zoom">
            <button onClick={() => zoom(-1)} aria-label="Zoom out">−</button>
            <span>{Math.round(scale * 100)}%</span>
            <button onClick={() => zoom(1)} aria-label="Zoom in">+</button>
          </div>
        )}
      </div>
    </div>
  )
}
