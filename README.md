# Paper Reader

A reading desk for research papers, in your browser.

Drop in a stack of PDFs and Paper Reader splits every page into its parts: headings, paragraphs, figures, tables and equations. You can then read, highlight, take notes in the margin, and jump around a paper by its sections. Every passage has a permanent address, so you can link straight to a sentence or have Claude read, search and quote your library for you.

Everything runs on your own machine. Your papers, notes and the AI models that process them stay with you.

## What you can do

- **Organise papers into projects.** A project is a set of papers you read together: a literature review, a course, a reading group. Drag PDFs onto the page to add them.
- **See how each paper is built.** Every page is split into labelled blocks (title, heading, paragraph, figure, table, equation, reference…), each outlined in its own colour. Turn the outlines off with **Blocks** when you just want to read.
- **Highlight and underline.** Select text, click a block (Shift-click to add more), or Alt-drag a box around part of a figure. Pick one of four colours, underline it, or add a note.
- **Write notes in the margin.** Notes line up beside the passage they belong to. Switch to **List** to see every highlight in reading order (filter by colour, or show only those with notes), or to **Outline** to jump between sections.
- **Link to anything.** Every project, paper and passage has its own address, so a bookmark or a link you share opens exactly that spot (see [Links](#links)).
- **Ask Claude about your papers.** Connect Claude and it can list, read, search and quote your library, citing the exact passages it used, and highlight or annotate for you (see [Ask Claude about your papers](#ask-claude-about-your-papers)).
- **Read in the light or the dark.** Two themes, Marginalia (light) and Ink (dark), switched with the sun/moon button.

## Getting started

You need [uv](https://docs.astral.sh/uv/) (which installs Python 3.12+ for you) and [Node.js](https://nodejs.org/) 20.19+ or 22.12+.

Start the backend, which stores and processes your papers:

```bash
cd backend
uv sync
uv run uvicorn app:app --port 8000
```

Then, in a second terminal, start the app:

```bash
cd frontend
npm install
npm run dev
```

Open **http://localhost:5173**, create a project, and drop in a PDF.

The first time a paper is processed, the backend downloads its AI models (about 1.5 GB). After that it works offline. A GPU is used if PyTorch can see one, but isn't required.

## Using it

### Adding papers

Drop PDFs anywhere on the page, or use **Upload PDFs** in the sidebar. Each paper is processed once, a few pages at a time, and its progress shows in the sidebar. You can start reading straight away: blocks appear on the pages as they're found. If processing stops partway, **Retry** picks up where it left off.

### Highlights and notes

| To | Do this |
| --- | --- |
| Highlight text | Select it, then pick a colour in the toolbar |
| Highlight whole blocks | Click a block; Shift-click to add more, even across pages |
| Highlight part of a figure | Hold Alt and drag a box over it |
| Add a note | Choose **Note** in the toolbar, or click a highlight and write in its card |
| Save a note | Click away, or press ⌘/Ctrl + Enter |
| Go to the next / previous highlight | `]` / `[` |
| Clear the selection | Esc |

Clicking a block also opens a card with its text and a reference such as `@[7:5:3]`, which you can copy into your notes.

### Links

The address bar always shows where you are, so refresh, the back button and shared links all work:

| Address | Opens |
| --- | --- |
| `/` | Home: all your projects |
| `/projects/1` | A project |
| `/projects/1/papers/7` | A paper |
| `/projects/1/papers/7#7:5:3` | A paper, scrolled to that passage and selected |

Selecting a block puts its id in the address, so copying the address gives a link to that exact passage.

## Ask Claude about your papers

Paper Reader includes an [MCP](https://modelcontextprotocol.io/) server, so Claude (in Claude Code, Claude Desktop or the Claude Agent SDK) can work with your library without opening the PDFs. Ask things like:

- "Which of my papers discuss spatial organisation of documents? Quote the key passages."
- "Summarise section 3 of the Vistribute paper."
- "What did I highlight in this project, and what did I write about it?"
- "Highlight the paragraphs that define the method, and note why each matters."

Claude cites the passages it relies on by their block ids (like `[7:5:3]`), so you can open them with a link like `/projects/1/papers/7#7:5:3`.

**With Claude Code in this folder:** it's already set up. Start the backend, open Claude Code here, and allow the `paper-reader` server when asked.

**From anywhere else on the same machine:**

```bash
claude mcp add paper-reader -- uv run /path/to/paper-reader/backend/mcp_server.py
```

**From another computer** (say, a laptop reaching the backend on your desktop), either:

- point the server at the backend: `claude mcp add paper-reader -e PAPER_READER_API=http://my-desktop:8000 -- uv run /path/to/backend/mcp_server.py` (it needs only `uv` on the laptop), or
- serve it from the desktop over HTTP, so the laptop needs nothing installed: run `uv run backend/mcp_server.py --http --host <tailscale-ip> --allow-host my-desktop` on the desktop, then `claude mcp add --transport http paper-reader http://my-desktop:8765/mcp` on the laptop.

What Claude can do with it: `list_documents`, `outline`, `read`, `get_blocks`, `search` and `notes` to read; `annotate`, `edit_annotation` and `delete_annotation` to write.

## Using it from other devices

The app works from any device that can reach your machine, e.g. over [Tailscale](https://tailscale.com/): open `http://<your-machine>:5173`. It finds the backend on port 8000 of the same host. If your device uses a name the dev server doesn't know, allow it with `VITE_ALLOWED_HOSTS=<name> npm run dev`, and add the app's address to the backend's `CORS_ORIGINS`.

> **There are no accounts or passwords yet.** Anyone who can reach these ports can read and change your library, so only expose them on a private network.

## Settings

| Variable | Where | Default | What it does |
| --- | --- | --- | --- |
| `DATA_DIR` | backend | `backend/data/` | Where your library lives: `library.db` plus the PDFs in `pdfs/`. Back this folder up to keep your work. |
| `CORS_ORIGINS` | backend | `http://localhost:5173` | Addresses the app may be opened from, comma-separated |
| `EMBED_DEVICE` | backend | automatic | Force the search model onto `cpu` or `cuda` |
| `VITE_API_URL` | frontend | port 8000 on the same host | Where the app finds the backend |
| `VITE_ALLOWED_HOSTS` | frontend | none | Extra hostnames the dev server answers to |
| `PAPER_READER_API` | MCP server | `http://localhost:8000` | Where the MCP server finds the backend |

## For developers

- `frontend/`: React, TypeScript and Vite. pdf.js draws the pages and handles text selection; blocks and highlights are drawn on top.
- `backend/`: FastAPI, [docling](https://github.com/docling-project/docling) and SQLite.
  - Uploading a PDF stores it and segments it in the background, 10 pages at a time.
  - Once segmented, it's indexed for search with a local embedding model (EmbeddingGemma 2) plus SQLite full-text search; results merge both rankings.
  - Block ids are `pdf:page:index` and never change, so links, notes and citations stay valid.
- `backend/mcp_server.py`: the MCP server. It talks to the backend over HTTP and declares its own dependencies.

Main API routes: `GET/POST /projects`, `GET/POST /projects/{id}/pdfs`, `GET /projects/{id}/search?q=`, `GET /pdfs/{id}/blocks`, `GET /pdfs/{id}/file`, `GET/POST /pdfs/{id}/annotations`, `PATCH/DELETE /annotations/{id}`. Interactive docs are at http://localhost:8000/docs while the backend runs.

Run the tests with `cd backend && uv run pytest`.

[NOTES.md](NOTES.md) records how things work and why; [IDEAS.md](IDEAS.md) holds the roadmap.
