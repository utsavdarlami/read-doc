# Document Reader

A document reader for your browser that understands how each document is built.

Drop in a stack of PDFs, or photos and scans of receipts, and it splits every page into its parts: headings, paragraphs, figures, tables and equations. You can then read, highlight, take notes in the margin, and jump around a document by its sections. Every passage has a permanent address, so you can link straight to a sentence or have Claude read, search and quote your library for you.

It works well with research papers today. Next come receipts, invoices and other financial documents, with extraction, analysis and generated results built on the same blocks.

Everything runs on your own machine. Your documents, notes and the AI models that process them stay with you.

## What you can do

- **Organise documents into projects.** A project is a set of documents you work on together: a literature review, a course, a month of expenses. Drag PDFs or images onto the page to add them.
- **See how each document is built.** Every page is split into labelled blocks (title, heading, paragraph, figure, table, equation, reference…), each outlined in its own colour. Turn the outlines off with **Blocks** when you just want to read.
- **Highlight and underline.** Select text, click a block (Shift-click to add more), or Alt-drag a box around part of a figure. Pick one of four colours, underline it, or add a note.
- **Write notes in the margin.** Notes line up beside the passage they belong to. Switch to **List** to see every highlight in reading order (filter by colour, or show only those with notes), or to **Outline** to jump between sections.
- **Find passages by asking.** Open **Ask** (or press `/`) and type a question. You get the passages that answer it, best first, across the project or in the open document. Click one and the document opens at it, with its blocks selected so you can highlight them (see [Asking questions](#asking-questions)).
- **Link to anything.** Every project, document and passage has its own address, so a bookmark or a link you share opens exactly that spot (see [Links](#links)).
- **Ask Claude about your documents.** Connect Claude and it can list, read, search and quote your library, citing the exact passages it used, and highlight or annotate for you (see [Ask Claude about your documents](#ask-claude-about-your-documents)).
- **Read in the light or the dark.** Two themes, Marginalia (light) and Ink (dark), switched with the sun/moon button.

## Getting started

You need [uv](https://docs.astral.sh/uv/) (which installs Python 3.12+ for you), [Node.js](https://nodejs.org/) 20.19+ or 22.12+, and Docker (for Redis).

The AI work happens in three **workers**, which take jobs from Redis queues: the **GPU worker** segments documents with docling and embeds them for search, the **query worker** embeds search queries (on the CPU, so a search never waits behind a document), and the **rerank worker** re-scores each search's best candidates with a reranker model (on the GPU, in its own queue for the same reason). The backend loads no models: it stores your documents, serves the app and saves what the workers send back.

1. Create `.env` with a Redis password, then start Redis:

   ```bash
   cp .env.example .env        # then set REDIS_PASSWORD to a long random string
   docker compose up -d redis
   ```

2. Start the three workers, each in its own terminal (the GPU and rerank workers use the CPU if PyTorch sees no GPU):

   ```bash
   cd worker
   uv sync
   uv run --env-file ../.env python -m worker.serve gpu   # and in two more terminals: ... query, ... rerank
   ```

3. In another terminal, start the backend:

   ```bash
   cd backend
   uv sync
   uv run --env-file ../.env uvicorn app.main:app --port 8000
   ```

4. In another terminal, start the app:

   ```bash
   cd frontend
   npm install
   npm run dev
   ```

5. Make yourself an account (you're asked for a password), then open **http://localhost:5173**, sign in, create a project, and drop in a PDF:

   ```bash
   cd backend
   uv run python -m app.features.accounts.cli add <name> <email> --admin
   ```

The first time they start, the workers download docling's models, the search model and the reranker (about 2 GB). After that it works offline. Uploads are accepted while a worker or Redis is down and are processed once they're back; while the query worker is down, search finds passages by keyword only, and while the rerank worker is down (or busy for more than 5 seconds) it returns them unreranked.

### Or run it with Docker

To run it as a background service on a home server, use [Docker Compose](https://docs.docker.com/compose/) for Redis, the backend and the app, and run the three workers on the host as systemd user services, where the GPU and rerank workers can use the GPU without the NVIDIA Container Toolkit:

```bash
cp .env.example .env               # set REDIS_PASSWORD
docker compose up -d --build
(cd worker && uv sync)
for w in gpu query rerank; do
  systemctl --user link "$PWD/worker/document-reader-$w.service"
  systemctl --user enable --now "document-reader-$w"
done
```

Make the first account with `docker compose exec backend python -m app.features.accounts.cli add <name> <email> --admin` (it asks for a password), then open **http://localhost:8080** and sign in. From your other devices, over Tailscale only: `sudo tailscale serve --bg --http 8080 http://127.0.0.1:8080` once (and `--http 9181 http://127.0.0.1:9181` for the job dashboard), then `http://<your-machine>:8080`. Every port is published on 127.0.0.1 only: Docker skips the host firewall, so `0.0.0.0` would reach the LAN, and over IPv6 possibly the internet. Everything starts with the machine and restarts if it crashes; the workers need `loginctl enable-linger` to start at boot without logging in.

- **Five containers.** `redis` holds the job queues and the results stream; `backend` runs the API (a small image: no models); `web` serves the built app and forwards `/api/*` to the backend and `/mcp` to `mcp`, so the app needs only one port; `mcp` is the MCP server over HTTP (see Ask Claude about your documents); `rq-dashboard` shows the queues (below).
- **Three workers on the host.** `worker/` has its own environment with docling, the embedder, the reranker and CUDA PyTorch. The workers read PDFs from `backend/data/pdfs/` and send results through Redis; only the backend writes the database. The unit files assume the repo is at `~/Desktop/homeServer/apps/paper-reader`; edit their paths if not. Logs: `journalctl --user -u document-reader-gpu -f` (or `-query`, `-rerank`). On a 6 GB GPU the GPU worker (up to ~3 GB after embedding) and the rerank worker (~1 GB) share it.
- **Your data stays where it was.** The library is `backend/data/`, shared with a local run, and the workers keep their models in `~/.cache/huggingface`. Don't run both at once: stop one before starting the other.
- **The MCP server still works.** The backend is also published on `localhost:8000`, as before. Redis is on `localhost:6379`, never on the network.
- **Pipeline status:** `curl -s localhost:8000/status | python3 -m json.tool`, or `http://<your-machine>:8080/api/status` from another device: the results stream (`undelivered`: not yet read; `pending`: read but not saved, and how old), queue depths, workers, the last results the API dropped and why, and documents in progress or failed. Backend logs: `docker compose logs -f backend` (`LOG_LEVEL=DEBUG` for more).
- **Job dashboard:** http://localhost:9181, or `:9181` on the tailnet (rq-dashboard) shows the `gpu`, `query` and `rerank` queues, the workers, and failed jobs with their tracebacks. Local only: it can delete and requeue jobs.

After changing the code, run `docker compose up -d --build` again, or `systemctl --user restart document-reader-gpu document-reader-query document-reader-rerank` for the workers. Logs: `docker compose logs -f`.

## Using it

### Adding documents

Drop PDFs anywhere on the page, or use **Add documents** in the sidebar. PNG, JPEG and WebP images (a photographed receipt, a scan) work too: each becomes a one-page document, and its text is read with OCR. Each document is processed once, a few pages at a time, and its progress shows in the sidebar. You can start reading straight away: blocks appear on the pages as they're found. If processing stops partway, **Retry** picks up where it left off.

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
| Copy a block's text | Click the block, then **Copy text** or ⌘/Ctrl + C |

Clicking a block also opens a card with its text and a reference such as `@[m7c4h2pz9e:5:3]`. **Copy text** copies the block's text; **Copy reference** copies the reference, to paste into your notes.

### Asking questions

**Ask** in the top bar (or `/`) opens a panel beside the paper. Type a question and press Enter. The panel lists the passages that answer it, best first. Each passage shows its document, page and section, with your question's words marked; the bar beside the page number shows how strongly it matches. Search goes by meaning as well as by keyword, so a passage that says the same thing in other words is found too.

- With a document open, choose **This document** or **All** under the question box to set where each question searches.
- Click a passage to open it. The document scrolls to it and selects its blocks, so the highlight toolbar is ready.
- Questions are kept in **chats**, saved with the project together with the passages found, so they're still there after a reload and on your other devices. A new chat is named after its first question. The chat's name at the top of the panel opens the list of chats; the pencil icon starts a **New chat**, and ⋯ renames or deletes the open one. The panel reopens the chat you used last.
- Hover a question and click the circular arrow to search again (for documents added or changed since).
- If you delete a document, questions asked of it alone go with it; in the others its passages stay, marked **Deleted**.
- A note under the results tells you when search was weaker than usual: matched by keyword only, not reranked, or documents still being processed.

This finds passages; it doesn't write answers. To get an answer written with citations, connect Claude (below).

### Links

The address bar always shows where you are, so refresh, the back button and shared links all work:

| Address | Opens |
| --- | --- |
| `/` | Home: all your projects |
| `/settings` | Your account, access tokens and (admins) people |
| `/projects/k3x9p2qa7m` | A project |
| `/projects/k3x9p2qa7m/documents/m7c4h2pz9e` | A document |
| `/projects/k3x9p2qa7m/documents/m7c4h2pz9e#m7c4h2pz9e:5:3` | A document, scrolled to that passage and selected |

Ids are random (ten lowercase letters and digits), so an address says nothing about how many projects or documents there are, and can't be guessed. A block's id starts with its document's. Links only open for the person whose library it is.

Selecting a block puts its id in the address, so copying the address gives a link to that exact passage.

## Ask Claude about your documents

Document Reader includes an [MCP](https://modelcontextprotocol.io/) server, so Claude (in Claude Code, Claude Desktop or the Claude Agent SDK) can work with your library without opening the PDFs. Ask things like:

- "What did I highlight in this project, and what did I write about it?"
- "Highlight the passages with the key numbers, and note why each matters."

Claude cites the passages it relies on by their block ids (like `[m7c4h2pz9e:5:3]`), so you can open them with a link like `/projects/k3x9p2qa7m/documents/m7c4h2pz9e#m7c4h2pz9e:5:3`.

Claude works as you, with an **access token**: make one in **Settings → Access tokens** (one per place you use Claude, so you can revoke each on its own). It sees only your library. Settings also shows the command below with your address filled in.

**By URL (nothing to install):** with Docker, the `mcp` service serves it over HTTP at `/mcp` on the app's own address. Set `MCP_HOST` in `.env` to the name your devices use for the app (behind a reverse proxy, its host name), then:

```bash
claude mcp add --transport http document-reader https://<app address>/mcp --header "Authorization: Bearer <token>"
```

One `mcp` service serves everyone: it passes each caller's token on to the backend. This works for Claude Code, the Agent SDK and any MCP client that can send a header.

**With Claude Code in this folder:** it's already set up (`.mcp.json`). Put your token in the environment first (`export DOCUMENT_READER_TOKEN=drt_...`), start the backend, open Claude Code here, and allow the `document-reader` server when asked.

**From anywhere else on the same machine:**

```bash
claude mcp add document-reader -e DOCUMENT_READER_TOKEN=<token> -- uv run /path/to/paper-reader/mcp/mcp_server.py
```

What Claude can do with it:
- **Read:** `list_documents`, `outline`, `read`, `get_blocks`.
- **Find:** `search` (meaning and keyword, reranked, with a relevance score; weak matches left out), `similar` (passages that make the same point as given blocks, in other documents by default), `notes` (your highlights and notes, filtered by colour or words) and `chats` (the questions you asked in the Ask panel, with what they found).
- **Write:** `annotate`, `edit_annotation` and `delete_annotation`.

## Accounts

Everyone signs in, with their name or email and a password, and has their own library: their projects, documents, notes, chats and extractions, which nobody else can see or reach, even with a link. There's no sign-up page. An admin adds people in **Settings → People** and can set a forgotten password or remove someone (with their whole library).

- **The first admin** is made on the server: `python -m app.features.accounts.cli add <name> <email> --admin` (in Docker: `docker compose exec backend python -m app.features.accounts.cli ...`). It asks for the password, or reads one line from stdin. A library from before accounts goes to this first admin. `python -m app.features.accounts.cli password <name>` sets a new password if an admin is locked out; `list` shows everyone.
- **Signing in** sets a cookie (HttpOnly, SameSite=Lax, Secure over HTTPS) that lasts 30 days from its last use. Ten wrong passwords for one name within 15 minutes lock that name for the rest of them. Changes sent from another site's page are refused.
- **Access tokens** (`drt_...`, sent as `Authorization: Bearer`) are for agents and scripts; they act as their user until revoked.
- Passwords are hashed with scrypt; of sessions and tokens only a SHA-256 is stored.
- `/status` (the pipeline) is for admins only, as it names everyone's documents.

## Using it from other devices

The app works from any device that can reach your machine, e.g. over [Tailscale](https://tailscale.com/): open `http://<your-machine>:5173`. It finds the backend on port 8000 of the same host. If your device uses a name the dev server doesn't know, allow it with `VITE_ALLOWED_HOSTS=<name> npm run dev`, and add the app's address to the backend's `CORS_ORIGINS`.

> Everything in the app and the API needs a sign-in (see [Accounts](#accounts)). The job dashboard (`:9181`) and Redis have no accounts of their own: keep them off the public internet.

## Settings

| Variable | Where | Default | What it does |
| --- | --- | --- | --- |
| `DATA_DIR` | backend | `backend/data/` | Where your library lives: `library.db` plus the PDFs in `pdfs/`. Back this folder up to keep your work. |
| `CORS_ORIGINS` | backend | `http://localhost:5173` | Addresses the app may be opened from, comma-separated |
| `EMBED_DEVICE` | workers | automatic (query worker: `cpu`) | Force the search model onto `cpu` or `cuda` |
| `MIN_RELEVANCE` | backend | `0.5` | Search leaves out passages the reranker scores below this (0..1); set it in `.env`, then `docker compose up -d backend` |
| `RERANK_DEVICE` | rerank worker | automatic | Force the reranker onto `cpu` or `cuda` |
| `VITE_API_URL` | frontend | port 8000 on the same host | Where the app finds the backend |
| `VITE_ALLOWED_HOSTS` | frontend | none | Extra hostnames the dev server answers to |
| `DOCUMENT_READER_TOKEN` | MCP server (stdio) | none | The access token it acts with (Settings → Access tokens); over HTTP each caller sends its own instead |
| `DOCUMENT_READER_API` | MCP server | `http://localhost:8000` | Where the MCP server finds the backend (from another device: the app's address plus `/api`) |
| `MCP_HOST` | `mcp` service | `localhost` | The host name agents use to reach `/mcp`; requests naming any other host are refused |

## For developers

- `frontend/`: React, TypeScript and Vite. pdf.js draws the pages and handles text selection; blocks and highlights are drawn on top.
- `backend/`: FastAPI, [docling](https://github.com/docling-project/docling) and SQLite.
  - Uploading a PDF stores it and queues it (Redis + RQ). The worker segments it 10 pages per job and adds each result to the Redis Stream `pr:results`; the backend's `db-writer` consumer saves it, then queues the next chunk, so several uploads take turns. A reconciler re-queues anything unfinished, so nothing is lost if Redis, a worker or the backend restarts.
  - Once segmented, it's indexed for search: the backend groups blocks into paragraphs (each led by its section's heading path; small pieces such as list items or a receipt's price join their neighbours), the GPU worker embeds the new ones with a local model (EmbeddingGemma 2), and SQLite full-text search covers keywords; results merge both rankings. Each query is embedded by the query worker; if it doesn't answer within 2 seconds, search ranks by keyword alone and says so (`"semantic": false`). A keyword match counts only if it is at least averagely similar in meaning. The best 30 are then re-scored by the rerank worker (gte-reranker-modernbert-base, which reads the question and each passage together) and re-sorted by its `relevance`; if it doesn't answer within 5 seconds, the order stays (`"reranked": false`). `rerank=false` skips it.
  - Block ids are `pdf:page:index` and never change, so links, notes and citations stay valid. Ids are random text (`app/core/ids.py`); a library from before that is converted once on start (`migrations.random_ids`: every place a block id is kept, and the PDF files), after copying the database to `library.before-random-ids-*.db`.

Where things are. Each layer has one job: the HTTP layer validates and maps errors, the work happens in the modules
below it, and storage never commits on its own.

```
frontend/src/
  main.tsx, App.tsx      entry point; App only connects the hooks and lays out the screen
  hooks/                 app-wide state: useRoute (the address bar), useProjects, useNotice, useTheme, useKeyboard
  shell/                 the frame: Titlebar, AppDialogs, FloatingBar (notices, zoom), file drop; shell.css,
                         panel.css (the side panel), responsive.css
  components/            shared controls: Dialogs, Menu, icons
  lib/api/               the backend client, one module per area (projects, documents, annotations, chats)
  lib/                   format.ts (times, names), files.ts (what can be uploaded), storage.ts (localStorage),
                         annotate.ts (selections, anchors), route.ts (URLs)
  features/account/      Session (who is signed in; the sign-in screen until someone is), SignIn, Settings and its
                         dialogs (password, access tokens, people)
  features/home/         the project list
  features/library/      the sidebar, its documents (useDocuments) and uploads (useUploads)
  features/reader/       Reader and PdfPage, the open document (useDocument), selection (useSelection),
                         annotations (useAnnotations), links to blocks (useBlockLinks), Notes, SelectionBar, RefCard
  features/ask/          Ask: AskPanel, ChatPicker, Turn, PassageCard; useAsk holds the chats
  styles/                index.css (imports every stylesheet in cascade order), tokens.css (colours, shadows,
                         radii for both themes), base.css, controls.css; each feature keeps its own .css
backend/app/              one folder per feature, each with its routes (routes.py) and its tables (repo.py)
  main.py                assembles the app: logging, startup, error handling, CORS, routers; `uvicorn app.main:app`
  state.py               the library and the pipeline, shared by the routes
  access.py              who is asking (cookie or access token), and the lookups that keep each user to their own
                         library: anything missing or someone else's is a 404
  core/                  what every feature uses: ids.py (random ids), http.py (a connection per request, the
                         same-site check, 404s), db/ (schema, migrations, Library)
  features/
    accounts/            sign-in, your account, access tokens, people (admins); security.py (scrypt, secrets,
                         the sign-in throttle); cli.py: `python -m app.features.accounts.cli add|password|list`
    projects/            projects, and deleting one with its files
    documents/           uploads (convert.py: images become one-page PDFs), the PDF, its blocks, re-parse
    annotations/         highlights and notes
    search/              GET/POST /projects/{id}/search; retrieval/: chunking (blocks into paragraphs), indexing
                         (vectors in step with blocks), ranking (cosine + BM25, fused), passages (rerank, headings)
    ask/                 the Ask panel's chats and their saved questions
    extract/             schemas and extractions; rules.py (allowed schemas, value places), layout.py (a
                         document as rows of text for the extractor)
  pipeline/              the job pipeline: __init__ (wiring, background loops), scheduler (what each PDF needs
                         next), results (saving what the workers send), jobqueue (queue, stream and job names),
                         status and routes (GET /health, GET /status)
backend/tests/           pytest; Redis is fakeredis, the workers are fakes run by a real RQ worker
mcp/
  mcp_server.py          the MCP server: talks to the backend over HTTP, declares its own dependencies
  Dockerfile             the `mcp` service; its tests are backend/tests/test_mcp_server.py
worker/
  worker/serve.py        `python -m worker.serve gpu|query|rerank`
  worker/parse/          docling: a PDF's pages into blocks (README.md has an example)
  worker/search/         EmbeddingGemma 2 vectors for chunks and questions; the gte reranker
  worker/extract/        GLiNER: an extraction schema filled from a document's rows
  worker/results.py      the results stream
  tests/                 pytest; also checks worker and backend agree on job names and the model
```

Style: `uvx ruff check --fix && uvx ruff format` for Python (settings in `ruff.toml`), `npm run format` and
`npm run lint` in `frontend/` (Prettier, oxlint). The UI follows `ui_design_guide.md`; Python follows
`code_writing_tips.md`.

Main API routes: `POST /auth/login`, `POST /auth/logout`, `GET /me`, `PUT /me/password`, `GET/POST /me/tokens`, `DELETE /me/tokens/{id}`, `GET/POST /users`, `PUT /users/{id}/password`, `DELETE /users/{id}` (admins), `GET/POST /projects`, `GET/POST /projects/{id}/pdfs`, `GET /projects/{id}/search?q=` (or `POST` with the question in the body), `GET /projects/{id}/sessions` (Ask chats), `GET /sessions/{id}/asks`, `PATCH/DELETE /sessions/{id}`, `POST /projects/{id}/asks` (ask and save), `POST /asks/{id}/rerun`, `GET /pdfs/{id}/blocks`, `GET /pdfs/{id}/file`, `GET/POST /pdfs/{id}/annotations`, `PATCH/DELETE /annotations/{id}`. Interactive docs are at http://localhost:8000/docs while the backend runs.

Run the tests with `cd backend && uv run pytest` and `cd worker && uv run pytest` (Redis is faked; nothing needs to be running).

[NOTES.md](NOTES.md) records how things work and why; [IDEAS.md](IDEAS.md) holds the roadmap.
