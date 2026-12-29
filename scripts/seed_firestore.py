"""Gives one person the sample invoices, unless they have them already.

    PAYWISE_PROJECT=my-project uv run python scripts/seed_firestore.py <person ID>

The person ID is Keycloak's own ID of the account, on the account's page under Users.

Author: Animesh Kumar Dubey
"""

import sys

from google.cloud import firestore

from app.agent import PROJECT_ID
from app.invoices import SAMPLES, FirestoreInvoices


def seed_database(person: str) -> None:
    print(f"Connecting to Firestore for project: {PROJECT_ID}")
    store = FirestoreInvoices(firestore.Client(project=PROJECT_ID))
    if store.add_samples(person):
        print(f"{person} now has {len(SAMPLES)} sample invoices.")
    else:
        print(f"{person} had sample invoices before. Nothing was changed.")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Which person? Give the ID of their account in Keycloak.")
    seed_database(sys.argv[1])
