# Schema extraction without an LLM (GLiNER2.5) — handoff

**Status:** experiment done in `extractor/`; the parser fixes it needed are in the worker and database, deployed 2026-12-02; extraction itself isn't wired into the app
**Audience:** whoever picks this up next (including future me)
**Scope:** what the 2026-12-01/02 session did for schema extraction, what it decided and why, what's left
**Verified against:** `3940ef8`, plus the untracked `extractor/` and `docs/table-cells-handoff.md`
**Environment:** Fedora 43, Intel i7-10700 (8 torch threads), NVIDIA GTX 1660 (6 GB), the worker's env (torch 2.15.0+cu132, docling)

---

## TL;DR

Users upload receipts, bills and statements and want values out of them (totals, line items, anything a JSON Schema
asks for) without an LLM: there's no API key to share with other users. The session built and measured a
**GLiNER2.5 extractor**: a JSON Schema and a document in, every value out as raw text with the model's confidence and
the block or table cell it came from. It only copies spans, so it can't invent a value.

- **base is the model to use:** 31 of 48 expected values overall (latest run, `runs/2026-12-02-0236/`), and
  **11/11 on the brokerage statement**, the same as Reducto's LLM-based extract on the same schema.
- **Speed:** 0.6–5.3 s per document on the CPU, 3–6× faster on the GPU, but base needs 1.13 GB of GPU memory and only
  ~1 GB is free beside the workers. The CPU is fine for a background job.
- **The failures are parsing, not the model:** labels above values (forms), stacked label columns (bills), OCR
  damage. Where the parse keeps a label next to its value, base is accurate.
- **The parser had to change first, and now has:**
  - The worker keeps docling's table cells, with docling's Markdown as the table's text.
  - It OCRs garbled pages: docling's `replace_broken_text_layer`, plus `garbled_pages()` for pages docling leaves garbled.
  - The database stores the cells.
  - `extractor/parse.py` calls the worker's `parse()` instead of copying it, so there is one parser.

  What's left: [table-cells-handoff.md](table-cells-handoff.md).

Everything to run it, every result table and the code with its output: [extractor/README.md](../extractor/README.md).

---

## 1. What was asked, and the constraints

| Constraint (from the user) | Consequence |
| --- | --- |
| No LLM, no API key; deterministic | An encoder that extracts spans: GLiNER2.5 |
| Generic: any document, schema given by the user as JSON Schema | No templates, no per-format rules |
| No regex, date or price parsers; raw text is fine | Values are text as printed (`"$274,222.20"`); types are a later step |
| No fixed-format models, nothing that needs finetuning | Ruled out Donut/receipt models, LayoutLM finetunes |
| Reducto's Parse → Extract as inspiration, not to copy | Same two stages: parse (docling) → extract (GLiNER) |
| Don't pursue LayoutLM; go straight to GLiNER2 | Only GLiNER2.5 was built and measured |
| No new environment | Runs in the worker's env; `gliner2` became a worker dependency when extraction was wired in (2026-12-02) |
| Confidence in the output | Every value carries `confidence` |
| The extractor is GLiNER only; parsing belongs to the parser | `extractor.py` takes rows of text; the worker's `parse()` is the parser; rows come from `backend/app/features/extract/layout.py` |
| Keep `numind/NuExtract-tiny` (0.5B, MIT) in the backlog | Bullet at the end of NOTES.md "Next" |

## 2. What's in `extractor/`

| File | Role | Belongs in the end |
| --- | --- | --- |
| ~~`extractor.py`~~ | The service, GLiNER only: `extract(model, rows, schema) -> (result, stats)` | moved 2026-12-02 to `worker/worker/extract/extractor.py`, with `extract_job` |
| ~~`layout.py`~~ | Blocks → rows of text with sources (lines joined, tables as header-prefixed rows) | moved 2026-12-02 to `backend/app/features/extract/layout.py`, next to the chunker |
| `parse.py` | Snapshots the samples' blocks with the worker's `parse()`; parses nothing itself | stays (fixed experiment input) |
| `example.py` | One document through the service | stays as an example |
| `experiment.py` | gpython notebook: 3 models × CPU/GPU × 4 samples, timed and scored | stays |
| `samples/` | project 7's four documents: `schema.json`, `expected.json`, parsed `blocks.json` | stays |
| `runs/2026-12-02/` | `summary.md`, `results.json`, `experiment.log` | stays |

Samples are the four documents in project 7: brokerage statement (65), Walmart receipt photo (66), W-2 scan (67),
utility bill (68). The Temu bill was left out on request. Schemas and expected values were written before any run
and not tuned afterwards.

## 3. How the extractor works

1. **Rows of text** (parser side, `backend/app/features/extract/layout.py`): short blocks on one visual line are joined left to right with two
   spaces; a table is one row per table row, each cell as `Header: value`. Each piece keeps its block id and cell.
