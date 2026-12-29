"""Unit tests for the chat proxy in frontend/main.py (A2A client faked)."""

import asyncio
import importlib
import runpy
import sys
import time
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

from people import load_rules
from tests.unit.realm import bearer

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
        self.valid = False
        self.refreshes = 0

    def refresh(self, request):
        self.refreshes += 1
        self.valid = True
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

    def post(events, body, **kwargs):
        FakeFactory.events = events
        return client.post("/api/chat", json=body, **kwargs)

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


def test_google_token_is_renewed_only_when_it_has_ended(proxy):
    async def ask():
        return (await proxy._google.headers())["Authorization"]

    assert [asyncio.run(ask()), asyncio.run(ask())] == ["Bearer token-1"] * 2
    proxy.test_creds.valid = False
    assert asyncio.run(ask()) == "Bearer token-2"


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


def test_chat_streams_artifact_updates_and_names_the_conversation(proxy, chat):
    events = [
        "ignored non-tuple event",
        (make_task("ctx-42"), None),
        (make_task("ctx-42"), artifact_event([text("Your bills:")])),
        (None, artifact_event([a2ui({"surfaceUpdate": {"components": []}})])),
    ]

    response = chat(events, {"message": "show bills"})

    assert response.status_code == 200
    assert response.json() == {
        "parts": [
            {"kind": "text", "text": "Your bills:"},
            {"kind": "a2ui", "data": {"surfaceUpdate": {"components": []}}},
        ],
        "conversation": "ctx-42",
    }
    (a2a_client,) = FakeFactory.clients
    (msg,) = a2a_client.sent
    assert msg.parts[0].root.text == "show bills"
    assert msg.context_id is None and msg.metadata is None
    assert a2a_client.card.url == proxy.A2A_BASE
    (config,) = FakeFactory.configs
    assert [t.value for t in config.supported_transports] == ["JSONRPC", "HTTP+JSON"]
    (card_request,) = chat.card_requests
    assert str(card_request.url) == proxy.A2A_CARD_URL
    assert card_request.headers["Authorization"] == "Bearer token-1"

    # The next turn names the conversation, and the agent card is kept.
    chat([], {"message": "and now?", "conversation": "ctx-42"})
    assert FakeFactory.clients[1].sent[0].context_id == "ctx-42"
    assert len(chat.card_requests) == 1


def test_chat_falls_back_to_final_task_artifacts(chat):
    final = make_task(
        context_id="",
        artifacts=[Artifact(artifact_id="a", parts=[text("Paid inv_101.")])],
    )

    response = chat([(final, None)], {"message": "pay inv_101"})

    assert response.json() == {
        "parts": [{"kind": "text", "text": "Paid inv_101."}],
        "conversation": None,
    }


def test_messages_without_a_conversation_start_a_new_one(chat):
    chat([(make_task("ctx-first"), None)], {"message": "remember my salary"})
    chat([], {"message": "what did I tell you?"})

    assert FakeFactory.clients[1].sent[0].context_id is None


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"message": ""},
        {"message": "x" * 4001},
        {"message": "hi", "conversation": "../else"},
    ],
)
def test_messages_that_are_empty_or_too_long_are_refused(chat, body):
    response = chat([], body)

    assert response.status_code == 422
    assert response.json() == {"detail": "A message can have 1 to 4,000 characters."}
    assert FakeFactory.clients == []
    assert chat([], {"message": "x" * 4000}).status_code == 200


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


def test_chat_without_a_reply(chat):
    response = chat([(make_task(artifacts=None), None)], {"message": "hi"})

    assert response.json()["parts"] == [
        {"kind": "text", "text": "(The agent didn't return a reply.)"}
    ]


def test_an_agent_that_is_away_is_an_error_without_internals(proxy, monkeypatch, caplog):
    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        proxy.httpx,
        "AsyncClient",
        lambda **kw: real_client(
            transport=httpx.MockTransport(lambda r: httpx.Response(403)), **kw
        ),
    )
    client = TestClient(proxy.app)

    answers = [client.post("/api/chat", json={"message": "hi"}) for _ in range(12)]

    assert answers[0].status_code == 502
    assert answers[0].json() == {"detail": proxy.AWAY}
    assert "403" in caplog.text  # the reason is in the log
    assert proxy._card is None
    # After ten failures nobody waits for the agent for a while.
    assert [a.status_code for a in answers[9:]] == [502, 503, 503]
    assert answers[-1].headers["Retry-After"] == "10"


# --- sign-in ---------------------------------------------------------------------------


@pytest.fixture
def signed_chat(signed_in, chat, proxy):
    """The same page behind the gateway: no /api, and a token with each request."""

    def request(method, path, token=None, **kwargs):
        headers = bearer(token) if token else {}
        FakeFactory.events = [(make_task(), artifact_event([text("ok")]))]
        return TestClient(proxy.app).request(method, path, headers=headers, **kwargs)

    return request


ROUTES = {
    "GET /healthz": {},
    "GET /me": {},
    "POST /chat": {"json": {"message": "hi"}},
    "GET /receipts/{name}": {},
}


