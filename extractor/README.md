# Extractor: fill a JSON Schema from a document, without an LLM

Give it a document and a JSON Schema; get the schema filled in, every value copied from the document, with the
model's confidence and the block (or table cell) it came from. The model is
[GLiNER2.5](https://github.com/fastino-ai/GLiNER2) (Fastino, Apache-2.0), a small encoder that finds labelled spans
in text. It can only point at text that is there, so it can't invent a value.

This folder is a research experiment: how fast and how accurate is that on four sample documents, on the CPU and the
GPU? The app runs the same extractor from the Extract panel ([docs/extract-ui.md](../docs/extract-ui.md)).

## Example

**Input 1, the document:** a 3-page brokerage statement (project 7, document 65). Its account table, as the parser
gives it to the extractor, one row of text per table row:

```
Account Type/Name: GENERAL INVESTMENTS
Page: 5  Account Type/Name: John W. Doe - Individual - TOD  Account Number: 111-111111  Beginning Value: $88,0853.95  Ending Value: $103,351.18
Account Type/Name: PERSONAL RETIREMENT
Page: 23  Account Type/Name: John W. Doe - Traditional IRA  Account Number: 222-222222  Beginning Value: 137,232.44  Ending Value: 142,413.12
Account Type/Name: EDUCATION (529) ACCOUNTS
Page: 29  Account Type/Name: John W. Doe - Education Account  Account Number: 333-333333  Beginning Value: 27,935.44  Ending Value: 28,457.90
Account Type/Name: Total Portfolio  Beginning Value: $253,221.83  Ending Value: $274,222.20
```

**Input 2, the schema** (`samples/brokerage-statement/schema.json`, the one from Reducto's demo):

```json
{
  "type": "object",
  "properties": {
    "customerName": {"type": "string", "description": "Full name of the customer."},
    "portfolioValue": {"type": "number", "description": "Total value of the customer's portfolio."},
    "accounts": {
      "type": "array",
      "description": "List of customer accounts.",
      "items": {
        "type": "object",
        "properties": {
          "accountNumber": {"type": "string", "description": "Unique identifier for the account."},
          "accountType": {"type": "string", "description": "Type of account. Extract only the specific account sub-type name (e.g., 'Individual - TOD', ...) — do NOT include the broader account category prefix ..."},
          "endValue": {"type": "number", "description": "End value of the account."}
        },
        "required": ["accountNumber", "accountType", "endValue"]
      }
    }
  }
}
```

**Output** (GLiNER2.5-base, CPU, 5.2 s; all 11 values right):

```json
{
  "customerName": {"text": "John W. Doe", "confidence": 1.0, "source": [{"block": "65:1:1", "cell": null}]},
  "portfolioValue": {"text": "$274,222.20", "confidence": 0.996, "source": [{"block": "65:1:11", "cell": [6, 1]}]},
  "accounts": [
    {
      "accountNumber": {"text": "111-111111", "confidence": 0.998, "source": [{"block": "65:2:3", "cell": [2, 2]}]},
      "accountType": {"text": "Individual - TOD", "confidence": 0.942, "source": [{"block": "65:2:3", "cell": [2, 1]}]},
      "endValue": {"text": "$103,351.18", "confidence": 0.986, "source": [{"block": "65:2:3", "cell": [2, 4]}]}
    },
    {
      "accountNumber": {"text": "222-222222", "confidence": 0.997, "source": [{"block": "65:2:3", "cell": [4, 2]}]},
      "accountType": {"text": "Traditional IRA", "confidence": 0.97, "source": [{"block": "65:2:3", "cell": [4, 1]}]},
      "endValue": {"text": "142,413.12", "confidence": 0.985, "source": [{"block": "65:2:3", "cell": [4, 4]}]}
    },
    {
      "accountNumber": {"text": "333-333333", "confidence": 0.996, "source": [{"block": "65:2:3", "cell": [6, 2]}]},
      "accountType": {"text": "Education Account", "confidence": 0.894, "source": [{"block": "65:2:3", "cell": [6, 1]}]},
      "endValue": {"text": "28,457.90", "confidence": 0.986, "source": [{"block": "65:2:3", "cell": [6, 4]}]}
    }
  ]
}
```

Each value has three parts:

| Key | Meaning |
| --- | --- |
| `text` | The value exactly as printed in the document: `"$274,222.20"`, not `274222.2`. Converting to the schema's types is a later step. |
| `confidence` | The model's score for this span, 0–1. A hint for review, not proof (see [Confidence](#confidence)). |
| `source` | Where it came from: the block id (`document:page:index`, as everywhere in Document Reader) and, in a table, the cell `[row, column]`. |

Things to notice in this output:
- "Individual - TOD" is cut out of the cell "John W. Doe - Individual - TOD", as the description asks.
- The section rows (GENERAL INVESTMENTS, …) and the "Total Portfolio" row aren't accounts, and they were left out.

## How it works

```
PDF ──▶ worker: docling ──▶ blocks (library.db) ──▶ rows of text ──▶ GLiNER2.5 ──▶ filled schema
        worker/worker/parse/segment.py parse()       backend/app/features/search/retrieval/  worker/worker/
                                            layout.py               extractor.py
```

| Step | Where | What it does |
| --- | --- | --- |
| **Parse** | `worker/worker/parse/segment.py` `parse()`, the app's one parser | docling turns the PDF into blocks. Tables keep docling's cells, and their text is docling's Markdown. Pages with a broken text layer are read with OCR: docling's own check (`replace_broken_text_layer`) catches whole broken pages; `garbled_pages()` catches pages with a few broken characters left (U+FFFD), and converts them again with forced OCR. |
| **Rows of text** | `backend/app/features/extract/layout.py`, next to the search chunker | Short blocks on one visual line are joined left to right, so "Order total:" and "$14.71", two blocks, are read together. A table becomes one row per table row, each cell prefixed by its column header (above). |
| **Extract** | `worker/worker/extract/extractor.py` | **Single fields:** one GLiNER label per field ("customerName" → "customer name", plus the field's description), over the whole text; the most confident span wins. **Arrays of objects:** one row = one item; each table and the one-line rows outside tables are read row by row; in a table each field keeps to its column; rows missing a required field are dropped; the source giving the most items wins. **Citations:** character offsets map back to blocks and cells. |

Choices made along the way, and why:

| Choice | Why |
| --- | --- |
| Entity spans, not GLiNER2's record mode (`extract_json`) | Record mode anchors each record on its first field and drops the whole record when that field isn't found. For arrays it bound no names to prices (anchored) or merged three items into one (unanchored). |
| Two spaces between cells, not `"; "` | With `"; "` the model took the previous row's value (receipt subtotal, tax and total all one row off). |
| docling's broken-page OCR, plus `garbled_pages()` | docling judges whole pages, so a page with a few broken characters keeps its text layer, and here those characters were the portfolio value (`$2��,222�20`). OCR-ing only those pages took the brokerage statement from 68.9 s (whole-document OCR) to 38.6 s, with no garbled characters left. |

## Results

Latest run: `runs/2026-12-02-0236/` (CPU). Intel Core i7-10700, 8 torch threads, fp32, threshold 0.5; each time is the
median of 5 runs after a warm-up, for the whole document. The GPU column is from the first run (`runs/2026-12-02/`,
GTX 1660, workers stopped).

### Accuracy: correct values per sample

Correct out of expected; partial matches in brackets; made-up array items after +. "Not in parsed text": values the
parse (OCR) already lost, which no extractor could get right.

| sample | values | not in parsed text | small | **base** | multi |
| --- | --- | --- | --- | --- | --- |
| brokerage-statement | 11 | 0 | 7 (0) | **11** (0) | 8 (3) |
| walmart-receipt | 13 | 4 | 4 (2) +2 | **7** (0) +1 | 4 (0) +1 |
| w2-form | 13 | 0 | 0 (3) | **9** (2) | 2 (4) |
| utility-bill | 11 | 0 | 4 (2) +2 | 4 (0) +8 | **6** (0) +2 |
| **all** | 48 | 4 | 15 | **31** | 20 |

**base is the one to use:** 31 of 48 values (31 of the 44 the parse kept). It gets the brokerage statement fully
right, matching Reducto's LLM-based result on the same schema. CPU and GPU give exactly the same values.

### Speed: seconds per document

| sample | words | small CPU | base CPU | multi CPU | base GPU (first run) |
| --- | --- | --- | --- | --- | --- |
| brokerage-statement | 582 | 1.85 | 5.24 | 6.84 | 1.27 |
| walmart-receipt | 70 | 0.23 | 0.58 | 0.66 | 0.17 |
| w2-form | 582 | 0.86 | 2.09 | 2.95 | — (new sample) |
| utility-bill | 730 | 1.20 | 3.14 | 4.14 | 0.73 |
| *model load* | | 4.4 | 3.4 | 7.0 | 3.0 |

- **base on the CPU: 0.6–5.2 s per document.** That's fine for a background job.
- **The GPU is 3–6× faster,** but base needs 1.13 GB of GPU memory (small 0.49, multi 1.60). Document Reader's
  workers leave only about 1 GB free.
- **Time grows with words and arrays,** not pages: 4 of the brokerage statement's 5.2 s go to reading its tables row by row.

### Confidence

Median confidence of the values each model got right and wrong:

| model | correct | partial | wrong or extra |
| --- | --- | --- | --- |
| small | 0.98 (15) | 0.70 (7) | 0.79 (18) |
| base | 0.99 (31) | 0.91 (2) | 0.91 (19) |
| multi | 0.99 (20) | 0.98 (7) | 0.91 (16) |

Wrong values score lower, but the ranges overlap: base got "UNIVERSITY OF PITTSBURGH" right at 0.83, and a wrong
account number (a phone number) at 0.998. Confidence can flag values to check, not decide them.

### What goes wrong, by sample (base)

| Sample | Score | Why |
| --- | --- | --- |
| brokerage-statement | 11/11 | Clean table, labels beside values. Needed the OCR for garbled pages and the table cells. |
| w2-form | 9/13 + 2 partial | The new, clean image. Boxes 1–6, SSN, EIN, employer and state are right. The employee's name and address are one block, so the last name came out as "PITTSBURGH" and the first name without its initial. Box 6 took a stray "p" from the next line. Box 17's value sits *below* its label and wasn't found. The first W-2, a poor scan since deleted, got 3/13. |
| walmart-receipt | 7/13 | 4 of the 6 misses are OCR errors: "$16,66" and "$14,99" (comma for the decimal point), "GV WHITE E BREAD", "EWALMART". The address shares one block with the store name and city. |
| utility-bill | 4/11 + 8 extra | Labels are stacked in one column and docling put their three values in one block beside them, so the pairing is lost. Reading every one-line row as a possible item turned 8 phone numbers and dates into "charges". |

### Findings

1. **When the parse keeps a label next to its value, base is accurate:** 11/11 on the brokerage statement, and boxes
   1–6 of the W-2. The misses are layout: labels above values, labels stacked apart from values, and OCR damage.
2. **Parsing matters more than the model.** A clean W-2 image went from 3/13 to 9/13. OCR for garbled pages made the
   brokerage numbers readable at all. multi, the bigger model, did no better than base.
3. **Tables are the reliable source of arrays:** all 3 accounts, no extras. Arrays from free lines are noisy (8
   extras on the bill).
4. **base on the CPU is fast enough for a background job.**

## Running it

There's no environment of its own: everything runs in the worker's (torch, transformers, docling, gliner2). The
extractor itself is the worker's (`worker/worker/extract/extractor.py`), the one the app runs; these scripts put `worker/` and
`backend/` on the import path. The experiment adds `loguru` for the run only.

```bash
cd worker
CUDA_VISIBLE_DEVICES= uv run python ../extractor/parse.py                            # samples -> blocks.json, with the worker's parser
CUDA_VISIBLE_DEVICES= uv run python ../extractor/example.py                          # the example above
uv run --with loguru python ../extractor/experiment.py                              # the experiment (or: gpy --with loguru ...)
```

The models (~0.3–1.2 GB each) download on first use into `~/.cache/huggingface`. For GPU numbers, free the GPU first,
and start the workers again afterwards:

```bash
systemctl --user stop document-reader-gpu document-reader-rerank
systemctl --user start document-reader-gpu document-reader-rerank
```

## Files

| File | What it is |
| --- | --- |
| `parse.py` | Snapshots each sample's blocks with the worker's `parse()`, so the experiment's input is fixed. It parses nothing itself |
| `example.py` | The example above, as a script |
| `experiment.py` | The experiment, as a gpython notebook: every model × device × sample, timed and scored |
| `samples/` | `samples.json` (which documents), and per sample `schema.json`, `expected.json` (written before any run) and `blocks.json` |
| `runs/<date-time>/` | `summary.md` (every value, verdict and source), `results.json`, `experiment.log` |

The four samples are project 7's documents, read from `backend/data/pdfs/` (images are stored there as one-page PDFs):

| Sample | Document | Schema |
| --- | --- | --- |
| brokerage-statement (65) | 3-page PDF whose text layer has a broken font | name, portfolio value, accounts[] from a table |
| walmart-receipt (66) | photo of a receipt | store, address, phone, date, subtotal, tax, total, codes, items[] |
| w2-form (69) | W-2 image, the form three times side by side | SSN, EIN, employer, employee names, boxes 1–6, state, state tax |
| utility-bill (68) | 2-page PDF: statement + scanned back page | provider, account, customer, service address and period, dates, balances, charges[] |

## What we ran

All on 2026-12-02, from `worker/`. The outputs are as printed (transformers warnings left out).

**1. Parse** (`parse.py`, the worker's parser, CPU):

```
02:35:28 pdf 65 page 2: garbled text, converting again with OCR
02:35:37 pdf 65 page 3: garbled text, converting again with OCR
02:35:45 brokerage-statement: 59 blocks, 5 tables, 38.6s
02:35:51 walmart-receipt: 21 blocks, 1 tables, 6.0s
02:35:59 w2-form: 142 blocks, 0 tables, 7.4s
02:36:16 utility-bill: 97 blocks, 0 tables, 17.8s
```

Page 1 of the brokerage statement was already replaced by docling's own check; pages 2 and 3 still had broken
characters and were converted again. No sample has U+FFFD left.

**2. Experiment** (`experiment.py`, CPU), the lines for base (`runs/2026-12-02-0236/experiment.log` has all three):

```
02:37:07  fastino/gliner2.5-base-v1 on cpu: loaded in 3.36s
02:37:39    brokerage-statement   5.24s  {'correct': 11, 'partial': 0, 'wrong': 0, 'missing': 0, 'extra': 0}
02:37:43    walmart-receipt       0.58s  {'correct': 7, 'partial': 0, 'wrong': 3, 'missing': 3, 'extra': 1}
02:37:55    w2-form               2.09s  {'correct': 9, 'partial': 2, 'wrong': 1, 'missing': 1, 'extra': 0}
02:38:14    utility-bill          3.14s  {'correct': 4, 'partial': 0, 'wrong': 6, 'missing': 1, 'extra': 8}
```

**3. The example** (`example.py`):

```python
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

```
582 words, 5.54s, arrays from {'accounts': '65:2:3'}
{'text': 'John W. Doe', 'confidence': 1.0, 'source': [{'block': '65:1:1', 'cell': None}]}
{'accountNumber': ('111-111111', 0.998), 'accountType': ('Individual - TOD', 0.942), 'endValue': ('$103,351.18', 0.986)}
{'accountNumber': ('222-222222', 0.997), 'accountType': ('Traditional IRA', 0.97), 'endValue': ('142,413.12', 0.985)}
{'accountNumber': ('333-333333', 0.996), 'accountType': ('Education Account', 0.894), 'endValue': ('28,457.90', 0.986)}
```

**Runs so far:**
- `runs/2026-12-02/`: the first run, CPU and GPU. It used the first W-2 (a poor scan, since deleted) and
  whole-document OCR for the brokerage statement.
- `runs/2026-12-02-0236/`: the latest run, CPU only. It uses the new W-2 and the worker's parser.

## Not done yet

- **Labels above values** (forms) and **stacked label columns** (bills): the next accuracy gain, a parser job.
- **Long documents:** the extractor reads the whole text, so on a paper the reference list wins. Search first, then
  read only the top passages.
- **Other gaps:** items spanning several lines outside a table; nested objects (skipped with a warning).
- **Types:** values are raw text; numbers and dates aren't converted.
- **Instructions in descriptions** steer which span is picked, but can't be followed as instructions. NuExtract-tiny
  (NOTES.md backlog) could be tried behind the same rows and citations.
- **In the app:** extraction runs from the Extract panel since 2026-12-02 ([docs/extract-ui.md](../docs/extract-ui.md)).
  Still to do: the project table, and re-parsing old documents automatically (by hand: Re-parse in a document's ⋯ menu).

What we learned building it: [docs/extractor-handoff.md](../docs/extractor-handoff.md) §9.
