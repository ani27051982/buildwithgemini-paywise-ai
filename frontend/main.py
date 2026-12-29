"""The server of the chat page: a small FastAPI proxy in front of the deployed A2A agent.

The browser talks ONLY to this server's address (same origin, no CORS, no Google credentials
in the browser). In front of it stands the sign-in gateway, which sends the person's token
with each request. This server checks it (see permissions.json for who may use which route),
passes the message on to the agent over the A2A protocol together with that token, and
returns the reply as structured parts the chat UI knows how to show:

  * {"kind": "text", "text": ...}  -> a normal chat bubble
  * {"kind": "a2ui", "data": ...}  -> one A2UI message (beginRendering /
    surfaceUpdate); static/app.js renders these as a card.

Why A2A: agents-cli 1.1.0 (GA) deploys ADK agents to Agent Runtime as A2A agents
and no longer registers the reasoning-engine operation schema the old
`agent_engines.get(...).stream_query()` path relied on (operation_schemas() comes
back empty). The container serves the A2A protocol over the Agent Engine HTTP
passthrough, so this proxy fetches the agent's card and sends messages with the
a2a-sdk client (the same path `agents-cli run --mode a2a` uses). This works for
both A2A and plain ADK 1.1.0 deployments (the container serves A2A either way).

Run it beside the agent on your own computer, without sign-in:
  uv run python -m app.fast_api_app                                 # the agent, port 8000
  AGENT_URL=http://127.0.0.1:8000/a2a/app uv run python frontend/main.py   # http://localhost:8080

Without AGENT_URL it calls the agent AGENT_ENGINE_RESOURCE_NAME on Agent Runtime with
Application Default Credentials. That agent answers only members who signed in.
"""

import asyncio
import logging
import os
import uuid
from typing import Annotated

import google.auth
import google.auth.transport.requests
import httpx
from a2a.client import ClientConfig, ClientFactory
from a2a.types import (
    AgentCard,
    FilePart,
    Message,
    Part,
    Role,
    TaskArtifactUpdateEvent,
    TaskState,
    TextPart,
    TransportProtocol,
)
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.base import RequestResponseEndpoint
from starlette.responses import Response

from frontend.breaker import Breaker
from frontend.receipts import Receipts
from people import (
    LOCAL,
    KeycloakAway,
    Person,
    SignIn,
    SignInFirst,
    from_this_computer,
    load_rules,
    token_check,
)

logger = logging.getLogger(__name__)

# In the cloud this stops the start when the settings of the sign-in are missing.
SIGN_IN = SignIn.from_env()
_authenticate = token_check(SIGN_IN) if SIGN_IN else None
RULES = load_rules("page")

RESOURCE = os.environ.get(
    "AGENT_ENGINE_RESOURCE_NAME",
    "projects/323576501943/locations/us-central1/reasoningEngines/3834168020113031168",
)
# The agent's app directory (matches agent_directory in agents-cli-manifest.yaml).
AGENT_DIRECTORY = os.environ.get("AGENT_DIRECTORY", "app")
# Location is embedded in the resource name: projects/<p>/locations/<loc>/reasoningEngines/<id>.
LOCATION = RESOURCE.split("/locations/")[1].split("/")[0]

# An agent that is not on Agent Runtime, such as the one in Docker.
AGENT_URL = os.environ.get("AGENT_URL", "")
# A2A endpoint for an Agent Runtime deployment, via the Agent Engine HTTP
# passthrough. The card lives at the well-known path under this base.
A2A_BASE = AGENT_URL or (
    f"https://{LOCATION}-aiplatform.googleapis.com/reasoningEngines/v1/"
    f"{RESOURCE}/api/a2a/{AGENT_DIRECTORY}"
)
A2A_CARD_URL = f"{A2A_BASE}/.well-known/agent-card.json"

# The agent tags its A2UI data parts with this mime type.
_A2UI_MIME = "application/json+a2ui"
# The agent looks for the person's token here (see app/app_utils/signed.py).
_TOKEN = "paywise/person-token"
# Every message costs. The gateway limits how many each person sends in a minute.
LONGEST_MESSAGE = 4000
AWAY = "The assistant can't be reached right now. Try again shortly."


