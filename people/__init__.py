"""Who is asking? The settings of the sign-in, the token check and the table of permissions.

The chat page's server and the agent both use this package, and both check the token: the
gateway sends it to the page's server, which passes it on to the agent with the message.

With ``OIDC_ISSUER_URI`` set, only members of the Keycloak realm get an answer. Without it,
sign-in is off: everybody is ``LOCAL``, only this computer gets an answer, invoices are
samples in memory, and nothing starts in the cloud.

Author: Animesh Kumar Dubey
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import os
import threading
import time
import urllib.request
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import jwt

logger = logging.getLogger(__name__)

MEMBER = "member"
ALGORITHMS = ["RS256", "PS256", "ES256"]
OWN_COMPUTER = frozenset({"localhost", "127.0.0.1", "::1"})
KEYS_KEPT_S = 600.0
# Keycloak is not asked more often than this, neither while it is away nor for tokens with
# invented key names.
KEYCLOAK_REST_S = 10.0
KEYCLOAK_TIMEOUT_S = 3.0


class SignInFirst(Exception):
    """There is no token, or it is not good (any more)."""


class NotAMember(Exception):
    """A good token of an account without the role."""


class KeycloakAway(Exception):
    """Keycloak could not be asked and no key is known yet."""


# ---- settings ---------------------------------------------------------------------------
def in_the_cloud() -> bool:
    """Agent Runtime and Cloud Run each set one of these."""
    return bool(os.environ.get("GOOGLE_CLOUD_AGENT_ENGINE_ID") or os.environ.get("K_SERVICE"))


def _host(name: str, value: str) -> str:
    url = urlparse(value)
    if url.scheme not in ("http", "https") or not url.hostname:
        raise ValueError(f"{name} must be an http or https address, got {value!r}")
    return url.hostname


@dataclass(frozen=True)
class SignIn:
    """The Keycloak realm whose tokens are accepted."""

    issuer: str  # the realm, as tokens name it
    audience: str  # the name of this project; tokens for any other are refused
    jwks_uri: str  # where the public keys are read

    @classmethod
    def from_env(cls) -> SignIn | None:
        """None when sign-in is off, which is for your own computer only."""
        issuer = os.environ.get("OIDC_ISSUER_URI", "")
        audience = os.environ.get("OIDC_AUDIENCE", "")
        if not issuer and not audience:
            if in_the_cloud():
                raise ValueError(
                    "In the cloud, PayWise starts only with sign-in: set OIDC_ISSUER_URI and OIDC_AUDIENCE"
                )
            return None
        if not issuer or not audience:
            raise ValueError("Sign-in needs both OIDC_ISSUER_URI and OIDC_AUDIENCE")
        if _host("OIDC_ISSUER_URI", issuer) not in OWN_COMPUTER and not issuer.startswith("https://"):
            raise ValueError("OIDC_ISSUER_URI must start with https, except on your own computer")
        jwks_uri = os.environ.get("OIDC_JWKS_URI") or f"{issuer}/protocol/openid-connect/certs"
        _host("OIDC_JWKS_URI", jwks_uri)
        return cls(issuer, audience, jwks_uri)


# ---- people -----------------------------------------------------------------------------
@dataclass(frozen=True)
class Person:
    """The person behind a message, or a test system with a space of its own."""

    id: str  # Keycloak's own id of the account: it stays the same when a name changes
    name: str
    roles: frozenset[str]


LOCAL = Person("local", "Local user", frozenset({MEMBER}))


def person_from(claims: dict[str, Any]) -> Person:
    """The person in a token that has already been checked."""
    person_id = claims["sub"]
    # The id becomes part of a database path and of a file name.
    if not isinstance(person_id, str) or not person_id.replace("-", "").isalnum():
        raise jwt.InvalidTokenError("the token does not say who it is for")
    roles = claims.get("roles")
    known = {MEMBER} & set(roles) if isinstance(roles, list) else set()
    name = claims.get("name") or claims.get("preferred_username") or "Unnamed"
    return Person(person_id, str(name), frozenset(known))


# ---- the token --------------------------------------------------------------------------
def fetch_keys(url: str) -> dict[str, jwt.PyJWK]:
    with urllib.request.urlopen(url, timeout=KEYCLOAK_TIMEOUT_S) as response:
        keys = jwt.PyJWKSet.from_dict(json.load(response))
    return {key.key_id: key for key in keys.keys if key.key_id}


class SigningKeys:
    """Keycloak's public keys. They are read again every ten minutes, and when a token names a
    new one. While Keycloak is away the last keys go on working."""

    def __init__(
        self,
        url: str,
        fetch: Callable[[str], dict[str, jwt.PyJWK]] = fetch_keys,
        now: Callable[[], float] = time.monotonic,
    ) -> None:
        self.url = url
        self._fetch = fetch
        self._now = now
        self._lock = threading.Lock()
        self._keys: dict[str, jwt.PyJWK] = {}
        self._read_at = float("-inf")
        self._asked_at = float("-inf")

    def known(self, key_id: str) -> jwt.PyJWK | None:
        """The key, if it needs no question to Keycloak."""
        return self._keys.get(key_id) if self._now() - self._read_at < KEYS_KEPT_S else None

    def get(self, key_id: str) -> jwt.PyJWK | None:
        with self._lock:  # one question at a time; the others then find its answer
            key = self.known(key_id)
            if key is None and self._now() - self._asked_at >= KEYCLOAK_REST_S:
                self._asked_at = self._now()
                try:
                    self._keys = self._fetch(self.url)
                    self._read_at = self._now()
                except (OSError, ValueError, AttributeError, jwt.PyJWTError) as exc:
                    logger.warning("Could not read Keycloak's keys: %r", exc)
            if not self._keys:
                raise KeycloakAway
            return key or self._keys.get(key_id)


Authenticate = Callable[[str], Awaitable[Person]]


def token_check(settings: SignIn, keys: SigningKeys | None = None) -> Authenticate:
    """Checks the signature, who issued the token, that it is for PayWise, and that it has not
    ended."""
    source = keys or SigningKeys(settings.jwks_uri)

    async def check(token: str) -> Person:
        try:
            key_id = jwt.get_unverified_header(token).get("kid") or ""
            key = source.known(key_id) or await asyncio.to_thread(source.get, key_id)
            if key is None:
                raise jwt.InvalidTokenError("no key for this token")
            return person_from(
                jwt.decode(
                    token,
                    key,
                    algorithms=ALGORITHMS,
                    audience=settings.audience,
                    issuer=settings.issuer,
                    leeway=5,
                    options={"require": ["exp", "sub", "aud", "iss"]},
                )
            )
        except jwt.PyJWTError as exc:
            raise SignInFirst(str(exc)) from None

    return check


async def member(authenticate: Authenticate | None, token: str) -> Person:
    """The member who holds this token. Everybody is LOCAL while sign-in is off."""
    if authenticate is None:
        return LOCAL
    person = await authenticate(token)
    if MEMBER not in person.roles:
        raise NotAMember
    return person


# ---- who may use which route ------------------------------------------------------------
@dataclass(frozen=True)
class Rule:
    open: bool
    roles: frozenset[str]  # empty when any signed-in person may use the route


def rules_from(table: dict[str, Any], server: str) -> dict[str, Rule]:
    rules: dict[str, Rule] = {}
    for line in table[server]:
        allow = line["allow"]
        if allow in ("anyone", "signed-in"):
            rules[line["route"]] = Rule(allow == "anyone", frozenset())
        elif isinstance(allow, list) and allow and set(allow) <= set(table["roles"]):
            rules[line["route"]] = Rule(False, frozenset(allow))
        else:
            raise ValueError(f"permissions.json does not say who may use {line['route']}")
    return rules


def load_rules(server: str) -> dict[str, Rule]:
    table = Path(__file__).with_name("permissions.json").read_text(encoding="utf-8")
    return rules_from(json.loads(table), server)


def from_this_computer(host: str | None) -> bool:
    try:
        return ipaddress.ip_address(host or "").is_loopback
    except ValueError:
        return True  # no network in between: a test client or a local socket
