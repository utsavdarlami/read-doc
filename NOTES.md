# Notes: progress so far

## Done

**Repo**
- A single parent repo, `paper-reader/`, holds `frontend/` and `backend/`.
- None of the Docsumo code is used; everything was written from scratch.
- `demo/` holds sample PDFs (the Docling technical report). Git ignores it.
- `design/themes.html` shows the two themes: Marginalia (light) and Ink (dark).

**Frontend** (React, TypeScript, Vite, pdf.js)
- The sidebar (`Library.tsx`) has a project picker with a More menu (rename, delete) and a + button, the project's papers, and an Upload PDFs drop target.
- Each paper row shows its segmentation progress and has a More menu (rename, delete), plus Retry if segmentation failed.
- Dropping files shows an overlay naming the target project. Each upload shows in the list straight away; a failed upload offers Retry (unless the file isn't a readable PDF) and Remove. Non-PDF files are skipped with a notice.
- Dialogs (`Dialogs.tsx`) are native `<dialog>` modals: NameDialog for new/rename, ConfirmDialog for deletes. Never use `prompt()`/`alert()`/`confirm()`.
- Errors come with a way forward: a "Can't reach the server" screen with Try again, and notices with Try again or Retry.
- Clicking a block opens a reference card (`RefCard.tsx`): its type, page, text, its `@[pdf:page:index]` reference and a Copy reference button.
- PDFs load from the backend. While a PDF is being segmented, its blocks are polled every 1.5 s and appear as they are stored; each poll asks only for pages after the last finished one (`?after_page=`).
- Each page has three layers: the canvas, a selectable text layer and the docling block outlines.
- Pages are drawn (canvas, text layer, highlights, block outlines) once within 1.5 screens of the view, and released (pixels, text spans, pdf.js page data) once more than 4 screens away; a released page keeps its size, so scrolling doesn't jump. Pages are memoised and get per-page props, so a hover or click re-renders only the pages it touches.
- Zoom from 50% to 300%. The Blocks button shows or hides the outlines.
- Block outlines have one colour per type (title, heading, paragraph, list item, caption, figure, table, equation, footnote, code, reference; tokens `--b-*` in both themes) and a faint tint; the reference card's tag matches. They ignore the pointer, so text can be selected with Blocks on. A plain click picks the smallest block under the cursor.
- Annotations: drag across text, click a block (Shift-click adds more, even across pages), or Alt-drag a rectangle over part of a figure. A toolbar over the selection highlights it in yellow, green, blue or pink, underlines it, or highlights it and opens a note.
- Highlights sit under the text layer, so text stays selectable; light pages multiply them in like a highlighter. Hovering a highlight lights up its note card and the other way round; clicking one makes it active and opens the panel.
- The notes panel (`Notes.tsx`) sits right of the paper. **Margin** lines each card up with its passage and scrolls with the paper (cards that would overlap are pushed down); **List** shows every annotation in reading order with colour and "With notes" filters. The active card offers colour, underline and delete (with Undo). Notes save on blur or ⌘/Ctrl+Enter.
- `[` and `]` (or the panel's arrows) step through annotations, scroll the paper to each one and flash it. Esc clears the selection. The panel and its mode are remembered; below 1100 px it slides over the paper.
- The sun/moon button switches between Marginalia and Ink and remembers the choice. The font is Inter; the light theme uses neutral greys, soft black (#18181b) text and a black primary, the dark theme a light one.

**Backend** (FastAPI, docling 2.148, SQLite)
- Modules: `db.py` (a `Library` for the SQLite file and PDF folder, plus `ProjectRepo`, `PdfRepo`, `BlockRepo` and `AnnotationRepo`, which never commit on their own), `segmenter.py` (docling) and `app.py` (routes).
- Data lives in `DATA_DIR` (default `backend/data/`, gitignored): `library.db` and `pdfs/{id}.pdf`.
- Tables: `projects`, `pdfs` (`pages`, `done` = pages segmented so far, `error`), `blocks`, `annotations`.
- An annotation has a kind (highlight, underline), a colour, a note, the quoted text and its anchors as JSON: `[{page, block_id, rects}]`, rects in page fractions. Rects rather than character offsets, because pdf.js text and docling text don't line up character for character, and rects work the same for text, figures and regions. `page` and `top` (where it starts) give reading order.
- Block ids are `pdf:page:index`, where index is the reading order within the page. They are unique and never change, so `@` references, citations and annotations can point at them.
- `POST /projects/{id}/pdfs` checks the file is a readable PDF, stores it, and starts segmenting it in a background thread.
- Segmentation runs 10 pages at a time. Each chunk's blocks and progress are committed together. On startup, unfinished PDFs carry on from the last committed chunk.
- Other endpoints: `GET/POST /projects`, `PATCH/DELETE /projects/{id}` (delete removes its papers, blocks and files), `GET /projects/{id}/pdfs`, `PATCH/DELETE /pdfs/{id}`, `GET /pdfs/{id}/file`, `GET /pdfs/{id}/blocks?after_page=N` (status plus the blocks stored so far on pages after N), `POST /pdfs/{id}/retry` (clears a segmentation error and resumes from the last stored chunk), `GET/POST /pdfs/{id}/annotations`, `PATCH/DELETE /annotations/{id}`. Deleting a paper deletes its annotations.
- Page headers and footers and the text inside figures are skipped. The demo paper gives 117 blocks.
- `test_app.py` checks chunking, search (both rankings, project and document scope, FTS5 syntax in queries, reuse of vectors, delete, startup backfill) with a fake embedder, block ids and coordinates, the upload, background segmentation and polling flow, retrying after a failed chunk, and renaming and deleting, and annotations (reading order, validation, edits, deleted with their paper), all with a fake converter.
- Search (`backend/retrieval.py`): blocks are grouped into chunks, each a heading plus the blocks under it, up to ~2,000 characters. Page headers and footers are skipped, and a paragraph docling repeats across columns is kept once. Chunks are embedded locally with EmbeddingGemma 2 (text encoder only, 256 dimensions, float32, GPU when available, `EMBED_DEVICE` to override) and indexed with FTS5. `GET /projects/{id}/search?q=&pdf_id=&limit=` ranks chunks by cosine similarity and by BM25 and merges the two lists by rank (RRF, k=60). Each result has its document, page, text and block ids, plus `unindexed`, the documents search can't see yet.
- Indexing runs after segmentation finishes, under the segmenter's lock so docling and the embedder never share the GPU, and on startup for finished documents with no chunks from the current model. Unchanged text keeps its vector (by text hash). Measured on a GTX 1660: 6 s to load the model, 4.5 s for a 13-page paper (62 chunks), 35–50 ms a query. On the CPU it was about 10× slower.

- MCP server (`backend/mcp_server.py`, mcp 2.x `MCPServer`, stdio): read-only tools that call the HTTP API and return compact text, one line per block led by its id. `read` pages through a document by block id; `get_blocks` takes ids from any document with surrounding context; `notes` covers a project or a document, filtered by colour or "has a note". `test_mcp_server.py` runs the tools against the real API in-process.

## Known limits
- Search sees only document text: annotation notes, tables (no text yet) and figures aren't indexed. A failed indexing run is only retried on the next start.
- The vector search scans every chunk in the project; fine to about 100k chunks, then sqlite-vec or FAISS.
- Beside the paper, a card whose passage is in the top ~50 px of the view is hidden behind the panel header until you scroll a little.
- A card pushed far down by a crowd of notes near the end of a paper can sit past the last page; List mode still shows it.
- Highlights are drawn from the rects stored when you made them; they don't follow the text if the PDF file is replaced.
- Block outlines have no hover highlight and can't be reached with the keyboard.
- Table blocks have no text yet. Figure blocks have no image yet.
- Segmentation runs 10 pages at a time, so a paper of 10 pages or fewer shows "0 of N" until it finishes.
- Upload progress isn't measured (fetch can't report it); uploads show an indeterminate bar.

## Next
- Index annotation notes and general Markdown notes for search; tools for agents (Claude Agent SDK or pi): read a block with its neighbours, list notes.
- Chat with the paper, with `@` references to blocks.
- Send table content as Markdown and figure crops to the frontend.