# ---- the agent --------------------------------------------------------------------------
class GoogleToken:
    """One set of Google credentials. An access token lasts about an hour."""

    def __init__(self) -> None:
        self._credentials, _ = google.auth.default(
            scopes=["https://www.googleapis.com/auth/cloud-platform"]
        )
        self._one_at_a_time = asyncio.Lock()

    async def headers(self) -> dict[str, str]:
        async with self._one_at_a_time:
            if not self._credentials.valid:
                request = google.auth.transport.requests.Request()
                await asyncio.to_thread(self._credentials.refresh, request)
        return {"Authorization": f"Bearer {self._credentials.token}"}


_google = None if AGENT_URL else GoogleToken()
_breaker = Breaker()
# Cache the agent card after the first fetch.
_card: AgentCard | None = None


async def _get_card(client: httpx.AsyncClient) -> AgentCard:
    global _card
    if _card is None:
        resp = await client.get(A2A_CARD_URL)
        resp.raise_for_status()
        card = AgentCard(**resp.json())
        # Agent Runtime does not serve a public card URL, so point the client at
        # the passthrough base for message sends.
        card.url = A2A_BASE
        _card = card
    return _card


def _extract_parts(parts: list) -> list[dict]:
    """Turn A2A response parts into structured parts for the chat UI.

    Text parts pass through as {"kind": "text"}. A2UI data parts (tagged
    application/json+a2ui) become {"kind": "a2ui", "data": <message>} so the UI
    renders the card; each data part is one A2UI message (beginRendering or
    surfaceUpdate).
    """
    out: list[dict] = []
    for p in parts:
        root = getattr(p, "root", p)
        if isinstance(root, TextPart) and getattr(root, "text", None):
            out.append({"kind": "text", "text": root.text})
        elif getattr(root, "data", None) is not None:
            meta = getattr(root, "metadata", None) or {}
            mime = meta.get("mimeType") if isinstance(meta, dict) else None
            if mime == _A2UI_MIME:
                out.append({"kind": "a2ui", "data": root.data})
        elif isinstance(root, FilePart):
            uri = getattr(getattr(root, "file", None), "uri", None)
            if uri:
                out.append({"kind": "text", "text": uri})
    return out


async def _ask(text: str, conversation: str | None, token: str) -> dict:
    """One message to the agent, in the name of the person who holds the token."""
    parts: list[dict] = []
    headers = await _google.headers() if _google else {}
    async with httpx.AsyncClient(headers=headers, timeout=120) as client:
        card = await _get_card(client)
        factory = ClientFactory(
            ClientConfig(
                supported_transports=[
                    TransportProtocol.jsonrpc,
                    TransportProtocol.http_json,
                ],
                httpx_client=client,
            )
        )
        a2a_client = factory.create(card)

        msg = Message(
            message_id=str(uuid.uuid4()),
            role=Role.user,
            parts=[Part(root=TextPart(text=text))],
            context_id=conversation,
            metadata={_TOKEN: token} if token else None,
        )

        last_task = None
        got_artifact_update = False
        async for event in a2a_client.send_message(msg):
            if not isinstance(event, tuple):
                continue
            task, update = event
            if task is not None:
                last_task = task
                conversation = getattr(task, "context_id", None) or conversation
            if isinstance(update, TaskArtifactUpdateEvent):
                got_artifact_update = True
                parts.extend(_extract_parts(update.artifact.parts))

        # Non-streaming fallback: pull parts from the final task's artifacts.
        if not got_artifact_update and last_task is not None:
            for artifact in getattr(last_task, "artifacts", None) or []:
                parts.extend(_extract_parts(artifact.parts))

    if not parts and last_task is not None:
        status = last_task.status
        if status.state == TaskState.failed:
            reason = _extract_parts(status.message.parts) if status.message else []
            parts = [{"kind": "text", "text": "The agent could not finish this:"}]
            parts += reason or [{"kind": "text", "text": "no reason was given."}]

    if not parts:
        # The turn produced no text or UI (e.g. the agent only ran tools, or a
        # tool stalled). Be honest rather than silent.
        parts = [{"kind": "text", "text": "(The agent didn't return a reply.)"}]
    return {"parts": parts, "conversation": conversation}


# ---- who is asking ----------------------------------------------------------------------
def _token(request: Request) -> str:
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    return token if scheme.lower() == "bearer" else ""


