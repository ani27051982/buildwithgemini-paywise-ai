"""Receipt pictures and videos: in a private bucket, in a folder for each person.

The agent only writes them. The page's server checks who is asking and then leads to a link
that ends after 15 minutes (see ``frontend/receipts.py``), so the address that the agent puts
into a chat opens nothing for anybody else.

Author: Animesh Kumar Dubey
"""

import datetime
import os
import uuid

from google.cloud import storage

ADDRESS = "/api/receipts/"


def bucket_name() -> str:
    """Empty while there is no bucket, as on your own computer without Docker."""
    return os.environ.get("RECEIPTS_BUCKET", "")


def new_name(prefix: str, ext: str) -> str:
    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    return f"{prefix}_{timestamp}_{uuid.uuid4().hex}.{ext}"


def save(project: str, person: str, name: str, data: bytes, mime_type: str) -> str:
    """Returns the address of the file on this site."""
    if not person or "/" in person:
        raise ValueError("a receipt belongs to one person")
    bucket = storage.Client(project=project).bucket(bucket_name())
    bucket.blob(f"users/{person}/{name}").upload_from_string(data, content_type=mime_type)
    return ADDRESS + name
