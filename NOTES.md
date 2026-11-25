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
- Search (`backend/app/retrieval.py`): blocks are grouped into chunks, each a section's heading path plus the blocks under it, up to ~2,000 characters (chunker v2, see "Retrieval: findings and decisions"). Page headers and footers are skipped, and a paragraph docling repeats across columns is kept once. Chunks are embedded locally with EmbeddingGemma 2 (text encoder only, 256 dimensions, float32, GPU when available, `EMBED_DEVICE` to override) and indexed with FTS5. `GET /projects/{id}/search?q=&pdf_id=&limit=` ranks chunks by cosine similarity and by BM25 and merges the two lists by rank (RRF, k=60). Each result has its document, page, text and block ids, plus `unindexed`, the documents search can't see yet.
- Indexing runs after segmentation finishes, under the segmenter's lock so docling and the embedder never share the GPU, and on startup for finished documents with no chunks from the current model. Unchanged text keeps its vector (by text hash). Measured on a GTX 1660: 6 s to load the model, 4.5 s for a 13-page paper (62 chunks), 35–50 ms a query. On the CPU it was about 10× slower.

- MCP server (`backend/mcp_server.py`, mcp 2.x `MCPServer`, stdio): read-only tools that call the HTTP API and return compact text, one line per block led by its id. `read` pages through a document by block id; `get_blocks` takes ids from any document with surrounding context; `notes` covers a project or a document, filtered by colour or "has a note". `test_mcp_server.py` runs the tools against the real API in-process.

## Retrieval: findings and decisions (2026-11-25)

Measured on the "vis" project (~1,800 chunks) with `brainstorm/retrieval_demo.py`, a local notebook (gpython or VS Code cells).

