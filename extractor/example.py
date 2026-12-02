"""The service on one document: the brokerage statement, with GLiNER2.5-base on the CPU.
cd worker && CUDA_VISIBLE_DEVICES= uv run python ../extractor/example.py
"""

import json
import sys
from pathlib import Path

from gliner2 import AutoExtractor

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "backend"))  # rows of text come from the backend's parser side
sys.path.insert(0, str(HERE.parent / "worker"))  # the extractor is the worker's
from app.features.extract.layout import rows  # noqa: E402
from worker.extract.extractor import extract  # noqa: E402

sample = HERE / "samples" / "brokerage-statement"
blocks = json.loads((sample / "blocks.json").read_text())["blocks"]
schema = json.loads((sample / "schema.json").read_text())
model = AutoExtractor.from_pretrained("fastino/gliner2.5-base-v1", map_location="cpu")  # or "cuda"

result, stats = extract(model, rows(blocks), schema)
print(f"{stats['words']} words, {stats['total']:.2f}s, arrays from {stats['array_sources']}")
print(result["customerName"])
for account in result["accounts"]:
    print({field: (v["text"], v["confidence"]) for field, v in account.items()})
