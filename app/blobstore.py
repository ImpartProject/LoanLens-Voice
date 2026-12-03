"""Temporary blob storage for uploaded documents (local disk by default, Cloud Storage when GCS_BUCKET is set).
Objects are deleted when the session is deleted or the TTL expires; for GCS also set a bucket lifecycle rule (see deploy/cloudrun.sh)."""
from __future__ import annotations

import os
from pathlib import Path


class LocalBlobs:
    def __init__(self, root: str):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def put(self, key: str, data: bytes) -> None:
        p = (self.root / key).resolve()
        if self.root.resolve() not in p.parents:      # path-traversal guard
            raise ValueError("bad blob key")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        os.chmod(p, 0o600)

    def delete(self, key: str) -> None:
        try:
            (self.root / key).unlink()
        except FileNotFoundError:
            pass


class GcsBlobs:
    def __init__(self, bucket: str):
        from google.cloud import storage
        self.bucket = storage.Client().bucket(bucket)

    def put(self, key: str, data: bytes) -> None:
        self.bucket.blob(key).upload_from_string(data, content_type="application/octet-stream")

    def delete(self, key: str) -> None:
        try:
            self.bucket.blob(key).delete()
        except Exception:  # noqa: BLE001
            pass


def make_blobs(settings):
    return GcsBlobs(settings.gcs_bucket) if settings.gcs_bucket else LocalBlobs(settings.blob_dir)
