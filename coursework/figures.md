# Figures plan

Save images in `figures/` with the file names below. Use the light theme (Marginalia) for screenshots unless noted,
a browser window around 1440×900, and the same sample project throughout so the figures tell one story. Diagrams can
be Mermaid in the Markdown (GitHub renders it) or exported PNGs from Excalidraw.

**Priority:** must = needed to meet the brief; should = strengthens a rubric item; nice = if time allows.

## Diagrams

| # | File | Shows | Used in | How to make | Priority |
| --- | --- | --- | --- | --- | --- |
| F1 | `f1-architecture.png` | Browser → web (Caddy) → FastAPI backend → SQLite + PDF files; backend ↔ Redis queues ↔ GPU, query and rerank workers; MCP server → backend, Claude → MCP | §3 | Already available as `docs/diagrams/architecture.svg`; export a PNG only if the submission system does not display SVG | must |
| F2 | `f2-workflow.png` | Upload and Ask workflows from user input through AI processing, storage, display and later retrieval | §3 | The report has the workflow table and the existing parser/search diagrams; make a combined image only if the advisor requires one figure | should |
| F3 | `f3-database.png` | The current tables and their main relationships, including users, tokens, projects, documents, search, chats, schemas and extractions | §6 | The report contains a Mermaid `erDiagram` generated from `backend/app/core/db/schema.py` | must |
| F12 | `f12-retrieval.png` | Ask pipeline with intermediate results: question → embedding (cosine top N) + FTS5 keyword top N → rank merge → top 30 → reranker → drop < 0.5 → top 8 | §10 | The existing `docs/diagrams/search-flow.svg` covers this; add real rank numbers only if space allows | should |

## Screenshots

| # | File | Shows | Used in | How to capture | Priority |
| --- | --- | --- | --- | --- | --- |
| F4 | `f4-home.png` | Home page with 2–3 project cards | §8 | `/` | must |
| F5 | `f5-upload.png` | A document being processed: sidebar progress, blocks appearing on the first pages | §8 | Drop a 20+ page PDF so the progress is visible | should |
| F6 | `f6-blocks.png` | A page with block outlines coloured by type and a block's reference card open | §8 | Click a block; pick a page with a figure and an equation | must |
| F7 | `f7-ask.png` | Ask panel with a question, ranked passages, page, section path, relevance bars and marked words | §8 | Use one of the sample questions from §7 | must |
| F8 | `f8-open-passage.png` | A clicked result opened and selected with its permanent block reference visible | §8 | Click a result in F7 and open the selected block's reference card | should |
| F9 | `f9-persistence.png` | Saved chats loaded again after reopening the application | §8 | Open Ask after a reload, then open the chat picker | must |
| F10 | `f10-notes.png` | Highlights and notes in reading order with their colours and page numbers | §8 | Open Notes and select List view | nice |
| F11 | `f11-claude-mcp.png` | Claude Code finding the first presentation of an idea, function and term, then adding source-linked highlights and notes through MCP | §10 | Combine the Claude Code result with the resulting annotations shown in Document Reader | must |
| F14 | `f14-dark.png` | The same reader page in the dark theme (Ink) | §8 | Toggle with the sun/moon button | nice |
| F17 | `f17-extract.png` | Extract panel with a receipt or statement schema filled in, with one value selected and highlighted at its source line or table cell | §8, §10 | Run an extraction, select a clear value such as total or account balance, and include both panel and page | must |

## Charts and evidence of iteration

| # | File | Shows | Used in | How to make | Priority |
| --- | --- | --- | --- | --- | --- |
| F13 | `f13-reranker.png` | Reranker comparison: time per search and peak GPU memory for gte fp32, gte fp16, Qwen3 fp32 and Qwen3 fp16 | §10, reflection | Bar chart from the table in NOTES.md ("Reranker benchmark") | should |
| F15 | `f15-timeline.png` | Development timeline: commits per day 11–30 Nov, labelled with the main features (reader, search, MCP, workers, reranker, Ask, chats) | Reflection intro, video | From `git log --format='%ad %s' --date=short`; a simple annotated timeline | should |
| F16 | `f16-before-after-*.png` | Before/after for the reflection's problem stories, e.g. the receipt question returning the whole receipt vs the item line | Reflection | Reconstruct by checking out the commit before the fix, or show the numbers from NOTES.md as a small table instead | nice |

## Captions

One sentence each, saying what to notice, not just what it is. E.g. *F7: The Ask panel ranks passages by the
reranker's score (bar beside the page number); the section path shows where each passage sits in the paper.*
