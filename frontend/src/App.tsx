// The app: which project and document are open, wired to the sidebar, the reader and its panels. State lives in the
// hooks (hooks/ for app-wide state, features/*/use*.ts for each feature); this file connects them.
import { useEffect, useMemo, useRef, useState } from 'react'
import * as api from './lib/api'
import type { Annotation, Block, Color, FieldValue, Passage, Pdf, Place, Project, Rect, User } from './lib/api'
import { finished } from './lib/api'
import { DOCUMENT_TYPES } from './lib/files'
import { documentName, pagesLeft } from './lib/format'
import { useStoredState } from './lib/storage'
import { useKeyboard } from './hooks/useKeyboard'
import { useLatest } from './hooks/useLatest'
import { useMedia } from './hooks/useMedia'
import { useNotice } from './hooks/useNotice'
import { useProjects } from './hooks/useProjects'
import { useResetOnChange } from './hooks/useResetOnChange'
import { useRoute } from './hooks/useRoute'
import { useTheme } from './hooks/useTheme'
import { Settings } from './features/account/Settings'
import { AskPanel } from './features/ask/AskPanel'
import { useAsk, type Scope } from './features/ask/useAsk'
import { ExtractPanel } from './features/extract/ExtractPanel'
import { kindOf, title } from './features/extract/fields'
import { useExtract } from './features/extract/useExtract'
import { Home } from './features/home/Home'
import { Library } from './features/library/Library'
import { useDocuments } from './features/library/useDocuments'
import { usePages } from './features/account/usePages'
import { useUploads } from './features/library/useUploads'
import { NotesPanel, type Mode } from './features/reader/Notes'
import { Pages, Reader, type PageHandlers } from './features/reader/Reader'
import { readerMessage } from './features/reader/readerMessage'
import { useAnnotations } from './features/reader/useAnnotations'
import { useBlockLinks } from './features/reader/useBlockLinks'
import { useCurrentPage } from './features/reader/useCurrentPage'
import { useDocument } from './features/reader/useDocument'
import { useSelection } from './features/reader/useSelection'
import { AppDialogs, type Dialog, type DialogActions } from './shell/AppDialogs'
import { DropOverlay } from './shell/DropOverlay'
import { FloatingBar } from './shell/FloatingBar'
import { PanelResizer } from './shell/PanelResizer'
import { Titlebar } from './shell/Titlebar'
import { useFileDrop } from './shell/useFileDrop'

const ZOOMS = [0.5, 0.75, 1, 1.25, 1.5, 1.75, 2, 2.5, 3]
const PANEL_COVERS_PAPER = '(max-width: 1100px)' // keep in step with shell/responsive.css
const SIDEBAR_COVERS_PAGE = '(max-width: 800px)' // keep in step with shell/responsive.css

type Props = {
  /** Who is signed in. The app is remade for each user (Session keys it by id). */
  user: User
  /** `deleted`: their account is gone, too. */
  onSignedOut: (deleted?: boolean) => void
}

