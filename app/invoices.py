"""Where invoices are kept: each person's own list, at ``users/{person}/invoices``.

The person always comes from the signed token (see ``app_utils/a2a.py``), never from the
chat. Every method needs one, so there is no way to ask for invoices of "everybody".

With sign-in, invoices are in Cloud Firestore. Without it they are samples in memory, so that
a server which cannot tell people apart never opens a real database.

Author: Animesh Kumar Dubey
"""

from __future__ import annotations

import functools
import os
import threading
from typing import Any, Protocol

from google.api_core.exceptions import AlreadyExists
from google.cloud import firestore

from people import SignIn

Invoice = dict[str, Any]

SAMPLES: list[Invoice] = [
    {
        "id": "inv_101",
        "vendor": "Acme Corp",
        "description": "Enterprise SaaS License",
        "amount": 250.00,
        "due_date": "2026-10-01",
        "status": "pending",
        "category": "Software",
        "recurring": True,
    },
    {
        "id": "inv_102",
        "vendor": "CloudHost Inc",
        "description": "Monthly Cloud Hosting",
        "amount": 45.00,
        "due_date": "2026-09-28",
        "status": "pending",
        "category": "Infrastructure",
        "recurring": True,
    },
    {
        "id": "inv_103",
        "vendor": "Office Supplies Co",
        "description": "Printer Paper & Desk Supplies",
        "amount": 85.50,
        "due_date": "2026-09-15",
        "status": "paid",
        "category": "Supplies",
        "recurring": False,
    },
    {
        "id": "inv_104",
        "vendor": "Designify",
        "description": "Design Assets Subscription",
        "amount": 15.00,
        "due_date": "2026-10-05",
        "status": "pending",
        "category": "Subscription",
        "recurring": True,
    },
]


class Invoices(Protocol):
    def find(self, person: str, **equal: Any) -> list[Invoice]: ...
    def get(self, person: str, invoice_id: str) -> Invoice | None: ...
    def put(self, person: str, invoice_id: str, invoice: Invoice) -> None: ...
    def change(self, person: str, invoice_id: str, changes: Invoice) -> None: ...


class FirestoreInvoices:
    """``samples`` gives everybody the sample invoices the first time they come."""

    def __init__(self, db: firestore.Client, samples: bool = False) -> None:
        self._db = db
        self._samples = samples
        self._known: set[str] = set()

    def _of(self, person: str):
        if not person or "/" in person:
            raise ValueError("invoices belong to one person")
        if self._samples and person not in self._known:
            self.add_samples(person)
            self._known.add(person)
        return self._db.collection("users").document(person).collection("invoices")

    def add_samples(self, person: str) -> bool:
        """All of them or none, and only once. False when the person has them already."""
        user = self._db.collection("users").document(person)
        batch = self._db.batch()
        batch.create(user, {"samples": True})
        for invoice in SAMPLES:
            batch.set(user.collection("invoices").document(invoice["id"]), invoice)
        try:
            batch.commit()
        except AlreadyExists:
            return False
        return True

    def find(self, person: str, **equal: Any) -> list[Invoice]:
        query: Any = self._of(person)
        for field, value in equal.items():
            query = query.where(filter=firestore.FieldFilter(field, "==", value))
        return [doc.to_dict() for doc in query.stream()]

    def get(self, person: str, invoice_id: str) -> Invoice | None:
        return self._of(person).document(invoice_id).get().to_dict()

    def put(self, person: str, invoice_id: str, invoice: Invoice) -> None:
        self._of(person).document(invoice_id).set(invoice)

    def change(self, person: str, invoice_id: str, changes: Invoice) -> None:
        self._of(person).document(invoice_id).update(changes)


class InvoicesInMemory:
    """Everybody starts with the samples, and everything is gone when the server stops."""

    def __init__(self) -> None:
        self._people: dict[str, dict[str, Invoice]] = {}
        self._lock = threading.Lock()

    def _of(self, person: str) -> dict[str, Invoice]:
        with self._lock:
            return self._people.setdefault(person, {invoice["id"]: dict(invoice) for invoice in SAMPLES})

    def find(self, person: str, **equal: Any) -> list[Invoice]:
        return [
            dict(invoice)
            for invoice in list(self._of(person).values())
            if all(invoice.get(field) == value for field, value in equal.items())
        ]

    def get(self, person: str, invoice_id: str) -> Invoice | None:
        found = self._of(person).get(invoice_id)
        return None if found is None else dict(found)

    def put(self, person: str, invoice_id: str, invoice: Invoice) -> None:
        self._of(person)[invoice_id] = dict(invoice)

    def change(self, person: str, invoice_id: str, changes: Invoice) -> None:
        self._of(person)[invoice_id].update(changes)


@functools.cache
def invoices(project: str) -> Invoices:
    """The store of this server."""
    if SignIn.from_env() is None:
        return InvoicesInMemory()
    samples = os.environ.get("SAMPLE_INVOICES", "").lower() == "true"
    return FirestoreInvoices(firestore.Client(project=project), samples)
