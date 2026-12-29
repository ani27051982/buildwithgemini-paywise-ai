"""Links to a person's own receipts that end after 15 minutes.

The bucket is private. Only the server of the page can make such a link, and it makes one only
for files in the folder of the person who asks.

Author: Animesh Kumar Dubey
"""

import datetime
import os
import re

import google.auth
import google.auth.transport.requests
from google.cloud import storage
from google.oauth2 import service_account

LIFE = datetime.timedelta(minutes=15)
# Exactly the names that the agent gives (app/receipts.py), so a name can't lead elsewhere.
NAME = re.compile(r"(receipt|payment_summary)_\d{8}_\d{6}_[0-9a-f]{32}\.(png|jpg|mp4)")


def _throwaway_key() -> service_account.Credentials:
    """For the stand-in of Cloud Storage in Docker, which doesn't check signatures."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return service_account.Credentials.from_service_account_info(
        {
            "client_email": "local@example.test",
            "token_uri": "http://localhost/unused",
            "private_key": key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            ).decode(),
        }
    )


class Receipts:
    def __init__(self, bucket: str) -> None:
        self._local_address = os.environ.get("RECEIPTS_LOCAL_URL", "")
        if self._local_address:
            self._credentials = _throwaway_key()
            client = storage.Client(project="local")  # reads STORAGE_EMULATOR_HOST
        else:
            self._credentials, project = google.auth.default(
                scopes=["https://www.googleapis.com/auth/cloud-platform"]
            )
            client = storage.Client(project=project, credentials=self._credentials)
        self._bucket = client.bucket(bucket)

    def _signer(self) -> dict:
        if self._local_address:
            return {"credentials": self._credentials, "api_access_endpoint": self._local_address}
        # Cloud Run holds no private key. Google signs for its service account.
        self._credentials.refresh(google.auth.transport.requests.Request())
        return {
            "service_account_email": self._credentials.service_account_email,
            "access_token": self._credentials.token,
        }

    def link(self, person: str, name: str) -> str | None:
        """None when this person has no such receipt."""
        if not NAME.fullmatch(name):
            return None
        blob = self._bucket.blob(f"users/{person}/{name}")
        if not blob.exists():
            return None
        return blob.generate_signed_url(version="v4", expiration=LIFE, method="GET", **self._signer())
