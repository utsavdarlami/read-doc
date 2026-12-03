# Table cells, OCR for garbled text, and rows of text — handoff

**Status:** steps 1–3 done and deployed on 2026-12-02 (worker, database, API type); step 4 done by hand (Re-parse), not automatically; step 5 open; step 6 done except `furniture()`
**Audience:** whoever picks this up next
**Scope:** what the parser (worker + backend) gives the rest of the app: table structure, readable text when a PDF's
text layer is broken, and a document as rows of text with sources
**Verified against:** `3940ef8`, library of 2026-12-02 (53 documents)
**Why now:** schema extraction (`extractor/README.md`) needs all three, and so do search, the MCP tools and the reader

---

## TL;DR

docling already finds table structure (header rows, columns, spanning cells, a box per cell), and the worker used to
throw it away: `to_blocks` kept `item.text`, which is empty for a table. **All 40 table blocks in the library (in 25
of 53 documents) have no text**: search can't find them, the MCP tools print "(no text)", the reference card is empty.

**Update 2026-12-02.** Steps 1–3 are in the code, using docling's own tools where it has them:
- **Table text:** docling's Markdown (`TableItem.export_to_markdown`).
- **Broken text layers:** docling's own check (`ocr_options.replace_broken_text_layer`).
- **Pages docling leaves garbled:** one small function, `garbled_pages()`, re-reads them with forced OCR.

Deployed 2026-12-02 (services restarted, `blocks.cells` migrated). They apply to new uploads only; old documents need step 4.

Do these, in order:

1. ~~**Worker: keep table cells** and give table blocks a text rendering~~ done: `cells` + docling's Markdown.
2. ~~**Database and API: store and serve `cells`.**~~ done: `blocks.cells`, migration `add_block_cells`.
3. ~~**Worker: OCR the pages whose text layer is garbled**~~ done: docling's `replace_broken_text_layer`, then
   `garbled_pages()` for pages it leaves garbled.
4. **Re-segment documents with tables.** Half done 2026-12-02: **Re-parse** in a document's ⋯ menu, by hand. The
   automatic part (a parser version, the reconciler re-parsing old documents) is not built.
5. **Search: index table text** (bump `CHUNKER`).
6. **Backend: rows of text**, for the extractor and anything else that reads a document as text with sources.
   Half done: `layout.py` is at `backend/app/features/extract/layout.py`; serving its rows is left.

1–2 are an afternoon; 3–5 a day; 6 belongs with wiring the extractor in.

---

## 1. How it works today

```
worker/worker/parse/segment.py
  segment_chunk(pdf_id, start, end)      10 pages per job (backend/app/pipeline/scheduler.py: CHUNK)
    converter().convert(path, page_range)      docling, default options
    to_blocks(doc, pdf_id)               {id "pdf:page:index", page, label, text, box}   <- item.text only
    publish("blocks", ...)               Redis stream pr:results
backend/app/pipeline/results.py
  _save_pages -> BlockRepo(con).save(pdf_id, blocks)    blocks table: id, pdf_id, page, label, text, box
backend/app/features/documents/routes.py:45   GET /pdfs/{id}/blocks   -> {pdf, blocks}
consumers of block text:
  backend/app/features/search/retrieval/chunking.py   chunk(): a block with no text is skipped  -> tables never indexed
  mcp/mcp_server.py           read / get_blocks print "(no text)"; similar refuses ("tables and figures have none yet")
  frontend RefCard / Copy text        empty for a table
```

## 2. What docling gives (measured on the samples, `extractor/parse.py`)

`TableItem.data.table_cells`: each cell has `text`, `start_row_offset_idx` / `end_row_offset_idx`,
`start_col_offset_idx` / `end_col_offset_idx`, `column_header`, `row_header`, `row_section` and a `bbox`.
The brokerage statement's account table (sample `brokerage-statement`, document 65, page 2) comes out as:

