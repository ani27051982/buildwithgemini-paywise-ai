"""Unit tests for the agent's FastAPI server (app/fast_api_app.py).

Google credentials and Cloud Logging are faked; everything else (ADK routes,
A2A routes, reasoning-engine routes) is the real application.
"""

import importlib
import runpy
import sys

import pytest
from fastapi.testclient import TestClient

from app.app_utils import services


class FakeLogger:
    def __init__(self, name):
        self.name = name
        self.entries = []

    def log_struct(self, info, severity):
        self.entries.append((info, severity))


class FakeLoggingClient:
    def __init__(self):
        self.loggers = []

    def logger(self, name):
        logger = FakeLogger(name)
        self.loggers.append(logger)
        return logger


@pytest.fixture
def server_env(monkeypatch):
    monkeypatch.setattr("google.auth.default", lambda *a, **k: (object(), "test-proj"))
    monkeypatch.setattr("google.cloud.logging.Client", FakeLoggingClient)
    monkeypatch.setenv("GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY", "false")
    monkeypatch.setenv("MEMORY_SERVICE_URI", "memory://")
    monkeypatch.delenv("LOGS_BUCKET_NAME", raising=False)
    monkeypatch.delenv("SESSION_SERVICE_URI", raising=False)
    monkeypatch.delenv("GOOGLE_CLOUD_AGENT_ENGINE_ID", raising=False)
    for fn in (
        services.get_session_service,
        services.get_artifact_service,
        services.get_memory_service,
    ):
        fn.cache_clear()
    monkeypatch.delitem(sys.modules, "app.fast_api_app", raising=False)
    return monkeypatch


@pytest.fixture
def server(server_env):
    return importlib.import_module("app.fast_api_app")


def test_module_setup(server, server_env):
    assert server.sign_in is None
    assert server.allow_origins is None
    assert server.app.title == "simple-agent"
    assert server.app.description == "API for interacting with the Agent simple-agent"
    assert server.logger.name == "app.fast_api_app"
    paths = {getattr(r, "path", None) for r in server.app.routes}
    assert {
        "/feedback",
        "/api/reasoning_engine",
        "/api/stream_reasoning_engine",
    } <= paths


def test_allow_origins_from_environment(server_env):
    server_env.setenv("ALLOW_ORIGINS", "https://a.example,https://b.example")

    server = importlib.import_module("app.fast_api_app")

    assert server.allow_origins == ["https://a.example", "https://b.example"]


def test_feedback_is_logged(server):
    client = TestClient(server.app)

    response = client.post(
        "/feedback",
        json={"score": 5, "text": "Great", "user_id": "u1", "session_id": "s1"},
    )

    assert response.status_code == 200
    assert response.json() == {"status": "success"}
    ((entry, severity),) = server.logger.entries
    assert severity == "INFO"
    assert entry == {
        "score": 5,
        "text": "Great",
        "log_type": "feedback",
        "service_name": "simple-agent",
        "user_id": "u1",
        "session_id": "s1",
    }


def test_feedback_validation_error(server):
    response = TestClient(server.app).post("/feedback", json={"text": "no score"})

    assert response.status_code == 422
    assert server.logger.entries == []


def test_lifespan_builds_runner_and_a2a_routes(server):
    with TestClient(server.app) as client:
        state = server.app.state
        assert state.agent_app_name == "app"
        assert state.runner.app_name == "app"
        assert state.runner.session_service is services.get_session_service()
        assert state.runner.artifact_service is services.get_artifact_service()
        assert state.runner.memory_service is services.get_memory_service()

        card = client.get("/a2a/app/.well-known/agent-card.json")

    assert card.status_code == 200
    body = card.json()
    assert body["name"] == "root_agent"
    assert body["url"].endswith("/a2a/app")


@pytest.mark.parametrize(("sign_in", "host"), [(False, "127.0.0.1"), (True, "0.0.0.0")])
def test_running_as_script_starts_uvicorn(server_env, realm, sign_in, host):
    for name, value in realm.env.items() if sign_in else ():
        server_env.setenv(name, value)
    calls = []
    server_env.setattr("uvicorn.run", lambda app, **kw: calls.append((app, kw)))

    namespace = runpy.run_module("app.fast_api_app", run_name="__main__")

    assert calls == [(namespace["app"], {"host": host, "port": 8000})]
