"""Unit tests for app.app_utils (services, telemetry, A2A, reasoning engine)."""

import logging
import sys
import types as pytypes
from typing import ClassVar

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from google.adk.artifacts import InMemoryArtifactService
from google.adk.cli.service_registry import get_service_registry
from google.adk.sessions.in_memory_session_service import InMemorySessionService

from app.app_utils import a2a, reasoning_engine_adapter, services, telemetry
from app.app_utils.typing import Feedback

ENV_VARS = [
    "SESSION_SERVICE_URI",
    "MEMORY_SERVICE_URI",
    "MEMORY_BANK_ID",
    "GOOGLE_CLOUD_AGENT_ENGINE_ID",
    "GOOGLE_CLOUD_PROJECT",
    "GOOGLE_CLOUD_LOCATION",
    "GOOGLE_CLOUD_AGENT_ENGINE_LOCATION",
    "LOGS_BUCKET_NAME",
    "APP_URL",
    "AGENT_VERSION",
]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    for fn in (
        services.get_session_service,
        services.get_artifact_service,
        services.get_memory_service,
    ):
        fn.cache_clear()
    yield
    for fn in (
        services.get_session_service,
        services.get_artifact_service,
        services.get_memory_service,
    ):
        fn.cache_clear()


class Recorder:
    """Callable that records its keyword arguments and returns a marker."""

    def __init__(self, name):
        self.name = name
        self.calls = []

    def __call__(self, **kwargs):
        self.calls.append(kwargs)
        return (self.name, kwargs)


# --- services ----------------------------------------------------------------


def test_session_service_defaults_to_in_memory_and_is_shared():
    first = services.get_session_service()

    assert isinstance(first, InMemorySessionService)
    assert services.get_session_service() is first
    registry = get_service_registry()
    assert registry.create_session_service("shared://session") is first


def test_session_service_from_uri(monkeypatch):
    factory = Recorder("from-uri")
    monkeypatch.setattr(services, "create_session_service_from_options", factory)
    monkeypatch.setenv("SESSION_SERVICE_URI", "sqlite:///s.db")

    assert services.get_session_service()[0] == "from-uri"
    assert factory.calls == [
        {"base_dir": services._AGENT_DIR, "session_service_uri": "sqlite:///s.db"}
    ]


def test_session_service_for_agent_engine(monkeypatch):
    from google.adk.sessions import vertex_ai_session_service

    factory = Recorder("vertex")
    monkeypatch.setattr(vertex_ai_session_service, "VertexAiSessionService", factory)
    monkeypatch.setenv("GOOGLE_CLOUD_AGENT_ENGINE_ID", "123")
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "proj")
    monkeypatch.setenv("GOOGLE_CLOUD_LOCATION", "europe-west1")

    services.get_session_service()

    assert factory.calls == [
        {"project": "proj", "location": "europe-west1", "agent_engine_id": "123"}
    ]

    services.get_session_service.cache_clear()
    monkeypatch.setenv("GOOGLE_CLOUD_AGENT_ENGINE_LOCATION", "us-east1")
    services.get_session_service()
    assert factory.calls[-1]["location"] == "us-east1"


def test_artifact_service_in_memory_or_gcs(monkeypatch):
    in_memory = services.get_artifact_service()
    assert isinstance(in_memory, InMemoryArtifactService)
    assert get_service_registry().create_artifact_service("shared://artifact") is (
        in_memory
    )

    services.get_artifact_service.cache_clear()
    gcs = Recorder("gcs")
    monkeypatch.setattr(services, "GcsArtifactService", gcs)
    monkeypatch.setenv("LOGS_BUCKET_NAME", "my-bucket")

    assert services.get_artifact_service()[0] == "gcs"
    assert gcs.calls == [{"bucket_name": "my-bucket"}]


def test_memory_service_from_uri(monkeypatch):
    factory = Recorder("mem-uri")
    monkeypatch.setattr(services, "create_memory_service_from_options", factory)
    monkeypatch.setenv("MEMORY_SERVICE_URI", "memory://")

    assert services.get_memory_service()[0] == "mem-uri"
    assert get_service_registry().create_memory_service("shared://memory")[0] == (
        "mem-uri"
    )
    assert factory.calls == [
        {"base_dir": services._AGENT_DIR, "memory_service_uri": "memory://"}
    ]


