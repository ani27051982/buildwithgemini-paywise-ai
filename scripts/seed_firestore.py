import os
from google.cloud import firestore

PROJECT_ID = "qwiklabs-gcp-02-b75a471b60ce"

def seed_database():
    print(f"Connecting to Firestore for project: {PROJECT_ID}")
    db = firestore.Client(project=PROJECT_ID)
    
    sample_invoices = [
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

    collection_ref = db.collection("invoices")
    for inv in sample_invoices:
        doc_ref = collection_ref.document(inv["id"])
        doc_ref.set(inv)
        print(f"Seeded invoice: {inv['id']} - {inv['vendor']} (${inv['amount']})")

    print("Firestore seeding completed successfully!")

if __name__ == "__main__":
    seed_database()
