# Extractor: schema extraction with GLiNER2.5

A research experiment on a service Document Reader doesn't have yet: give it a document and a JSON Schema, get the
schema filled in, every value pointing at the block (or table cell) it came from. No LLM: the extractor is
[GLiNER2.5](https://github.com/fastino-ai/GLiNER2) (Fastino, Apache-2.0), a DeBERTa-v3 encoder that finds labelled
spans in text. It can only copy text out of the document, never write any, so a value can't be invented.

This folder measures how fast and how accurate that is on four sample documents, on the CPU and on the GPU. It is
not wired into the app yet.

The extractor itself is only the GLiNER part: text in, cited values out. Turning a PDF into that text (docling, table
cells, an OCR fallback, joining blocks into lines) is the parser's job, which belongs in the worker and backend. It is
done here, in `parse.py` and `layout.py`, only so the experiment can run;
[docs/table-cells-handoff.md](../docs/table-cells-handoff.md) is the plan for moving it there.

## What's here

| File | What it does |
| --- | --- |
| `extractor.py` | The service, GLiNER only: `extract(model, rows, schema)` → the filled schema, plus timings |
| `parse.py` | *Parser stand-in.* The samples into blocks with docling, as the worker does, plus table cells and an OCR fallback |
| `layout.py` | *Parser stand-in.* Blocks into rows of text (lines joined, tables as header-prefixed rows), each piece remembering its block and cell |
| `example.py` | The service on one document (the brokerage statement), as you'd call it |
| `experiment.py` | The experiment, as a gpython notebook: every model × device × sample, timed and scored |
| `samples/` | `samples.json` (which library documents), and per sample its `schema.json`, `expected.json` and parsed `blocks.json` |
| `runs/<date>/` | `summary.md` (the tables below and every extracted value), `results.json` (everything), `experiment.log` |

## Running it

There's no environment of its own: it runs in the worker's (which has torch, transformers and docling), with
`gliner2` and `loguru` added for the run only. Nothing is installed into the worker's environment.

```bash
cd worker
CUDA_VISIBLE_DEVICES= uv run --with loguru python ../extractor/parse.py      # once: samples -> blocks.json
uv run --with gliner2 --with loguru python ../extractor/experiment.py        # the experiment
gpy --with gliner2 --with loguru ../extractor/experiment.py                  # or as a notebook
```

The models (~0.3–1.2 GB each) download on first use into `~/.cache/huggingface`. For the GPU columns, free the GPU
first: Document Reader's workers hold ~4.7 of its 6 GB.

```bash
systemctl --user stop document-reader-gpu document-reader-rerank     # before
systemctl --user start document-reader-gpu document-reader-rerank    # after
```

## What we ran

Every block below ran on 2026-12-02, from `worker/`; the output is what it printed (transformers warnings left out).

### 1. Parse the samples (once)

```bash
CUDA_VISIBLE_DEVICES= uv run --with loguru python ../extractor/parse.py
```

| sample | document | blocks | tables | OCR fallback | parse time (CPU) |
| --- | --- | --- | --- | --- | --- |
| brokerage-statement | `backend/data/pdfs/65.pdf` | 59 | 5 | yes (53 U+FFFD characters) | 68.9 s |
| walmart-receipt | `backend/data/pdfs/66.pdf` | 21 | 1 | no | 7.5 s |
| w2-form | `backend/data/pdfs/67.pdf` | 105 | 0 | no | 7.9 s |
| utility-bill | `backend/data/pdfs/68.pdf` | 97 | 0 | no | 19.1 s |

The brokerage time is two conversions: the normal one, then full-page OCR because the first had garbled text.

### 2. The experiment (3 models × CPU and GPU × 4 samples)

```bash
systemctl --user stop document-reader-gpu document-reader-rerank
uv run --with gliner2 --with loguru python ../extractor/experiment.py
systemctl --user start document-reader-gpu document-reader-rerank
```

The log for base (`runs/2026-12-02/experiment.log` has all three models): median seconds, then the scores.

```
01:47:27  machine: {'cpu': 'Intel(R) Core(TM) i7-10700 CPU @ 2.90GHz', 'torch_threads': 8, 'gpu': 'NVIDIA GeForce GTX 1660', 'torch': '2.15.0+cu132'}
01:48:11  fastino/gliner2.5-base-v1 on cpu: loaded in 3.04s
01:48:43    brokerage-statement   5.25s  {'correct': 11, 'partial': 0, 'wrong': 0, 'missing': 0, 'extra': 0}
01:48:46    walmart-receipt       0.58s  {'correct': 7, 'partial': 0, 'wrong': 3, 'missing': 3, 'extra': 1}
01:48:57    w2-form               1.80s  {'correct': 3, 'partial': 1, 'wrong': 2, 'missing': 7, 'extra': 0}
01:49:16    utility-bill          3.09s  {'correct': 4, 'partial': 0, 'wrong': 6, 'missing': 1, 'extra': 8}
01:49:19  fastino/gliner2.5-base-v1 on cuda: loaded in 3.03s
01:49:26    brokerage-statement   1.27s  {'correct': 11, 'partial': 0, 'wrong': 0, 'missing': 0, 'extra': 0}
01:49:27    walmart-receipt       0.17s  {'correct': 7, 'partial': 0, 'wrong': 3, 'missing': 3, 'extra': 1}
01:49:29    w2-form               0.33s  {'correct': 3, 'partial': 1, 'wrong': 2, 'missing': 7, 'extra': 0}
01:49:34    utility-bill          0.73s  {'correct': 4, 'partial': 0, 'wrong': 6, 'missing': 1, 'extra': 8}
01:49:34    peak GPU memory 1.13 GB
```

### 3. Using the service on one document

`example.py`:

```python
import json
from pathlib import Path

from gliner2 import AutoExtractor
from layout import rows

from extractor import extract

sample = Path(__file__).resolve().parent / "samples" / "brokerage-statement"
blocks = json.loads((sample / "blocks.json").read_text())["blocks"]
schema = json.loads((sample / "schema.json").read_text())
model = AutoExtractor.from_pretrained("fastino/gliner2.5-base-v1", map_location="cpu")  # or "cuda"

result, stats = extract(model, rows(blocks), schema)
print(f"{stats['words']} words, {stats['total']:.2f}s, arrays from {stats['array_sources']}")
print(result["customerName"])
for account in result["accounts"]:
    print({field: (v["text"], v["confidence"]) for field, v in account.items()})
```

```bash
CUDA_VISIBLE_DEVICES= uv run --with gliner2 --with loguru python ../extractor/example.py
```

```
582 words, 5.24s, arrays from {'accounts': '65:2:3'}
{'text': 'John W. Doe', 'confidence': 1.0, 'source': [{'block': '65:1:1', 'cell': None}]}
{'accountNumber': ('111-111111', 0.998), 'accountType': ('Individual - TOD', 0.942), 'endValue': ('$103,351.18', 0.986)}
{'accountNumber': ('222-222222', 0.997), 'accountType': ('Traditional IRA', 0.97), 'endValue': ('142,413.12', 0.985)}
{'accountNumber': ('333-333333', 0.996), 'accountType': ('Education Account', 0.894), 'endValue': ('28,457.90', 0.986)}
```

The accounts come from table block `65:2:3`; the section row ("GENERAL INVESTMENTS") and the "Total Portfolio" row
were dropped by the column and required-field rules.

### 4. Checking the parser/extractor split changed nothing

After `layout.py` was split out of `extractor.py`, base on the CPU was run again on every sample and compared, value
by value, with the recorded run:

```python
import json
import sys

sys.path.insert(0, "../extractor")
from gliner2 import AutoExtractor
from extractor import extract
from layout import rows

recorded = {r["sample"]: r["result"] for r in json.load(open("../extractor/runs/2026-12-02/results.json"))["records"]
            if r["model"].endswith("base-v1") and r["device"] == "cpu"}
m = AutoExtractor.from_pretrained("fastino/gliner2.5-base-v1", map_location="cpu")
for s in json.load(open("../extractor/samples/samples.json")):
    d = f"../extractor/samples/{s['name']}"
    result, stats = extract(m, rows(json.load(open(f"{d}/blocks.json"))["blocks"]), json.load(open(f"{d}/schema.json")))
    print(s["name"], "same as recorded:", json.loads(json.dumps(result)) == recorded[s["name"]], f"{stats['total']:.2f}s")
```

```
brokerage-statement same as recorded: True 5.46s
walmart-receipt same as recorded: True 0.58s
w2-form same as recorded: True 1.76s
utility-bill same as recorded: True 3.12s
```

## The service

**In:** the document as rows of text from the parser (`layout.rows(blocks)`), each piece of text remembering its
block and table cell, and a JSON Schema:

```json
{"type": "object", "properties": {
  "customerName": {"type": "string", "description": "Full name of the customer."},
  "accounts": {"type": "array", "items": {"type": "object", "properties": {
    "accountNumber": {"type": "string", "description": "Unique identifier for the account."}, ...},
    "required": ["accountNumber", "accountType", "endValue"]}}}}
```

**Out:** the same shape, each value with the model's confidence and its source:

```json
{"customerName": {"text": "John W. Doe", "confidence": 1.0, "source": [{"block": "65:1:1", "cell": null}]},
 "accounts": [{"accountNumber": {"text": "111-111111", "confidence": 0.998,
                                 "source": [{"block": "65:2:3", "cell": [2, 2]}]}, ...}]}
```

Values are raw text, as printed: `"$274,222.20"`, not `274222.2`. Converting to the schema's types is a later step.

### How it works

1. **Layout (the parser's side, `layout.py`).** The blocks become rows of text. Short blocks on one visual line are
   joined left to right, so a label and its value are read together: docling gives "Order total:" and "$14.71" as
   two blocks, the model sees `Order total:  $14.71`. A table becomes one row per table row, each cell prefixed by
   its column header: `Account Type/Name: John W. Doe - Individual - TOD  Account Number: 111-111111  …`.
2. **Single fields** (strings, numbers, lists of strings): one GLiNER2 entity label per field ("customerName" →
   "customer name"), described by the schema's description, over the whole text (`extract_entities_long`, 384-word
   windows). The most confident span wins; ties go to the earliest in the document.
3. **Arrays of objects:** one row is one item. Each table, and the one-line rows outside tables, are read row by row
   with the item's fields as labels. In a table each field keeps to the column most rows took it from, and rows
   missing a required field are dropped, so section rows ("GENERAL INVESTMENTS") and totals fall out. The source
   that gives the most items wins.
4. **Citations:** each span's character offsets map back to the blocks (and cells) its text came from.

Choices made along the way, and why:

- **Spans, not GLiNER2's record mode, for single fields.** `extract_json` on GLiNER2.5 uses "natural" record mode:
  the first field is the record's anchor, and a record whose anchor isn't found is dropped with all its other
  fields. Separate spans per field can't lose one field because of another.
- **Rows, not record mode, for arrays.** In record mode, anchored on price, the model found every item's price on a
  receipt but bound no name or quantity to them; without an anchor it merged three items into one. A table row
  already is an item, so the model only has to find each field inside one row.
- **Two spaces between cells.** Cells joined with `"; "` made the model take the *previous* row's value
  (receipt: subtotal "$14,99", tax "$16,66", total "$2.17"). With two spaces, the separator also used for visual
  lines, all three are right.
- **OCR fallback in parsing.** The brokerage statement's text layer reads "$2��,222�20" for $274,222.20 (a font
  with no usable text mapping); no extractor can fix that. If any text has U+FFFD, `parse.py` converts again with
  full-page OCR, which fixed every number (and garbled one paragraph that had been fine, so a later version should
  redo only the bad pages).