@pytest.fixture
def memory_bank(monkeypatch):
    from google.adk.memory import vertex_ai_memory_bank_service

    factory = Recorder("bank")
    monkeypatch.setattr(
        vertex_ai_memory_bank_service, "VertexAiMemoryBankService", factory
    )
    return factory


def test_memory_service_defaults(memory_bank):
    services.get_memory_service()

    assert memory_bank.calls == [
        {
            "project": "qwiklabs-gcp-02-b75a471b60ce",
            "location": "us-central1",
            "agent_engine_id": "7383004526480982016",
        }
    ]


def test_memory_service_prefers_explicit_settings(memory_bank, monkeypatch):
    monkeypatch.setenv("MEMORY_BANK_ID", "bank-1")
    monkeypatch.setenv("GOOGLE_CLOUD_AGENT_ENGINE_ID", "engine-1")
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "proj")
    monkeypatch.setenv("GOOGLE_CLOUD_AGENT_ENGINE_LOCATION", "asia-south1")
    monkeypatch.setenv("GOOGLE_CLOUD_LOCATION", "global")

    services.get_memory_service()

    assert memory_bank.calls[-1] == {
        "project": "proj",
        "location": "asia-south1",
        "agent_engine_id": "bank-1",
    }


def test_memory_service_maps_global_location_to_us_central1(memory_bank, monkeypatch):
    monkeypatch.setenv("GOOGLE_CLOUD_AGENT_ENGINE_ID", "engine-1")
    monkeypatch.setenv("GOOGLE_CLOUD_LOCATION", "global")

    services.get_memory_service()

    assert memory_bank.calls[-1]["location"] == "us-central1"
    assert memory_bank.calls[-1]["agent_engine_id"] == "engine-1"


# --- telemetry -----------------------------------------------------------------

TELEMETRY_VARS = [
    "ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS",
    "GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY",
    "OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT",
    "OTEL_INSTRUMENTATION_GENAI_UPLOAD_FORMAT",
    "OTEL_INSTRUMENTATION_GENAI_COMPLETION_HOOK",
    "OTEL_SEMCONV_STABILITY_OPT_IN",
    "OTEL_RESOURCE_ATTRIBUTES",
    "OTEL_INSTRUMENTATION_GENAI_UPLOAD_BASE_PATH",
    "COMMIT_SHA",
    "GENAI_TELEMETRY_PATH",
]


@pytest.fixture
def telemetry_env(monkeypatch):
    for name in TELEMETRY_VARS:
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def test_telemetry_disabled_without_bucket(telemetry_env, caplog):
    import os

    with caplog.at_level(logging.INFO):
        assert telemetry.setup_telemetry() is None

    assert os.environ["ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS"] == "false"
    assert os.environ["GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY"] == "true"
    assert "OTEL_INSTRUMENTATION_GENAI_UPLOAD_BASE_PATH" not in os.environ
    assert "Prompt-response logging disabled" in caplog.text


def test_telemetry_enabled_with_bucket_and_content_capture(telemetry_env, caplog):
    import os

    telemetry_env.setenv("LOGS_BUCKET_NAME", "logs")
    telemetry_env.setenv("OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT", "true")
    telemetry_env.setenv("COMMIT_SHA", "abc123")

    with caplog.at_level(logging.INFO):
        assert telemetry.setup_telemetry() == "logs"

    assert os.environ["OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT"] == (
        "NO_CONTENT"
    )
    assert os.environ["OTEL_INSTRUMENTATION_GENAI_UPLOAD_FORMAT"] == "jsonl"
    assert os.environ["OTEL_INSTRUMENTATION_GENAI_COMPLETION_HOOK"] == "upload"
    assert os.environ["OTEL_SEMCONV_STABILITY_OPT_IN"] == "gen_ai_latest_experimental"
    assert os.environ["OTEL_RESOURCE_ATTRIBUTES"] == (
        "service.namespace=simple-agent,service.version=abc123"
    )
    assert os.environ["OTEL_INSTRUMENTATION_GENAI_UPLOAD_BASE_PATH"] == (
        "gs://logs/completions"
    )
    assert "full prompts and responses are uploaded to the logs bucket" in caplog.text


