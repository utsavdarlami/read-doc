# Passages for search: docling's chunkers instead of our own rule — handoff

**Status:** compared on the guest account's documents 2026-12-03 (results below); nothing in the app changed. Recommended, not decided: keep chunker 4, write its tables without padding
**Audience:** the session that picks this up, starting cold
**Scope:** how blocks become the passages search ranks (`backend/app/features/search/retrieval/chunking.py`)
**User's decision:** look at docling's own tool first, rather than add another rule of ours ("a table is its own passage")

---

## Why

Blocks come from docling's layout model. Passages come from a rule we wrote: blocks under 200 characters join their
neighbours, never across a heading. The 200 was picked with papers in mind, without a test set, and the rule ignores
docling's `table` label. We never compared it with docling's chunkers.

It shows on a receipt without headings (`nawf9774vq`): 21 blocks became **one** passage, so "what is the price of bread"
returned the whole receipt. The address (about 100 characters) joins the table after it, and the 17 small blocks after
the table (under 200 together) join back.

Library on 2026-12-03: 7,835 passages in 80 documents (4,019 of one block, 3,456 of 2-3, 360 of 4 or more, at most 53).
14,037 blocks with text, 6,649 under 200 characters and 2,276 under 30: searching bare blocks is not an option either.

## What is live now

Ask has a second step since 2026-12-03 (`retrieval/lines.py`): the lines of the passages found are reranked too, and the best is
shown if it is a clear match. It hides the problem when a line answers; when none does ("what store is it"), the user still
gets the whole receipt. It is **deployed but not committed** (see `git status`). It reads blocks, not passages' text, so it should
work with any chunker that cites block ids.

## What docling has (docling 2.152.0, docling-core 2.108.0, installed in `worker/.venv`)

In `docling_core.transforms.chunker`:
- `HierarchicalChunker`: one chunk per item; a table with its caption; headings as metadata. Joins nothing small.
- `HybridChunker`: the same, then splits what is over `max_tokens` (a table by rows, `repeat_table_header`) and, with
  `merge_peers`, joins neighbours under the same headings **up to `max_tokens`**.
- `LineBasedTokenChunker` and `PageChunker` (`line_chunker.py`, `page_chunker.py`): not looked at.
- Tables are written as "row, column = value" by default; `MarkdownTableSerializer` through a `ChunkingSerializerProvider`
  keeps Markdown, as our blocks do.

Measured with `brainstorm/docling_chunkers.py` (local, not in git) and our embedder's tokenizer:

| Receipt, Markdown tables | Passages | The table is |
|---|---|---|
| ours (chunker 4) | 1 | with everything |
| Hierarchical | 20 | alone, but so are `REF #` and `746290` |
| Hybrid, 512 tokens | 1 | with everything |
| Hybrid, 256 | 2 | with the address and most of the payment details |
| Hybrid, 128 | 4 | cut in two, TEND apart from TOTAL |

**So `HybridChunker` as it comes does not fix this.** It fills passages up to a size, and a receipt is small (291 tokens). On
pages 7-9 of "Attention is all you need" it also joined the end of Table 2 to the next paragraphs (512), and with default
tables cut a row in the middle of a cell. A limit of 128 gave 98 passages for three pages (Markdown tables).
Hierarchical kept every table whole with its caption.

Nothing was searched with these passages yet: the table compares how they are cut, not how well they answer.

## Results on the guest account's documents (2026-12-03)

The account named `guest`: 4 bills and 5 papers, parsed by the current worker, every table with text and cells. Used as stored; our
chunker gives exactly the app's passages for all 9. 78 questions written before any run on them (28 bills, 26 tables, 24 prose; most of
the bill questions are from the first test below, the papers are new), asked of one document and of its project, through the app's own
`find_passages`.