async def person(request: Request) -> Person:
    """Whoever sent this request, if they may use the route."""
    if _authenticate is None:
        if not from_this_computer(request.client.host if request.client else None):
            raise HTTPException(403, "Without sign-in, PayWise answers only to its own computer")
        return LOCAL
    try:
        someone = await _authenticate(_token(request))
    except SignInFirst:
        raise HTTPException(401, "Sign in first") from None
    except KeycloakAway:
        raise HTTPException(503, "Sign-in is not available right now. Try again shortly.") from None
    needed = RULES[_name_of(request.method, request.scope["route"].path)].roles
    if needed and not needed & someone.roles:
        raise HTTPException(403, "Your account isn't a member yet. Ask whoever invited you.")
    return someone


Asking = Annotated[Person, Depends(person)]


# ---- the routes -------------------------------------------------------------------------
# The gateway takes off the /api before it sends a request here. Without a gateway the page
# calls the same addresses, so they are here with it.
PREFIX = "" if SIGN_IN else "/api"
api = APIRouter(prefix=PREFIX)


def _name_of(method: str, path: str) -> str:
    return f"{method} {path.removeprefix(PREFIX)}"


class Chat(BaseModel):
    message: str = Field(min_length=1, max_length=LONGEST_MESSAGE)
    # The conversation that the last reply named. The agent opens it only for its own person.
    conversation: str | None = Field(default=None, pattern=r"^[0-9a-zA-Z-]{1,64}$")


@api.get("/healthz")
async def healthz() -> dict:
    return {"status": "ok"}


@api.get("/me")
async def me(someone: Asking) -> dict:
    return {
        "id": someone.id,
        "name": someone.name,
        "roles": sorted(someone.roles),
        "signIn": SIGN_IN is not None,
    }


@api.post("/chat")
async def chat(body: Chat, someone: Asking, request: Request) -> dict:
    if not _breaker.lets_through():
        raise HTTPException(503, AWAY, headers={"Retry-After": "10"})
    well = False
    try:
        answer = await _ask(body.message, body.conversation, _token(request) if SIGN_IN else "")
        well = True
        return answer
    except Exception:
        # The reason can name internal addresses, so it stays in the log.
        logger.exception("The agent gave no answer")
        raise HTTPException(502, AWAY) from None
    finally:
        _breaker.done(well)


_receipts: Receipts | None = None


@api.get("/receipts/{name}")
async def receipt(name: str, someone: Asking) -> RedirectResponse:
    global _receipts
    bucket = os.environ.get("RECEIPTS_BUCKET", "")
    if bucket and _receipts is None:
        _receipts = Receipts(bucket)
    link = await asyncio.to_thread(_receipts.link, someone.id, name) if _receipts else None
    if link is None:  # also for a receipt of somebody else
        raise HTTPException(404, "There is no such receipt")
    return RedirectResponse(link, 302, headers={"Cache-Control": "no-store"})


app = FastAPI(title="PayWise AI", docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(api)


@app.exception_handler(RequestValidationError)
async def wrong_message(request: Request, exc: RequestValidationError) -> JSONResponse:
    """The page shows ``detail``, so it is one sentence and not FastAPI's list."""
    wrong = f"A message can have 1 to {LONGEST_MESSAGE:,} characters."
    return JSONResponse({"detail": wrong}, status_code=422)


# The page runs only its own script and loads pictures only from here and from the private
# bucket, so a text hidden in an invoice can't send anything to another site.
PAGE_RULES = "; ".join(
    [
        "default-src 'self'",
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
        "font-src https://fonts.gstatic.com",
        f"img-src 'self' {os.environ.get('RECEIPTS_LOCAL_URL') or 'https://storage.googleapis.com'}",
        "form-action 'self'",
        "frame-ancestors 'none'",
        "base-uri 'none'",
    ]
)


@app.middleware("http")
async def page_rules(request: Request, call_next: RequestResponseEndpoint) -> Response:
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = PAGE_RULES
    return response


def require_every_route() -> None:
    """Stops the start when a route has no line in permissions.json, so nobody can add an open
    one by mistake."""
    for route in api.routes:
        for method in route.methods:
            if _name_of(method, route.path) not in RULES:
                raise RuntimeError(f"{method} {route.path} has no line in permissions.json")


require_every_route()

# Serve the chat UI (keep this mount last so the routes above win).
STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")
app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")


if __name__ == "__main__":
    import uvicorn

    # Without sign-in, only this computer gets an answer.
    host = "0.0.0.0" if SIGN_IN else "127.0.0.1"
    uvicorn.run(app, host=host, port=int(os.environ.get("PORT", 8080)))
