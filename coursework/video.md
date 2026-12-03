# Demonstration video plan and script (~5 minutes)

Narrate throughout and show your face at least at the beginning. A small webcam overlay is enough. Prepare the papers
project in advance and keep one sample PDF ready for upload. Hide `.env`, access tokens and terminals containing
credentials.

## 0:00–0:30 — Problem and solution

**Show:** Your face briefly, then the Document Reader home page and the `papers` project.

**Script:**

> Hi, I’m Utsav Darlami. My project is Document Reader, an AI-powered application for organising and searching PDFs,
> scans and document images. Finding one fact in a large collection normally means opening files individually, and a
> keyword search can miss a passage that uses different wording. Document Reader processes the files locally, searches
> them by meaning and keywords, and keeps every result linked to its original page and passage.

## 0:30–1:15 — Input and document processing

**Show:** Open a test project, upload `worker/samples/corner-bakery-receipt.pdf`, point out the progress indicator, then
open an already processed paper and enable its block outlines.

**Script:**

> I start by uploading a PDF or image. FastAPI saves it and sends a job through Redis to the model worker. Docling
> detects headings, paragraphs, tables, figures and equations. TableFormer preserves table cells, while RapidOCR reads
> scans and photographs. The worker then creates searchable passages and embeddings. These coloured outlines show the
> detected structure, and clicking one displays its text and permanent reference. The models run locally, so the
> document is not sent to a paid AI service.

## 1:15–2:15 — Ask, rank and inspect a source

**Show:** Open the `papers` project, click Ask and enter a prepared question such as “What datasets are used in these
papers?” Show the ranked results, then click one result and open its block reference.

**Script:**

> The Ask panel searches one document or the whole project. I’ll ask what datasets are used across these papers. The
> system compares an embedding of the question with stored passages and also runs SQLite full-text search. It merges
> both result lists and sends the best 30 candidates to a reranker. Weak passages are removed.
>
> Each result shows its document, section, page and score. Selecting one opens the correct paper and source blocks. Its
> permanent reference can be copied and reopened later, making the result easy to check.

## 2:15–2:45 — Saved and retrieved data

**Show:** Refresh the page, reopen the Ask panel and display the chat picker with earlier questions. If useful, briefly
show the Notes list or a saved extraction.

**Script:**

> The application saves more than the uploaded files. Projects, block data, notes, extraction results and Ask chats are
> stored in SQLite. I can refresh or reopen the application and select an earlier chat. The original question and its
> ranked-result snapshot are still available. Search sessions are stored in the `sessions` and `asks` tables, so a
> later re-index does not silently change an old result.

## 2:45–3:30 — Graduate enhancement through MCP

**Show:** Display the Claude Code request from Figure F11. Show Claude finding the attention paper and adding three
source-linked notes, then switch to Document Reader and show the notes on pages 1, 3 and 4.

**Script:**

> My graduate enhancement connects Claude to the document library through the Model Context Protocol. The MCP server
> provides 11 authenticated tools for listing documents, reading blocks, searching, viewing saved work and managing
> annotations. It uses the same backend permission checks as the web application.
>
> In this example, I asked Claude to find where the idea, function and term for attention first appeared in the papers
> project. Claude searched the library, read the relevant blocks and added three coloured highlights with notes. Here
> they are in Document Reader on pages 1, 3 and 4. Claude also returned the source references, so its work can be
> checked directly against the paper.

## 3:30–4:30 — How AI coding helped and one problem

**Show:** Open `coursework/reflection.md`, `NOTES.md`, or the relevant Git commits. Show the before-and-after numbers for
the keyword-search problem.

**Script:**

> I used Claude Code to draft features, investigate failures and write tests, then checked its suggestions with real
> documents. One hybrid-search problem came from joining every query word with OR, including common words. About 98
> percent of the stored passages matched.
>
> The first suggested fix reduced the keyword weight to 0.5. Testing eight questions showed that this also removed
> useful exact matches, so I rejected it. The final version removes stopwords and keeps a keyword-only passage when its
> semantic similarity is at least the collection median. Repeating the tests removed weak top-ten results while
> preserving all eight useful keyword-only matches. I learned to judge AI-generated code by its output, not only by
> whether it runs.

## 4:30–5:00 — Lessons and limitations

**Show:** Return to the application, briefly show the Extract panel, then finish on the project home page or README
limitations section.

**Script:**

> I learned to measure models on the hardware and documents that will actually be used. I also found that one clear
> failing example gives the coding assistant a better target than a broad request to improve the system.
>
> The Ask panel retrieves evidence but needs Claude to produce a combined written answer. The local models also use
> several gigabytes of storage and run more slowly without a GPU. The project still covers upload, local processing,
> source-linked search, persistence, structured extraction and MCP access. Thank you.

## Checks before recording

- [ ] Replace the student ID and demonstration-video placeholders in `coursework/README.md`.
- [ ] Confirm the sample upload and prepared questions work.
- [ ] Confirm all three workers are running and a search takes about a second.
- [ ] Open the saved Ask chats and MCP example before recording.
- [ ] Set browser zoom so document text remains readable at 1080p.
- [ ] Hide passwords, access tokens, `.env` files and private browser tabs.
- [ ] Rehearse once and shorten pauses if the recording exceeds five minutes.
