"""Unit tests for the chat proxy in frontend/main.py (A2A client faked)."""

import importlib
import runpy
import sys
from typing import ClassVar

import httpx
import pytest
from a2a.types import (
    Artifact,
    DataPart,
    FilePart,
    FileWithUri,
    Message,
    Part,
    Role,
    Task,
    TaskArtifactUpdateEvent,
    TaskState,
    TaskStatus,
    TextPart,
)
from fastapi.testclient import TestClient

RESOURCE = "projects/p1/locations/europe-west4/reasoningEngines/77"
CARD = {
    "name": "paywise",
    "description": "PayWise AI",
    "url": "https://placeholder",
    "version": "1.0",
    "capabilities": {},
    "default_input_modes": ["text"],
    "default_output_modes": ["text"],
    "skills": [],
}


class FakeCreds:
    def __init__(self):
        self.token = None
        self.refreshes = 0

    def refresh(self, request):
        self.refreshes += 1
        self.token = f"token-{self.refreshes}"


@pytest.fixture
def proxy(monkeypatch):
    creds = FakeCreds()
    scopes = []

    def fake_default(scopes=None):
        scopes_seen.append(scopes)
        return creds, "proj"

    scopes_seen = scopes
    monkeypatch.setattr("google.auth.default", fake_default)
    monkeypatch.setenv("AGENT_ENGINE_RESOURCE_NAME", RESOURCE)
    monkeypatch.setenv("AGENT_DIRECTORY", "paywise")
    monkeypatch.delitem(sys.modules, "frontend.main", raising=False)
    module = importlib.import_module("frontend.main")
    module.test_creds = creds
    module.test_scopes = scopes
    return module


def text(value):
    return Part(root=TextPart(text=value))


def a2ui(data, mime="application/json+a2ui"):
    return Part(root=DataPart(data=data, metadata={"mimeType": mime}))


def make_task(context_id="ctx-1", artifacts=None, status=None):
    return Task(
        id="task-1",
        context_id=context_id,
        status=status or TaskStatus(state=TaskState.completed),
        artifacts=artifacts,
    )


def artifact_event(parts):
    return TaskArtifactUpdateEvent(
        task_id="task-1",
        context_id="ctx-1",
        artifact=Artifact(artifact_id="a1", parts=parts),
    )


class FakeA2AClient:
    def __init__(self, events):
        self.events = events
        self.sent = []

    async def send_message(self, msg):
        self.sent.append(msg)
        for event in self.events:
            yield event


class FakeFactory:
    events: ClassVar[list] = []
    configs: ClassVar[list] = []
    clients: ClassVar[list] = []

    def __init__(self, config):
        FakeFactory.configs.append(config)

    def create(self, card):
        client = FakeA2AClient(FakeFactory.events)
        client.card = card
        FakeFactory.clients.append(client)
        return client


