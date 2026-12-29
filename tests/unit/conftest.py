import pytest

from app import invoices
from tests.unit.realm import Realm

SETTINGS = [
    "OIDC_ISSUER_URI",
    "OIDC_AUDIENCE",
    "OIDC_JWKS_URI",
    "GOOGLE_CLOUD_AGENT_ENGINE_ID",
    "K_SERVICE",
    "PAYWISE_OFFLINE",
    "SAMPLE_INVOICES",
    "RECEIPTS_BUCKET",
    "RECEIPTS_LOCAL_URL",
    "AGENT_URL",
]


@pytest.fixture(autouse=True)
def own_settings(monkeypatch):
    """No setting of the person who runs the tests reaches them, and no store is left over."""
    for name in SETTINGS:
        monkeypatch.delenv(name, raising=False)
    invoices.invoices.cache_clear()
    yield
    invoices.invoices.cache_clear()


@pytest.fixture
def realm():
    realm = Realm()
    yield realm
    realm.close()


@pytest.fixture
def signed_in(realm, monkeypatch):
    """The settings of a server with sign-in."""
    for name, value in realm.env.items():
        monkeypatch.setenv(name, value)
    return realm
