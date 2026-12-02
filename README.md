# Document Reader

A document reader for your browser that understands how each document is built.

Drop in research papers, statements, or photos of receipts. Every page is split into its parts (headings, paragraphs,
tables, figures), so you can read, highlight and take notes, find passages by asking a question, pull values out into
fields, and have Claude read and search your library for you. Every passage has a permanent address, so a note, a link or
a citation points at the exact sentence.

It runs on your own machine: the documents, the notes and the AI models that read them stay with you.

## Features

- **Projects and uploads.** Group documents into projects. Drop in PDFs, or PNG, JPEG and WebP images (a photographed
  receipt is read with OCR).
- **Document structure.** Each page is split into labelled blocks (title, heading, paragraph, table, figure, equation,
  reference), outlined on the page. Tables keep their rows and cells.
- **Highlights and notes.** Highlight text, whole blocks or part of a figure in four colours, and write notes that sit
  in the margin beside their passage.
- **Ask.** Type a question and get the passages that answer it, best first, across a project or in one document. Search
  goes by meaning as well as by keyword, then a second model re-scores the best ones.
- **Extract.** Pick or write a schema (store, date, total, items…) and the document's values fill it in. Each value is
  the document's own text, and clicking it highlights where it was found.
- **Claude, through MCP.** Claude can list, read, search and quote your library, citing the exact blocks it used, and
  highlight or annotate for you.
- **Accounts.** Everyone signs in and has their own library, which nobody else can see. An admin adds people; each
  person makes access tokens for Claude in Settings.
- **Links to anything.** Every project, document and passage has its own address, so a bookmark opens that exact spot.

How to use each of these: [docs/user-guide.md](docs/user-guide.md).

## How it works

![From a document to answers and extracted values](docs/diagrams/document-flow.svg)

1. **Upload and parse.** The backend stores the file and queues it, 10 pages per job. The GPU worker runs docling,
   which finds every block on the page with its kind and box (Heron), reads tables into rows and cells (TableFormer),
   and reads scans and photos with OCR (RapidOCR). The blocks are saved in SQLite, each with an id like
   `k3x9p2qa7m:1:2` (document, page, position) that never changes.
2. **Index for search.** The backend groups the blocks into paragraphs, each led by its section's headings.
   EmbeddingGemma 2 turns each paragraph into 256 numbers that capture its meaning, and SQLite's FTS5 indexes its words.
3. **Ask.** A question is embedded the same way (on the CPU, so it never waits behind a document). Paragraphs are ranked
   by meaning and by keyword, the two rankings are merged, and the reranker reads the question with each of the best 30
   to score them. Weak matches are left out. Each passage cites its blocks.
4. **Extract.** The backend reads the blocks as rows of text (a table row becomes
   `Item: Croissant  Qty: 2  Price: $5.00`), with every piece remembering its block and cell. GLiNER2.5 finds the text
   for each field of the schema, so a value always points back to where it is on the page.

![How the parts connect](docs/diagrams/architecture.svg)

- **web** (Caddy) serves the app and passes `/api` to the backend and `/mcp` to the MCP server, so everything is on one
  address.
- **backend** (FastAPI) handles accounts, projects, documents, notes, search, chats and extraction. It's the only
  process that writes the database, and it loads no models.
- **redis** holds the job queues (`gpu`, `query`, `rerank`) and the stream the workers send their results back on.
- **Workers** on the host run the models with PyTorch: the GPU worker (docling, document embeddings, extraction, one
  job at a time), the query worker (question embeddings, on the CPU) and the rerank worker. They read the PDFs but never
  the database.
- **mcp** turns the API into tools for Claude, acting with each caller's access token.

## Models

All run locally. The workers download them on first start (about 3.5 GB), then work offline.

