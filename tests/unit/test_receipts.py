"""Links to receipts: only to a person's own files, and only for 15 minutes.

Author: Animesh Kumar Dubey
"""

from urllib.parse import parse_qs, urlparse

import pytest
from google.auth.credentials import AnonymousCredentials
from google.cloud import storage
from google.oauth2 import service_account

from frontend import receipts
from frontend.receipts import Receipts

NAME = "receipt_20261229_101112_" + "a" * 32 + ".png"


@pytest.fixture
def files(monkeypatch):
    """Cloud Storage with one file of Ada's. The signing is the library's own."""
    there = {f"users/ada/{NAME}"}
    monkeypatch.setattr(storage.Blob, "exists", lambda blob: blob.name in there)
    return there


def signed(link):
    url = urlparse(link)
    return url, {name: values[0] for name, values in parse_qs(url.query).items()}


def test_in_docker_a_throwaway_key_signs(files, monkeypatch):
    monkeypatch.setenv("STORAGE_EMULATOR_HOST", "http://storage:4443")
    monkeypatch.setenv("RECEIPTS_LOCAL_URL", "http://localhost:4443")

    url, query = signed(Receipts("all").link("ada", NAME))

    assert (url.scheme, url.netloc) == ("http", "localhost:4443")
    assert url.path == f"/all/users/ada/{NAME}"
    assert query["X-Goog-Expires"] == "900"
    assert query["X-Goog-Credential"].startswith("local@example.test/")


def test_in_the_cloud_google_signs_for_the_service_account(files, monkeypatch):
    class CloudRun(AnonymousCredentials):
        service_account_email = "page@p.iam.gserviceaccount.com"
        token = None

        def refresh(self, request):
            self.token = "fresh"

    signatures = []
    monkeypatch.setattr("google.auth.default", lambda scopes: (CloudRun(), "p"))
    monkeypatch.setattr(
        "google.cloud.storage._signing._sign_message",
        lambda text, token, email, *rest: signatures.append((token, email)) or "c2ln",
    )

    url, query = signed(Receipts("all").link("ada", NAME))

    assert url.netloc == "storage.googleapis.com"
    assert query["X-Goog-Expires"] == "900"
    assert signatures == [("fresh", "page@p.iam.gserviceaccount.com")]


@pytest.mark.parametrize(
    ("person", "name"),
    [
        ("bob", NAME),
        ("ada", NAME.replace("a" * 32, "b" * 32)),
        ("bob", f"../ada/{NAME}"),
        ("ada", "receipt.png"),
        ("ada", ""),
    ],
)
def test_nobody_gets_a_link_to_a_file_that_is_not_theirs(files, monkeypatch, person, name):
    monkeypatch.setenv("STORAGE_EMULATOR_HOST", "http://storage:4443")
    monkeypatch.setenv("RECEIPTS_LOCAL_URL", "http://localhost:4443")
    assert Receipts("all").link(person, name) is None


def test_the_throwaway_key_is_a_new_one_each_time():
    first, second = receipts._throwaway_key(), receipts._throwaway_key()
    assert isinstance(first, service_account.Credentials)
    assert first.sign_bytes(b"x") != second.sign_bytes(b"x")
