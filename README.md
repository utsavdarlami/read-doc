# Document Reader

A web-based document workspace for reading, searching, annotating and extracting information from PDFs and images.
A public deployment is available at <https://reader.utsavdarlami.com.np/>. Its AI models are self-hosted on the
application server instead of being accessed through paid external APIs.

Research papers, statements and receipts can be difficult to search because their meaning depends on page structure,
and the same idea may be written in different words. Document Reader splits each page into labelled parts such as
headings, paragraphs, tables and figures, then keeps their text and position together.

You can read and annotate documents, ask questions to find relevant passages, extract values into structured fields and
let Claude search the library through MCP. Every passage has a permanent address, so notes, links and citations open at
the exact source. Documents and notes stay in each user's account, while the self-hosted AI models run on the
application server.

## Contents

- [Features](#features)
- [Services and models](#services-and-models)
- [Tech stack](#tech-stack)
- [Connect Claude through MCP](#connect-claude-mcp)
- [Run it](#run-it)
- [Documentation](#documentation)

![How the parts connect](docs/diagrams/architecture.svg)

- **web** (Caddy) serves the app and passes `/api` to the backend and `/mcp` to the MCP server, so everything is on one
  address.
- **backend** (FastAPI) handles accounts, projects, documents, notes, search, chats and extraction. It's the only
  process that writes the database, and it loads no models.
- **redis** holds the job queues (`gpu`, `query`, `rerank`) and the stream the workers send their results back on.
- **Workers** on the host run the models with PyTorch: the GPU worker (docling, document embeddings, extraction, one
  job at a time), the query worker (question embeddings, on the CPU) and the rerank worker. They read the PDFs but never
  the database.
- **mcp** turns the backend's API into tools for Claude. It never touches the database or the queues: each tool call is
  an HTTP request to the backend with the caller's access token, so Claude sees and changes exactly what that person
  could in the app.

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

## Services and models

All run locally. The workers download them on first start (about 3.5 GB), then work offline. They're grouped below by
the service that runs them, each with the path a document takes through it. Each row shows what the model did with the
same sample, a small
bakery receipt; **See it →** opens the worker's README with the full input and output.

### Parser service

![Parser service: from a file to blocks](docs/diagrams/parser-flow.svg)

The backend stores the file and queues it, 10 pages per job. The GPU worker runs docling, which finds every block on the
page with its kind and box (Heron), reads tables into rows and cells (TableFormer), and reads scans and photos with OCR
(RapidOCR). The blocks are saved in SQLite, each with an id like `k3x9p2qa7m:1:2` (document, page, position) that never
changes.

Used by [uploads](docs/user-guide.md#adding-documents) (PDFs, photos and scans), the
[blocks you see on each page](docs/user-guide.md#reading), [highlights and
notes](docs/user-guide.md#highlights-and-notes),
and everything after it: search and extraction read these blocks. Runs in the **gpu worker**, through docling
([`worker/worker/parse/`](worker/worker/parse/README.md)).

| Detected document structure |
| --- |
| [![Detected document blocks](coursework/figures/f6-blocks.png)](coursework/figures/f6-blocks.png) |
| Coloured outlines show the detected block types, and the open card contains the block's permanent reference. |

| Model | What it does, on the sample receipt | Size |
| --- | --- | --- |
| [docling-layout-heron](https://huggingface.co/docling-project/docling-layout-heron) | Finds each block on a page and what kind it is. The receipt page becomes 4 blocks (a heading, a paragraph, a table, a line of text), each with its box on the page. [See it →](worker/worker/parse/README.md#example) | 164 MB |
| [TableFormer](https://huggingface.co/docling-project/docling-models) (accurate mode) | Reads a table's structure. The receipt's table becomes 3 rows × 3 columns: 9 cells, headers marked, each with its box. [See it →](worker/worker/parse/README.md#example) | 406 MB |
| [RapidOCR](https://github.com/RapidAI/RapidOCR) (PP-OCR) | Reads the text in photos and scans, and in pages whose text layer is broken, so they get blocks like any PDF. | 62 MB, ships with the `rapidocr` package |

### Search and ranking service

![Search and ranking service](docs/diagrams/search-flow.svg)

The backend groups the blocks into paragraphs, each led by its section's headings. EmbeddingGemma 2 turns each paragraph
into 256 numbers that capture its meaning, and SQLite's FTS5 indexes its words. A question is embedded the same way (on
the CPU, so it never waits behind a document). Paragraphs are ranked by meaning and by keyword, the two rankings are
merged, and the reranker reads the question with each of the best 30 to score them. Weak matches are left out. Each
passage cites its blocks.

Used by [Ask](docs/user-guide.md#asking-questions) and by Claude's `search` and `similar` tools
([MCP](#connect-claude-mcp)). Documents are embedded in the **gpu worker**, questions in the **query worker** (on the
CPU, so a search never waits behind a document), and the best results are re-scored in the **rerank worker**
([`worker/worker/search/`](worker/worker/search/README.md)).

| Ranked results | Opened source | Saved chats |
| --- | --- | --- |
| [![Ask results](coursework/figures/f7-ask.png)](coursework/figures/f7-ask.png) | [![Opened source passage](coursework/figures/f8-open-passage.png)](coursework/figures/f8-open-passage.png) | [![Saved Ask chats](coursework/figures/f9-persistence.png)](coursework/figures/f9-persistence.png) |
| Search a project. | Inspect the cited passage. | Reopen earlier questions. |

| Model | What it does, on the sample receipt | Size |
| --- | --- | --- |
| [EmbeddingGemma 2](https://huggingface.co/google/embeddinggemma-2) | Turns text into 256 numbers that capture its meaning, so search finds a passage that uses other words. The receipt scores 0.83 for "how much was the croissant", 0.55 for "transformer attention heads". [See it →](worker/worker/search/README.md#example-embedding) | 1.5 GB |
| [gte-reranker-modernbert-base](https://huggingface.co/Alibaba-NLP/gte-reranker-modernbert-base) | Reads a question and a passage together and scores the match from 0 to 1. For "how much was the croissant": the croissant's line 0.93, the total 0.78, the thank-you line 0.62. [See it →](worker/worker/search/README.md#example-reranking) | 575 MB |

### Extraction service

![Extraction service: from a schema to values on the page](docs/diagrams/extraction-flow.svg)

The backend reads the blocks as rows of text (a table row becomes `Item: Croissant  Qty: 2  Price: $5.00`), with every
piece remembering its block and cell. GLiNER2.5 finds the text for each field of the schema, so a value always points
back to where it is on the page.

Used by [Extract](docs/user-guide.md#extracting-values): a schema's fields filled from the open document, each value
shown where it was found. Runs in the **gpu worker**, one job at a time beside docling
([`worker/worker/extract/`](worker/worker/extract/README.md)).

[<img src="coursework/figures/f17-extract.png" alt="Extracted receipt values linked to their source" width="760">](coursework/figures/f17-extract.png)

*Selecting an extracted value highlights the line or table cell it came from.*

| Schema and extracted output |
| --- |
| [![Receipt extraction schema and its output](coursework/figures/f20-extraction-schema-output.png)](coursework/figures/f20-extraction-schema-output.png) |
| The schema defines the requested fields, and the result panel shows the extracted values and items marked for review. |

| Model | What it does, on the sample receipt | Size |
| --- | --- | --- |
| [GLiNER2.5 base](https://huggingface.co/fastino/gliner2.5-base-v1) | Finds the text for each field of a schema, without generating any. Asked for store, total and items, it returns "Corner Bakery", "$11.50" and both items with quantity and price, each pointing at its block and table cell. [See it →](worker/worker/extract/README.md#example) | 748 MB |

Why these models, and how they were compared with others: [NOTES.md](NOTES.md) and
[extractor/README.md](extractor/README.md).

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

| Claude through MCP | Result in Document Reader |
| --- | --- |
| [![Claude using the Document Reader MCP tools](coursework/figures/f21-claude-mcp-request.png)](coursework/figures/f21-claude-mcp-request.png) | [![Source-linked annotations created in Document Reader](coursework/figures/f22-claude-mcp-result.png)](coursework/figures/f22-claude-mcp-result.png) |
| Claude finds where the paper introduces the idea, function and term for attention. | The three source-linked notes appear on the corresponding passages in Document Reader. |

## Run it

You need Docker, [uv](https://docs.astral.sh/uv/), and an NVIDIA GPU for the workers (without one they use the CPU,
slowly).

```bash
cp .env.example .env                 # set REDIS_PASSWORD to a long random string
docker compose up -d --build         # web, backend, mcp, redis
(cd worker && uv sync && uv run python -m worker.download)   # the models, about 3.5 GB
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