- **Table cells.** docling reads tables well (header rows, columns, spanning cells), but the worker keeps only
  `item.text`, which is empty for a table: all 40 table blocks in the library have no text. `parse.py` keeps the
  cells; the worker will need to as well (docs/table-cells-handoff.md).

## Samples

The four documents in project 7 (`/projects/7`), read from `backend/data/pdfs/` (images are stored there as one-page
PDFs). The schemas were written as a user might, and the expected values read off the documents, before any run; the
schemas weren't changed after seeing results. The brokerage schema is the one from Reducto's demo.

| Sample | Document | Schema |
| --- | --- | --- |
| brokerage-statement | Fidelity sample statement, 3-page PDF whose text layer has a broken font (OCR fallback) | name, portfolio value, accounts[] from a table (3 items) |
| walmart-receipt | photo of a receipt (OCR) | store, address, phone, date, subtotal, tax, total, approval code, transaction id, items[] (2) |
| w2-form | scan of a W-2 form (OCR) | SSN, EIN, employer, employee names, boxes 1–6, state, state tax |
| utility-bill | 2-page PDF: billing statement + scanned back page | provider, account, customer, service address and period, dates, balances, charges[] (1) |

## Results

Run 2026-12-02 (`runs/2026-12-02/summary.md` has every value). Intel Core i7-10700 (8 cores; torch used 8 threads),
NVIDIA GTX 1660 (6 GB), torch 2.15.0 + CUDA 13.2, fp32, threshold 0.5. Each time is the median of 5 runs after one
warm-up, for the whole document: single fields and arrays together (making the rows takes about a millisecond and
isn't counted).

### Speed: seconds per document

| sample | words | small CPU | small GPU | base CPU | base GPU | multi CPU | multi GPU |
| --- | --- | --- | --- | --- | --- | --- | --- |
| brokerage-statement | 582 | 1.88 | 0.40 | 5.25 | 1.27 | 6.71 | 1.51 |
| walmart-receipt | 70 | 0.23 | 0.08 | 0.58 | 0.17 | 0.67 | 0.19 |
| w2-form | 378 | 0.79 | 0.13 | 1.80 | 0.33 | 2.23 | 0.43 |
| utility-bill | 730 | 1.24 | 0.27 | 3.09 | 0.73 | 4.17 | 0.93 |
| *model load (s)* | | 4.1 | 1.9 | 3.0 | 3.0 | 4.4 | 4.9 |
| *peak GPU memory* | | | 0.49 GB | | 1.13 GB | | 1.60 GB |

- **The GPU is 3–6× faster** (base: 3.5× on the receipt, 4.1× on the brokerage statement, 5.4× on the W-2). The
  receipt gains least: at 70 words there's little to parallelise.
- **Time grows with the text and the arrays,** not the page count: the brokerage statement (582 words) is slower than
  the utility bill (730) because it reads its five tables row by row (4.0 of its 5.25 s on the CPU go to the array).
- **On the CPU, base handles a short document in under 2 s and a 3-page statement in ~5 s.** Fine for a background
  job. On the GPU base needs 1.13 GB, a little more than the ~1 GB left beside Document Reader's workers
  (docs/hardware.md); small (0.49 GB) would fit, but is much less accurate (below).
- small (74M) is ~2.5× faster than base (194M); multi (287M, multilingual) is ~1.3× slower than base.

### Accuracy: correct values per sample

Correct out of the expected values; partial matches in brackets; extra (made-up) array items after +.
"Not in parsed text": expected values the parse (OCR) already lost, which no extractor could get right.

| sample | values | not in parsed text | small | base | multi |
| --- | --- | --- | --- | --- | --- |
| brokerage-statement | 11 | 0 | 7 (0) | **11** (0) | 8 (3) |
| walmart-receipt | 13 | 4 | 4 (2) +2 | **7** (0) +1 | 4 (0) +1 |
| w2-form | 13 | 0 | 0 (2) | **3** (1) | 2 (1) |
| utility-bill | 11 | 0 | 4 (2) +2 | 4 (0) +8 | **6** (0) +2 |
| **all** | 48 | 4 | 15 | **25** | 20 |

CPU and GPU give exactly the same values: the device changes the speed, not the result.

**base is the one to use:** 25 of 48 values (25 of the 44 the parse kept), and every value of the brokerage
statement, which matches Reducto's LLM-based result on the same schema, sub-types included ("Individual - TOD", taken
out of "John W. Doe - Individual - TOD").