2. **Single fields:** one GLiNER label per schema property (`customerName` → "customer name", described by the
   property's description), `extract_entities_long` over the whole text. Best = highest confidence, ties to the
   earliest.
3. **Arrays of objects:** one row is one item. Every table, and the one-line rows outside tables, are read row by row
   (`batch_extract_entities`); in a table each field keeps to its majority column; rows missing a required field are
   dropped; the source with the most items wins.
4. **Citations:** character offsets map back to blocks and cells.

## 4. Decisions, and what was tried and dropped

| Tried | What happened | Now |
| --- | --- | --- |
| GLiNER2's `extract_json` (record mode) for single fields | "natural" mode anchors on the first field; a record without its anchor is dropped whole | separate entity spans per field |
| Record mode for arrays | anchored on price: prices found, no names bound; unanchored: three items merged | one table row = one item |
| Cells joined with `"; "` | receipt subtotal/tax/total each took the previous row's value | two spaces |
| Worker's docling output as is | tables have no text; brokerage numbers read `$2��,222�20` | the worker keeps cells and OCRs garbled pages |
| Whole-document OCR when anything is garbled | 68.9 s, and garbled one good paragraph | docling's per-page check plus `garbled_pages()`: 38.6 s, nothing garbled |
| A copy of the worker's parser in `parse.py` | two parsers to keep in step | `parse.py` calls the worker's `parse()` |
| The first W-2 (a poor scan) | 3/13: OCR garbled the labels | replaced by a clean image (document 69): 9/13 + 2 partial |
| Full-page OCR for the whole document | fixed every number, garbled one good paragraph | per-page OCR is in the table-cells plan |
| "Total Portfolio" row became an account | | majority-column rule + required fields |
| Layout code inside `extractor.py` | mixed parsing with GLiNER | split into `layout.py`; rerun gave identical values on all 4 samples |
| Timing the first run | load times included model downloads (110 s, 363 s) | `snapshot_download` before timing, clean rerun |

## 5. Results (base; full tables in the README)

| sample | correct / expected | CPU s | GPU s | why it misses |
| --- | --- | --- | --- | --- |
| brokerage-statement | 11 / 11 | 5.24 | 1.27 | — (needed OCR for garbled pages and table cells) |
| walmart-receipt | 7 / 13 | 0.58 | 0.17 | 4 values already lost by OCR; address in one block with the name |
| w2-form (new image) | 9 / 13 + 2 partial | 2.09 | — | name and address in one block; box 17's value below its label |
| utility-bill | 4 / 11, +8 extra | 3.14 | 0.73 | stacked label column; "lines" source turned phone numbers and dates into charges |

Latest run (CPU): small 15/48, base 31/48, multi 20/48. GPU times are from the first run. CPU and GPU give identical
values. Confidence medians for base: correct 0.99, wrong 0.91, so it can flag values for review, not filter them.

## 6. State left on the machine

- **Git:** everything is committed on branch `extractor-gliner` (not merged into `main`, not pushed).
- **Deployed:** the services were restarted on 2026-12-02 and `blocks.cells` exists. New uploads get table cells and
  OCR for garbled pages; old documents don't until re-segmenting exists.
- **Workers:** `document-reader-gpu` and `document-reader-rerank` were stopped twice (~10 min each) for the GPU runs
  and restarted; both are active.
- **Models:** `fastino/gliner2.5-{small,base,multi}-v1` in `~/.cache/huggingface`. Nothing added to any venv.
- **`brainstorm/`** (git-excluded, local notes): the spikes this grew from (`extract_spike.py`,
  `extract_spike2.py`, `docling_tables_spike.py`, `schemas/`, `experiment-stdout.txt`). Not needed to rerun anything.
- **Server log:** entries in `homeServer/logs/paper-reader.md` for 2026-12-02.

## 7. What's next, in order

1. **The rest of the parser work** in [table-cells-handoff.md](table-cells-handoff.md): re-segment old documents with tables, index tables for search, and give the extractor its rows from the
   database (`layout.py` is in the backend now; nothing serves its rows yet).
2. **Forms and bills** (the next accuracy gain, bigger than a bigger model): pair a label with the value below it in
   the same box, and stacked label columns with the value block beside them. Try docling's key-value output first.
   Measure on `w2-form` and `utility-bill`.
3. **Array sources outside tables:** the "lines" source is noisy. Require items to look alike (same columns
   filled), or only use it when there is no table.
4. **Long documents:** search first (the app's hybrid search with each field's description as the query) and read
   only the top passages; on a paper, reading everything lets the reference list win.
5. **Wiring** (planned in [extract-ui.md](extract-ui.md)): an extraction job in the `gpu` worker (base; see open questions), `schemas` and `extractions` tables, an Extract panel
   that shows each value with its confidence and jumps to its block or cell.
6. **Compare NuExtract-tiny** behind the same rows and citation steps, on the same samples, if instructions in
   descriptions ("do NOT include the category prefix") turn out to matter.
7. **Types:** convert raw text to the schema's number and date types, as a separate step.

## 8. Open questions

- ~~GPU or CPU for extraction?~~ Decided 2026-12-02: **GPU, inside the existing `document-reader-gpu` worker, on its
  `gpu` queue** (load GLiNER2.5-base there beside docling and the embedder). Jobs in that worker run one at a time,
  so docling's and GLiNER's memory peaks never overlap, and they share one CUDA context. A separate GPU process was
  ruled out: after a big parse the workers leave ~1 GB, less than base's 1.13 GB in its own process. Cost: an
  extraction waits behind any docling job in the queue. Still to measure when wiring it in: the worker's memory
  after a big parse with GLiNER loaded (fp16 if fp32 doesn't fit with room to spare), and fp16's scores on the samples.
  Measured 2026-12-02 after deploying: GLiNER2.5-base adds **~1.2 GB** to the worker (1694 → 2882 MiB, fp32). Still to
  measure: a big parse after it is loaded ([extract-ui.md](extract-ui.md), "Deployed"). The estimate is ~6.0 of 6 GB.
- Should low-confidence values be shown, or held back for review? Confidence overlaps between right and wrong.
- Nested objects in schemas: skipped with a warning today. Flatten them, or treat each as its own record?
- Re-run the experiment after the parser work, with the same samples, to see how much of the gap was parsing.
