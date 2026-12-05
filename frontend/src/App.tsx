// The app: which project and document are open, wired to the sidebar, the reader and its panels. State lives in the
// hooks (hooks/ for app-wide state, features/*/use*.ts for each feature); this file connects them.
import { useEffect, useMemo, useRef, useState } from 'react'
import * as api from './lib/api'
import type { Annotation, Block, Color, Passage, Pdf, Project, Rect, User } from './lib/api'
import { finished } from './lib/api'
import { DOCUMENT_TYPES } from './lib/files'
import { documentName, pagesLeft } from './lib/format'
import { useStoredState } from './lib/storage'
import { useKeyboard } from './hooks/useKeyboard'
import { useLatest } from './hooks/useLatest'
import { useMedia } from './hooks/useMedia'
import { useNotice } from './hooks/useNotice'
import { useProjects } from './hooks/useProjects'
import { useRoute } from './hooks/useRoute'
import { useTheme } from './hooks/useTheme'
import { Settings } from './features/account/Settings'
import { AskPanel } from './features/ask/AskPanel'
import { useAsk, type Scope } from './features/ask/useAsk'
import { ExtractPanel } from './features/extract/ExtractPanel'
import { useExtract } from './features/extract/useExtract'
import { useValueOnPage } from './features/extract/useValueOnPage'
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
import { AppDialogs, type Dialog } from './shell/AppDialogs'
import { DropOverlay } from './shell/DropOverlay'
import { FloatingBar } from './shell/FloatingBar'
import { PanelResizer } from './shell/PanelResizer'
import { Titlebar } from './shell/Titlebar'
import { useDialogActions } from './shell/useDialogActions'
import { useFileDrop } from './shell/useFileDrop'
import { PANEL_COVERS_PAPER, usePanels } from './shell/usePanels'

const ZOOMS = [0.5, 0.75, 1, 1.25, 1.5, 1.75, 2, 2.5, 3]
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
  const [notesMode, setNotesMode] = useStoredState<Mode>('notesMode', raw =>
    raw === 'list' || raw === 'outline' ? raw : 'margin',
  )
  const [askScope, setAskScope] = useStoredState<Scope>('askScope', raw => (raw === 'project' ? 'project' : 'document'))
  const [askFocus, setAskFocus] = useState(0)
  const [dialog, setDialog] = useState<Dialog>()
  const fileInput = useRef<HTMLInputElement>(null)

  const panels = usePanels({ projectKnown, hasOpen: !!open, hasDoc: !!reading.doc })
  const { notesShown, askShown, extractShown, panelShown, showNotes, showAsk, showExtract } = panels
  const value = useValueOnPage({
    resetKey: `${openKey}/${extract.schema?.id}`,
    extract,
    blockById: reading.blockById,
    selection,
    readerRef,
    notices,
    extractShown,
    closeExtract: panels.closeExtract,
  })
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
      value.clear()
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
    value.clear()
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
   * Opens a passage Ask found, with its blocks selected, or only the line of it that answers, marked. On narrow screens
   * the panel covers the paper, so it closes.
   */
  function openPassage(p: Passage) {
    const ids = p.line?.block_ids ?? p.block_ids
    value.clear()
    setAskLine(l => (p.line ? { blockId: ids[0], page: p.line.page, box: p.line.box, n: (l?.n ?? 0) + 1 } : undefined))
    go({ projectId, documentId: p.pdf_id, blockId: ids[0] }, false, ids)
    if (matchMedia(PANEL_COVERS_PAPER).matches) panels.closeAsk()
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

  const dialogActions = useDialogActions({
    setProjects: projects.setProjects,
    docs,
    uploads,
    ask,
    rewatch: reading.rewatch,
    go,
    projectId,
    openId,
    refreshPages,
    info,
  })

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
                  toggle: panels.toggleNotes,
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
                  target={askLine && selection.pickedIds.has(askLine.blockId) ? lineTarget : value.shown}
                  handlers={pageHandlers}
                  toolbar={{
                    lastColor: marks.lastColor,
                    annotate,
                    useAs: value.asFields.length
                      ? { fields: value.asFields, onPick: value.setFromSelection }
                      : undefined,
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
                onClose={panels.closeAsk}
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
                onOpen={value.openValue}
                shown={value.shown?.path}
                onCopied={() => info('Copied the values as JSON.')}
                onCopyFailed={e => fail("Couldn't copy the values.", e)}
                onClose={panels.closeExtract}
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
                onClose={panels.closeNotes}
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
