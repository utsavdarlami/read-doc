# parse: a PDF's pages into blocks

Runs [docling](https://github.com/docling-project/docling) on pages of a stored PDF and turns what it finds into
**blocks**: one per heading, paragraph, table, figure, list item and so on, each with its text, its kind and its box
on the page. Blocks are what the reader draws, what notes are anchored to, and what search and extraction read.

- **Job:** `worker.parse.segment.segment_chunk(pdf_id, start, end)`, on queue `gpu` (the GPU worker), 10 pages per job.
- **Reads** `backend/data/pdfs/<pdf_id>.pdf` (`DATA_DIR`). It never reads the database or calls the API.
- **Sends** a `blocks` entry to the Redis stream `pr:results` (or `error`, with docling's message); the backend saves it
  and queues the next 10 pages.
- A page whose text layer is garbled (a font with no character mapping) is read again with OCR, on the CPU.

## Example

**In:** `segment_chunk("k3x9p2qa7m", 1, 1)`, where `k3x9p2qa7m.pdf` is this one-page receipt
([`samples/corner-bakery-receipt.pdf`](../../samples/corner-bakery-receipt.pdf)):

```
Corner Bakery
Thank you for shopping with us. Receipt for order 1042, 2 December 2026.
┌────────────────┬─────┬───────┐
│ Item           │ Qty │ Price │
│ Sourdough loaf │ 1   │ $6.50 │
│ Croissant      │ 2   │ $5.00 │
└────────────────┴─────┴───────┘
Total: $11.50
```

**Out:** four blocks (real output, boxes rounded, table cells shortened):

```json
[
  {"id": "k3x9p2qa7m:1:0", "page": 1, "label": "section_header", "text": "Corner Bakery",
   "box": [0.095, 0.049, 0.373, 0.081]},
  {"id": "k3x9p2qa7m:1:1", "page": 1, "label": "text",
   "text": "Thank you for shopping with us. Receipt for order 1042, 2 December 2026.",
   "box": [0.095, 0.098, 0.798, 0.118]},
  {"id": "k3x9p2qa7m:1:2", "page": 1, "label": "table",
   "text": "| Item           |   Qty | Price   |\n|----------------|-------|---------|\n| Sourdough loaf |     1 | $6.50   |\n| Croissant      |     2 | $5.00   |",
   "box": [0.094, 0.133, 0.379, 0.266],
   "cells": [
     {"row": 0, "col": 0, "col_end": 1, "text": "Item", "header": true, "box": [0.153, 0.143, 0.199, 0.154]},
     {"row": 0, "col": 1, "col_end": 2, "text": "Qty", "header": true, "box": [0.266, 0.143, 0.301, 0.157]},
     "... 9 cells in all"
   ]},
  {"id": "k3x9p2qa7m:1:3", "page": 1, "label": "text", "text": "Total: $11.50",
   "box": [0.095, 0.266, 0.216, 0.287]}
]
```

- `id` is `document:page:index`, in reading order. It never changes, so notes and citations can point at it.
- `box` is `[left, top, right, bottom]` as fractions of the page, from its top-left corner.
- `label` is docling's: `title`, `section_header`, `text`, `list_item`, `table`, `picture`, `caption`,
  `page_header`, `footnote` and so on.
- A table's `text` is docling's Markdown of it, and `cells` hold each non-empty cell with its own box.
- A block docling built from several text cells (lines, or words read by OCR) also has `lines: [{text, box}]`, so a
  value inside it can be pointed at exactly.

The stream entry the backend receives:
`{"v": "1", "type": "blocks", "pdf_id": "k3x9p2qa7m", "start": "1", "end": "1", "blocks": "<the JSON above>"}`.

## Try it

```bash
cd worker
CUDA_VISIBLE_DEVICES= uv run python -c '
import json; from pathlib import Path; from worker.parse.segment import parse
print(json.dumps(parse(Path("samples/corner-bakery-receipt.pdf"), "k3x9p2qa7m", 1, 1), indent=1))'
```

`CUDA_VISIBLE_DEVICES=` runs it on the CPU (a few seconds for one page), leaving the GPU to the running worker.

`segment.py` holds all of it: `converter` (docling, loaded once), `parse`, `to_blocks` and the job.
