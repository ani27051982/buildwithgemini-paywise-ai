"""A stand-in for the Keycloak realm: it signs tokens with the same claims and serves its
public keys, and it can be switched off.

Author: Animesh Kumar Dubey
"""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm

from people import SignIn

AUDIENCE = "paywise-api"


class Realm:
    def __init__(self) -> None:
        self.away = False
        self.asked = 0
        self.change_key("first")
        realm = self

        class Keys(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                realm.asked += 1
                body = json.dumps({"keys": [realm.public_key]}).encode()
                self.send_response(503 if realm.away else 200)
                self.end_headers()
                self.wfile.write(b"" if realm.away else body)

            def log_message(self, *args: Any) -> None:
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Keys)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.issuer = f"http://localhost:{self.server.server_port}/realms/test"
        jwks_uri = f"{self.issuer}/protocol/openid-connect/certs"
        self.sign_in = SignIn(self.issuer, AUDIENCE, jwks_uri)
        self.env = {
            "OIDC_ISSUER_URI": self.issuer,
            "OIDC_AUDIENCE": AUDIENCE,
        }

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def change_key(self, name: str) -> None:
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.key_id = name
        public = RSAAlgorithm.to_jwk(self.key.public_key(), as_dict=True)
        self.public_key = {**public, "kid": name, "alg": "RS256", "use": "sig"}

    def token(self, **claims: Any) -> str:
        """A valid token; a claim given as None is left out."""
        now = int(time.time())
        full = {"iss": self.issuer, "aud": AUDIENCE, "iat": now, "exp": now + 3600, "sub": "1", **claims}
        full = {name: value for name, value in full.items() if value is not None}
        return jwt.encode(full, self.key, algorithm="RS256", headers={"kid": self.key_id})

    def person(self, name: str, *roles: str, **claims: Any) -> str:
        return self.token(sub=name, name=f"{name} Test", roles=list(roles), **claims)


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}
