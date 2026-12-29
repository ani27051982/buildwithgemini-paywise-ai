"""The person behind each message, and what is open on the agent's server.

Agent Runtime lets a caller in by Google's own token, which shows that the page's server is
calling but not for whom. So the person's token comes with the message itself, in its
metadata. It is checked and taken out before anything is stored or reaches the model.

Author: Animesh Kumar Dubey
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import aclosing
from typing import Any

from a2a.auth.user import User
from a2a.server.context import ServerCallContext
from a2a.server.events.event_queue import Event
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.types import (
    InternalError,
    InvalidParamsError,
    InvalidRequestError,
    Message,
    MessageSendParams,
    Task,
    UnsupportedOperationError,
)
from a2a.utils.errors import ServerError
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from people import (
    Authenticate,
    KeycloakAway,
    NotAMember,
    Person,
    SignInFirst,
    from_this_computer,
    load_rules,
    member,
)

# The page's server uses the same name (see frontend/main.py).
TOKEN = "paywise/person-token"


class SignedInPerson(User):
    """ADK takes ``user_name`` as the user of the session, the memories and the tools."""

    def __init__(self, person: Person) -> None:
        self._person = person

    @property
    def is_authenticated(self) -> bool:
        return True

    @property
    def user_name(self) -> str:
        return self._person.id


class SignedMessages(DefaultRequestHandler):
    """Answers messages of members, and nothing else.

    A2A also lets a caller look up and cancel tasks by their ID. Those calls carry no person,
    and the page doesn't need them.
    """

    def __init__(self, authenticate: Authenticate | None, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._authenticate = authenticate

    async def _signed(
        self, params: MessageSendParams, context: ServerCallContext | None
    ) -> ServerCallContext:
        message = params.message
        metadata = dict(message.metadata or {})
        token = metadata.pop(TOKEN, "")
        message.metadata = metadata or None
        if message.task_id:
            raise ServerError(InvalidParamsError(message="A message starts a task of its own"))
        try:
            person = await member(self._authenticate, str(token))
        except SignInFirst:
            raise ServerError(InvalidRequestError(message="Sign in first")) from None
        except NotAMember:
            raise ServerError(InvalidRequestError(message="This account is not a member")) from None
        except KeycloakAway:
            raise ServerError(InternalError(message="Sign-in is not available right now")) from None
        context = context or ServerCallContext()
        context.user = SignedInPerson(person)
        return context

    async def on_message_send(
        self, params: MessageSendParams, context: ServerCallContext | None = None
    ) -> Message | Task:
        return await super().on_message_send(params, await self._signed(params, context))

    async def on_message_send_stream(
        self, params: MessageSendParams, context: ServerCallContext | None = None
    ) -> AsyncGenerator[Event]:
        signed = await self._signed(params, context)
        async with aclosing(super().on_message_send_stream(params, signed)) as events:
            async for event in events:
                yield event

    async def _refuse(self, *_: Any, **__: Any) -> Any:
        raise ServerError(UnsupportedOperationError())

    async def _refuse_stream(self, *_: Any, **__: Any) -> AsyncGenerator[Event]:
        raise ServerError(UnsupportedOperationError())
        yield  # pragma: no cover - makes this a generator, as the caller expects

    on_get_task = on_cancel_task = _refuse
    on_resubscribe_to_task = _refuse_stream
    on_set_task_push_notification_config = _refuse
    on_get_task_push_notification_config = _refuse
    on_list_task_push_notification_config = _refuse
    on_delete_task_push_notification_config = _refuse


class Door:
    """In front of every route of the agent's server.

    With sign-in, only the routes in ``permissions.json`` exist. The rest is ADK's dev UI and
    its APIs, the playground's among them: they take any user ID that a caller types. Without
    sign-in everything is there, for this computer only.
    """

    def __init__(self, app: ASGIApp, sign_in: bool) -> None:
        self._app = app
        self._routes = frozenset(load_rules("agent")) if sign_in else None

    def _open(self, scope: Scope) -> bool:
        if self._routes is not None:
            return f"{scope.get('method')} {scope['path']}" in self._routes
        client = scope.get("client")
        return from_this_computer(client[0] if client else None)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan" or self._open(scope):
            await self._app(scope, receive, send)
        elif scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
        else:
            await JSONResponse({"detail": "Not found"}, status_code=404)(scope, receive, send)