def test_agent_engine_telemetry_is_a_noop_when_disabled(telemetry_env):
    telemetry_env.setenv("GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY", "false")
    telemetry_env.setattr(
        "google.auth.default", lambda: pytest.fail("must not ask for credentials")
    )

    assert telemetry.setup_agent_engine_telemetry() is None


def test_agent_engine_telemetry_installs_the_instrumentor(telemetry_env):
    calls = []
    fake_adk = pytypes.ModuleType("vertexai.agent_engines.templates.adk")
    fake_adk._default_instrumentor_builder = lambda project, **kw: calls.append(
        (project, kw)
    )
    telemetry_env.setitem(sys.modules, "vertexai.agent_engines.templates.adk", fake_adk)
    telemetry_env.setattr("google.auth.default", lambda: (object(), "proj-1"))
    telemetry_env.setenv("GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY", "1")

    telemetry.setup_agent_engine_telemetry()

    assert calls == [("proj-1", {"enable_tracing": True, "enable_logging": True})]


# --- typing ----------------------------------------------------------------------


def test_feedback_defaults():
    fb = Feedback(score=4)

    assert fb.text == ""
    assert fb.log_type == "feedback"
    assert fb.service_name == "simple-agent"
    assert len(fb.user_id) == 36 and len(fb.session_id) == 36
    assert Feedback(score=1).user_id != fb.user_id


# --- A2A ---------------------------------------------------------------------------


def test_resolve_app_url_precedence(monkeypatch):
    assert a2a._resolve_app_url("https://explicit") == "https://explicit"
    assert a2a._resolve_app_url(None) == "http://0.0.0.0:8000"

    monkeypatch.setenv("GOOGLE_CLOUD_AGENT_ENGINE_ID", "42")
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "proj")
    assert a2a._resolve_app_url(None) == (
        "https://us-east1-aiplatform.googleapis.com/reasoningEngines/v1"
        "/projects/proj/locations/us-east1/reasoningEngines/42/api"
    )
    monkeypatch.setenv("GOOGLE_CLOUD_AGENT_ENGINE_LOCATION", "europe-west4")
    assert "europe-west4-aiplatform" in a2a._resolve_app_url(None)

    monkeypatch.setenv("APP_URL", "https://from-env")
    assert a2a._resolve_app_url(None) == "https://from-env"


def test_default_capabilities_advertise_streaming_and_adk_extension():
    caps = a2a._default_capabilities()

    assert caps.streaming is True
    assert [e.uri for e in caps.extensions] == [a2a._ADK_AGENT_EXECUTOR_EXTENSION_URI]


@pytest.mark.asyncio
async def test_attach_a2a_routes_serves_the_agent_card():
    from a2a.server.tasks import InMemoryTaskStore
    from google.adk.agents import Agent
    from google.adk.runners import Runner

    agent = Agent(name="card_agent", model="gemini-flash-latest", description="Test")
    runner = Runner(
        app_name="card_app",
        agent=agent,
        session_service=InMemorySessionService(),
    )
    app = FastAPI()

    await a2a.attach_a2a_routes(
        app,
        agent=agent,
        runner=runner,
        task_store=InMemoryTaskStore(),
        rpc_path="/a2a/card_app",
        app_url="https://agent.example",
    )

    card = TestClient(app).get("/a2a/card_app/.well-known/agent-card.json").json()
    assert card["name"] == "card_agent"
    assert card["url"] == "https://agent.example/a2a/card_app"
    assert card["version"] == "0.1.0"
    assert card["capabilities"]["streaming"] is True


@pytest.mark.asyncio
async def test_attach_a2a_routes_honours_overrides(monkeypatch):
    from a2a.server.tasks import InMemoryTaskStore
    from a2a.types import AgentCapabilities
    from google.adk.agents import Agent
    from google.adk.runners import Runner

    monkeypatch.setenv("AGENT_VERSION", "9.9.9")
    agent = Agent(name="card_agent", model="gemini-flash-latest")
    runner = Runner(app_name="x", agent=agent, session_service=InMemorySessionService())
    app = FastAPI()

    await a2a.attach_a2a_routes(
        app,
        agent=agent,
        runner=runner,
        task_store=InMemoryTaskStore(),
        rpc_path="/a2a/x",
        capabilities=AgentCapabilities(streaming=False),
        agent_version="2.0.0",
    )

    card = TestClient(app).get("/a2a/x/.well-known/agent-card.json").json()
    assert card["version"] == "2.0.0"
    assert card["url"] == "http://0.0.0.0:8000/a2a/x"
    assert card["capabilities"].get("streaming") in (False, None)


