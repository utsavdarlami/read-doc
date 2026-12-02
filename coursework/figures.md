# Figures plan

Save images in `figures/` with the file names below. Use the light theme (Marginalia) for screenshots unless noted,
a browser window around 1440×900, and the same sample project throughout so the figures tell one story. Diagrams can
be Mermaid in the Markdown (GitHub renders it) or exported PNGs from Excalidraw.

**Priority:** must = needed to meet the brief; should = strengthens a rubric item; nice = if time allows.

## Diagrams

| # | File | Shows | Used in | How to make | Priority |
| --- | --- | --- | --- | --- | --- |
| F1 | `f1-architecture.png` | Browser → web (Caddy) → FastAPI backend → SQLite + PDF files; backend ↔ Redis queues ↔ GPU, query and rerank workers (with the model each loads); MCP server → backend, Claude → MCP | §2 | Excalidraw or Mermaid `flowchart LR`. Colour the AI parts one colour so they stand out | must |
| F2 | `f2-workflow.png` | The course's chain, twice: *upload* (PDF → docling → blocks/chunks/vectors → DB → outlines on page) and *ask* (question → embed → hybrid search → rerank → `asks` → Ask panel → reopened later). Label each arrow with the step name from §3D of the brief | §2 | Mermaid `flowchart TB` with two lanes | must |
| F3 | `f3-database.png` | The 7 tables (`projects`, `pdfs`, `blocks`, `annotations`, `chunks`, `sessions`, `asks`) and their links; mark which columns hold user input vs AI output | §4 | Mermaid `erDiagram`, from `backend/app/db/schema.py`. Leave out `chunks_fts` and triggers | must |
| F12 | `f12-retrieval.png` | Ask pipeline with intermediate results: question → embedding (cosine top N) + BM25 (keyword top N) → RRF merge → top 30 → reranker → drop < 0.5 → top 8. Annotate each stage with one real example (a passage's rank at each stage) | §8 | Excalidraw; example numbers from one real search | should |

## Screenshots

| # | File | Shows | Used in | How to capture | Priority |
| --- | --- | --- | --- | --- | --- |
| F4 | `f4-home.png` | Home page with 2–3 project cards | §1 | `/` | must |
| F5 | `f5-upload.png` | A document being processed: sidebar progress, blocks appearing on the first pages | §6 | Drop a 20+ page PDF so the progress is visible | should |
| F6 | `f6-blocks.png` | A page with block outlines coloured by type (title, heading, paragraph, figure, table, equation) and a block's reference card open | §6, §8 | Click a block; pick a page with a figure and an equation | must |
| F7 | `f7-ask.png` | Ask panel: a question, ranked passages with document, page, section path, relevance bars and marked words | §1, §6 | Use one of the sample questions from §5 | must |
| F8 | `f8-open-passage.png` | After clicking a result: the document scrolled to it with its blocks selected, the address bar showing `#doc:page:index` | §6 | Click a result in F7; include the address bar | should |
| F9 | `f9-persistence.png` | Proof that saved data survives a restart: (a) the chat list after `docker compose restart backend` and a page reload; (b) a terminal with `sqlite3 backend/data/library.db "select q, created from asks order by created desc limit 5"` | §6 | Two images side by side, or one terminal + one browser | must |
| F10 | `f10-notes.png` | Highlights in several colours and notes in the margin | §6 | Margin mode, 3–4 highlights with notes | nice |
| F11 | `f11-claude-mcp.png` | Claude Code answering a question about the library with block citations like `[7:5:3]`, and (b) one citation opened in the app | §8 | Run `claude` in the repo, ask a question over the sample project; second shot is the link opened | must |
| F14 | `f14-dark.png` | The same reader page in the dark theme (Ink) | §6 | Toggle with the sun/moon button | nice |

## Charts and evidence of iteration

| # | File | Shows | Used in | How to make | Priority |
| --- | --- | --- | --- | --- | --- |
| F13 | `f13-reranker.png` | Reranker comparison: time per search and peak GPU memory for gte fp32, gte fp16, Qwen3 fp32, Qwen3 fp16 | §8, reflection | Bar chart from the table in NOTES.md ("Reranker benchmark") | should |
| F15 | `f15-timeline.png` | Development timeline: commits per day 11–30 Nov, labelled with the main features (reader, search, MCP, workers, reranker, Ask, chats) | Reflection intro, video | From `git log --format='%ad %s' --date=short`; a simple annotated timeline | should |
| F16 | `f16-before-after-*.png` | Before/after for the reflection's problem stories, e.g. the receipt question returning the whole receipt vs the item line | Reflection | Reconstruct by checking out the commit before the fix, or show the numbers from NOTES.md as a small table instead | nice |

## Captions

One sentence each, saying what to notice, not just what it is. E.g. *F7: The Ask panel ranks passages by the
reranker's score (bar beside the page number); the section path shows where each passage sits in the paper.*