```
H'Page' | H'Account Type/Name'             | H'Account Number' | H'Beginning Value' | H'Ending Value'
·       | 'GENERAL INVESTMENTS'             | ·                 | ·                  | ·
'5'     | 'John W. Doe - Individual - TOD'  | '111-111111'      | '$88,0853.95'      | '$103,351.18'
...
·       | 'Total Portfolio'                 | ·                 | '$253,221.83'      | '$274,222.20'
```

Header rows, section rows and totals are all there. A receipt photo's items came out as a two-column table without
headers (`walmart-receipt`), which also works.

## 3. The plan

### Step 1. Worker: keep table cells, and a text for tables

`worker/worker/parse/segment.py` `to_blocks`: for a `TableItem`, add

```python
"cells": [{"row": c.start_row_offset_idx, "row_end": c.end_row_offset_idx,
           "col": c.start_col_offset_idx, "col_end": c.end_col_offset_idx,
           "text": " ".join(c.text.split()), "header": c.column_header, "row_header": c.row_header,
           "box": <c.bbox as page fractions, top-left origin, like the block's box>}
          for c in item.data.table_cells if c.text.strip()]
```

and set the block's `text` to the table as rows: one line per body row, cells two spaces apart, each prefixed by its
column header (`Account Number: 111-111111  Ending Value: $103,351.18`). Then search, MCP, the reference card and
Copy text work with no other change. `backend/app/features/extract/layout.py` `table_rows` already does exactly this, header folding
and spanning headers included; move it rather than rewrite it. Two lessons from the experiment:

- Separate cells with two spaces, not `"; "`: with `"; "` GLiNER took the previous row's value for a field.
- Keep `col_end`: a header spanning two columns names both.

Test (`worker/tests/test_jobs.py`): `fake_doc` with a `TableItem` (a header row, a spanning header, an empty cell);
check `cells`, the cell boxes and the rendered `text`.

### Step 2. Database and API: store and serve `cells`

- `backend/app/core/db/schema.py`: `blocks` gets `cells TEXT` (JSON, NULL for everything but tables).
- `backend/app/core/db/migrations.py`: add the column to existing libraries (`_columns` check, like `add_created`).
- `backend/app/features/documents/repo.py` `BlockRepo`: `save` writes it, `list` and `get_many` return it (parsed, or omitted
  when NULL so other blocks' JSON doesn't grow).
- `backend/app/pipeline/results.py` needs no change: it saves what the worker sends.
- `frontend/src/lib/api/documents.ts`: `Block` gets `cells?: Cell[]`. Later the reference card can show a grid and
  a cell can be highlighted on its own box; not needed for the first version.

Tests (`backend/tests/test_app.py`): the migration on an old library; blocks with cells round-trip through
`/pdfs/{id}/blocks`.

### Step 3. Worker: OCR the pages with a garbled text layer

**Done, differently from the plan below.** docling 2.152 already has this check: `ocr_options.replace_broken_text_layer`
(`docling/utils/text_quality.py` `is_broken_text_layer`), which OCRs a page whose text layer is broken throughout. On
the brokerage statement it replaced page 1 but kept pages 2 and 3, whose text was mostly fine apart from a few
broken numbers, the portfolio value among them. So `parse()` turns docling's check on, and `garbled_pages()`
converts any page still holding U+FFFD again with forced full-page OCR, on the CPU (the GPU has no room for a second
set of docling models). Brokerage statement: 38.6 s, no U+FFFD left (whole-document OCR took 68.9 s). Papers 2 and 9,
garbled in the library, convert clean with today's docling, so nothing is replaced there.

The original plan, kept for the record:

Some PDFs have a font with no usable text mapping: the brokerage statement's text layer reads `$2��,222�20` for
$274,222.20. Forced OCR fixed every number, but full-page OCR on every page also garbled a paragraph that had been
fine, and cost ~35% more time. So:

