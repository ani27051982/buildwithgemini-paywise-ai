"""Unit tests for scripts/seed_firestore.py with Firestore faked."""

import runpy
from pathlib import Path

import pytest

from tests.unit.fakes import FakeFirestore

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "seed_firestore.py"


@pytest.fixture
def fake_db(monkeypatch):
    db = FakeFirestore()
    projects = []

    def client(project):
        projects.append(project)
        return db

    monkeypatch.setattr("google.cloud.firestore.Client", client)
    db.projects = projects
    return db


def test_seed_writes_the_sample_invoices(fake_db, capsys):
    namespace = runpy.run_path(str(SCRIPT))
    namespace["seed_database"]()

    invoices = fake_db.collections["invoices"]
    assert list(invoices) == ["inv_101", "inv_102", "inv_103", "inv_104"]
    assert invoices["inv_103"]["status"] == "paid"
    assert invoices["inv_101"] == {
        "id": "inv_101",
        "vendor": "Acme Corp",
        "description": "Enterprise SaaS License",
        "amount": 250.0,
        "due_date": "2026-10-01",
        "status": "pending",
        "category": "Software",
        "recurring": True,
    }
    assert sum(inv["recurring"] for inv in invoices.values()) == 3
    assert fake_db.projects == [namespace["PROJECT_ID"]]

    out = capsys.readouterr().out.splitlines()
    assert out[0] == f"Connecting to Firestore for project: {namespace['PROJECT_ID']}"
    assert out[1] == "Seeded invoice: inv_101 - Acme Corp ($250.0)"
    assert out[-1] == "Firestore seeding completed successfully!"


def test_running_the_script_seeds_the_database(fake_db, capsys):
    runpy.run_path(str(SCRIPT), run_name="__main__")

    assert len(fake_db.collections["invoices"]) == 4
    assert "seeding completed" in capsys.readouterr().out
