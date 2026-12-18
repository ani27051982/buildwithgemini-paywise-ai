"""Small in-memory stand-ins for Google Cloud clients used by the unit tests."""

from __future__ import annotations

import json
from typing import Any, ClassVar


class FakeSnapshot:
    def __init__(self, data: dict | None):
        self._data = data
        self.exists = data is not None

    def to_dict(self) -> dict | None:
        return None if self._data is None else dict(self._data)


class FakeDocument:
    def __init__(self, store: dict, doc_id: str):
        self._store = store
        self.id = doc_id

    def get(self) -> FakeSnapshot:
        return FakeSnapshot(self._store.get(self.id))

    def set(self, data: dict) -> None:
        self._store[self.id] = dict(data)

    def update(self, changes: dict) -> None:
        self._store[self.id].update(changes)


class FakeQuery:
    def __init__(self, store: dict, filters: tuple = ()):
        self._store = store
        self.filters = filters

    def where(self, field: str, op: str, value: Any) -> FakeQuery:
        assert op == "=="
        return FakeQuery(self._store, (*self.filters, (field, value)))

    def stream(self):
        for data in self._store.values():
            if all(data.get(f) == v for f, v in self.filters):
                yield FakeSnapshot(data)


class FakeCollection(FakeQuery):
    def document(self, doc_id: str) -> FakeDocument:
        return FakeDocument(self._store, doc_id)


class FakeFirestore:
    """Mimics the subset of google.cloud.firestore.Client the tools use."""

    def __init__(self, invoices: list[dict] | None = None):
        self.collections: dict[str, dict] = {"invoices": {}}
        for inv in invoices or []:
            self.collections["invoices"][inv["id"]] = dict(inv)
        self.collection_names: list[str] = []

    def collection(self, name: str) -> FakeCollection:
        self.collection_names.append(name)
        return FakeCollection(self.collections.setdefault(name, {}))


class FakeHTTPResponse:
    """Context-manager response returned by a patched urllib.request.urlopen."""

    def __init__(self, payload: Any):
        self._body = json.dumps(payload).encode()

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> FakeHTTPResponse:
        return self

    def __exit__(self, *exc) -> None:
        return None


class FakeBlob:
    def __init__(self, bucket: FakeBucket, name: str):
        self.bucket = bucket
        self.name = name

    def upload_from_string(self, data: bytes, content_type: str) -> None:
        self.bucket.uploads.append((self.name, data, content_type))


class FakeBucket:
    def __init__(self, name: str):
        self.name = name
        self.uploads: list[tuple[str, bytes, str]] = []

    def blob(self, name: str) -> FakeBlob:
        return FakeBlob(self, name)


class FakeStorageClient:
    instances: ClassVar[list[FakeStorageClient]] = []

    def __init__(self, project: str):
        self.project = project
        self.buckets: dict[str, FakeBucket] = {}
        FakeStorageClient.instances.append(self)

    def bucket(self, name: str) -> FakeBucket:
        return self.buckets.setdefault(name, FakeBucket(name))


class FakeToolContext:
    def __init__(self):
        self.artifacts: list[tuple[str, Any]] = []

    async def save_artifact(self, filename: str, part: Any) -> int:
        self.artifacts.append((filename, part))
        return 0