@pytest.fixture
def chat(proxy, monkeypatch):
    """Returns a function that posts to /chat with the given A2A events."""
    FakeFactory.configs, FakeFactory.clients = [], []
    card_requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        card_requests.append(request)
        return httpx.Response(200, json=CARD)

    real_client = httpx.AsyncClient

    def client_with_mock_transport(**kwargs):
        return real_client(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(proxy.httpx, "AsyncClient", client_with_mock_transport)
    monkeypatch.setattr(proxy, "ClientFactory", FakeFactory)
    client = TestClient(proxy.app)

    def post(events, body):
        FakeFactory.events = events
        return client.post("/chat", json=body)

    post.card_requests = card_requests
    return post


def test_module_configuration(proxy):
    assert proxy.LOCATION == "europe-west4"
    assert proxy.A2A_BASE == (
        "https://europe-west4-aiplatform.googleapis.com/reasoningEngines/v1/"
        f"{RESOURCE}/api/a2a/paywise"
    )
    assert proxy.A2A_CARD_URL == proxy.A2A_BASE + "/.well-known/agent-card.json"
    assert proxy.test_scopes == [["https://www.googleapis.com/auth/cloud-platform"]]


def test_auth_headers_refresh_the_token(proxy):
    first = proxy._auth_headers()
    second = proxy._auth_headers()

    assert first == {
        "Authorization": "Bearer token-1",
        "Content-Type": "application/json",
    }
    assert second["Authorization"] == "Bearer token-2"


def test_extract_parts_keeps_text_a2ui_and_file_links(proxy):
    parts = [
        text("Hello"),
        TextPart(text=""),  # an unwrapped, empty text part is skipped
        a2ui({"beginRendering": {"root": "card"}}),
        a2ui({"other": 1}, mime="application/json"),
        Part(root=DataPart(data={"x": 1})),
        Part(root=FilePart(file=FileWithUri(uri="https://storage/r.png"))),
        Part(root=FilePart(file=FileWithUri(uri=""))),
    ]

    assert proxy._extract_parts(parts) == [
        {"kind": "text", "text": "Hello"},
        {"kind": "a2ui", "data": {"beginRendering": {"root": "card"}}},
        {"kind": "text", "text": "https://storage/r.png"},
    ]


def test_chat_streams_artifact_updates_and_remembers_context(proxy, chat):
    events = [
        "ignored non-tuple event",
        (make_task("ctx-42"), None),
        (make_task("ctx-42"), artifact_event([text("Your bills:")])),
        (None, artifact_event([a2ui({"surfaceUpdate": {"components": []}})])),
    ]

    response = chat(events, {"message": "show bills", "user_id": "alice"})

    assert response.status_code == 200
    assert response.json() == {
        "parts": [
            {"kind": "text", "text": "Your bills:"},
            {"kind": "a2ui", "data": {"surfaceUpdate": {"components": []}}},
        ]
    }
    (a2a_client,) = FakeFactory.clients
    (msg,) = a2a_client.sent
    assert msg.parts[0].root.text == "show bills"
    assert msg.context_id is None
    assert a2a_client.card.url == proxy.A2A_BASE
    assert proxy._contexts["alice"] == "ctx-42"
    (config,) = FakeFactory.configs
    assert [t.value for t in config.supported_transports] == ["JSONRPC", "HTTP+JSON"]
    (card_request,) = chat.card_requests
    assert str(card_request.url) == proxy.A2A_CARD_URL
    assert card_request.headers["Authorization"] == "Bearer token-1"

    # The next turn reuses the context and the cached agent card.
    chat([], {"message": "and now?", "user_id": "alice"})
    assert FakeFactory.clients[1].sent[0].context_id == "ctx-42"
    assert len(chat.card_requests) == 1


def test_chat_falls_back_to_final_task_artifacts(proxy, chat):
    final = make_task(
        context_id="",
        artifacts=[Artifact(artifact_id="a", parts=[text("Paid inv_101.")])],
    )

    response = chat([(final, None)], {"message": "pay inv_101"})

    assert response.json() == {"parts": [{"kind": "text", "text": "Paid inv_101."}]}
    assert "web-user" not in proxy._contexts


def test_messages_without_an_id_never_share_a_conversation(proxy, chat):
    first_visitor = [(make_task("ctx-first"), artifact_event([text("My salary...")]))]

    chat(first_visitor, {"message": "remember my salary"})
    chat([], {"message": "what did I tell you?"})

    assert FakeFactory.clients[1].sent[0].context_id is None
    assert proxy._contexts == {}


def test_oldest_conversations_are_dropped_at_the_limit(proxy, chat, monkeypatch):
    monkeypatch.setattr(proxy, "_MAX_CONTEXTS", 2)

    for user in ("a", "b", "a", "c"):
        chat([(make_task(f"ctx-{user}"), None)], {"message": "hi", "user_id": user})

    assert list(proxy._contexts) == ["a", "c"]


def test_a_failed_turn_shows_the_reason(proxy, chat):
    reason = Message(
        message_id="m", role=Role.agent, parts=[text("429 quota exceeded")]
    )

    def failed(message):
        return make_task(status=TaskStatus(state=TaskState.failed, message=message))

    with_reason = chat([(failed(reason), None)], {"message": "hi"}).json()
    without = chat([(failed(None), None)], {"message": "hi"}).json()

    assert [p["text"] for p in with_reason["parts"]] == [
        "The agent could not finish this:",
        "429 quota exceeded",
    ]
    assert without["parts"][1]["text"] == "no reason was given."


def test_chat_without_a_reply(proxy, chat):
    response = chat([(make_task(artifacts=None), None)], {})

    assert response.json() == {
        "parts": [{"kind": "text", "text": "(The agent didn't return a reply.)"}]
    }
    assert FakeFactory.clients[0].sent[0].parts[0].root.text == ""


def test_errors_are_returned_as_chat_text(proxy, monkeypatch):
    def broken_headers():
        raise RuntimeError("credentials expired")

    monkeypatch.setattr(proxy, "_auth_headers", broken_headers)
    client = TestClient(proxy.app, raise_server_exceptions=False)

    response = client.post("/chat", json={"message": "hi"})

    assert response.status_code == 200
    assert response.json() == {
        "parts": [{"kind": "text", "text": "Error: RuntimeError: credentials expired"}]
    }


def test_card_fetch_failure_is_reported(proxy, monkeypatch):
    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        proxy.httpx,
        "AsyncClient",
        lambda **kw: real_client(
            transport=httpx.MockTransport(lambda r: httpx.Response(403)), **kw
        ),
    )
    client = TestClient(proxy.app, raise_server_exceptions=False)

    body = client.post("/chat", json={"message": "hi"}).json()

    assert body["parts"][0]["text"].startswith("Error: HTTPStatusError:")
    assert proxy._card is None


def test_static_chat_page_is_served(proxy):
    response = TestClient(proxy.app).get("/")

    assert response.status_code == 200
    assert "<html" in response.text.lower()
    assert '<script src="app.js"></script>' in response.text
    script = TestClient(proxy.app).get("/app.js")
    assert script.status_code == 200
    assert "renderReply" in script.text


def test_running_as_script_starts_uvicorn(proxy, monkeypatch):
    calls = []
    monkeypatch.setattr("uvicorn.run", lambda app, **kw: calls.append((app, kw)))
    monkeypatch.setenv("PORT", "9090")

    namespace = runpy.run_module("frontend.main", run_name="__main__")

    assert calls == [(namespace["app"], {"host": "0.0.0.0", "port": 9090})]
