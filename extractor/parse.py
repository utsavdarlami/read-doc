"""Snapshot the samples' blocks with the worker's own parser (worker/worker/parse/segment.py `parse`), so the experiment's input
is exactly what Document Reader stores, and fixed: rerunning the experiment doesn't depend on docling's version.

The parser is the worker's; nothing here parses. Each sample's blocks go to samples/<name>/blocks.json. Runs in the
worker's environment, on the CPU so it leaves the GPU workers alone:
    cd worker && CUDA_VISIBLE_DEVICES= uv run python ../extractor/parse.py
"""

import json
import logging
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "worker"))  # the worker isn't an installed package; its services run from there
from worker.parse.segment import parse  # noqa: E402

LIBRARY = HERE.parent / "backend" / "data" / "pdfs"  # uploaded images are stored here as one-page PDFs

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S", force=True)
    for sample in json.loads((HERE / "samples" / "samples.json").read_text()):
        t = time.perf_counter()
        blocks = parse(LIBRARY / f"{sample['pdf']}.pdf", sample["pdf"])
        seconds = time.perf_counter() - t
        tables = sum("cells" in b for b in blocks)
        logging.info("%s: %s blocks, %s tables, %.1fs", sample["name"], len(blocks), tables, seconds)
        out = {"source": f"backend/data/pdfs/{sample['pdf']}.pdf", "parse_seconds": round(seconds, 1), "blocks": blocks}
        (HERE / "samples" / sample["name"] / "blocks.json").write_text(json.dumps(out, indent=1, ensure_ascii=False))
