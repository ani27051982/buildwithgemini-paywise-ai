"""Where invoices are kept: a list for each person, in Firestore or in memory.

Author: Animesh Kumar Dubey
"""

import pytest

from app import invoices
from app.invoices import SAMPLES, FirestoreInvoices, InvoicesInMemory
from tests.unit.fakes import FakeFirestore


@pytest.fixture(params=["firestore", "memory"])
def store(request):
    return FirestoreInvoices(FakeFirestore(), samples=True) if request.param == "firestore" else InvoicesInMemory()


def test_everybody_starts_with_samples_of_their_own(store):
    assert store.find("ada") == store.find("bob") == SAMPLES

    store.change("ada", "inv_101", {"status": "paid"})
    store.put("ada", "inv_200", {"id": "inv_200", "status": "pending"})

    assert store.get("ada", "inv_101")["status"] == "paid"
    assert [i["id"] for i in store.find("ada", status="pending")] == ["inv_102", "inv_104", "inv_200"]
    assert store.get("ada", "none") is None
    assert store.find("bob") == SAMPLES and store.get("bob", "inv_200") is None


def test_what_a_caller_does_with_an_answer_changes_nothing(store):
    store.get("ada", "inv_101")["status"] = "paid"
    store.find("ada")[0]["status"] = "paid"
    assert store.get("ada", "inv_101")["status"] == "pending"


def test_samples_come_once_also_after_a_restart():
    db = FakeFirestore()
    FirestoreInvoices(db, samples=True).put("ada", "inv_101", {"id": "inv_101", "vendor": "Mine"})

    again = FirestoreInvoices(db, samples=True)

    assert again.get("ada", "inv_101")["vendor"] == "Mine"
    assert again.add_samples("ada") is False


def test_without_samples_a_list_starts_empty():
    db = FakeFirestore()
    assert FirestoreInvoices(db).find("ada") == []
    assert db.docs == {}


@pytest.mark.parametrize("person", ["", "ada/invoices/inv_101/x"])
def test_invoices_belong_to_one_person(person):
    with pytest.raises(ValueError, match="one person"):
        FirestoreInvoices(FakeFirestore()).find(person)


def test_a_server_without_sign_in_never_opens_the_database(monkeypatch):
    monkeypatch.setattr(invoices.firestore, "Client", lambda **_: pytest.fail("must stay closed"))

    store = invoices.invoices("p")

    assert isinstance(store, InvoicesInMemory)
    assert invoices.invoices("p") is store


@pytest.mark.parametrize("samples", ["true", ""])
def test_a_server_with_sign_in_uses_firestore(monkeypatch, signed_in, samples):
    projects = []
    db = FakeFirestore()
    monkeypatch.setattr(invoices.firestore, "Client", lambda project: projects.append(project) or db)
    monkeypatch.setenv("SAMPLE_INVOICES", samples)

    found = invoices.invoices("my-project").find("ada")

    assert found == (SAMPLES if samples else [])
    assert projects == ["my-project"]