export default function App({ user, onSignedOut }: Props) {
  // What's open, from the address bar.
  const { route, go, seek, setSeek } = useRoute()
  const { projectId, documentId: openId, settings } = route
  const isHome = projectId === undefined && !settings
  const openKey = `${projectId}/${openId}` // a new key starts the document's state afresh

  const notices = useNotice()
  const { info, fail } = notices
  const theme = useTheme()
  const projects = useProjects(isHome)
  // Only ids the server listed are loaded; any other id in the URL shows "not found" instead of failing requests.
  const project = projects.projects.find(p => p.id === projectId)
  const projectKnown = !!project
  const docs = useDocuments(projectId, projectKnown, notices)
  const open = docs.pdfs.find(p => p.id === openId)

  const readerRef = useRef<HTMLElement>(null)
  const reading = useDocument(open, openKey, docs.replace, notices)
  const selection = useSelection(readerRef, reading.byPage, openKey)
  const marks = useAnnotations(open?.id, openKey, readerRef, notices)
  const pageNo = useCurrentPage(readerRef, reading.doc)
  const ask = useAsk(projectId)
  const { pages, refresh: refreshPages } = usePages()
  const extract = useExtract(projectKnown ? projectId : undefined, open, notices, refreshPages)
  // The extracted value shown on the page; `n` counts showings, so showing one again flares it again.
  const [shownValue, setShownValue] = useState<{ path: string; places: Place[]; blocks: Place[]; n: number }>()
  useResetOnChange(`${openKey}/${extract.schema?.id}`, () => setShownValue(undefined))
  // The line of a passage that answered a question, marked on the page for as long as its block stays selected.
  const [askLine, setAskLine] = useState<{ blockId: string; page: number; box: Rect; n: number }>()
  const lineTarget = useMemo(
    () => askLine && { places: [{ page: askLine.page, box: askLine.box }], blocks: [], n: askLine.n },
    [askLine],
  )
  const current = useLatest({ projectId, openId }) // read when an upload finishes
  const uploads = useUploads(
    (pdf, pid) => {
      refreshPages()
      if (current.current.projectId !== pid) return
      docs.add(pdf)
      if (current.current.openId === undefined) go({ projectId: pid, documentId: pdf.id })
    },
    refreshPages,
    info,
  )

  // View preferences, remembered per browser.
  const [scale, setScale] = useState(1.25)
  const [showBlocks, setShowBlocks] = useState(true)
  const [libraryOpen, setLibraryOpen] = useStoredState('libraryOpen', raw => raw !== 'false')
  // On a narrow screen the sidebar lies over the page: it starts closed, and goes once you've picked something.
  const narrow = useMedia(SIDEBAR_COVERS_PAGE)
  const [drawerOpen, setDrawerOpen] = useState(false)
  const libraryShown = narrow ? drawerOpen : libraryOpen
  const [notesOpen, setNotesOpen] = useStoredState('notesOpen', raw => raw !== 'false')
  const [notesMode, setNotesMode] = useStoredState<Mode>('notesMode', raw =>
    raw === 'list' || raw === 'outline' ? raw : 'margin',
  )
  // Ask and Extract share the notes' place beside the paper; opening one hides the others.
  const [askOpen, setAskOpen] = useStoredState('askOpen', raw => raw === 'true')
  const [extractOpen, setExtractOpen] = useStoredState('extractOpen', raw => raw === 'true')
  const [askScope, setAskScope] = useStoredState<Scope>('askScope', raw => (raw === 'project' ? 'project' : 'document'))
  const [askFocus, setAskFocus] = useState(0)
  const [dialog, setDialog] = useState<Dialog>()
  const fileInput = useRef<HTMLInputElement>(null)

  const extractShown = extractOpen && projectKnown && !!open
  const askShown = askOpen && projectKnown && !extractShown
  const notesShown = !!reading.doc && notesOpen && !askShown && !extractShown
  const panelShown = notesShown || askShown || extractShown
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
  // Tables parsed before the worker kept cells have no `cells`: values in them are easy to miss.
  const oldTables = useMemo(
    () => [...reading.blockById.values()].some(b => b.label === 'table' && !b.cells),
    [reading.blockById],
  )

  // The tab and history entries are named after what's open.
  const tabTitle = [open && documentName(open.name), project?.name, 'Document Reader'].filter(Boolean).join(' · ')
  useEffect(() => {
    document.title = tabTitle
  }, [tabTitle])

  // [ and ] step through annotations; Esc clears the selection and the active note; / asks a question.
  useKeyboard(e => {
    if (e.key === '[' || e.key === ']') {
      e.preventDefault()
      marks.step(e.key === ']' ? 1 : -1)
    } else if (e.key === 'Escape' && narrow && drawerOpen) {
      setDrawerOpen(false)
    } else if (e.key === 'Escape') {
      selection.clear()
      setShownValue(undefined)
      marks.setActiveId(undefined)
    } else if (e.key === '/' && projectKnown) {
      e.preventDefault()
      showAsk(true)
      setAskFocus(n => n + 1)
    }
  })

  useBlockLinks({
    seek,
    setSeek,
    line: askLine,
    projectId,
    documentId: openId,
    open,
    doc: reading.doc,
    blockById: reading.blockById,
    pagesLoaded: reading.byPage.size,
    readerRef,
    picked: selection.picked,
    select: selection.selectBlocks,
    onMissing: () => info("The linked block isn't in this document."),
  })

  function pickBlock(b: Block | undefined, add: boolean) {
    setShownValue(undefined)
    if (b) return selection.pickBlock(b, add)
    selection.clear()
    marks.setActiveId(undefined)
  }

  function markClicked(a: Annotation) {
    selection.clear()
    marks.setActiveId(a.id)
    showNotes()
  }

  async function annotate(kind: Annotation['kind'], color: Color, withNote = false) {
    const { pending } = selection
    if (!pending || !openId) return
    selection.clear()
    const a = await marks.create({ kind, color, note: '', quote: pending.quote, anchors: pending.anchors })
    if (a && withNote) {
      marks.setActiveId(a.id)
      marks.setEditId(a.id)
      showNotes()
    }
  }

  // Pages are memoised, so they get callbacks that never change and call the latest handlers.
  const latest = useLatest({ pickBlock, markClicked, selectRegion: selection.selectRegion })
  const pageHandlers = useMemo<PageHandlers>(
    () => ({
      onPickBlock: (b, add) => latest.current.pickBlock(b, add),
      onMark: a => latest.current.markClicked(a),
      onRegion: (page: number, rect: Rect) => latest.current.selectRegion(page, rect),
      onHover: marks.setHotId,
    }),
    [latest, marks.setHotId],
  )

  async function retrySegment(pdf: Pdf) {
    try {
      docs.replace(await api.retrySegment(pdf.id))
      if (pdf.id === openId) reading.rewatch()
    } catch (e) {
      fail(`Couldn't retry ${documentName(pdf.name)}.`, e)
    }
  }

  /**
   * Shows an extracted value on the page: its own highlight over exactly where it is (its cell, or its part of its
   * block), and an outline round the blocks it came from, scrolled into view. A value served without places falls
   * back to its blocks. On narrow screens the panel covers the paper, so it closes.
   */
  function openValue(path: string, value: FieldValue) {
    const blocks: Place[] = [...new Set(value.source.map(s => s.block))].flatMap(id => {
      const b = reading.blockById.get(id)
      return b ? [{ page: b.page, box: b.box }] : []
    })
    const places = value.places?.length ? value.places : blocks
    if (!places.length) return info("This value's block isn't in the document any more. Run the extraction again.")
    selection.clear()
    setShownValue(v => ({ path, places, blocks, n: (v?.n ?? 0) + 1 }))
    const reader = readerRef.current
    const page = reader?.querySelector<HTMLElement>(`.page[data-page="${places[0].page}"]`)
    if (reader && page) {
      const [x0, y0] = places[0].box
      reader.scrollTo({
        top: page.offsetTop + y0 * page.offsetHeight - reader.clientHeight / 3,
        left: page.offsetLeft + x0 * page.offsetWidth - reader.clientWidth / 3, // when zoomed wider than the view
        behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth',
      })
    }
    if (matchMedia(PANEL_COVERS_PAPER).matches) setExtractOpen(false)
  }

  /** "Use as" in the selection bar: the selected text becomes the field's value, cited to its blocks. */
  async function useSelectionAs(path: string) {
    const { pending } = selection
    if (!pending) return
    selection.clear()
    const blocks = [...new Set(pending.anchors.map(a => a.block_id).filter((b): b is string => !!b))]
    const places = pending.anchors.flatMap(a => a.rects.map(box => ({ page: a.page, box }))) // pdf.js's rectangles
    try {
      await extract.edit(path, {
        text: pending.quote,
        source: blocks.map(block => ({ block, cell: null })),
        places: places.slice(0, 100),
      })
      info(`${title(path)} set from the selection.`)
    } catch (e) {
      fail(`Couldn't set ${title(path)}.`, e)
    }
  }
  const useAsFields =
    extractShown && extract.schema && extract.extraction
      ? Object.entries(extract.schema.json.properties)
          .filter(([, p]) => ['text', 'number', 'date'].includes(kindOf(p)))
          .map(([key]) => ({ path: key, label: title(key) }))
      : []

  /** Opens a passage Ask found, with its blocks selected, or only the line of it that answers, marked. On narrow screens the panel covers the paper, so it closes. */
  function openPassage(p: Passage) {
    const ids = p.line?.block_ids ?? p.block_ids
    setShownValue(undefined)
    setAskLine(l => (p.line ? { blockId: ids[0], page: p.line.page, box: p.line.box, n: (l?.n ?? 0) + 1 } : undefined))
    go({ projectId, documentId: p.pdf_id, blockId: ids[0] }, false, ids)
    if (matchMedia(PANEL_COVERS_PAPER).matches) setAskOpen(false)
  }

  async function signOut() {
    try {
      await api.signOut()
    } catch (e) {
      return fail("Couldn't sign out.", e)
    }
    leave()
  }

  function leave(deleted = false) {
    history.replaceState(null, '', '/') // whoever signs in next starts at their own home, not at this address
    onSignedOut(deleted)
  }

  const zoom = (dir: 1 | -1) =>
    setScale(s => ZOOMS[Math.max(0, Math.min(ZOOMS.length - 1, ZOOMS.indexOf(s) + dir))] ?? 1)

  const dialogActions: DialogActions = {
    async createProject(name) {
      const p = await api.createProject(name)
      projects.setProjects(ps => [...ps, p])
      go({ projectId: p.id })
    },
    async renameProject(project, name) {
      const p = await api.renameProject(project.id, name)
      projects.setProjects(ps => ps.map(x => (x.id === p.id ? { ...x, ...p } : x))) // the reply has no counts; keep them
    },
    async deleteProject(project) {
      await api.deleteProject(project.id)
      projects.setProjects(ps => ps.filter(p => p.id !== project.id))
      uploads.forgetProject(project.id)
      if (project.id === projectId) go({}, true)
      info(`Deleted ${project.name}.`)
    },
    async renamePdf(pdf, name) {
      docs.replace(await api.renamePdf(pdf.id, name))
    },
    async reparsePdf(pdf) {
      docs.replace(await api.reparsePdf(pdf.id).finally(refreshPages))
      if (pdf.id === openId) reading.rewatch() // follow the new pages as they arrive
      info(`Re-parsing ${documentName(pdf.name)}.`)
    },
    async deletePdf(pdf) {
      await api.deletePdf(pdf.id)
      docs.remove(pdf.id)
      if (openId === pdf.id) go({ projectId }, true)
      info(`Deleted ${documentName(pdf.name)}.`)
    },
    renameChat: (chat, title) => ask.rename(chat.id, title),
    deleteChat: chat => ask.remove(chat.id),
  }

  const drop = useFileDrop(files => uploads.upload(projectId, files), !!project)
  const message = readerMessage({
    open,
    hasDoc: !!reading.doc,
    projectId,
    projectKnown,
    documentId: openId,
    documentsState: docs.state,
    offline: projects.offline,
    projectsLoaded: projects.loaded,
    project,
  })
  const pick = (kind: 'renameProject' | 'deleteProject') => (project: Project) => setDialog({ kind, project })

  return (
    <div
      className={'app' + (panelShown ? ' withNotes' : '') + (libraryShown && !narrow ? '' : ' noLibrary')}
      {...drop.handlers}
    >
      {narrow && drawerOpen && (
        <button className="sidebarScrim" onClick={() => setDrawerOpen(false)} aria-label="Hide sidebar" />
      )}
      {libraryShown && (
        <Library
          isHome={isHome}
          onHome={() => {
            go({})
            setDrawerOpen(false)
          }}
          projects={projects.projects}
          projectId={projectKnown ? projectId : undefined}
          pdfs={docs.pdfs}
          pdfsState={docs.state}
          onRetryDocuments={docs.reload}
          uploads={uploads.uploads}
          pages={pages}
          guestUntil={user.guest_until}
          openId={openId}
          onPickProject={id => go({ projectId: id })}
          onNewProject={() => setDialog({ kind: 'newProject' })}
          onOpen={id => {
            go({ projectId, documentId: id })
            setDrawerOpen(false)
          }}
          onUpload={() => fileInput.current?.click()}
          onRetryUpload={uploads.retry}
          onRemoveUpload={uploads.remove}
          onRetrySegment={retrySegment}
          onRenameProject={pick('renameProject')}
          onDeleteProject={pick('deleteProject')}
          onRenamePdf={pdf => setDialog({ kind: 'renamePdf', pdf })}
          onReparsePdf={pdf => setDialog({ kind: 'reparsePdf', pdf })}
          onDeletePdf={pdf => setDialog({ kind: 'deletePdf', pdf })}
        />
      )}
      <div className="main">
        <Titlebar
          library={{ on: libraryShown, toggle: () => (narrow ? setDrawerOpen : setLibraryOpen)(v => !v) }}
          place={{ isHome, settings, project, doc: open }}
          go={go}
          ask={projectKnown ? { on: askShown, toggle: () => showAsk(!askShown) } : undefined}
          extract={projectKnown && open ? { on: extractShown, toggle: () => showExtract(!extractShown) } : undefined}
          notes={
            reading.doc
              ? {
                  on: notesShown,
                  toggle: () => (askShown || extractShown ? showNotes() : setNotesOpen(v => !v)),
                  count: marks.annotations.length,
                }
              : undefined
          }
          blocks={reading.doc ? { on: showBlocks, toggle: () => setShowBlocks(v => !v) } : undefined}
          theme={theme}
          account={{ user, onSettings: () => go({ settings: true }), onSignOut: signOut }}
        />
        {settings ? (
          <Settings user={user} pages={pages} notices={notices} onSignOut={signOut} onDeleted={() => leave(true)} />
        ) : isHome ? (
          <Home
            projects={projects.projects}
            state={projects.state}
            onOpen={id => go({ projectId: id })}
            onNew={() => setDialog({ kind: 'newProject' })}
            onRetry={projects.retry}
            onRename={pick('renameProject')}
            onDelete={pick('deleteProject')}
          />
        ) : (
          <div className="body">
            <Reader
              readerRef={readerRef}
              onMouseUp={selection.selectText}
              message={message}
              actions={{
                onRetry: projects.retry,
                onHome: () => go({}),
                onProject: () => go({ projectId }),
                onUpload: () => fileInput.current?.click(),
              }}
            >
              {reading.doc && (
                <Pages
                  doc={reading.doc}
                  pageNos={reading.pageNos}
                  scale={scale}
                  base={reading.base}
                  blocksByPage={reading.byPage}
                  showBlocks={showBlocks}
                  selection={{ ids: selection.pickedIds, pages: selection.pickedPages, pending: selection.pending }}
                  marks={{ byPage: marks.byPage, activeId: marks.activeId, hotId: marks.hotId, flashId: marks.flashId }}
                  target={askLine && selection.pickedIds.has(askLine.blockId) ? lineTarget : shownValue}
                  handlers={pageHandlers}
                  toolbar={{
                    lastColor: marks.lastColor,
                    annotate,
                    useAs: useAsFields.length ? { fields: useAsFields, onPick: useSelectionAs } : undefined,
                  }}
                />
              )}
            </Reader>
            {panelShown && <PanelResizer />}
            {askShown && projectId !== undefined && (
              <AskPanel
                projectId={projectId}
                chat={ask}
                doc={open && reading.doc ? open : undefined}
                documents={docs.pdfs.length}
                scope={askScope}
                onScope={setAskScope}
                onOpen={openPassage}
                onRename={chat => setDialog({ kind: 'renameChat', chat })}
                onDelete={chat => setDialog({ kind: 'deleteChat', chat })}
                onClose={() => setAskOpen(false)}
                focusKey={askFocus}
              />
            )}
            {extractShown && open && (
              <ExtractPanel
                pagesLeft={pagesLeft(pages)}
                x={extract}
                doc={open}
                segmenting={!finished(open)}
                oldTables={oldTables}
                onOpen={openValue}
                shown={shownValue?.path}
                onCopied={() => info('Copied the values as JSON.')}
                onCopyFailed={e => fail("Couldn't copy the values.", e)}
                onClose={() => setExtractOpen(false)}
              />
            )}
            {notesShown && (
              <NotesPanel
                annotations={marks.annotations}
                blocks={reading.blockById}
                readerRef={readerRef}
                segmenting={!!open && !finished(open)}
                mode={notesMode}
                onMode={setNotesMode}
                activeId={marks.activeId}
                hotId={marks.hotId}
                editId={marks.editId}
                onActivate={(a, toIt) => (toIt ? marks.jump(a) : marks.setActiveId(a.id))}
                onHover={marks.setHotId}
                onEdit={marks.setEditId}
                onChange={marks.change}
                onDelete={marks.remove}
                onStep={marks.step}
                onClose={() => setNotesOpen(false)}
              />
            )}
          </div>
        )}
      </div>

      {drop.dragging && <DropOverlay project={project} hasProjects={projects.projects.length > 0} />}
      <input
        ref={fileInput}
        type="file"
        accept={DOCUMENT_TYPES}
        multiple
        hidden
        onChange={e => {
          uploads.upload(projectId, [...(e.target.files ?? [])])
          e.target.value = ''
        }}
      />
      <AppDialogs
        dialog={dialog}
        actions={dialogActions}
        onClose={() => setDialog(undefined)}
        openProjectId={projectId}
        documentsInOpenProject={docs.pdfs.length}
        pagesLeft={pagesLeft(pages)}
      />
      <FloatingBar
        notice={notices.notice}
        onDismiss={notices.dismiss}
        open={open}
        onRetrySegment={retrySegment}
        block={selection.picked.at(-1)}
        onCloseBlock={selection.clear}
        zoom={reading.doc ? { scale, step: zoom } : undefined}
        page={reading.doc ? { current: pageNo, total: reading.doc.numPages } : undefined}
      />
    </div>
  )
}