- **How search works.** Upload: chunk → one 256-d vector per chunk (GPU worker), stored in `chunks.vec`. Search: the query is embedded with the model's own prompt (`task: search result | query: …`) by the query worker, compared with every stored vector by dot product (= cosine, all unit length), and merged with an FTS5/BM25 keyword ranking by reciprocal rank fusion. Checked: the query and stored vectors match what the workers produce (cosine 1.000000).
- **Chunker v2.** docling labels every heading `section_header` with no level (the title, author names and running heads too), so the level comes from the text: `4.2 …` is level 2, `Abstract`/`References`/… level 1. In a paper with numbered sections, other unnumbered headings are kept as text, not put in the path: docling also labels figure labels ("Explore", "Compare" inside a figure) and misplaced titles as headings. In a paper without numbers every heading is level 1, and on page 1 headings before the first one (title, authors) are text. Each chunk starts with its heading path (`3 Study > 3.4 Tasks > Compare`). Short text repeated on 3+ pages (running heads, "Manuscript submitted to ACM" labelled as a footnote) is dropped. A chunk never ends mid-sentence (up to 2× the size limit). References are kept on purpose. Result on "vis": 1,814 → 1,692 chunks, median 1,584 characters, 64 → 39 under 200 characters. Deployed 2026-11-25: all 35 PDFs re-indexed (1,736 chunks) in about 2 minutes on the GPU.
- **Index version.** Chunks are stored under `retrieval.INDEX` = embedding model + `CHUNKER`. Bump `CHUNKER` when `chunk()` or `embed_input()` changes and the reconciler re-chunks and re-embeds every PDF once; meanwhile keyword search still works and `/search` lists the rest as `unindexed`.
- **Rename bug (fixed).** The chunk hash covered only the text, but the embedder input includes the document name as title, so a renamed PDF kept vectors made with the old name (found: 33 chunks of PDF 17, cosine 0.90–0.99 against a fresh embedding). The hash now covers the full embedder input, and a rename re-indexes the PDF.
- **256 vs 768 dimensions.** Over 5 questions, 7–9 of the top 10 are the same and the #1 result is the same in 4 of 5; 768 separates the best match from the median a little more in 4 of 5. Kept 256: the gain is small and chunking and ranking matter more.
- **No chunk overlap.** Cuts fall at headings and whole blocks, so a thought is rarely split; only 12 chunks ended mid-sentence before v2 (now kept whole). Overlap would add 20–50% chunks and duplicate results for little gain.
- **Keyword fusion (fixed 2026-11-25).** Every query word was OR-ed, stopwords included, so ~98% of chunks matched, and keyword-only hits with below-median cosine reached the top 10. Compared on 8 questions (live library, chunker v2): weighting keyword search at 0.5 removed every keyword-only hit, including good ones the meaning search missed (e.g. "2.3 Studies about Use of Space in Externalization…", keyword #1, not in the meaning top 50), so it was rejected. Chosen: stopwords dropped from the keyword query, and a keyword hit kept only if its cosine is at least the median over the chunks searched (meaning vets keyword); equal weights. Result: no below-median hits in any top 10 (was 2), all 8 useful keyword-only hits kept. Each result now has `similarity` (its cosine, None without a query vector), the base for a relevance cutoff.
- **Reranker (planned).** A cross-encoder reads question and passage together and outputs one relevance score; it can't be precomputed, so it only re-scores the ~30 candidates from embeddings + keyword. Embeddings stay: a reranker only reorders what it is handed, and keyword-only candidates miss paraphrases (a top-4 meaning match wasn't in the keyword top 50). Candidates: `gte-reranker-modernbert-base` (150M) and `Qwen3-Reranker-0.6B`; `bge-reranker-v2-m3` (568M, fp16-native) as baseline. It should run in its own worker on the GPU (not behind docling's queue), batching concurrent searches, with a time limit and fallback to unreranked results.
- **GPU budget (GTX 1660, 6 GB, no tensor cores, no native bfloat16).** GPU worker idle 1.7 GB + desktop ~0.25 GB. A 0.15–0.6B reranker fits beside it; `Qwen3-VL-Reranker-2B` (~4.3 GB in fp16) does not. **On this card fp16 is 3–4× slower than fp32** (no tensor cores), with the same results, so models run in fp32 here.
- **Reranker benchmark** (30 candidates per search, GPU beside the idle GPU worker; 5 questions, judged by eye, chunker v1):

  | | peak GPU memory | 1 search | per candidate |
  |---|---|---|---|
  | gte-reranker-modernbert-base, fp32 | 0.93 GB | 1.9 s | 63 ms |
  | gte, fp16 / CPU fp32 | 0.53 GB / – | 6.3 s / 8.5 s | |
  | Qwen3-Reranker-0.6B, fp32 (batch 2; batch 8 ran out of memory) | 2.78 GB | 7.0 s | 232 ms |
  | Qwen3, fp16 | 1.97 GB | 28.5 s | |

  12 searches at once take 12× as long; batching them together doesn't help (the GPU is already full). fp16 vs fp32: same top 5 in 5/5 questions for both. Quality: Qwen pulled up the best passages the embeddings ranked low (e.g. "2.2 How do People Organize Their Information?" from #23 to #2, which gte left out of its top 5); the two share about 3 of their top 5. gte ranked chunks starting with the running title "The intelligent use of space" first, an artifact chunker v2 removes. Qwen's scores bunch near 1.0 (median 0.99 on one question), so neither score is a clean relevance cutoff yet; a reference-list entry reached Qwen's top 5 once. Qwen is the better reranker but ~7 s a search on this GPU; gte is 3.7× faster and weaker. **Decision: use gte-reranker-modernbert-base (fp32, GPU); Qwen is not used, for its latency.** Built 2026-11-25: a third worker (`python -m worker.serve rerank`, queue `rerank`, systemd `document-reader-rerank`) loads gte once in fp32 on the GPU (~1 GB). `/search` sends the fused top 20 (`RERANK_CANDIDATES`) and re-sorts by the scores (`relevance`, 0..1); it waits up to 5 s (`RERANK_WAIT`) and otherwise returns the fused order with `reranked: false`; `rerank=false` skips it. Live: a search takes ~1.1–1.3 s end to end. Watch: GPU worker ~3.1 GB after embedding (PyTorch keeps its cache) + rerank worker ~1 GB = 4.3 of 6 GB; an upload while searching is the case to check for running out of memory. Revisit with a faster GPU, and check gte on a real test set (questions with known answer blocks) once chunker v2 is deployed.
- **FAISS.** `IndexFlatIP` gives the same top results as the numpy scan; at this size numpy takes ~0.06 ms, so it's not needed. If the library reaches ~100k chunks, prefer sqlite-vec (vectors stay in `library.db`) over a separate FAISS index to keep in sync.
- **Agents and grep.** Claude Code finds things in code with grep and reading (agentic search), not embeddings: code has exact names. Papers need meaning-based search because questions rarely use the paper's words; a chat service should combine the `search` tool (with reranking) with agentic reading (`outline`, `read`, `get_blocks`).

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