| Model | Used for | Runs in | Size |
| --- | --- | --- | --- |
| [docling-layout-heron](https://huggingface.co/docling-project/docling-layout-heron) | Finding each block on a page, and its kind | gpu worker (docling) | 164 MB |
| [TableFormer](https://huggingface.co/docling-project/docling-models) (accurate mode) | A table's rows, columns and cells | gpu worker (docling) | 406 MB |
| [RapidOCR](https://github.com/RapidAI/RapidOCR) (PP-OCR) | The text of scans, photos and pages without a text layer | gpu worker (docling) | 62 MB, ships with the `rapidocr` package |
| [EmbeddingGemma 2](https://huggingface.co/google/embeddinggemma-2) | Meaning vectors (256 numbers) for paragraphs and questions | gpu worker (documents), query worker on the CPU (questions) | 1.5 GB |
| [gte-reranker-modernbert-base](https://huggingface.co/Alibaba-NLP/gte-reranker-modernbert-base) | Re-scoring a search's best passages against the question | rerank worker | 575 MB |
| [GLiNER2.5 base](https://huggingface.co/fastino/gliner2.5-base-v1) | Finding each schema field's value in a document | gpu worker | 748 MB |

Each worker folder shows its models on a real example: [parse](worker/worker/parse/README.md),
[search](worker/worker/search/README.md), [extract](worker/worker/extract/README.md). Why these models, and how they
were compared: [NOTES.md](NOTES.md) and [extractor/README.md](extractor/README.md).

## Tech stack

| Part | Built with |
| --- | --- |
| App | React 19, TypeScript, Vite; [pdf.js](https://mozilla.github.io/pdf.js/) draws the pages and handles text selection |
| Web server | [Caddy](https://caddyserver.com/) 2: serves the built app, passes `/api` and `/mcp` on |
| API | Python 3.12, [FastAPI](https://fastapi.tiangolo.com/), uvicorn |
| Database | [SQLite](https://sqlite.org/): the library, an FTS5 keyword index, and the vectors (ranked with NumPy) |
| Jobs | [Redis](https://redis.io/) 7.4 with [RQ](https://python-rq.org/) queues, and a Redis Stream for results |
| Models | [PyTorch](https://pytorch.org/) on CUDA, [docling](https://github.com/docling-project/docling), [sentence-transformers](https://sbert.net/), [transformers](https://huggingface.co/docs/transformers), [gliner2](https://pypi.org/project/gliner2/) |
| MCP | The [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk), over stdio or HTTP |
| Running it | Docker Compose for web, backend, mcp and redis; the workers as systemd user services, for the GPU |
| Tooling | uv, ruff and pytest for Python; npm, oxlint and Prettier for the app |

## Connect Claude (MCP)

Document Reader includes an [MCP](https://modelcontextprotocol.io/) server, so Claude can work with your library
without opening the PDFs. Ask things like:

- "What did I highlight in this project, and what did I write about it?"
- "Find where these papers disagree about colour, and quote them."
- "Highlight the passages with the key numbers, and note why each matters."

Claude cites the blocks it relies on (like `[m7c4h2pz9e:5:3]`), and each opens at
`/projects/<project>/documents/m7c4h2pz9e#m7c4h2pz9e:5:3`.

Claude works as you, with an **access token**: make one in **Settings → Access tokens**, one for each place you use
Claude, so you can revoke each on its own. It sees only your library. Settings shows this command with your address
and token filled in:

```bash
claude mcp add --transport http document-reader https://<app address>/mcp --header "Authorization: Bearer <token>"
```

That works for Claude Code, the Claude Agent SDK and any MCP client that can send a header. To run the server yourself
over stdio instead:

```bash
claude mcp add document-reader -e DOCUMENT_READER_TOKEN=<token> -e DOCUMENT_READER_API=https://<app address>/api \
  -- uv run /path/to/paper-reader/mcp/mcp_server.py
```

| Kind | Tools |
| --- | --- |
| Read | `list_documents`, `outline`, `read`, `get_blocks` |
| Find | `search` (meaning and keyword, reranked, with a relevance score), `similar` (passages making the same point as given blocks, in other documents by default), `notes` (your highlights and notes), `chats` (your Ask questions and what they found) |
| Write | `annotate`, `edit_annotation`, `delete_annotation` |

## Run it

You need Docker, [uv](https://docs.astral.sh/uv/), and an NVIDIA GPU for the workers (without one they use the CPU,
slowly).

```bash
cp .env.example .env                 # set REDIS_PASSWORD to a long random string
docker compose up -d --build         # web, backend, mcp, redis
(cd worker && uv sync)
for w in gpu query rerank; do        # the three workers, as systemd user services
  systemctl --user link "$PWD/worker/document-reader-$w.service"
  systemctl --user enable --now "document-reader-$w"
done
docker compose exec backend python -m app.features.accounts.cli add <name> <email> --admin
```

Then open **http://localhost:8080** and sign in. Running it without Docker, putting it behind HTTPS, every setting, the
code layout, the API and the tests: [docs/development.md](docs/development.md).

## Documentation

- [User guide](docs/user-guide.md): highlights, Ask, Extract, links and accounts, step by step.
- [Development](docs/development.md): setup, settings, operations, code layout, API, tests.
- Worker READMEs with real examples: [parse](worker/worker/parse/README.md), [search](worker/worker/search/README.md),
  [extract](worker/worker/extract/README.md).
- [NOTES.md](NOTES.md): how things work and why, with the measurements behind each choice. [IDEAS.md](IDEAS.md): what's
  next.
- The diagrams are drawn by [docs/diagrams/make_diagrams.py](docs/diagrams/make_diagrams.py), with logos from
  [Simple Icons](https://simpleicons.org) (CC0).
