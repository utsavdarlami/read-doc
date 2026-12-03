# Extract in the app: UI plan

**Status:** phase 1 built on branch `extractor-gliner` (`193c109`) and **deployed** 2026-12-02. GPU memory after a big
parse with GLiNER loaded is not measured yet (below). Phase 2 (the project table) not built; its API route exists
**Audience:** whoever builds it (including future me)
**Scope:** how schema extraction appears in Document Reader: the Extract panel, the schema editor, the project
table, and the backend they need. Decided with the user on 2026-12-02.

---

## TL;DR

A project has **schemas** (lists of values to pull out: "Receipt", "Brokerage statement"). In the reader, an
**Extract** panel beside the paper runs a schema on the open document and shows each value. Clicking a value jumps
to the block it came from, and you can fix a value by typing or by picking it in the page. Runs are only by hand.
Later, a **project table** shows every document × one schema, for reading across documents and exporting CSV.

| Decision | Choice | Why |
| --- | --- | --- |
| Where schemas live | **Several per project**; each document picks one, the panel remembers the last used | Project 7 alone has four kinds of document |
| When extraction runs | **Only by hand**: Extract, Re-run (and later "Run on N not run" in the table) | Predictable; no surprise GPU work on upload |
| Editing values | **Yes**: inline, or Pick in page. The model's value is kept; edits survive re-runs | Confidence can't separate right from wrong (median 0.99 vs 0.91) |
| Project table | **Phase 2**, after the panel works | It only reads what the panel creates; nothing underneath changes |
| Where it runs | GLiNER2.5-base **inside `document-reader-gpu`, on the `gpu` queue** | One job at a time, so docling's and GLiNER's memory peaks never overlap ([extractor-handoff.md](extractor-handoff.md) §8) |
| Where rows come from | The backend builds them (`app/features/extract/layout.py`) and puts them in the job | The worker never reads the database |

---

## As built (phase 1)

| Part | Where |
| --- | --- |
| Tables, repositories | `backend/app/core/db/schema.py`, `backend/app/features/extract/repo.py` (`SchemaRepo`, `ExtractionRepo`) |
| Which schemas are allowed; rows for the worker | `backend/app/features/extract/rules.py` (`check_schema`, `rows_payload`) |
| Routes | `backend/app/features/extract/routes.py` |
| Queueing, reconciling, saving results | `backend/app/pipeline/scheduler.py` (`extract`, `position`), `results.py` (`_save_extraction`) |
| The job | `worker/worker/extract/extractor.py` (`extract_job`; moved from `extractor/`), `gliner2` added to the worker |
| Panel, editor, state | `frontend/src/features/extract/` (`ExtractPanel`, `SchemaDialog`, `useExtract`, `fields.ts`) |
| "Use as" | `frontend/src/features/reader/SelectionBar.tsx`, wired in `App.tsx` |
| Tests | `backend/tests/test_extract.py` (16), `worker/tests/test_jobs.py` (job + contract) |

Decided while building, beyond the plan:

- **Each run has its own job id** (`pr-ext-<extraction>-<run>`), and a result from an older run is dropped when it
  arrives. One id per extraction would make a re-run right after a run finish look like that run's result still on
  its way (the scheduler's 2-minute window), and do nothing.
- **A failed run keeps the previous values**, under a note saying it failed.
- **"Use as" fills single fields only** (text, number, date), and only for a selection of at most 300 characters: a
  whole table block's Markdown is not a value. Table cells and list items are edited by typing.
- **Edits on table cells are keyed by row index** (`accounts.2.endValue`). A re-run that finds rows in a different
  order puts an old edit on the wrong row. Fine while runs are by hand; revisit if it bites.
- **GLiNER loads on the first extraction**, not when the worker starts, so a worker that never extracts never holds
  its memory.
- **Amber tokens** `--warn` / `--warn-bg` added for the Check tag (the design guide's "in between, needs a look").
- **Check below 0.95**, a placeholder until measured (`CHECK_BELOW` in `fields.ts`).
- The titlebar's toggles take less padding under 480px, so the fourth one (Extract) fits on a phone.

Verified on an isolated copy (own Redis on 6390, a copy of `backend/data`, the API on 8001, a CPU worker, Vite on
5174): the brokerage statement re-uploaded and parsed by the new parser gives all 11 values through the app, the
same as the experiment; queued, done, edit, Use as, Copy JSON, the schema editor in both views, light, dark and 390px.
Documents parsed before 2026-12-02 have no table cells and keep garbled text (document 65 gives
`$2��,222�20` and no accounts): they need re-segmenting ([table-cells-handoff.md](table-cells-handoff.md) step 4)
before extraction is useful on them. The panel says so, and points at **Re-parse** in the document's ⋯ menu (added
2026-12-02).

**To deploy:** rebuild the backend and web containers (`docker compose up -d --build backend web`; the backend creates
the two tables on start) and restart the GPU worker (`systemctl --user restart document-reader-gpu`; `uv sync` in
`worker/` first, which adds `gliner2`). Then measure GPU memory after a big parse plus an extraction
([extractor-handoff.md](extractor-handoff.md) §8).

**Deployed 2026-12-02**, in that order (worker first, with the `gpu` queue empty). On the live stack a "W-2" schema
in project 7 run on `clean_w2.png` (document 69) gives the experiment's base result exactly: 9 right, 2 partial,
queued to done in ~8 s (1.3 s in the model). GPU memory: the worker went from 1694 MiB (fresh, docling and embedder
loaded) to 2882 MiB with GLiNER loaded, **+1.2 GB**; the whole GPU idles at 3.8 of 6 GB. Not measured: a big parse
after GLiNER is loaded. `docs/hardware.md` has the worker at ~3.4 GB after big parses and the reranker up to
~1.3 GB, so 3.4 + 1.2 + 1.3 + 0.1 is about 6.0 GB, right at the limit. Needs a real big parse to settle; if tight,
free the CUDA cache after each job first; fp16 was 3–4× slower on this card for the rerankers
([extractor-handoff.md](extractor-handoff.md) §9, lesson 7).

**Showing a value** (2026-12-02). Clicking a value used to select its whole block: an outline like the dozens of
other block outlines, hard to find (worst on the W-2), the selection toolbar over the page, and a table value
selected its whole table. Now:

- The worker keeps where text sits inside a block: each table cell's `box`, and a block's `lines` [{text, box}]
  when docling built it from several text cells (lines; words read by OCR). From the assembled page's clusters,
  matched to items by box. Results grow ~50% (the W-2: 25 → 39 KB). `blocks.lines` is not sent to the reader.
- **No position is computed by us; every box comes from a package.** The rows the extractor reads take a block
  with `lines` piece by piece (layout.py), as tables already were, so GLiNER's character span (its own output) lands
  on docling's text cell, and the value cites it: `{block, cell}` for a table cell, `{block, line}` for a text cell.
  The API serves `places` [{page, box}] (`extraction.places`) straight from docling's boxes: the cell's, the line's,
  else the whole block. A value picked with "Use as" keeps pdf.js's selection rectangles (`places` saved with the
  edit); a typed value points at its sources' blocks. Line text is docling's (`cell_text_lines`,
  `normalize_extracted_text`), joined with spaces as docling joins it, so results are unchanged: on a copy, the W-2
  gives the same 9, the brokerage statement its 2 fields and 3 accounts.