| Chunker | Passages | First, one document | First, project | Top 10 (one / project) | Answer passage, median characters: bills / tables / prose |
|---|---|---|---|---|---|
| ours (chunker 4) | 493 | 65 | 61 | 78 / 78 | 288 / 1,147 / 476 |
| **ours, compact tables** | 492 | 66 | 63 | 78 / 78 | 288 / 825 / 476 |
| ours + a table is its own passage | 492 | 64 | 62 | 77 / 77 | 239 / 1,345 / 476 |
| Hierarchical | 724 | 57 | 55 | 70 / 69 | 244 / 1,082 / 525 |
| Hybrid 512 | 205 | 67 | 62 | 78 / 78 | 770 / 1,764 / 1,507 |
| Hybrid 512, compact | 203 | 68 | 63 | 78 / 78 | 467 / 1,327 / 1,507 |
| Hybrid 512, tables kept out of `merge_peers`, compact | 235 | 65 | 62 | 77 / 77 | 239 / 712 / 1,507 |
| Hybrid 256 | 385 | 60 | 58 | 76 / 76 | 559 / 816 / 820 |
| Hybrid 256, compact | 362 | 64 | 62 | 77 / 76 | 432 / 592 / 820 |
| Hybrid 256, tables kept out of `merge_peers` | 402 | 64 | 62 | 76 / 76 | 410 / 584 / 820 |
| same, compact | 380 | 62 | 60 | 77 / 77 | 239 / 354 / 820 |

- **No docling chunker ranks clearly better than ours.** The best, Hybrid 512 compact, against ours question by question: better on 8,
  worse on 4 (one document, p = 0.39); better on 11, worse on 5 (project, p = 0.21), with prose passages three times as long.
  Hierarchical is clearly worse (p = 0.03 and 0.04).
- **The 256-token candidate of the first test did not hold up**: level at best, and behind ours when compact (4 to 11, 6 to 12).
- **"Compact" is docling's own `compact_tables`**: Markdown tables without the spaces that line columns up. `export_to_markdown` pads,
  so our stored tables do too. Table 3 of "Attention Is All You Need" (`2t4j7ubygy:9:1`) is 9,608 characters, about 1,800 without padding.
  Padded, Hybrid 256 cut it into 22 pieces and its rows in two.
- **Padding costs the live app something now**: the reranker reads 1,024 tokens (`MAX_TOKENS`, whose comment says passages never reach
  that). That table's passage is 1,141, so its last rows are not read; compact it is 705, and "parameters of the big
  Transformer model" goes from second to first. One more passage (Table 3 of `kn8w9vz2bm`, 1,222) stays over, at 1,177.
  Otherwise compact tables change ranks by one place here and there, both ways: the gain is size, not ranking.
- **"What store is it"** finds nothing in every version that keeps the receipt's table apart, ours included: the reranker gives the address
  alone less than `MIN_RELEVANCE`. "What is the price of bread" is already answered by the line (`lines.py`).

If compact tables are wanted: compact a table's text in `chunk()` and bump `CHUNKER`, so stored documents get it with a re-embedding and
no re-parse. `lines.py` uses cells, so it is not affected. The passage cards show the text as Markdown, not checked with compact tables.

Limits: Claude wrote the questions and expected strings, and the owner has not checked them; a passage counts if it has the strings, which
favours long ones; the compact rows were added after seeing the others; 9 documents.

Scripts: `make_questions_guest.py`, `chunk_eval_guest.py` (local, in `brainstorm/`).

## First test: the owner's older library (2026-12-03)

Kept for the numbers. These documents were parsed by older workers (known: tables without text), so the papers were parsed afresh for it.

65 questions (26 receipts and forms, 23 tables in papers, 16 prose) over 20 documents, through the app's own `find_passages`
with embeddings, keyword and reranker. One set of passages per chunker; docling's ran on a `DoclingDocument` rebuilt from our
blocks, with our heading levels and `furniture()`, and Markdown tables. "First" = the right passage came first.

