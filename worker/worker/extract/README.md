# extract: fill in a schema from a document

[GLiNER2.5](https://huggingface.co/fastino/gliner2.5-base-v1) reads a document's rows of text and picks out the values
a JSON Schema asks for: a store's name, a total, each line of a table. Nothing is generated: every value is a piece of
the document's own text, with the block (and table cell, or line) it came from, so the app can show where it is.

- **Job:** `worker.extract.extractor.extract_job(extraction_id, run, pdf_id, rows, schema)`, on queue `gpu` (the GPU
  worker; jobs there run one at a time, so docling, the embedder and GLiNER never peak together).
- **The backend** turns the blocks into rows (`backend/app/features/extract/layout.py`) and checks the schema
  (`rules.py`). The worker never reads the database.
- **Sends** an `extraction` entry to `pr:results` (or `extraction_error`), tagged with the run, so a result from an
  older run is dropped.

## Example

**In:** the receipt from [`../parse/`](../parse/README.md) as rows. Short blocks on one line are joined; a table
becomes one row per table row, each cell led by its column's header:

```
Corner Bakery
Thank you for shopping with us. Receipt for order 1042, 2 December 2026.
Item: Sourdough loaf  Qty: 1  Price: $6.50
Item: Croissant  Qty: 2  Price: $5.00
Total: $11.50
```

Each row also says where each piece of its text came from: `[start, end, block, [row, col] or null, line or null]`.

```json
{"text": "Item: Croissant  Qty: 2  Price: $5.00",
 "spans": [[6, 15, "k3x9p2qa7m:1:2", [2, 0], null],
           [22, 23, "k3x9p2qa7m:1:2", [2, 1], null],
           [32, 37, "k3x9p2qa7m:1:2", [2, 2], null]],
 "table": "k3x9p2qa7m:1:2", "one_line": false}
```

And the schema:

```json
{"type": "object", "properties": {
  "store": {"type": "string", "description": "the shop's name"},
  "total": {"type": "string", "description": "the amount paid"},
  "items": {"type": "array", "items": {"type": "object", "required": ["name"], "properties": {
    "name": {"type": "string"}, "quantity": {"type": "string"}, "price": {"type": "string"}}}}}}
```

**Out** (real output, 0.37 s on the CPU):

```json
{
  "store": {"text": "Corner Bakery", "confidence": 0.999, "source": [{"block": "k3x9p2qa7m:1:0", "cell": null}]},
  "total": {"text": "$11.50", "confidence": 0.994, "source": [{"block": "k3x9p2qa7m:1:3", "cell": null}]},
  "items": [
    {"name": {"text": "Sourdough loaf", "confidence": 0.995, "source": [{"block": "k3x9p2qa7m:1:2", "cell": [1, 0]}]},
     "quantity": {"text": "1", "confidence": 0.997, "source": [{"block": "k3x9p2qa7m:1:2", "cell": [1, 1]}]},
     "price": {"text": "$6.50", "confidence": 0.993, "source": [{"block": "k3x9p2qa7m:1:2", "cell": [1, 2]}]}},
    {"name": {"text": "Croissant", "confidence": 0.994, "source": [{"block": "k3x9p2qa7m:1:2", "cell": [2, 0]}]},
     "quantity": {"text": "2", "confidence": 0.996, "source": [{"block": "k3x9p2qa7m:1:2", "cell": [2, 1]}]},
     "price": {"text": "$5.00", "confidence": 0.993, "source": [{"block": "k3x9p2qa7m:1:2", "cell": [2, 2]}]}}
  ]
}
```

Values are the text as printed (`"$11.50"`, not `11.5`).

- **A single field** gets one label ("customerName" becomes "customer name", plus its description) over the whole text.
  The most confident span wins.
- **A list of objects** is read row by row: each table, and the one-line rows outside tables (a receipt's items), with
  the item's fields as labels. The source giving the most items wins; rows missing a required field are dropped.
- **Not handled yet:** nested objects, and long documents (on a paper, the reference list wins).

How the model was chosen, and its scores on real samples: [`extractor/README.md`](../../../extractor/README.md). How the
app shows the values: [`docs/extract-ui.md`](../../../docs/extract-ui.md).

## Try it

```bash
cd worker
CUDA_VISIBLE_DEVICES= uv run python -c '
from worker.extract.extractor import Row, extract, model
rows = [Row("Corner Bakery", [(0, 13, "b:1:0", None, None)]), Row("Total: $11.50", [(0, 13, "b:1:3", None, None)])]
schema = {"type": "object", "properties": {"store": {"type": "string"}, "total": {"type": "string"}}}
print(extract(model(), rows, schema)[0])'
```
