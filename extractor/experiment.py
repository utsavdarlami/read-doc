# %% [markdown]
# # GLiNER2.5 schema extraction: speed and accuracy on four sample documents
# For each model and device: load the model, then extract each sample's schema (one warm-up, then REPEATS timed
# runs) and score the result against the sample's expected values.
#
# Runs in the worker's environment (torch, transformers), with gliner2 and loguru added for the run only:
#   cd worker && uv run --with loguru python ../extractor/experiment.py
#   cd worker && gpy --with loguru ../extractor/experiment.py      (as a notebook)
# Needs samples/*/blocks.json (parse.py). For the GPU columns, free the GPU first: the Document Reader workers hold
# ~4.7 of its 6 GB (`systemctl --user stop document-reader-gpu document-reader-rerank`, start them again after).
#
# gpython rule: one cell defines each name, so throwaway names (loop variables) start with `_`.

# %%
import json
import platform
import re
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

import torch
from gliner2 import AutoExtractor
from huggingface_hub import snapshot_download
from loguru import logger

# The repo root: the first folder at or above here that has extractor/experiment.py.
ROOT = next(_p for _p in [Path.cwd(), *Path.cwd().parents] if (_p / "extractor" / "experiment.py").exists())
HERE = ROOT / "extractor"
sys.path.insert(0, str(ROOT / "worker"))  # the extractor is the worker's (worker/worker/extract/extractor.py)
sys.path.insert(0, str(ROOT / "backend"))
from app.features.extract.layout import rows  # noqa: E402  the parser's side: blocks -> rows of text
from worker.extract.extractor import extract  # noqa: E402

RUN = HERE / "runs" / datetime.now().strftime("%Y-%m-%d-%H%M")  # one folder per run
RUN.mkdir(parents=True, exist_ok=True)
logger.remove()
logger.add(sys.stderr, level="INFO")
logger.add(RUN / "experiment.log", level="DEBUG", mode="w")

# %%
MODELS = ["fastino/gliner2.5-small-v1", "fastino/gliner2.5-base-v1", "fastino/gliner2.5-multi-v1"]
DETAIL_MODEL = "fastino/gliner2.5-base-v1"  # the model whose every value is listed in the summary
DEVICES = ["cpu"] + (["cuda"] if torch.cuda.is_available() else [])
REPEATS = 5
THRESHOLD = 0.5  # GLiNER2's default: spans below this confidence are dropped
VERDICTS = ("correct", "partial", "wrong", "missing", "extra")


def cpu_name() -> str:
    """The CPU's model name (platform.processor() is empty on Linux)."""
    cpuinfo = Path("/proc/cpuinfo")
    lines = cpuinfo.read_text().splitlines() if cpuinfo.exists() else []
    return next((ln.split(":", 1)[1].strip() for ln in lines if ln.startswith("model name")), platform.machine())


machine = {
    "cpu": cpu_name(),
    "torch_threads": torch.get_num_threads(),
    "gpu": torch.cuda.get_device_name(0) if torch.cuda.is_available() else None,
    "torch": torch.__version__,
}
logger.info("machine: {}", machine)

# Download every model before timing anything, so a model's first load doesn't count its download.
for _model_name in MODELS:
    snapshot_download(_model_name)


# %%
def load_sample(entry: dict) -> dict:
    """A sample: its blocks, the rows of text the parser makes of them, its schema and its expected values."""
    folder = HERE / "samples" / entry["name"]
    read = lambda name: json.loads((folder / name).read_text())  # noqa: E731
    blocks = read("blocks.json")["blocks"]
    return {
        **entry,
        "blocks": blocks,
        "rows": rows(blocks),
        "schema": read("schema.json"),
        "expected": read("expected.json"),
    }


samples = [load_sample(_e) for _e in json.loads((HERE / "samples" / "samples.json").read_text())]
logger.info("{} samples: {}", len(samples), [s["name"] for s in samples])

# %% [markdown]
# ## Scoring
# A value is **correct** if it equals the expected value after normalising case and spaces, or, when both read as
# numbers ("$274,222.20" and "274222.2"), as the same number. **partial**: one contains the other. Otherwise
# **wrong**, or **missing** (nothing found). Array items are matched to expected items by their first field; predicted
# items left over count as **extra**.
#
# **in_text** says whether the expected value appears in the parsed text at all. When it doesn't, the parse (OCR)
# lost it and no extractor could get it right: a parse error, not a GLiNER error.


# %%
def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.casefold()).strip(" .,:;")


def as_number(s: str) -> float | None:
    try:
        return float(re.sub(r"[$,\s]", "", s))
    except ValueError:
        return None