# --- reasoning engine adapter -----------------------------------------------------


class FakeAdkApp:
    """Stands in for vertexai's AdkApp with one sync, async and stream method."""

    instances: ClassVar[list] = []

    def __init__(
        self,
        *,
        app,
        session_service_builder,
        artifact_service_builder,
        memory_service_builder=None,
    ):
        self.app = app
        self.session_service_builder = session_service_builder
        self.artifact_service_builder = artifact_service_builder
        self.memory_service_builder = memory_service_builder
        self.set_up_calls = 0
        FakeAdkApp.instances.append(self)

    def set_up(self):
        self.set_up_calls += 1

    def register_operations(self):
        return {
            "": ["get_session"],
            "async": ["async_get_session"],
            "stream": ["stream_query"],
            "async_stream": ["async_stream_query"],
        }

    def get_session(self, user_id, session_id):
        return {"user_id": user_id, "session_id": session_id, "kind": "sync"}

    async def async_get_session(self, user_id):
        return {"user_id": user_id, "kind": "async"}

    async def async_stream_query(self, message):
        for word in message.split():
            yield {"word": word}

    def secret(self):
        """Not a registered operation, so it must never be reachable over HTTP."""
        return "leaked"


@pytest.fixture
def engine_client(monkeypatch):
    FakeAdkApp.instances = []
    monkeypatch.setattr(reasoning_engine_adapter, "AdkApp", FakeAdkApp)
    app = FastAPI()
    reasoning_engine_adapter.attach_reasoning_engine_routes(app)
    return TestClient(app)


def test_sync_reasoning_engine_call(engine_client):
    response = engine_client.post(
        "/api/reasoning_engine",
        json={
            "class_method": "get_session",
            "input": {"user_id": "u", "session_id": "s"},
        },
    )

    assert response.status_code == 200
    assert response.json() == {
        "output": {"user_id": "u", "session_id": "s", "kind": "sync"}
    }
    (runtime,) = FakeAdkApp.instances
    from app.agent import app as adk_app

    assert runtime.app is adk_app
    assert runtime.session_service_builder is services.get_session_service
    assert runtime.artifact_service_builder is services.get_artifact_service
    assert runtime.memory_service_builder is services.get_memory_service
    assert runtime.set_up_calls == 1


def test_async_reasoning_engine_call_reuses_the_runtime(engine_client):
    first = engine_client.post(
        "/api/reasoning_engine",
        json={"class_method": "async_get_session", "input": {"user_id": "u"}},
    )
    second = engine_client.post(
        "/api/reasoning_engine",
        json={"class_method": "async_get_session", "input": {"user_id": "v"}},
    )

    assert first.json() == {"output": {"user_id": "u", "kind": "async"}}
    assert second.json()["output"]["user_id"] == "v"
    assert len(FakeAdkApp.instances) == 1


def test_streaming_reasoning_engine_call(engine_client):
    response = engine_client.post(
        "/api/stream_reasoning_engine",
        json={
            "class_method": "async_stream_query",
            "input": {"message": "pay my bills"},
        },
    )

    assert response.status_code == 200
    assert response.text.splitlines() == [
        '{"word": "pay"}',
        '{"word": "my"}',
        '{"word": "bills"}',
    ]


def test_unsupported_methods_are_rejected(engine_client):
    sync = engine_client.post("/api/reasoning_engine", json={"class_method": "secret"})
    # A streaming method is not allowed on the sync route, and vice versa.
    wrong_kind = engine_client.post(
        "/api/reasoning_engine", json={"class_method": "async_stream_query"}
    )
    stream = engine_client.post(
        "/api/stream_reasoning_engine", json={"class_method": "get_session"}
    )

    assert sync.status_code == 404
    assert sync.json()["detail"] == "Unsupported reasoning_engine method: 'secret'"
    assert wrong_kind.status_code == 404
    assert stream.status_code == 404