| Chunker | Passages | First, asking one document | First, asking all 20 | Found in top 10 (one / all) | Answer passage, median characters: receipts / tables / prose |
|---|---|---|---|---|---|
| ours (chunker 4) | 1,650 | 53 | 46 | 63 / 63 | 273 / 2,319 / 906 |
| ours + a table is its own passage | 1,654 | 51 | 47 | 62 / 63 | 232 / 2,389 / 906 |
| Hierarchical | 1,740 | 40 | 38 | 54 / 55 | 157 / 2,319 / 906 |
| Hybrid 512 | 653 | 55 | 50 | 64 / 63 | 770 / 2,592 / 1,687 |
| Hybrid 256 | 1,213 | 55 | 51 | 63 / 62 | 550 / 1,305 / 1,019 |
| Hybrid 128 | 2,472 | 45 | 43 | 55 / 55 | 238 / 507 / 511 |
| Hybrid 512, tables kept out of `merge_peers` | 678 | 53 | 49 | 64 / 62 | 242 / 2,187 / 1,687 |
| same, joining only up to 128 / 64 / 32 tokens | 1,393-1,667 | 50 / 48 / 46 | 45 / 44 / 42 | 62, 62, 59 / 63, 63, 60 | |
| **Hybrid 256, tables kept out of `merge_peers`** | 1,230 | 54 | 51 | 63 / 62 | 242 / 1,305 / 1,019 |
| same, joining only up to 128 tokens | 1,636 | 50 | 47 | 62 / 62 | 224 / 1,305 / 842 |

(Answer passage lengths are from asking one document.)

- **No chunker ranks clearly better than ours.** Hybrid 256 with tables alone against ours, question by question: better on 5, worse
  on 3 (one document); better on 8, worse on 4 (all). Plain Hybrid 256, the best case: 10 to 3, p = 0.09, picked out of 12.
- **What docling does give is shorter tables**: it splits a long one by rows or columns and repeats the header (2,319 to 1,305).
- **Joining less text is worse**, not better: labels lose their values. Hierarchical, which joins nothing, is the worst case.
- **The receipt this started from** becomes 3 passages with tables alone (address, table, payment) instead of 1. But "what store is
  it" then finds nothing: the reranker gives the address passage 0.32, under `MIN_RELEVANCE` 0.5. The whole receipt passes with 0.51.

Limits: one person (Claude) wrote the questions and expected strings; a passage counts if it has the strings, which favours long
ones; the last two rows were added after seeing the others.

Scripts, local in `brainstorm/`: `chunk_parse.py` (docling on the CPU), `chunkers.py` (the rebuild and the variants),
`make_questions.py`, `chunk_eval.py`.

## Questions to settle, in order

1. **A test set first.** *Done, see above; the owner has not checked the questions yet.* 30-50 questions with the blocks that answer them, over receipts, bills, statements, the W-2 and
   papers. Without it any choice is judged by eye again, as 200 and `MIN_LINE` were.
2. **Which part of docling to use.** Likely candidates: Hierarchical for the boundaries (tables with captions, headings),
   plus joining small text only; or a subclass of `HybridChunker` that leaves tables out of `merge_peers`. `line_chunker.py` and `page_chunker.py` are out: no headings, and a passage cites the whole document or page.
   *Compared: none is clearly better than chunker 4.* If one is wanted anyway, Hybrid 512 with `compact_tables` did best. A subclass that
   leaves tables alone must check the label: its copy of a chunk turns `TableItem` into `DocItem`.
   Compare each with chunker 4 on the test set.
3. **What it runs on.** docling's chunkers take a `DoclingDocument`, and we keep only blocks (`to_blocks`, `worker/worker/parse/segment.py`).
   Either chunk in the worker while parsing, which means parsing all 80 documents again, or rebuild a `DoclingDocument` from
   stored blocks and cells. *Rebuilding works (checked on 12 documents: no text block lost), except merged cells: `to_blocks` would have
   to keep each cell's last row.* `HybridChunker` needs `docling-core[chunking]` in the backend, with transformers and the embedder's tokenizer.
4. **Things ours does that must not get lost** (`chunking.py`, `NOTES.md` "Retrieval"): citing our block ids; heading levels from
   the numbering (docling gives every heading the same level); dropping repeated page furniture; a paragraph split across
   columns or pages. Documents are parsed a few pages at a time, so a chunker run per part can't see the heading before it.

## Rules

- The site is public: test on a private copy (copy the database, and don't let a second backend read the live stream `pr:results`).
- A new chunker means a new `CHUNKER` number: every document is embedded again (143 s for 4,724 passages in November) and is
  not fully searchable until its turn is done.
- The GPU is nearly full (5.6 of 6 GB): run experiments with `CUDA_VISIBLE_DEVICES=""`.
