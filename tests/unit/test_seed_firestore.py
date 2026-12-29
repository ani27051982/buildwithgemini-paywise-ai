"""Unit tests for scripts/seed_firestore.py with Firestore faked."""

import runpy
from pathlib import Path

import pytest

from app.agent import PROJECT_ID
from app.invoices import SAMPLES
from tests.unit.fakes import FakeFirestore

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "seed_firestore.py"


@pytest.fixture
def run(monkeypatch):
    db = FakeFirestore()
    projects = []
    monkeypatch.setattr(
        "google.cloud.firestore.Client", lambda project: projects.append(project) or db
    )

    def with_arguments(*arguments):
        monkeypatch.setattr("sys.argv", [str(SCRIPT), *arguments])
        runpy.run_path(str(SCRIPT), run_name="__main__")

    with_arguments.db = db
    with_arguments.projects = projects
    return with_arguments


def test_seed_writes_the_sample_invoices_for_one_person(run, capsys):
    run("ada")

    invoices = [d for path, d in run.db.docs.items() if path.startswith("users/ada/invoices/")]
    assert invoices == SAMPLES
    assert run.projects == [PROJECT_ID]
    assert "ada now has 4 sample invoices" in capsys.readouterr().out


def test_a_second_run_leaves_what_the_person_changed(run, capsys):
    run("ada")
    run.db.docs["users/ada/invoices/inv_101"]["status"] = "paid"

    run("ada")

    assert run.db.docs["users/ada/invoices/inv_101"]["status"] == "paid"
    assert "Nothing was changed" in capsys.readouterr().out


def test_it_needs_a_person(run):
    with pytest.raises(SystemExit, match="Which person"):
        run()
    assert run.db.docs == {}