def verdict(pred: dict | None, expected: str) -> str:
    if not pred:
        return "missing"
    p, e = pred["text"], expected
    if norm(p) == norm(e) or (as_number(p) is not None and as_number(p) == as_number(e)):
        return "correct"
    if norm(e) in norm(p) or norm(p) in norm(e):
        return "partial"
    return "wrong"


def document_text(blocks: list[dict]) -> str:
    return norm(" ".join([b["text"] for b in blocks] + [c["text"] for b in blocks for c in b.get("cells", [])]))


def score_value(name: str, pred: dict | None, expected: str, text: str) -> dict:
    return {
        "field": name,
        "expected": expected,
        "predicted": pred["text"] if pred else None,
        "confidence": pred["confidence"] if pred else None,
        "source": pred["source"] if pred else [],
        "verdict": verdict(pred, expected),
        "in_text": norm(expected) in text,
    }


def score_items(key: str, preds: list[dict], expected: list[dict], text: str) -> list[dict]:
    """Expected items matched to predicted ones by their first field; predicted items left over are extra."""
    rows, left = [], list(preds)
    for i, item in enumerate(expected):
        anchor = next(iter(item))
        match = next((p for p in left if verdict(p.get(anchor), item[anchor]) == "correct"), {})
        if match:
            left.remove(match)
        rows += [score_value(f"{key}[{i}].{f}", match.get(f), v, text) for f, v in item.items()]
    for p in left:
        rows.append(
            {
                "field": f"{key}[+]",
                "expected": None,
                "predicted": "; ".join(v["text"] for v in p.values()),
                "confidence": min(v["confidence"] for v in p.values()),
                "source": [],
                "verdict": "extra",
                "in_text": None,
            }
        )
    return rows


def score(result: dict, expected: dict, blocks: list[dict]) -> list[dict]:
    """One row per expected value (and one per extra item)."""
    text = document_text(blocks)
    rows = []
    for key, exp in expected.items():
        if isinstance(exp, list):
            rows += score_items(key, result.get(key) or [], exp, text)
        else:
            rows.append(score_value(key, result.get(key), exp, text))
    return rows


# %% [markdown]
# ## Run
# Times are wall clock for `extract()` on one document: single fields and arrays together. The rows are made once,
# beforehand: that's the parser's work, and takes about a millisecond. The first call per document is a warm-up (CUDA
# kernels, tokenizer caches) and isn't counted.


# %%
def time_sample(model, sample: dict) -> dict:
    """Warm up, then REPEATS timed runs of one sample; the result of the last run is scored."""
    extract(model, sample["rows"], sample["schema"], THRESHOLD)
    runs = [extract(model, sample["rows"], sample["schema"], THRESHOLD) for _ in range(REPEATS)]
    result, stats = runs[-1]
    times = [s["total"] for _, s in runs]
    scores = score(result, sample["expected"], sample["blocks"])
    return {
        "sample": sample["name"],
        "words": stats["words"],
        "median_s": round(statistics.median(times), 3),
        "min_s": round(min(times), 3),
        "fields_s": round(statistics.median(s["fields"] for _, s in runs), 3),
        "arrays_s": round(statistics.median(s["arrays"] for _, s in runs), 3),
        "array_sources": stats["array_sources"],
        "scores": scores,
        "counts": {v: sum(r["verdict"] == v for r in scores) for v in VERDICTS},
        "result": result,
    }


def run_model(model_name: str, device: str) -> list[dict]:
    """Every sample on one model and device, with the model's load time and (on the GPU) peak memory."""
    if device == "cuda":
        torch.cuda.empty_cache()
        torch.cuda.reset_peak_memory_stats()
    t = time.perf_counter()
    model = AutoExtractor.from_pretrained(model_name, map_location=device)
    load_s = round(time.perf_counter() - t, 2)
    logger.info("{} on {}: loaded in {}s", model_name, device, load_s)
    records = []
    for sample in samples:
        rec = {"model": model_name, "device": device, "load_s": load_s, **time_sample(model, sample)}
        logger.info("  {:20} {:5.2f}s  {}", rec["sample"], rec["median_s"], rec["counts"])
        records.append(rec)
    if device == "cuda":
        peak = round(torch.cuda.max_memory_allocated() / 2**30, 2)
        logger.info("  peak GPU memory {} GB", peak)
        records = [{**r, "peak_gpu_gb": peak} for r in records]
    return records


# %%
records = [_r for _m in MODELS for _d in DEVICES for _r in run_model(_m, _d)]
(RUN / "results.json").write_text(
    json.dumps(
        {"machine": machine, "repeats": REPEATS, "threshold": THRESHOLD, "records": records},
        indent=1,
        ensure_ascii=False,
    )
)

# %% [markdown]
# ## Summary
# Written to runs/<date>/summary.md: speed per model and device, accuracy per model and sample, how confidence
# relates to being right, and every value for the detail model.