@pytest.mark.parametrize("route", load_rules("page"))
def test_every_route_with_every_role(signed_in, signed_chat, route):
    rule = load_rules("page")[route]
    kwargs = ROUTES[route]
    method, path = route.split()
    late = signed_in.person("ada", "member", exp=int(time.time()) - 60)
    other = signed_in.person("ada", "member", aud="order-saga-api")
    let_in = {200, 404}  # 404: there is no such receipt

    for token in (None, "not-a-token", late, other):
        status = signed_chat(method, path, token, **kwargs).status_code
        assert status == (200 if rule.open else 401), (route, token)
    newcomer = signed_chat(method, path, signed_in.person("nora"), **kwargs).status_code
    assert newcomer == (403 if rule.roles else 200)
    member = signed_chat(method, path, signed_in.person("ada", "member"), **kwargs)
    assert member.status_code in let_in


def test_a_route_that_is_missing_in_the_table_stops_the_start(proxy, monkeypatch):
    proxy.require_every_route()
    monkeypatch.setattr(proxy, "RULES", {})
    with pytest.raises(RuntimeError, match=r"has no line in permissions\.json"):
        proxy.require_every_route()


def test_the_token_goes_to_the_agent_with_the_message(signed_in, signed_chat):
    from app.app_utils.signed import TOKEN

    ada = signed_in.person("ada", "member")
    assert signed_chat("POST", "/chat", ada, json={"message": "hi"}).status_code == 200

    (msg,) = FakeFactory.clients[0].sent
    assert msg.metadata == {TOKEN: ada}


def test_me(signed_in, signed_chat):
    assert signed_chat("GET", "/me", signed_in.person("ada", "member")).json() == {
        "id": "ada",
        "name": "ada Test",
        "roles": ["member"],
        "signIn": True,
    }


def test_while_keycloak_is_away_nobody_new_gets_in(signed_in, signed_chat):
    signed_in.away = True
    answer = signed_chat("GET", "/me", signed_in.person("ada", "member"))
    assert answer.status_code == 503
    assert answer.json()["detail"].startswith("Sign-in is not available")


def test_without_sign_in_only_this_computer_gets_an_answer(proxy):
    here = TestClient(proxy.app, client=("127.0.0.1", 5000)).get("/api/me")
    assert here.json()["signIn"] is False
    neighbor = TestClient(proxy.app, client=("192.168.1.20", 5000)).get("/api/me")
    assert neighbor.status_code == 403


def test_the_page_does_not_start_in_the_cloud_without_sign_in(monkeypatch):
    monkeypatch.setenv("K_SERVICE", "paywise-page")
    monkeypatch.delitem(sys.modules, "frontend.main", raising=False)
    with pytest.raises(ValueError, match="starts only with sign-in"):
        importlib.import_module("frontend.main")


def test_an_agent_on_this_computer_needs_no_google_account(monkeypatch):
    monkeypatch.setattr("google.auth.default", lambda *a, **k: pytest.fail("no Google here"))
    monkeypatch.setenv("AGENT_URL", "http://127.0.0.1:8000/a2a/app")
    monkeypatch.delitem(sys.modules, "frontend.main", raising=False)

    module = importlib.import_module("frontend.main")

    assert module.A2A_CARD_URL == "http://127.0.0.1:8000/a2a/app/.well-known/agent-card.json"
    assert module._google is None


# --- receipts --------------------------------------------------------------------------

RECEIPT = "receipt_20261229_101112_" + "0" * 32 + ".png"


def test_a_receipt_leads_to_a_link_for_its_owner_only(signed_in, signed_chat, monkeypatch):
    asked = []

    class FakeReceipts:
        def __init__(self, bucket):
            asked.append(bucket)

        def link(self, person, name):
            return f"https://storage.example/{name}?signed" if person == "ada" else None

    monkeypatch.setattr("frontend.main.Receipts", FakeReceipts)
    monkeypatch.setenv("RECEIPTS_BUCKET", "receipts-of-all")
    ada, bob = (signed_in.person(name, "member") for name in ("ada", "bob"))

    hers = signed_chat("GET", f"/receipts/{RECEIPT}", ada, follow_redirects=False)
    his = signed_chat("GET", f"/receipts/{RECEIPT}", bob, follow_redirects=False)

    assert hers.status_code == 302
    assert hers.headers["Location"] == f"https://storage.example/{RECEIPT}?signed"
    assert hers.headers["Cache-Control"] == "no-store"
    assert his.status_code == 404
    assert his.json() == {"detail": "There is no such receipt"}
    assert asked == ["receipts-of-all"]


def test_static_chat_page_is_served(proxy):
    response = TestClient(proxy.app).get("/")

    assert response.status_code == 200
    assert "<html" in response.text.lower()
    assert '<script src="app.js"></script>' in response.text
    assert "onclick" not in response.text  # the page's own rules forbid it
    rules = response.headers["Content-Security-Policy"].split("; ")
    assert "default-src 'self'" in rules
    assert "img-src 'self' https://storage.googleapis.com" in rules
    script = TestClient(proxy.app).get("/app.js")
    assert script.status_code == 200
    assert "renderReply" in script.text


@pytest.mark.parametrize(("sign_in", "host"), [(False, "127.0.0.1"), (True, "0.0.0.0")])
def test_running_as_script_starts_uvicorn(proxy, realm, monkeypatch, sign_in, host):
    for name, value in realm.env.items() if sign_in else ():
        monkeypatch.setenv(name, value)
    calls = []
    monkeypatch.setattr("uvicorn.run", lambda app, **kw: calls.append((app, kw)))
    monkeypatch.setenv("PORT", "9090")

    namespace = runpy.run_module("frontend.main", run_name="__main__")

    assert calls == [(namespace["app"], {"host": host, "port": 9090})]
