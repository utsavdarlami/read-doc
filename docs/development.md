# Developing Document Reader

Setting it up, running it as a service, its settings, and where the code is. For what it does and how it works, see the
[README](../README.md); for using the app, the [user guide](user-guide.md).

## Run it locally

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

## Run it as a service, with Docker

To run it as a background service on a home server, use [Docker Compose](https://docs.docker.com/compose/) for Redis, the backend and the app, and run the three workers on the host as systemd user services, where the GPU and rerank workers can use the GPU without the NVIDIA Container Toolkit:

```bash
cp .env.example .env               # set REDIS_PASSWORD
docker compose up -d --build
(cd worker && uv sync && uv run python -m worker.download)   # the models: the services can't download them
for w in gpu query rerank; do
  systemctl --user link "$PWD/worker/document-reader-$w.service"
  systemctl --user enable --now "document-reader-$w"
done
```

Make the first account with `docker compose exec backend python -m app.features.accounts.cli add <name> <email> --admin` (it asks for a password), then open **http://localhost:8080** and sign in. The admin site, where you add and manage users, is **http://localhost:8081**. To reach the app from other devices, put an HTTPS reverse proxy in front of port 8080 (the app, `/api` and `/mcp` all go through it) and set `MCP_HOST` in `.env` to its host name. Every port is published on 127.0.0.1 only: Docker skips the host firewall, so `0.0.0.0` would reach the LAN, and over IPv6 possibly the internet. Everything starts with the machine and restarts if it crashes; the workers need `loginctl enable-linger` to start at boot without logging in.

- **Five containers.** `redis` holds the job queues and the results stream; `backend` runs the API (a small image: no models); `web` serves the built app and forwards `/api/*` to the backend and `/mcp` to `mcp`, so the app needs only one port; `mcp` is the MCP server over HTTP (see the README's "Connect Claude"); `rq-dashboard` shows the queues (below).
- **Three workers on the host.** `worker/` has its own environment with docling, the embedder, the reranker and CUDA PyTorch. The workers read PDFs from `backend/data/pdfs/` and send results through Redis; only the backend writes the database. The unit files assume the repo is at `~/Desktop/homeServer/apps/paper-reader`; edit their paths if not. Logs: `journalctl --user -u document-reader-gpu -f` (or `-query`, `-rerank`). On a 6 GB GPU the GPU worker (up to ~3 GB after embedding) and the rerank worker (~1 GB) share it.
- **The workers are sandboxed** (the unit files say how), because they open files other people made: they see their own code, the models and, for the GPU worker, the PDFs, all read-only, and have no network. They reach Redis through a socket in `run/`. After editing a unit file, run `python3 worker/sandbox_check.py`: it tries to get out of each one. After changing a model or running `uv sync`, run `uv run python -m worker.download` again.
- **Your data stays where it was.** The library is `backend/data/`, shared with a local run, and the workers keep their models in `~/.cache/huggingface`. Don't run both at once: stop one before starting the other.
- **Local ports.** The backend is also published on `localhost:8000` (for the stdio MCP server and `curl`), Redis on `localhost:6379`; neither is on the network.
- **Pipeline status:** `curl -s -H 'X-Reader-Admin: 1' -H 'Authorization: Bearer drt_...' localhost:8000/status | python3 -m json.tool`, with an admin's access token: the results stream (`undelivered`: not yet read; `pending`: read but not saved, and how old), queue depths, workers, the last results the API dropped and why, and documents in progress or failed. Backend logs: `docker compose logs -f backend` (`LOG_LEVEL=DEBUG` for more).
- **Job dashboard:** http://localhost:9181 (rq-dashboard) shows the `gpu`, `query` and `rerank` queues, the workers, and failed jobs with their tracebacks. Keep it local: it has no sign-in, and it can delete and requeue jobs.

After changing the code, run `docker compose up -d --build` again, or `systemctl --user restart document-reader-gpu document-reader-query document-reader-rerank` for the workers. Logs: `docker compose logs -f`.

## Limits

What one user may ask of the server is in `backend/app/limits.py`; the messages go to the app as they are.

| Limit | Value |
| --- | --- |
| One month (calendar, UTC) | 50 pages parsed, re-parsed or extracted from; admins have no limit, and an admin sets anyone's on the admin site (`users.page_limit`), or resets what they used this month (a negative row in `usage`) |
| One user's files | 1 GB; a guest's, 100 MB with the samples; admins have no limit, and an admin sets anyone's on the admin site (`users.storage_limit`, in MB). Counts the stored PDFs, not the text in the database |
| One user's saved text | 50 MB; a guest's, 5 MB; admins have no limit. Notes, chats with the passages found, schemas, edited values and names (`accounts/activity.py`, `SAVED`). A route that saves text calls `limits.keep_text` after writing, inside its transaction |
| A project's or document's name | 255 characters |
| One guest | 20 pages in all, 7 days |
| All guests | 300 pages a day (UTC) together, 200 guests at a time; 3 new ones a day and 30 tries an hour from one address (not counted on the tailnet) |
| One document | 50 MB (also in `frontend/src/lib/files.ts`) and 200 pages; an image, 64 million pixels |
| Documents waiting or being parsed | 20 per user, of which 2 are parsed at a time |
| Uploads, retries and re-parses together | 60 an hour |
| Renames; extractions | 60 an hour each |
| Searches and questions together | 30 a minute |
| Any other request's body | 1 MB |
| Memory (unit files) | GPU worker 6 GB, the others 3 GB each |

A crash answers "Something went wrong on the server (ref …)"; the reference finds the traceback in
`docker compose logs backend`. Why a document failed to parse is in `journalctl --user -u document-reader-gpu`.

## Accounts from the command line

- **The first admin** is made on the server: `python -m app.features.accounts.cli add <name> <email> --admin` (in Docker: `docker compose exec backend python -m app.features.accounts.cli ...`). It asks for the password, or reads one line from stdin. A library from before accounts goes to this first admin. `python -m app.features.accounts.cli password <name>` sets a new password if an admin is locked out; `list` shows everyone.
- **Signing in** sets a cookie (HttpOnly, SameSite=Lax, Secure over HTTPS) that lasts 30 days from its last use. Within 15 minutes, ten wrong passwords for one name from one address lock that name for that address only; 30 from one address lock the address, and 100 for one name lock the name. Changes sent from another site's page are refused.
- **Access tokens** (`drt_...`, sent as `Authorization: Bearer`) are for agents and scripts; they act as their user until revoked.
- Passwords are hashed with scrypt; of sessions and tokens only a SHA-256 is stored.
- **The admin site** (`frontend/src/admin`, port 8081; in development http://localhost:5173/admin.html) is for whoever runs the server; keep it off the public internet. Its requests carry `X-Reader-Admin`, which the app's own address strips (`frontend/Caddyfile`), so `/users` and `/status` are 404 there even for an admin. Whatever is public must therefore point at port 8080, never at 8081 or at the backend.
- **Guests** (`accounts/guests.py`) make their own account with a name and a password, while the switch on the admin site is on (table `settings`; off in a new library). `users.guest_until` is when they end: refused from then on, and deleted with their library and files by a sweep every 10 minutes.
- **Sample documents** are what each guest starts with: copies of exactly the documents set with `docker compose exec backend python -m app.features.accounts.cli samples PROJECT ID ...`, once for each project guests should have, e.g. `Bills` and `Papers` (without arguments it lists them). `ID=receipt` gives the copy a schema to extract with, from `backend/app/features/extract/examples/`; the fields there are the ones that come out right on the samples, and they affect each other, so run a changed one before keeping it. Look at each one first: any visitor can read it. A copy has the document's pages, blocks and search index, never its notes, questions or extracted values; its file is a hard link, so it takes no space. Renaming or re-parsing a sample changes it for new guests, and deleting it takes it off the list; copies that guests have stay as they are.
- **Suspending** someone refuses their sessions and access tokens from the next request on and takes their waiting jobs out of the queue; nothing is deleted. **Sign out everywhere** ends their sessions and revokes their tokens.
- **Deleting an account** (`POST /me/delete` with the password, Remove on the admin site, or a guest's end) removes the files, every row and the sign-ins at once. Text from documents also passes through Redis: a result is deleted from the stream as soon as it is saved, finished jobs go after 2 minutes, and the reconciler removes jobs of documents that no longer exist (`Scheduler.forget_deleted`, every minute). Redis's file on disk is rewritten every hour, as it otherwise keeps what was deleted. Jobs have a description of their own, because RQ's default is the call with its arguments, which the workers log.
- **What the app says about itself:** nothing on screen, in an API response or in a header names the parts inside (docling, GLiNER, the reranker, Redis). `model` and `stats` of an extraction stay in the database. Keep it so in new texts and error messages.
- **What is recorded about people** (`accounts/activity.py`): when they were last here, the addresses they used in the last 30 days (older ones are deleted; IPv6 is cut to its /64), and the pages they had processed (table `usage`). Not what they read or ask. The access log has no visitor addresses.
- **A visitor's address** is the last one in `X-Forwarded-For` outside our own network (`core/http.py`, `client_ip`), so one they make up is ignored. From this PC, its network or the tailnet it is `local`: `tailscale serve --tcp` passes no address on.
- **The privacy note** on the sign-in screen (`features/account/PrivacyDialog.tsx`) says what is kept, for how long and who could see it. Change it when that changes: new things recorded, backups, an outside service.
- **Browsers load only from our own address** (the `safe` snippet in `frontend/Caddyfile`): a font, script or API from elsewhere is blocked until it is added there. The dev server doesn't send these headers, so check such a change in Docker.
- **The MCP server keeps no sessions** (`stateless_http`), as they would be made before anyone shows a token.
- **The containers** have no root powers beyond what each needs, and a memory limit (`x-locked` in `compose.yml`).
- `/status` (the pipeline) is for admins too, as it names everyone's documents.

## Opening the dev server from another device

The Vite dev server finds the backend on port 8000 of the same host. If your device uses a name the dev server doesn't
know, allow it with `VITE_ALLOWED_HOSTS=<name> npm run dev`, and add the app's address to the backend's `CORS_ORIGINS`.

> Everything in the app and the API needs a sign-in. The job dashboard (`:9181`) and Redis have no accounts of their
> own: keep them off the public internet.

## Settings

| Variable | Where | Default | What it does |
| --- | --- | --- | --- |
| `DATA_DIR` | backend | `backend/data/` | Where your library lives: `library.db` plus the PDFs in `pdfs/`. Back this folder up to keep your work. |
| `CORS_ORIGINS` | backend | `http://localhost:5173` | Other addresses the app may be opened from, comma-separated. With Docker: none |
| `EMBED_DEVICE` | workers | automatic (query worker: `cpu`) | Force the search model onto `cpu` or `cuda` |
| `MIN_RELEVANCE` | backend | `0.5` | Search leaves out passages the reranker scores below this (0..1); set it in `.env`, then `docker compose up -d backend` |
| `RERANK_DEVICE` | rerank worker | automatic | Force the reranker onto `cpu` or `cuda` |
| `VITE_API_URL` | frontend | port 8000 on the same host | Where the app finds the backend |
| `VITE_ALLOWED_HOSTS` | frontend | none | Extra hostnames the dev server answers to |
| `REDIS_SOCKET` | workers | none | Reach Redis through this socket instead of `REDIS_HOST` and `REDIS_PORT`; the unit files set it |
| `DOCUMENT_READER_TOKEN` | MCP server (stdio) | none | The access token it acts with (Settings → Access tokens); over HTTP each caller sends its own instead |
| `DOCUMENT_READER_API` | MCP server | `http://localhost:8000` | Where the MCP server finds the backend (from another device: the app's address plus `/api`) |
| `MCP_HOST` | `mcp` service | `localhost` | The host name agents use to reach `/mcp`; requests naming any other host are refused |
| `PUBLIC_HOST` | `mcp` service | `localhost` | The same, for the app's name on the internet |

## Code

- `frontend/`: React, TypeScript and Vite. pdf.js draws the pages and handles text selection; blocks and highlights are drawn on top.
- `backend/`: FastAPI and SQLite. It loads no models: those run in `worker/`.
  - Uploading a PDF stores it and queues it (Redis + RQ). The worker segments it 10 pages per job and adds each result to the Redis Stream `pr:results`; the backend's `db-writer` consumer saves it, then queues the next chunk, so several uploads take turns. A reconciler re-queues anything unfinished, so nothing is lost if Redis, a worker or the backend restarts.
  - Once segmented, it's indexed for search: the backend groups blocks into paragraphs (each led by its section's heading path; small pieces such as list items or a receipt's price join their neighbours), the GPU worker embeds the new ones with a local model (EmbeddingGemma 2), and SQLite full-text search covers keywords; results merge both rankings. Each query is embedded by the query worker; if it doesn't answer within 2 seconds, search ranks by keyword alone and says so (`"semantic": false`). A keyword match counts only if it is at least averagely similar in meaning. The best 30 are then re-scored by the rerank worker (gte-reranker-modernbert-base, which reads the question and each passage together) and re-sorted by its `relevance`; if it doesn't answer within 5 seconds, the order stays (`"reranked": false`). `rerank=false` skips it.
  - Block ids are `pdf:page:index` and never change, so links, notes and citations stay valid. Ids are random text (`app/core/ids.py`); a library from before that is converted once on start (`migrations.random_ids`: every place a block id is kept, and the PDF files), after copying the database to `library.before-random-ids-*.db`.

Where things are. Each top-level folder is one thing that runs; inside the backend, each feature keeps its routes and
its tables together, and storage never commits on its own.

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
  admin/                 the admin site, a page of its own (admin.html): Admin (sign-in, frame), Users, UserDialogs
  features/account/      Session (who is signed in; the sign-in screen until someone is), SignIn, Settings and its
                         dialogs (password, access tokens, deleting)
  features/home/         the project list
  features/library/      the sidebar, its documents (useDocuments) and uploads (useUploads)
  features/reader/       Reader and PdfPage, the open document (useDocument), selection (useSelection),
                         annotations (useAnnotations), links to blocks (useBlockLinks), Notes, SelectionBar, RefCard
  features/ask/          Ask: AskPanel, ChatPicker, Turn, PassageCard; useAsk holds the chats
  styles/                index.css (imports every stylesheet in cascade order), tokens.css (colours, shadows,
                         radii for both themes), base.css, controls.css; each feature keeps its own .css
backend/app/              one folder per feature, each with its routes (routes.py) and its tables (repo.py)
  main.py                assembles the app: logging, startup, error handling, CORS, routers; `uvicorn app.main:app`
  limits.py              what one user may ask of the server: sizes, pages, rates
  state.py               the library and the pipeline, shared by the routes
  access.py              who is asking (cookie or access token), and the lookups that keep each user to their own
                         library: anything missing or someone else's is a 404
  core/                  what every feature uses: ids.py (random ids), http.py (a connection per request, the
                         same-site check, 404s), db/ (schema, migrations, Library)
  features/
    accounts/            sign-in, your account, access tokens, people (admins); security.py (scrypt, secrets,
                         the sign-in throttles); activity.py (visits, pages processed); cli.py: `python -m app.features.accounts.cli add|password|list`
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
  worker/download.py     `python -m worker.download`: every model, before the sandboxed services start
  sandbox_check.py       tries to get out of each service's sandbox
  worker/parse/          docling: a PDF's pages into blocks (README.md has an example)
  worker/search/         EmbeddingGemma 2 vectors for chunks and questions; the gte reranker
  worker/extract/        GLiNER: an extraction schema filled from a document's rows
  worker/results.py      the results stream
  tests/                 pytest; also checks worker and backend agree on job names and the model
```

Style: `uvx ruff check --fix && uvx ruff format` for Python (settings in `ruff.toml`), `npm run format` and
`npm run lint` in `frontend/` (Prettier, oxlint). The UI follows [`ui_design_guide.md`](../ui_design_guide.md); Python follows
[`code_writing_tips.md`](../code_writing_tips.md).

Main API routes: `POST /auth/login`, `POST /auth/logout`, `GET/POST /auth/guest`, `GET /me`, `GET /me/pages`, `GET /me/storage`, `PUT /me/password`, `POST /me/delete`, `GET/POST /me/tokens`, `DELETE /me/tokens/{id}`, `GET/POST /users`, `PUT /users/{id}/password`, `PUT /users/{id}/suspended`, `PUT /users/{id}/page-limit`, `PUT /users/{id}/storage-limit`, `POST /users/{id}/reset-pages`, `POST /users/{id}/sign-out`, `DELETE /users/{id}`, `GET/PUT /guests` (admins), `GET/POST /projects`, `GET/POST /projects/{id}/pdfs`, `GET /projects/{id}/search?q=` (or `POST` with the question in the body), `GET /schema-examples`, `GET /projects/{id}/sessions` (Ask chats), `GET /sessions/{id}/asks`, `PATCH/DELETE /sessions/{id}`, `POST /projects/{id}/asks` (ask and save), `POST /asks/{id}/rerun`, `GET /pdfs/{id}/blocks`, `GET /pdfs/{id}/file`, `GET/POST /pdfs/{id}/annotations`, `PATCH/DELETE /annotations/{id}`. The interactive docs (http://localhost:8000/docs) are off unless the backend runs with `API_DOCS=1`: they describe the server's insides, and `/api` is public.

Run the tests with `cd backend && uv run pytest` and `cd worker && uv run pytest` (Redis is faked; nothing needs to be running).

[NOTES.md](../NOTES.md) records how things work and why, with the findings behind each decision; [IDEAS.md](../IDEAS.md) holds the roadmap. Each worker folder (`worker/worker/parse/`, `search/`, `extract/`) has a README with a real input and output.