### Confidence

Median confidence of the values each model got right and wrong:

| model | correct | partial | wrong or extra |
| --- | --- | --- | --- |
| small | 0.98 (15) | 0.71 (6) | 0.83 (16) |
| base | 0.99 (25) | 0.58 (1) | 0.90 (20) |
| multi | 0.99 (20) | 0.98 (4) | 0.86 (16) |

Wrong values score lower, but not cleanly: base got "New Tech Company" right at 0.85, and a wrong account number (a
phone number) at 0.998. For base, a cutoff at 0.95 would drop 14 of the 20 wrong values but also 6 of the 25 right
ones; at 0.9, 10 wrong and 3 right. Confidence can flag values to check, not decide them.

## What goes wrong, by sample (base)

- **brokerage-statement, 11/11.** Clean table, labels beside values. Needed the OCR fallback and table cells.
- **walmart-receipt, 7/13.** 4 of the 6 misses are OCR: "$16,66" and "$14,99" (comma for the decimal point), "GV
  WHITE E BREAD", "EWALMART". The store address is in one block with the store name and city and wasn't found.
- **w2-form, 3/13.** Every value is in the parsed text, but on a form the label is *above* the value in the same box,
  and OCR garbled the small labels ("1 Wagen, ops. oder compmsation"). Line joining only pairs labels and values
  side by side, so the numbers reach the model with no usable label near them: 7 boxes found nothing, 2 took label
  text instead.
