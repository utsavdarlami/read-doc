# Document Reader: an AI-powered document understanding system

| Submission detail | Value |
| --- | --- |
| Student | Utsav Darlami, TODO student ID |
| Course | CS 530 / CS 530J, Vibe Coding Project |
| Repository | <https://github.com/utsavdarlami/read-doc> |
| Live system | <https://reader.utsavdarlami.com.np/> |
| Demonstration video | TODO video link |

## Contents

1. [Problem definition and proposed solution](#1-problem-definition-and-proposed-solution)
2. [Main features](#2-main-features)
3. [System architecture and workflow](#3-system-architecture-and-workflow)
4. [AI models and processing services](#4-ai-models-and-processing-services)
5. [Tools, frameworks and database](#5-tools-frameworks-and-database)
6. [Data storage and persistence](#6-data-storage-and-persistence)
7. [Running the system](#7-running-the-system)
8. [Application walkthrough](#8-application-walkthrough)
9. [Individual contribution and use of AI coding tools](#9-individual-contribution-and-use-of-ai-coding-tools)
10. [Graduate enhancement and evaluation](#10-graduate-enhancement-and-evaluation)
11. [Known limitations](#11-known-limitations)
12. [What I learned](#12-what-i-learned)

## 1. Problem definition and proposed solution

### 1.1 Problem definition

People often keep useful information in PDFs, scanned documents and photographs of receipts or statements. Finding a
specific fact in these files takes time because the reader must remember which document contains it, open the file and
scan through its pages. Ordinary keyword search only works when the document uses the same words as the query. It can
miss a relevant passage when the wording is different, and it gives little help with page structure such as headings,
tables, figures and equations.

Scanned files create another problem because they may not contain a usable text layer. Even when text is available,
most readers treat a page as a flat sequence of words. This makes it difficult to search a table accurately, link a
note to an exact passage, or show where an extracted value came from. Sending private documents to a hosted AI service
may also be unsuitable for personal, academic or financial records.

The project therefore addresses the following question:

> How can a web application help a user organise, read and search mixed document collections while keeping each AI
> result linked to its original location and storing the data locally?

### 1.2 Proposed solution

Document Reader is a browser-based document library that processes PDFs and images with local AI models. A user can
create a project, upload documents and read them in the browser. The system identifies the structure of each page,
including headings, paragraphs, tables, figures and equations. It then stores these blocks with their page positions
and permanent identifiers.

The user can ask a question in everyday language. The application searches by meaning and keyword, reranks the best
candidates and returns passages with their document, page, section and relevance score. Selecting a result opens the
source document at the cited passage. The system also supports highlights, margin notes, saved question sessions,
schema-based value extraction and access through Claude using the Model Context Protocol (MCP).

The main objectives were to:

- support PDFs, scans and common image formats;
- preserve document structure and the location of every result;
- find passages even when the query and source use different wording;
- save documents, questions, results, notes and extracted values for later use;
- keep the core AI processing and stored documents on the user's machine.

## 2. Main features

| Feature | What the user can do | How the system supports it |
| --- | --- | --- |
| Projects and document upload | Group related PDFs and images, then reopen them later | Files and metadata are stored by project in SQLite and on disk |
| Document structure | View labelled outlines for titles, headings, paragraphs, tables, figures and equations | docling analyses each page and stores blocks with page coordinates |
| OCR and table reading | Use photographed receipts, scans and documents containing tables | RapidOCR reads images and TableFormer preserves rows and cells |
| Ask | Ask a question across one document or a whole project | Meaning search and FTS5 keyword search are merged, then a reranker scores the best passages |
| Source-linked results | Open a result at the exact page and block that produced it | Every block has a permanent identifier such as `document:page:block` |
| Highlights and notes | Highlight text, blocks or figure regions and add margin notes | Annotations are stored with their source anchors and reload with the document |
| Extract | Fill a schema such as store, date, total and items from a document | GLiNER2.5 extracts source text and keeps the block or table cell used for each value |
| Saved chats | Reopen earlier questions and their ranked results | Questions, sessions and result snapshots are stored in SQLite |
| Claude through MCP | Let Claude read, search, quote and annotate the library | The MCP server converts authenticated tool calls into backend API requests |
| Accounts | Keep each person's projects and documents separate | Sign-in, ownership checks and access tokens protect each library |

## 3. System architecture and workflow

![Document Reader system architecture](../docs/diagrams/architecture.svg)

*Figure A1. Document Reader architecture. The web application and Claude use the same FastAPI backend. Redis carries
jobs to local workers, while the backend remains the only process that writes to SQLite.*

The React and TypeScript frontend provides the reader, project pages, Ask panel, Extract panel, annotations and account
settings. Caddy serves the built application and forwards `/api` requests to FastAPI and `/mcp` requests to the MCP
server.

The FastAPI backend handles accounts, projects, documents, annotations, search sessions and extraction data. It stores
structured data in SQLite and uploaded documents on disk. The backend does not load AI models. Instead, it sends jobs
to Redis queues and saves the results returned by the workers.

Three worker processes separate long-running model work from the web API. The GPU worker parses documents, creates
document embeddings and runs extraction jobs. The query worker embeds questions on the CPU so a search does not wait
behind document processing. The rerank worker scores the strongest search candidates. This design keeps the interface
responsive and allows failed jobs to be inspected or retried.

Claude connects through the MCP server using an access token. The server has no direct database access. Each MCP tool
calls the backend API with the user's identity, so Claude can only access the same library as that user.

### 3.1 End-to-end workflow

| Stage | Upload and processing | Asking a question |
| --- | --- | --- |
| User input | Upload a PDF, PNG, JPEG or WebP file | Enter a question and select one document or the whole project |
| AI processing | Detect layout, read tables and OCR images; group blocks into searchable passages; create embeddings | Embed the question; run vector and FTS5 search; merge rankings; rerank the best 30; remove weak matches |
| Storage | Save the file, document record, page blocks, table cells, chunks and vectors | Save the chat, question and a snapshot of the ranked passages |
| Display | Show processing progress and coloured block outlines on each page | Show ranked passages with page, section, marked terms and relevance score |
| Later retrieval | Reopen the project, document or permanent passage link | Reopen the saved chat and its original results |

## 4. AI models and processing services

The application uses several local models grouped into three services. They follow the same order as the user's work.
The system first understands the document, then makes its contents searchable and finally turns selected information
into structured fields. The models are downloaded once and run on the host machine, so documents do not need to be
sent to a paid external AI service.

### 4.1 Document understanding and parsing service

A PDF contains more than plain text. Headings, columns, tables, figures and page positions show how its content is
organised. A scan or photograph may have no digital text at all. The parsing service turns both types of input into a
structure the rest of the application can use. When a document is uploaded, the backend divides it into page
jobs and sends them to the GPU worker. Docling identifies regions such as titles, paragraphs, tables and equations,
TableFormer reconstructs table rows and cells, and RapidOCR reads scans and photographs. The resulting blocks are
stored with their text, type, coordinates and permanent identifiers. These blocks drive the coloured page overlays,
search index, annotations, citations and extraction results.

![Parser service flow](../docs/diagrams/parser-flow.svg)

*Figure A2. The parsing service converts a PDF or image into labelled blocks, table cells and searchable text while
retaining the position of each item on the page.*

| Model | General purpose | Use in Document Reader | Approximate size |
| --- | --- | --- | ---: |
| `docling-layout-heron` | Document layout analysis and region classification | Finds page blocks and labels their types | 164 MB |
| TableFormer | Table structure recognition | Reconstructs rows, columns, headers and individual cells | 406 MB |
| RapidOCR / PP-OCR | Optical character recognition | Reads text from photographs, scans and damaged PDF text layers | 62 MB |

### 4.2 Information retrieval and ranking service

Once the document structure has been stored, the retrieval service lets the user find relevant passages without
checking every page manually. Keyword search works well for exact terms, but it can miss a passage that uses different
wording. To cover both cases, Document Reader combines keyword and semantic search. The backend groups blocks into
paragraph-sized chunks and includes their section headings as context. EmbeddingGemma 2 converts both the chunks and
the user's question into 256-dimensional vectors, allowing cosine similarity to find passages with related meaning.
SQLite FTS5 supplies direct word matches, and the two rankings are merged.

The best 30 candidates are then passed to `gte-reranker-modernbert-base`, which reads each passage together with the
question and gives it a relevance score. Weak matches are removed before the remaining passages appear in the Ask
panel or Claude's MCP tools. Each result still carries its document, section, page and block identifiers, so selecting
it opens the original source. This two-stage design keeps the initial search broad while using the slower reranker only
where it is useful.

![Search and ranking flow](../docs/diagrams/search-flow.svg)

*Figure A3. The retrieval service combines semantic and keyword search before a second model reranks the strongest
passages.*

| Model | General purpose | Use in Document Reader | Approximate size |
| --- | --- | --- | ---: |
| EmbeddingGemma 2 | Represents text as vectors whose distance reflects semantic similarity | Embeds document chunks and questions for meaning-based retrieval | 1.5 GB |
| `gte-reranker-modernbert-base` | Reads a query and passage together and predicts their relevance | Reorders the best 30 candidates and supplies the displayed relevance score | 575 MB |

In the measured receipt example, the question "how much was the croissant" gave the croissant line a relevance score
of 0.929, the receipt total 0.777 and an unrelated thank-you line 0.616.

### 4.3 Structured information extraction service

The extraction service is used when a user needs specific fields rather than a list of passages. This is useful for
repeated document types such as receipts, invoices, tax forms and account statements. The user describes the required
fields with a JSON Schema. A receipt schema can request the store, date, total and purchased items, while a statement
schema can request account numbers and balances.

The backend converts the parsed blocks into rows of text while retaining their block and table-cell references.
GLiNER2.5 reads those rows with the schema's field names and descriptions, then locates matching spans in the document.
The service returns text that already exists in the source instead of generating new values. Each value is stored with
its confidence and source location, allowing the user to click a result, inspect the original line or cell and correct
it when needed.

![Extraction service flow](../docs/diagrams/extraction-flow.svg)

*Figure A4. The extraction service fills a user-defined schema with document text and retains the source block or table
cell for every value.*

| Model | General purpose | Use in Document Reader | Approximate size |
| --- | --- | --- | ---: |
| GLiNER2.5 base | Extracts entities and fields defined at runtime from supplied text | Fills JSON Schema fields with source-linked spans from a document | 748 MB |

## 5. Tools, frameworks and database

| Part | Used |
| --- | --- |
| AI coding assistant | Claude Code with Claude Opus 5.5 |
| Frontend | React 19, TypeScript, Vite and pdf.js |
| Web server | Caddy 2 |
| Backend | Python 3.12, FastAPI and uvicorn |
| Database | SQLite, FTS5 and NumPy vector ranking |
| Job processing | Redis 7.4, RQ queues and a Redis result stream |
| AI runtime | PyTorch, docling, sentence-transformers, transformers and gliner2 |
| Agent integration | MCP Python SDK, used from Claude Code or another MCP client |
| Deployment | Docker Compose for web services and systemd user services for model workers |
| Development tools | uv, ruff and pytest; npm, oxlint and Prettier |

## 6. Data storage and persistence

The application stores structured data in SQLite at `backend/data/library.db`. Uploaded files are kept separately in
`backend/data/pdfs/`. SQLite was suitable for this project because the application runs on one server, needs reliable
persistence and benefits from the built-in FTS5 full-text index. The backend is the only service allowed to write to
the database. Model workers receive job inputs through Redis and return results to the backend.

```mermaid
erDiagram
    USERS ||--o{ TOKENS : owns
    USERS ||--o{ PROJECTS : owns
    PROJECTS ||--o{ PDFS : contains
    PROJECTS ||--o{ SESSIONS : has
    PROJECTS ||--o{ SCHEMAS : defines
    PDFS ||--o{ BLOCKS : contains
    PDFS ||--o{ ANNOTATIONS : has
    PDFS ||--o{ CHUNKS : indexed_as
    PDFS ||--o{ ASKS : scopes
    SESSIONS ||--o{ ASKS : contains
    SCHEMAS ||--o{ EXTRACTIONS : used_by
    PDFS ||--o{ EXTRACTIONS : produces
```

*Figure A5. Simplified database relationships. Search chunks and AI outputs remain linked to the project, document and
user that produced them.*

| Table | Stored information | Source |
| --- | --- | --- |
| `users` | Name, email, password hash, administrator flag and creation time | Administrator and user input |
| `tokens` | Hashed sign-in sessions and named access tokens | System and user input |
| `projects` | Project name, owner and creation time | User input |
| `pdfs` | File name, page count, progress and processing errors | User upload and system state |
| `blocks` | Block label, text, page box, table cells and text-line boxes | Parser model output |
| `annotations` | Highlight type, colour, note, quote and page anchors | User input |
| `chunks` | Search passages, block references, model version and embedding vector | Backend processing and embedding model output |
| `chunks_fts` | FTS5 keyword index over search passages | Generated from `chunks` |
| `sessions` | Ask chat title and activity times | User input and system timestamps |
| `asks` | Question, search scope and saved ranked results | User input and search output |
| `schemas` | Named JSON Schemas that describe fields to extract | User input |
| `extractions` | Extracted values, confidence, source locations, edits, model and status | Extraction model output and user corrections |

The `asks` table stores the question and a snapshot of the ranked results together. Re-indexing a document can improve
future searches without silently changing an earlier chat. Extraction edits are also kept separately from model
output, so a correction survives when the extraction is run again.

## 7. Running the system

### 7.1 Requirements

The system requires Docker, Docker Compose and `uv`. An NVIDIA GPU is recommended for the workers. CPU fallback is
available but model processing is much slower. The first start downloads approximately 3.5 GB of model files. The web
application itself does not require a paid API key.

Create the local environment file and replace the example Redis password:

```bash
cp .env.example .env
```

The required setting is `REDIS_PASSWORD`. `MIN_RELEVANCE` and `MCP_HOST` are optional. The real `.env` file is excluded
from Git and must not be included in the coursework submission.

### 7.2 Start the services

From the repository root:

```bash
docker compose up -d --build
(cd worker && uv sync)

for worker in gpu query rerank; do
  systemctl --user link "$PWD/worker/document-reader-$worker.service"
  systemctl --user enable --now "document-reader-$worker"
done
```

Create the first administrator account:

```bash
docker compose exec backend python -m app.features.accounts.cli add <name> <email> --admin
```

The local application is then available at <http://localhost:8080>. The public deployment is available at
<https://reader.utsavdarlami.com.np/>. Full development and reverse-proxy instructions are in
[`docs/development.md`](../docs/development.md).

### 7.3 Sample data and questions

The repository includes `worker/samples/corner-bakery-receipt.pdf`, a short sample that contains receipt text and a
three-column item table. It can be uploaded directly into a test project. These questions demonstrate the search:

| Question | Expected source passage |
| --- | --- |
| "How much was the croissant?" | `Croissant`, quantity `2`, price `$5.00` |
| "What was the order total?" | `Total: $11.50` |
| "When was order 1042 placed?" | The receipt line containing `2 December 2026` |

A longer demonstration can use the open-access Docling Technical Report, arXiv:2408.09869. This gives the parser
headings, paragraphs, figures and tables to identify, and it gives Ask enough content for semantic questions.

## 8. Application walkthrough

### 8.1 Sign in and create a project

The user signs in and reaches a home page containing their own project cards. They create a project for a related set
of documents. Account ownership is checked by the backend, so another user cannot open the project by guessing or
receiving its link.

### 8.2 Upload and process a document

The user drops a PDF or image onto the project page. The sidebar shows processing progress while the GPU worker handles
the document in small page batches. Completed pages can be read while later pages are still being processed. Retry
continues an interrupted job, while Re-parse starts the document analysis again.

![Document upload and processing progress](figures/f5-upload.png)

*Figure F5. The sidebar shows upload progress before the document is added to the processing queue.*

### 8.3 Read the detected structure

The reader draws each page with pdf.js and overlays the blocks detected by docling. Colours distinguish headings,
paragraphs, tables, figures, equations and references. Clicking a block opens its text and permanent reference. Block
outlines can be hidden when the user wants an uncluttered reading view.

### 8.4 Ask a question and inspect its source

The Ask panel searches the open document or the whole project. Each result shows the document, page, section path,
matched words and reranker score. Clicking a result opens its document, scrolls to the cited blocks and selects them.
The user can then read the surrounding context or turn the result into a highlight.

### 8.5 Highlight and annotate

The user can highlight selected text, whole blocks or a region of a figure. Notes appear beside their source passage
in margin view and can also be viewed as a list. The annotation stores page coordinates and block references, so it
returns to the same position after a refresh.

### 8.6 Extract structured values

The user selects or creates a schema, such as a receipt with store, date, total and item fields. GLiNER fills the
schema with text from the document. Selecting a value highlights the original line or table cell. Low-confidence
values receive a Check label, and user corrections remain after a later rerun.

### 8.7 Reopen saved work

Projects, annotations, Ask chats and extraction results remain after a page refresh or service restart. The Ask chat
picker reloads earlier questions together with the passages found at the time. This demonstrates that both the user's
input and the AI result are persisted.

### 8.8 Walkthrough screenshots

The screenshots below collect the reading and AI workflow in one compact gallery. Select an image to open it at full
size.

| Detected structure | Ranked Ask results |
| --- | --- |
| [![Detected document blocks](figures/f6-blocks.png)](figures/f6-blocks.png) | [![Ask panel with ranked passages](figures/f7-ask.png)](figures/f7-ask.png) |
| **F6.** Detected block types and a permanent block reference. | **F7.** Ranked passages with document, page, section and score. |
| Opened source passage | Highlights and notes |
| [![Search result opened in the reader](figures/f8-open-passage.png)](figures/f8-open-passage.png) | [![Highlights and margin notes](figures/f10-notes.png)](figures/f10-notes.png) |
| **F8.** A result opened at its cited passage. | **F10.** Saved highlights and notes in reading order. |
| Structured extraction | Reopened Ask chat |
| [![Extracted values linked to their sources](figures/f17-extract.png)](figures/f17-extract.png) | [![Saved chat and database persistence](figures/f9-persistence.png)](figures/f9-persistence.png) |
| **F17.** An extracted value linked to its source. | **F9.** Earlier questions and results restored from SQLite. |

## 9. Individual contribution and use of AI coding tools

This was a solo project. I designed the application, selected and compared the local models, decided how the services
and database should connect, tested the system with real documents, reviewed the generated code and prepared the
coursework material. I used Claude Code throughout development to draft code, investigate bugs, refactor modules and
write tests and documentation. I remained responsible for the requirements and final decisions. I checked changes by
running the application, inspecting database and model outputs, measuring alternatives and asking for revisions when
the first result was incorrect or too complex.

The Git history records the work from the first reader and upload flow through search, workers, reranking, saved Ask
chats, MCP, schema extraction and accounts. Important decisions were based on tests rather than accepting the first AI
suggestion. Examples include rejecting a simple keyword weighting change, fixing stale embeddings after a file rename
and choosing a faster reranker after benchmarking two candidates.

## 10. Graduate enhancement and evaluation

### 10.1 Document-grounded work through MCP

The main graduate enhancement is an agent interface that lets Claude work with the document library while keeping its
answers and actions linked to source blocks. The MCP server provides 11 tools:

- reading: `list_documents`, `outline`, `read` and `get_blocks`;
- finding information: `search`, `similar`, `notes` and `chats`;
- writing annotations: `annotate`, `edit_annotation` and `delete_annotation`.

Claude can search several documents, read the useful passages and write a combined answer with citations such as
`[m7c4h2pz9e:5:3]`. Each citation identifies the document, page and block, and opens the reader at that location. The
agent can also add a highlight or note through the same authenticated backend used by the web application. Access
tokens restrict Claude to the library of the signed-in user.

![Claude creating source-linked highlights through MCP](figures/f11-claude-mcp.png)

*Figure F11. Claude uses MCP to find where a paper first presents the idea, function and term for attention, then adds
three coloured notes. The lower image shows those annotations in Document Reader.*

### 10.2 Multi-stage retrieval

The Ask feature is a multi-stage AI workflow rather than a single keyword query. It performs layout analysis,
paragraph chunking, embedding, vector search, FTS5 search, rank merging, reranking and relevance filtering. The final
result still contains the block identifiers from the parser, so the user can inspect the evidence on the page.

The search design was changed after testing eight questions. The first keyword implementation OR-ed every query word,
including stopwords, and matched about 98% of chunks. Reducing the keyword weight removed useful keyword-only results.
The implemented fix removes stopwords and keeps a keyword candidate only when its semantic similarity is at least the
median for the searched collection. This removed weak top-ten matches while preserving all eight useful keyword-only
results observed in the test.

### 10.3 Reranker evaluation

Two rerankers were tested with 30 candidate passages and five questions on a 6 GB GTX 1660. Qwen3 sometimes produced a
better order, but its latency was too high for an interactive search. The smaller gte model was selected because it
completed searches much faster and used less GPU memory.

| Model and precision | Peak GPU memory | Time for 30 passages | Approximate time per passage |
| --- | ---: | ---: | ---: |
| gte reranker, fp32 | 0.93 GB | 1.9 s | 63 ms |
| gte reranker, fp16 | 0.53 GB | 6.3 s | 210 ms |
| Qwen3 reranker, fp32 | 2.78 GB | 7.0 s | 232 ms |
| Qwen3 reranker, fp16 | 1.97 GB | 28.5 s | 950 ms |

On this GPU, fp16 was slower because the card has no tensor cores. The deployed system therefore uses
`gte-reranker-modernbert-base` in fp32. After paragraph-sized chunking, a live search normally took about 1.1 to 1.3
seconds. The relevance threshold remains configurable through `MIN_RELEVANCE`.

### 10.4 Additional AI capability

Schema-based extraction is a separate AI capability from search. GLiNER2.5 fills a user-defined JSON Schema with spans
from the document and cites the source block or table cell for every value. This allows the same reader to answer
questions and convert documents such as receipts or statements into editable structured data without generating
unsupported values.

## 11. Known limitations

- The Ask panel retrieves and ranks passages but does not write a combined answer. A written answer requires Claude
  through MCP.
- Figure content is not searched by visual meaning. Captions and nearby text may still be searchable.
- Public registration and email-based password recovery are not provided. An administrator creates accounts and can
  reset passwords.
- The default relevance cutoff of 0.5 was chosen from manual tests rather than a large labelled evaluation set.
- Long document processing and extraction can be slow, especially without a GPU.
- The local installation is heavier than a normal web application because it downloads about 3.5 GB of models and
  runs three worker processes.
- The GPU worker performs parsing, document embedding and extraction one job at a time. A large queue can delay later
  jobs.

## 12. What I learned

- A feature working without an error does not mean its AI output is useful. Testing real questions exposed weak
  keyword matches, over-large chunks and stale embeddings that ordinary unit checks would not have shown.
- Model selection should be measured on the hardware that will run the application. Qwen3 ranked some passages better,
  but gte gave a much better response time on the available GPU.
- Keeping permanent source identifiers through parsing, search, extraction and the interface made results easier to
  verify and allowed the same references to support links, notes and Claude citations.
- Small prompts with a specific failure case produced better coding results than asking the AI to improve a broad area
  of the application at once.
- I still needed to review generated code and test outside localhost. Problems involving HTTP security, reverse
  proxies, cached embeddings and database identifiers only became clear when the system was used in realistic
  conditions.
