"""Download every model the workers use: `python -m worker.download`. Once, before the systemd services first start, and
after a model changes: their sandbox has no network and can't write to the model cache."""

from docling.datamodel.base_models import InputFormat

from worker.extract import extractor
from worker.parse import segment
from worker.search import embedder, reranker


def main() -> None:
    segment.converter().initialize_pipeline(InputFormat.PDF)
    for module in (embedder, reranker, extractor):
        module.model()
    print("All models are downloaded.")


if __name__ == "__main__":
    main()
