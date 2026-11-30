"""Measure the existing snapshot cache against an emulated private object store."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
from statistics import median
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]
os.environ.update(APP_ENV="test", PYTHON_DOTENV_DISABLED="1", SYNTHESIS_PROVIDER="mock", STORAGE_PROVIDER="local",
                  HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")

from app.retrieval.publisher import IndexPublisher
from app.retrieval.service import RetrievalService
from app.storage.s3 import S3StorageAdapter
from tests.test_durable_snapshot_publication import MockEmbedder, MockS3Client, setup_test_repository


class MeasuredObjectStore(MockS3Client):
    downloads = 0

    def download_file(self, Bucket, Key, Filename, **kwargs):
        self.downloads += 1
        return super().download_file(Bucket, Key, Filename, **kwargs)


def measure(root):
    collection = "synthetic_phase10_cache"
    processed = root / "processed"
    store = MeasuredObjectStore("durable-bucket")
    adapter = S3StorageAdapter(bucket_name="durable-bucket", s3_client=store)
    IndexPublisher(repository_factory=setup_test_repository(processed, collection), indexes_dir=root / "publish",
                   processed_dir=processed, embedder=MockEmbedder(), collection_id=collection,
                   storage_adapter=adapter).build_and_publish_snapshot()

    cold, warm, bytes_used = [], [], 0

    def sample(service):
        calls = store.get_object_calls
        downloads = store.downloads
        started = perf_counter()
        directory = service.get_active_snapshot_dir(collection)
        assert directory is not None
        return {"ms": (perf_counter() - started) * 1000, "pointer_reads": store.get_object_calls - calls,
                "artifact_downloads": store.downloads - downloads}, directory

    for index in range(8):
        service = RetrievalService(processed_dir=processed, indexes_dir=root / f"node-{index}",
                                   dense_embedder=MockEmbedder(), storage_adapter=adapter, repository_factory=None)
        event, path = sample(service)
        cold.append(event)
        bytes_used = max(bytes_used, sum(item.stat().st_size for item in path.iterdir() if item.is_file()))
        for _ in range(3):
            event, warmed = sample(service)
            assert warmed == path and event["pointer_reads"] == 1 and event["artifact_downloads"] == 0
            warm.append(event)

    return {"mock_object_store": True, "cold_samples": len(cold), "warm_samples": len(warm),
            "cold_ms_p50": median(row["ms"] for row in cold), "warm_ms_p50": median(row["ms"] for row in warm),
            "cold_artifact_downloads_p50": median(row["artifact_downloads"] for row in cold),
            "warm_artifact_downloads_p50": median(row["artifact_downloads"] for row in warm), "peak_artifact_bytes": bytes_used,
            "warm_verified_artifact_reuse": len(warm)}


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="citenza-cache-") as path:
        result = measure(Path(path))
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(result, output, indent=2)
    print(json.dumps(result))
