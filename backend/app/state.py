"""What the routes share at run time: the library on disk, and the pipeline to the workers (set at startup)."""

import os
from pathlib import Path

from app import pipeline
from app.core.db import Library

library = Library(Path(os.environ.get("DATA_DIR", Path(__file__).resolve().parents[1] / "data")))
pipe: pipeline.Pipeline  # set by main.lifespan