# %%
def short(model_name: str) -> str:
    return model_name.split("/")[-1].removeprefix("gliner2.5-").removesuffix("-v1")


def record(model_name: str, device: str, sample: str) -> dict:
    return next(r for r in records if (r["model"], r["device"], r["sample"]) == (model_name, device, sample))


def table(header: list[str], rows: list[list]) -> list[str]:
    return ["| " + " | ".join(header) + " |", "|" + " --- |" * len(header)] + [
        "| " + " | ".join(str(c) for c in row) + " |" for row in rows
    ]


def speed_table() -> list[str]:
    runs = [(m, d) for m in MODELS for d in DEVICES]
    rows = [
        [s["name"], record(MODELS[0], "cpu", s["name"])["words"]]
        + [f"{record(m, d, s['name'])['median_s']:.2f}" for m, d in runs]
        for s in samples
    ]
    first = samples[0]["name"]
    rows.append(["*model load*", ""] + [f"{record(m, d, first)['load_s']:.1f}" for m, d in runs])
    if "cuda" in DEVICES:
        rows.append(["*peak GPU memory (GB)*", ""] + [record(m, d, first).get("peak_gpu_gb", "") for m, d in runs])
    return table(["sample", "words"] + [f"{short(m)} {d}" for m, d in runs], rows)


def accuracy_table() -> list[str]:
    def cell(c: dict) -> str:
        return f"{c['correct']} ({c['partial']})" + (f" +{c['extra']}" if c["extra"] else "")

    rows = []
    for s in samples:
        scores = record(MODELS[0], "cpu", s["name"])["scores"]
        expected = sum(r["verdict"] != "extra" for r in scores)
        lost = sum(r["in_text"] is False for r in scores)
        rows.append([s["name"], expected, lost] + [cell(record(m, "cpu", s["name"])["counts"]) for m in MODELS])
    return table(["sample", "values", "not in parsed text"] + [short(m) for m in MODELS], rows)


def confidence_table() -> list[str]:
    """Median confidence of the values each model got right and wrong: can a cutoff tell them apart?"""

    def median(model_name: str, verdicts: set[str]) -> str:
        conf = [
            r["confidence"]
            for s in samples
            for r in record(model_name, "cpu", s["name"])["scores"]
            if r["verdict"] in verdicts and r["confidence"] is not None
        ]
        return f"{statistics.median(conf):.2f} (n={len(conf)})" if conf else "–"

    rows = [[short(m), median(m, {"correct"}), median(m, {"partial"}), median(m, {"wrong", "extra"})] for m in MODELS]
    return table(["model", "correct", "partial", "wrong or extra"], rows)


def values_table(sample: str) -> list[str]:
    def source(r: dict) -> str:
        return ", ".join(s["block"] + (f" r{s['cell'][0]}c{s['cell'][1]}" if s["cell"] else "") for s in r["source"])

    def found(r: dict) -> str:
        return "" if r["in_text"] is None else ("yes" if r["in_text"] else "**no**")

    rows = [
        [
            r["field"],
            r["expected"] or "",
            (r["predicted"] or "").replace("\n", " ⏎ "),  # a span can cross a line; keep the table row whole
            r["confidence"] or "",
            r["verdict"],
            found(r),
            source(r),
        ]
        for r in record(DETAIL_MODEL, "cpu", sample)["scores"]
    ]
    return table(["field", "expected", "extracted", "confidence", "verdict", "in text", "source"], rows)


def same_on_both_devices() -> bool:
    return all(
        record(m, "cpu", s["name"])["counts"] == record(m, "cuda", s["name"])["counts"] for m in MODELS for s in samples
    )


def summary() -> str:
    lines = [
        f"Machine: {machine['cpu']} ({machine['torch_threads']} torch threads), GPU {machine['gpu']}, "
        f"torch {machine['torch']}. Threshold {THRESHOLD}. Median of {REPEATS} runs after a warm-up.",
        "",
        "### Speed (seconds per document)",
        "",
        *speed_table(),
        "",
        "### Accuracy (correct values; partial in brackets; extra items after +)",
        "",
        *accuracy_table(),
    ]
    if "cuda" in DEVICES:
        lines += ["", f"CPU and GPU give the same verdicts: {same_on_both_devices()}."]
    lines += ["", "### Confidence: median for values that were right and wrong", "", *confidence_table()]
    lines += ["", f"### Every value, {short(DETAIL_MODEL)}"]
    for s in samples:
        lines += ["", f"**{s['name']}** ({s['kind']})", "", *values_table(s["name"])]
    return "\n".join(lines) + "\n"


(RUN / "summary.md").write_text(summary())
logger.info("wrote {}", RUN / "summary.md")
print(summary())