- The finest box is what docling gives: a line of a digital PDF, a line read by OCR on a scan. A value inside a
  longer line (the W-2's "PA" in "PITTSBURGH, PA 15260") fills that whole line; the block is outlined around it.
  Word boxes exist in docling-parse for digital PDFs (`generate_parsed_pages`), not kept yet.
- The page draws a `--target` (orange) highlight on top of everything, Blocks on or off, with a short flare, and
  outlines the block (or table) it came from in the same colour; the
  value in the panel is marked in the same colour. Click on the page or Esc clears it. No selection, no toolbar.
- Documents parsed before this have no lines or cell boxes: their values show as whole blocks, in the new style,
  until re-parsed. Checked on a copy: the W-2's Wages boxes only "44629.35", the receipt's tax and total their cells.

Known, not from this change: on a phone with the sidebar open, the page scrolls sideways (521px wide at 390px before
Extract, 591px with it). The sidebar sits beside the page instead of over it, as the design guide asks under ~800px.

## Phase 1: the Extract panel and schemas

### 1. The Extract panel

An **Extract** toggle in the titlebar beside Ask and Notes. It takes the same place on the right; one of the three
shows at a time (like Ask and Notes today, `App.tsx`).

```
 Project 7 / brokerage-statement                          Ask   Notes   Extract
┌──────────────────────────────────────┬──────────────────────────────────────────┐
│                                      │ Extract              Brokerage stmt ▾  ⋯ │
│                                      │ Ran 2 min ago · 11 values · 1 to check   │
│                                      ├──────────────────────────────────────────┤
│    ┌─────────────┐                   │ Customer name                            │
│    │ John W. Doe │ ◀── selected,     │ John W. Doe                         p.1  │
│    └─────────────┘     scrolled to   │ Portfolio value                          │
│                                      │ $274,222.20                         p.1  │
│          (the page)                  │ Accounts · 3                             │
│                                      │  Number       Type              End value│
│                                      │  111-111111   Individual - TOD $103,351… │
│                                      │  222-222222   Traditional IRA   142,413… │
│                                      │  333-333333   Education Acc. ⚠  28,457.90│
│                                      ├──────────────────────────────────────────┤
│                                      │                     Copy JSON    Re-run  │
└──────────────────────────────────────┴──────────────────────────────────────────┘
```

- **Header:** the schema picker (the project's schemas, plus "New schema…"), a ⋯ menu (Edit schema, Delete schema).
  Under it one muted line: when it ran, how many values, how many to check.
- **Single fields:** label (12px muted), value below it, page on the right. **Tables** (arrays of objects): a small
  table, one row per item, scrolling sideways inside the panel when wide.
- **Click a value:** scrolls to it and draws its own orange highlight over exactly where it is (see "Showing a
  value"). Keyboard: values are focusable, Enter jumps.
- **Confidence:** not shown as a number on every value. Below a threshold a value gets an amber **Check** tag; the
  score shows on hover or focus. Threshold: open question below.
- **Not found:** faint "Not found", never an empty cell.
- **Fixing a value:**
  - Inline: click the value's edit affordance (or press E on a focused value), type, Enter saves, Esc cancels.
  - **Pick in page:** select a block or text in the paper; with the Extract panel open, the selection bar offers
    "Use as …" with the schema's fields. The value takes that text and that block as its source.
  - An edited value is marked *edited*, keeps the model's original (shown on hover, with "Revert"), and survives
    Re-run.
- **Footer:** Copy JSON (the values, edits applied), Re-run (the one primary button once there are results; before
  the first run it says **Extract**).

### 2. The schema editor (a dialog)

```
┌ New schema ────────────────────────────────────────────────┐
│ Name   [ Brokerage statement                ]              │
│                                                            │
│ Fields                                       Edit as JSON  │
│  customer name     Text     Full name of the customer.   ⋯ │
│  portfolio value   Number   Total value of the portfolio. ⋯│
│  accounts          Table    List of customer accounts.   ⋯ │
│    account number  Text     Required                       │
│    account type    Text     Required · Only the sub-type…  │
│    end value       Number   Required                       │
│  + Add field                                               │
├────────────────────────────────────────────────────────────┤
│ Esc to cancel                         Cancel   Save and run│
└────────────────────────────────────────────────────────────┘
```

- **Field types:** Text, Number, Date, List of text (single fields), and **Table** (an array of objects with its
  own fields). No nested objects: the extractor skips them today.
- **Description** is prominent, not tucked away: GLiNER reads it, and it changes results.
- **Required** appears only on a Table's fields: that is what drops section and total rows.
- **Edit as JSON:** the same schema as JSON Schema, for pasting one from elsewhere (Reducto's demo schemas work).
  Both views edit one schema; invalid JSON or an unsupported shape says what's wrong and stays in JSON view.
- Stored as JSON Schema, so the extractor takes it unchanged. Field names are made from labels
  ("customer name" → `customerName`); the extractor turns them back into labels.
- Deleting a schema deletes its extractions: the shared confirm dialog, focus on Cancel.

### 3. States

| State | What the panel shows |
| --- | --- |
| No schema in the project | Empty state: "A schema lists the values to pull out of documents like this one." **New schema** |
| A schema, never run on this document | The schema's fields, values blank, and **Extract** |
| Document still being parsed | "Extraction starts when parsing finishes." Extract disabled until then |
| Queued | Placeholders in the fields' shape; "Waiting behind 1 document" (other jobs on the `gpu` queue) |
| Running | Same placeholders; "Extracting…"; the button disabled |
| Failed | What went wrong, **Try again** |
| Schema changed since the run | Old values stay, under "The schema changed since this ran" and **Re-run** |
| Parsed before tables kept cells | "Parsed before tables kept their cells; re-parse for better results." Needs re-segmenting ([table-cells-handoff.md](table-cells-handoff.md) step 4) |
| Long document (over N pages) | Runs, with a note that long documents aren't handled well yet (the reference list wins) |
| A failure while values are on screen | A toast; the values stay |

Polling: while queued or running, the panel polls like documents being segmented do (`POLL_MS`).

---

## Phase 2: the project table

One view of every document in the project × one schema: one row per document, one column per single field (a
Table field shows its item count). Reached from the sidebar under the project, at `/projects/7/schemas/<id>`.

```
 Project 7 / Receipts                                        Export CSV   Run on 2 not run
┌──────────────────────────────────────────────────────────────────────────────────────┐
│ Document        Store      Date         Total     Items   Status                     │
│ walmart.png     Walmart    08/14/2024   $14.71    5       Done · 2 to check          │
│ target.pdf      ░░░░░      ░░░░░        ░░░░      ░       Extracting…                │
│ costco.pdf      —          —            —         —       Not run                    │
└──────────────────────────────────────────────────────────────────────────────────────┘
```

- For reading across documents (a month of totals) and export (CSV, JSON).
- "Run on N not run" is the bulk version of the panel's Extract; still by hand.
- A row opens that document with its Extract panel; values are checked and fixed there, not in the table.
- Phase 1 has to make this cheap: a whole project's extractions for one schema in one request.

---

## Backend

**Tables** (ids: random UUIDs for new tables):

- `schemas (id, project_id, name, json, updated_at)`
- `extractions (id, pdf_id, schema_id, schema_hash, status, result, edits, model, stats, error, created_at,
  finished_at)`: one current extraction per (document, schema); a re-run replaces `result` and keeps `edits`.
  `schema_hash` against the schema's current hash gives the "schema changed" state. `edits` maps a field path
  (`accounts[2].accountType`) to `{text, source}`.

**API:**

| Route | Does |
| --- | --- |
| `GET/POST /projects/{p}/schemas`, `PUT/DELETE /schemas/{s}` | Schemas |
| `POST /pdfs/{d}/extractions {schema_id}` | Queue a run (202); refused while the document is being parsed |
| `GET /pdfs/{d}/extractions?schema_id=` | The current extraction: status, result, edits |
| `PATCH /extractions/{e}/edits` | Set or revert one value's edit |
| `GET /schemas/{s}/extractions` (phase 2) | Every document's extraction for the table; `?format=csv` |

**The job:** `extract(extraction_id, rows, schema)` on the `gpu` queue, in `document-reader-gpu`, GLiNER2.5-base
loaded once beside docling and the embedder. The backend builds `rows` with `layout.rows()` from the stored blocks
(that finishes step 6 of the table-cells handoff), the worker runs `extractor.extract()` and writes the result back
the way segmentation results come back today (`worker/worker/results.py`). `extractor/extractor.py` moves into the
worker.

---

## Gaps found while planning

- ~~**Cells have no boxes.**~~ Done 2026-12-02, with lines: see "Showing a value" above.
- **GPU memory with GLiNER loaded** isn't measured yet: the worker after a big parse, in fp32
  ([extractor-handoff.md](extractor-handoff.md) §8; why not fp16: §9).
- **Long documents:** the extractor reads the whole text. Search-first extraction is in the extractor handoff's
  next steps; until then, a note on long documents.

## Open questions

- The **Check** threshold. 0.95 sits between the medians; measure it on the samples' results before picking.
- Number and Date fields stay raw text ("$274,222.20") until the types step. Fine for display; the table's CSV
  should say so, or convert.
- Copy a schema from another project? Not in phase 1; "Edit as JSON" covers it by pasting.
- Should picking a document's schema be remembered per document (the one it was last extracted with) or per
  project (the last used)? Plan: per document if it has a run, else the project's last used.