- **utility-bill, 4/11 + 8 extra.** The labels are stacked in one column ("SERVICE ADDRESS: / SERVICE PERIOD: /
  BILLING DATE:") and docling put the three values in one block beside them, so the pairing is lost; it picked a
  phone number for the account number and the back page's address for the service address. The charges came out
  right, but reading every one-line row as a possible item also turned 8 phone numbers and dates into "charges".

## Findings

1. **When the parse keeps a label next to its value, GLiNER2.5-base is accurate** (the brokerage statement: 11/11,
   matching an LLM). The errors are layout errors: labels above values (forms), labels stacked apart from their
   values (bills), and OCR damage.
2. **Layout is where the work is,** not the model: pairing labels with values vertically and inside form boxes, and
   OCR quality, would move the W-2 and the bill more than a bigger model (multi did no better than base overall).
3. **Tables are the reliable source of arrays.** One row per item, header-prefixed cells, one column per field and
   required fields gave all 3 accounts with no extras. Arrays from free lines are noisy (8 extras on the bill).
4. **base on the CPU is fast enough for a background job** (0.6–5 s per document); the GPU is 3–6× faster but
   base's 1.13 GB doesn't fit beside the current workers.
5. **Confidence is a hint, not a filter** (correct 0.99, wrong 0.90 median, overlapping).

## Not done yet

- Long documents: it reads the whole text, so on a paper the reference list wins (title, year and venue all came
  from cited papers in an earlier test, at ~21 s on the CPU). Search first (the app's hybrid search with each
  field's description as the query) and read only the top passages.
- Labels above values (forms), stacked label columns, tables continued on the next page, items spanning several
  lines outside a table, nested objects.
- Instructions in descriptions ("do NOT include the category prefix") steer which span is picked, but can't be
  followed as instructions. A small local LLM (NuExtract-tiny, in NOTES.md's backlog) could be tried behind the same
  layout and citation steps.
- Types: values are raw text; numbers and dates aren't converted.
- In the app: the parser's part first (table cells, OCR for garbled pages, rows of text in the backend:
  docs/table-cells-handoff.md), then an extraction job, `schemas` and `extractions` tables, an Extract panel.
