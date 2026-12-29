"""Small in-memory stand-ins for Google Cloud clients used by the unit tests."""

from __future__ import annotations

import json
from typing import Any, ClassVar

from google.api_core.exceptions import AlreadyExists


class FakeSnapshot:
    def __init__(self, data: dict | None):
        self._data = data
        self.exists = data is not None

    def to_dict(self) -> dict | None:
        return None if self._data is None else dict(self._data)


class FakeDocument:
    def __init__(self, store: dict, path: str):
        self._store = store
        self.path = path

    def collection(self, name: str) -> FakeCollection:
        return FakeCollection(self._store, f"{self.path}/{name}")

    def get(self) -> FakeSnapshot:
        return FakeSnapshot(self._store.get(self.path))

    def set(self, data: dict) -> None:
        self._store[self.path] = dict(data)

    def update(self, changes: dict) -> None:
        self._store[self.path].update(changes)


class FakeCollection:
    def __init__(self, store: dict, path: str, filters: tuple = ()):
        self._store = store
        self.path = path
        self._filters = filters

    def document(self, doc_id: str) -> FakeDocument:
        return FakeDocument(self._store, f"{self.path}/{doc_id}")

    def where(self, *, filter: Any) -> FakeCollection:
        assert filter.op_string == "=="
        one = (filter.field_path, filter.value)
        return FakeCollection(self._store, self.path, (*self._filters, one))

    def stream(self):
        for path, data in list(self._store.items()):
            if path.rpartition("/")[0] == self.path and all(
                data.get(field) == value for field, value in self._filters
            ):
                yield FakeSnapshot(data)


class FakeBatch:
    """All of it or nothing, as in Firestore."""

    def __init__(self, store: dict):
        self._store = store
        self._new: list[tuple[str, dict]] = []
        self._must_be_new: list[str] = []

    def create(self, doc: FakeDocument, data: dict) -> None:
        self._must_be_new.append(doc.path)
        self.set(doc, data)

    def set(self, doc: FakeDocument, data: dict) -> None:
        self._new.append((doc.path, dict(data)))

    def commit(self) -> None:
        if any(path in self._store for path in self._must_be_new):
            raise AlreadyExists("Document already exists")
        self._store.update(self._new)


class FakeFirestore:
    """The part of google.cloud.firestore.Client that the invoices use. ``docs`` holds every
    document under its path."""

    def __init__(self, docs: dict[str, dict] | None = None):
        self.docs: dict[str, dict] = docs or {}

    def collection(self, name: str) -> FakeCollection:
        return FakeCollection(self.docs, name)

    def batch(self) -> FakeBatch:
        return FakeBatch(self.docs)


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
    def __init__(self, user_id: str = "ada"):
        self.user_id = user_id
        self.artifacts: list[tuple[str, Any]] = []

    async def save_artifact(self, filename: str, part: Any) -> int:
        self.artifacts.append((filename, part))
        return 0
