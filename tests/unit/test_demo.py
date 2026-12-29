"""scripts/demo.py with the gateway and Keycloak faked.

Author: Animesh Kumar Dubey
"""

import runpy
import time
from pathlib import Path

import httpx

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "demo.py"


def test_it_signs_in_waits_when_told_and_goes_on_with_one_conversation(monkeypatch, capsys):
    seen = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, request.headers.get("Authorization"), request.content))
        if request.url.path.endswith("/token"):
            return httpx.Response(200, json={"access_token": "t"})
        if request.url.path == "/api/me":
            return httpx.Response(200, json={"name": "robot"})
        if len(seen) == 3:  # the first message
            return httpx.Response(429, headers={"Retry-After": "7"})
        text = {"Text": {"text": {"literalString": "in a card"}}}
        parts = [
            {"kind": "text", "text": "plain"},
            {"kind": "a2ui", "data": {"beginRendering": {"root": "a"}}},
            {
                "kind": "a2ui",
                "data": {"surfaceUpdate": {"components": [{"component": text}, {"component": {"Card": {}}}]}},
            },
        ]
        return httpx.Response(200, json={"parts": parts, "conversation": "chat-1"})

    waited = []
    monkeypatch.setattr(time, "sleep", waited.append)
    transport = httpx.MockTransport(answer)
    real = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: real(transport=transport, **kw))
    monkeypatch.setattr(httpx, "post", lambda *a, **kw: real(transport=transport).post(*a, **kw))

    runpy.run_path(str(SCRIPT), run_name="__main__")

    chats = [(token, body) for path, token, body in seen if path == "/api/chat"]
    assert waited == [7]
    assert chats[0] == chats[1]
    chats = chats[1:]
    assert len(chats) == 5 and {token for token, _ in chats} == {"Bearer t"}
    assert b"chat-1" not in chats[0][1] and all(b"chat-1" in body for _, body in chats[1:])
    out = capsys.readouterr().out
    assert "Signed in as robot" in out and "  plain\n  in a card\n" in out
