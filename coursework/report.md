# Submission README outline

The course asks for one README (section 9A) with set contents. This is its outline: headings in order, with notes on
what to write under each. Replace every `TODO` and delete the notes in *italics* before submitting. Aim for 3–5 pages
plus figures; the course says no formal report is needed, so keep each part short.

---

# Document Reader: a Document Q&A Assistant

**Student:** TODO name, ID
**Course:** CS 530 / CS 530J, Vibe Coding Project · **Repository:** TODO link · **Video:** TODO link

## 1. What it does

*One paragraph: the problem (reading and searching a stack of research papers or receipts is slow; keyword search
misses passages that say the same thing in other words) and what the app does about it.*

*Then the three-step story a grader can follow:*
1. Upload PDFs or photos into a project. An AI model splits every page into labelled blocks (title, heading,
   paragraph, figure, table, equation…).
2. Ask a question. The app finds the passages that answer it, by meaning and by keyword, re-scored by a second
   model, best first, each with its document, page, section and a relevance bar.
3. Everything is saved: documents, blocks, highlights, notes and every question with its results, grouped into chats
   you can reopen, rename or delete.

**Figure F4** (home page) here.

## 2. How it works

**Figure F1** (architecture) and **Figure F2** (workflow) here.

*Short paragraph per piece, plain language. You must be able to explain this section in the video (course §5).*

- **Frontend:** React + TypeScript + Vite, pdf.js for rendering. Single-page app; URLs for projects, documents and
  passages.
- **Backend:** FastAPI (Python). Stores documents, serves the API, saves what the workers send back. Loads no models.
- **Workers:** three Python processes taking jobs from Redis queues: GPU worker (docling segmentation + embeddings),
  query worker (embeds questions on the CPU), rerank worker (re-scores candidates on the GPU).
- **Database:** SQLite (`backend/data/library.db`) with full-text search (FTS5); PDFs on disk in `backend/data/pdfs/`.
- **MCP server:** lets Claude read, search, quote and annotate the library (graduate enhancement, §8).

### The workflow the course asks for (§3D)

| Step | Upload a document | Ask a question |
| --- | --- | --- |
| User input | Drop a PDF or image | Type a question in Ask, choose "This document" or "All" |
| AI processing | docling layout model → blocks; chunker → paragraphs; EmbeddingGemma → vectors | Embed the question; cosine + BM25 search merged by rank; gte reranker re-scores the top 30; weak results (< 0.5) dropped |
| Database storage | `pdfs`, `blocks`, `chunks` (+ `chunks_fts`) | `sessions` (chats), `asks` (question + saved results) |
| Results displayed | Coloured block outlines on the page, progress in the sidebar | Ranked passages with section, page and relevance; click opens the document at the passage |
| Retrieve later | Reopen the project or a link to a passage | Chat picker lists past chats; questions and passages reload as they were |

## 3. Tools, frameworks, database and AI models

| Part | Used |
| --- | --- |
| AI coding assistant | Claude Code (TODO: model(s) used, and any other AI tool you used) |
| Frontend | React, TypeScript, Vite, pdf.js, Prettier |
| Backend | Python 3.12, FastAPI, uv, ruff, pytest |
| Database | SQLite with FTS5 |
| Job queue | Redis + RQ, rq-dashboard |
| Layout model | docling (IBM), layout analysis + OCR for images |
| Embedding model | EmbeddingGemma (256-dim, runs locally) |
| Reranker | `gte-reranker-modernbert-base` (runs locally) |
| Agent integration | MCP (Model Context Protocol) server, used from Claude Code |
| Deployment | Docker Compose; workers as systemd user services |

*One sentence on why local models: documents stay on the machine, no API key needed for the core feature.*

## 4. What is stored

**Figure F3** (database diagram) here.

*Short table: table → what it holds → user input or AI output. Make the point that both the user's input (question)
and the AI's output (ranked passages) are stored together, and that results are kept as they were found, so an old
chat doesn't change after re-indexing.*

## 5. Running it

*Copy the short version of "Getting started" from the main README; link to it for the rest. State:*
- Requirements: Docker, uv, Node.js 20.19+; GPU optional (CPU works, ~10× slower).
- First start downloads ~2 GB of models.
- `.env` from `.env.example`: only `REDIS_PASSWORD`, a placeholder in the example. No API keys needed for the web app.

**Sample data.** *The repo's `demo/` folder is gitignored, so name the files to download, e.g. the Docling Technical
Report (arXiv 2408.09869) plus 2–3 other open-access papers, and one photographed receipt.* Give 3 questions to try,
with what they should find. TODO: pick questions that work well on the sample set and test them.

## 6. Using it: a walkthrough

*Screenshots with one-line captions, in the order a new user meets them:*
- **F5** upload and progress · **F6** blocks on a page · **F7** Ask panel with results · **F8** passage opened and
  selected · **F10** highlights and margin notes · **F9** saved chats after a restart

## 7. Contribution

*Solo project: one short paragraph saying you did all of it (design, prompting, testing, fixes, report, video), and
what you did yourself versus what the AI generated: e.g. you chose the models and measured them, found the bugs by
testing, and reviewed and directed every change; Claude Code wrote most of the code.*

## 8. Graduate enhancement

*Name it in one line, then show its value with a figure. Candidates already built (pick one as the headline, mention
the others):*

1. **Answers grounded in the documents, with sources, through an agent with multiple tools.** Claude connects to the
   app's MCP server and uses 11 tools (`list_documents`, `outline`, `read`, `get_blocks`, `search`, `similar`,
   `notes`, `chats`, `annotate`, `edit_annotation`, `delete_annotation`). It writes an answer citing block ids like
   `[7:5:3]`; each id is a link that opens the document at that passage. **Figure F11.**
2. **A multistep AI workflow with intermediate results:** layout segmentation → paragraph chunks with section paths →
   embeddings → hybrid search → reranking → relevance floor. The Ask panel shows the intermediate signals (section
   path, relevance score, a note when search fell back to keyword only or wasn't reranked). **Figure F12.**
3. **A second AI capability:** document layout understanding (docling), separate from Q&A, which drives the block
   outlines, highlighting by block and citations.

*If open question 2 in README.md is done (an answer written in the Ask panel), make that the headline: it is exactly
the course's first example.*

*Include one measured result to show it was evaluated, not just built, e.g. the reranker comparison
(**Figure F13**): gte vs Qwen3 on speed and memory, and why gte was chosen.*

## 9. Known limitations

*Honest, short list. From NOTES.md "Known limits":*
- The Ask panel finds passages but doesn't write an answer (unless built before submission); written answers come
  from Claude via MCP.
- Tables and figures aren't searchable yet (no text for tables, no image for figures); notes aren't indexed.
- No user accounts; meant for a private network only.
- Relevance cutoff (0.5) is a judgement, not tuned on a labelled test set.
- Heavy to set up: three workers and ~2 GB of models.

## 10. What I learned

*3–5 bullets, drawn from the reflections. Link to reflection.md.*