- after converting a chunk, find the pages whose blocks (or cells) contain U+FFFD;
- convert only those pages again with `PdfPipelineOptions(do_ocr=True)` and `ocr_options.force_full_page_ocr = True`
  (`extractor/parse.py` `converter(ocr=True)`), and use their blocks instead.

Library today: 6 blocks in 3 documents (2, 9, 65) have U+FFFD. Test: a fake converter whose first pass returns
U+FFFD on one page; only that page is converted again.

### Step 4. Re-segment documents with tables

**By hand, done 2026-12-02:** Re-parse in the sidebar's ⋯ menu for a document, after a confirmation.
`POST /pdfs/{id}/reparse` sets `done = 0` and re-enqueues every chunk (`Scheduler.reparse`). The old blocks stay
until each chunk's new ones replace those pages (`BlockRepo.save_pages`), so the document stays readable, and search
is rebuilt after the last page. On `images.png` (document 66, a copy of the stack): the table got its cells, the same
21 block ids, and the receipt schema then found total and tax in their cells. What follows is the automatic version,
not built:

Existing documents keep their empty tables until they are segmented again. Without Re-parse the only path was
`retry` after a failure. Add a parser version, as `CHUNKER` does for search:

- `PARSER = 2` in the worker; `pdfs.parser` (column, default 1); the reconciler re-enqueues finished documents with
  an older version, oldest first, behind new uploads.
- Only documents that need it: those with a `table` block or U+FFFD (25 + 3 today, overlapping), not all 53.

Risk: annotations store block ids in their anchors. Re-segmenting with the same docling version and options keeps
the same blocks in the same order, so ids stay; OCR on a page changes that page's blocks. No annotation sits on a
table block today; check annotations on re-OCR'd pages before replacing them (their rects still draw either way).

### Step 5. Search: index table text

`backend/app/features/search/retrieval/chunking.py` skips blocks with no text, so once tables have text they start to count. Decide
how: a table as one chunk (small tables), or a chunk per few rows with the header line repeated (large ones). Bump
`CHUNKER` to 5; the reconciler re-indexes, as it did for v2–v4.

### Step 6. Backend: rows of text

The extractor reads a document as rows of text, each piece remembering its block and cell: short blocks on one
visual line joined left to right (so "Order total:" and "$14.71", two docling blocks, are read together), tables as
the rows from step 1. That is the parser's view of a document, not the extractor's.

- ~~Move `extractor/layout.py` into the backend next to the chunker~~ done 2026-12-02: `backend/app/features/extract/layout.py`,
  tests in `backend/tests/test_layout.py`. It takes the chunker's page header/footer labels (`chunking.SKIP`); the
  four samples' rows are byte-identical to before. The extractor scripts import it with `backend/` on `sys.path`.
- ~~Give the extractor rows from there~~ done 2026-12-02: the backend puts them in the job (`rows_payload`). Open: the chunker drops
  running heads docling missed (`furniture()`), rows don't. Adding it changes the extractor's input (a name repeated on
  every page would go), so measure on the samples first.

## 4. Open questions

- Step 5: one chunk per table, or per group of rows? Measure on the library's 40 tables.
- Step 4: the button per document exists (Re-parse). Is the automatic version still worth building?
- Forms: on the W-2, labels sit *above* their values in boxes, and on the utility bill labels are stacked in a column
  beside one block of values. Rows of text lose both pairings; that is where extraction failed (README, "What goes
  wrong"). Does it belong in `layout.py` (pair a label with the value below it in the same box) or in docling's
  key-value output? Not part of this handoff, but it is the next parser problem.

## 5. Samples to check with

| Document | Why |
| --- | --- |
| 65 `brokerage-statement.pdf` (project 7) | 5 tables with header rows, section rows and totals; garbled text layer |
| 66 `images.png` (project 7) | receipt photo; items as a table without headers |
| 31 `ubill.png` (project receipts) | a table stored with no text today |
| 2, 9 (project vis) | papers with a few U+FFFD characters |

`extractor/samples/*/blocks.json` hold what steps 1 and 3 should produce for project 7's documents.
