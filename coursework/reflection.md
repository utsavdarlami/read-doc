# Vibe Coding Reflection

I used Claude Code throughout the project to help me investigate problems, compare models and implement changes. Most
of the useful work took more than one prompt. I would try the suggested change on real documents, check the result and
return with a specific failure when it did not work as expected. The following three interactions summarise that
process.

## 1. Improving search and ranking

**What I wanted.** I wanted the Ask feature to return a short passage that answered the question, even when the source
used different wording. Results also needed to appear quickly and open at the correct location in the document.

**What I asked.** I asked Claude to help improve each stage of search, from combining keyword and semantic results to
building chunks, reranking candidates and removing weak matches. I supplied questions with answers I already knew so
that I could compare the output before and after each change.

**What happened.** The testing uncovered several problems that affected one another. The original FTS query joined
every word with OR, including stopwords, which meant that about 98 percent of the stored chunks matched. Claude first
suggested reducing the keyword weight to 0.5. That lowered the noise, but it also removed useful exact matches that
semantic search had missed. Chunk size caused another issue. When I asked, “What is the cost of the dish rack?”, the
result was the entire receipt because the one-page document had been treated like the front matter of a paper. I also
compared two rerankers. Qwen3 sometimes gave a better order, but it took around 7.0 seconds to rerank 30 passages. The
`gte` model took about 1.9 seconds and used much less GPU memory.

**What I did next.** I rejected the keyword-weight change and kept testing with the same questions. The final approach
removes stopwords and only keeps a keyword-only result when its semantic similarity is at least the median for that
collection. I then corrected the rule for one-page documents and later changed the chunker from sections to individual
paragraphs. The dish-rack item moved to first place with a score of 0.91, while search time fell to about 1.25 to 1.3
seconds. I chose the `gte` reranker in fp32, added a timeout and kept the original ranking as a fallback. Across eight
test questions, the revised search kept all useful keyword-only matches and removed the weak results that had
previously reached the top ten. The related commits are `ac52042`, `399bc15` and `a0ede8b`, with the measurements
recorded in `NOTES.md`.

## 2. Building source-linked structured extraction

**What I wanted.** I wanted a user to describe fields with JSON Schema and then extract those values from receipts,
statements and forms. The feature needed to run locally, without a paid LLM API, and every value needed to point back
to the block or table cell where it was found.

**What I asked.** I asked Claude to investigate an extraction method that copied spans from the source document rather
than generating new text. We compared the small, base and multi versions of GLiNER2.5 on four documents and measured
them on both the CPU and GPU. I wrote the schemas and expected values before running the experiment so that I would
not adjust them to fit the model's output.

**What happened.** GLiNER2.5 base gave the best overall result. In the latest run it found 31 of 48 expected values,
including all 11 fields in the brokerage statement. Looking at the failures showed that the parser was often the real
problem. The application was discarding table cells because a table block's plain text was empty, and some PDF text
layers contained damaged numbers. This became clear when the first receipt extraction failed to find the total and tax
even though GLiNER could find both from correctly parsed text.

**What I did next.** Instead of changing models, I inspected the stored blocks and fixed the input. I kept docling's
table cells and Markdown table text, stored the cells in SQLite and added OCR for pages that still contained damaged
characters. I also removed the separate experimental parser so the experiment and the application used the same
parsing code. After re-parsing the receipt, the same schema found `$18.83` and `$2.17`. Claude then helped me move
GLiNER into the existing GPU worker and add the Extract panel, schema storage, source highlights and editable values.
The experiment, including the approaches that did not work, is documented in `docs/extractor-handoff.md`. The main
implementation is in commits `ea17ec7`, `e149bcb` and `193c109`.

## 3. Self-hosting the AI models without blocking the application

**What I wanted.** I wanted the document and search models to run on my own machine so private files did not have to be
sent to an external AI service. Loading every model inside FastAPI, however, made the API heavy and could leave the
interface waiting behind a long parsing task.

**What I asked.** I asked Claude to help separate model execution from the web API and design a local job pipeline that
could recover after a restart. I also set two constraints. FastAPI had to remain the only process that wrote to SQLite,
and a short search request should not have to wait for a large document to finish processing.

**What happened.** Moving the models out of the API solved only part of the problem. I still needed a safe way to queue
work, save partial progress, handle a failed worker and return results to the database. Putting every model task into a
single worker would have created another delay because question embedding would sit behind document uploads.

**What I did next.** Claude helped me introduce Redis queues and separate host workers. The GPU worker parses documents,
creates document embeddings and runs extraction jobs one at a time. A CPU query worker handles question embeddings,
while another worker reranks search candidates. Results return through a Redis stream, and FastAPI remains the only
database writer. Documents are split into ten-page jobs, and a reconciler resumes unfinished work after a restart.
This design reduced the backend container from about 18.7 GB to 465 MB and kept the model dependencies out of the API.
I tested worker failures, retries, partial progress and the keyword fallback before keeping the design. Commit
`ad750c0` contains the first complete worker and Docker Compose implementation, with later commits adding reranking
and extraction.
