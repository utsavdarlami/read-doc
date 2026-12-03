"""Schemas to start from, one JSON file each ({name, json}): the Extract panel offers them, and guests' sample documents come
with the one that fits (accounts/guests.py). They started as the
extractor's test schemas (extractor/samples), and keep only fields that come out right on the samples. None for papers: the
model reads every page, and names and titles from the references win (docs/extractor-handoff.md)."""

import json
from pathlib import Path

ORDER = ("receipt", "utility-bill", "w2", "brokerage-statement")  # as offered
EXAMPLES = {key: json.loads(Path(__file__).with_name(f"{key}.json").read_text("utf-8")) for key in ORDER}
