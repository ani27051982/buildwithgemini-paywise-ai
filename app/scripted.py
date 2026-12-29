"""A stand-in for Gemini, for ``docker compose up`` and the browser tests.

With ``PAYWISE_OFFLINE=true`` nothing here needs a Google account. The stand-in knows a few
sentences, calls the same tools as Gemini does and shows their answers as the same cards, so
everything around the model is the real thing. It understands nothing beyond that.

Author: Animesh Kumar Dubey
"""

from __future__ import annotations

import json
import os
import re
import struct
import zlib
from collections.abc import AsyncGenerator, Callable
from types import SimpleNamespace
from typing import Any

from google.adk.models import BaseLlm
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.genai import types

from .receipts import ADDRESS

HELP = (
    "I'm a stand-in for Gemini and know only a few sentences: show my (pending or paid) "
    "invoices, show invoice inv_101, mark invoice inv_101 as paid, add invoice inv_200 "
    "from Paper Co for 12.50, show subscriptions over $20, generate a payment receipt, "
    "remember that ..., and what do you remember?"
)
_ID = r"(?P<id>[\w-]*\d[\w-]*)"


def offline() -> bool:
    return os.environ.get("PAYWISE_OFFLINE", "").lower() == "true"


# ---- what it understands ----------------------------------------------------------------
def _list(found: re.Match) -> tuple[str, dict]:
    status = re.search(r"pending|paid", found.string, re.I)
    return "list_invoices", {"status": status[0].lower()} if status else {}


def _add(found: re.Match) -> tuple[str, dict]:
    return "create_or_update_invoice", {
        "invoice_id": found["id"],
        "vendor": found["vendor"],
        "amount": float(found["amount"]),
    }


def _subscriptions(found: re.Match) -> tuple[str, dict]:
    over = re.search(r"\$\s?(\d+(?:\.\d+)?)", found.string)
    return "analyze_subscriptions", {"threshold": float(over[1])} if over else {}


Reading = Callable[[re.Match], tuple[str, dict]]
SENTENCES: list[tuple[str, Reading]] = [
    (r"\b(video|animation)\b", lambda m: ("generate_payment_summary_video", {"description": m.string})),
    (r"\breceipt\b", lambda m: ("generate_payment_receipt_image", {"description": m.string})),
    (rf"\badd invoice {_ID} from (?P<vendor>.+?) for \$?(?P<amount>\d+(\.\d+)?)", _add),
    (rf"\b(mark|pay)\b.*?\binvoice {_ID}", lambda m: ("pay_invoice", {"invoice_id": m["id"]})),
    (r"\bsubscriptions?\b", _subscriptions),
    (rf"\binvoice {_ID}", lambda m: ("get_invoice", {"invoice_id": m["id"]})),
    (r"\binvoices\b", _list),
]


# ---- how it answers ---------------------------------------------------------------------
def card(title: str, *lines: str, picture: str = "") -> str:
    """The same JSON that Gemini is asked to write."""
    parts: dict[str, dict] = {
        "title": {"Text": {"text": {"literalString": title}, "usageHint": "h2"}}
    }
    for number, line in enumerate(lines):
        parts[f"line{number}"] = {"Text": {"text": {"literalString": line}, "usageHint": "body"}}
    if picture:
        parts["picture"] = {"Image": {"url": {"literalString": picture}}}
    column = {"Column": {"children": {"explicitList": list(parts)}}}
    parts = {"card": {"Card": {"child": "column"}}, "column": column, **parts}
    components = [{"id": name, "component": part} for name, part in parts.items()]
    return json.dumps(
        [
            {"beginRendering": {"surfaceId": "main", "root": "card"}},
            {"surfaceUpdate": {"surfaceId": "main", "components": components}},
        ]
    )


def _invoice_line(invoice: dict[str, Any]) -> str:
    return f"{invoice['id']}: {invoice['vendor']}, ${invoice['amount']:.2f}, {invoice['status']}"


def _show(tool: str, answer: str) -> str:
    if tool == "list_invoices":
        found = json.loads(answer)
        return card("Your invoices", *(map(_invoice_line, found) if found else ["There are none."]))
    if tool == "analyze_subscriptions":
        found = json.loads(answer)
        flagged = map(_invoice_line, found["flagged_subscriptions_over_threshold"])
        return card(
            "Subscriptions",
            f"${found['total_monthly_spend']:.2f} a month in all",
            f"Over ${found['threshold_usd']:.2f}:",
            *flagged,
        )
    if address := re.search(re.escape(ADDRESS) + r"[\w.]+", answer):
        return card("Payment receipt", picture=address[0])
    if answer.startswith("{"):
        return card("Invoice", _invoice_line(json.loads(answer)))
    return answer


def reply(contents: list[types.Content]) -> types.Part:
    """A tool call for a sentence it knows, a card for a tool's answer, or plain text."""
    # ADK adds what it remembers of earlier chats close to the end, also after a tool's answer.
    texts = ["\n".join(part.text or "" for part in c.parts or []) for c in contents]
    now = next(n for n in reversed(range(len(contents))) if "<PAST_CONVERSATIONS>" not in texts[n])
    for part in contents[now].parts or []:
        if part.function_response:
            answer = (part.function_response.response or {}).get("result", "")
            return types.Part(text=_show(part.function_response.name or "", str(answer)))
    asked = texts[now].strip()
    if re.search(r"\bwhat do you remember\b", asked, re.I):
        said = "\n".join(text for text, c in zip(texts, contents, strict=True) if c.role == "user")
        facts = re.findall(r"^(?:user: )?remember that (.+)$", said, re.I | re.M)
        return types.Part(text="\n".join(dict.fromkeys(facts)) or "Nothing yet.")
    if re.search(r"\bremember that\b", asked, re.I):
        return types.Part(text="I'll keep that in mind.")
    for sentence, reading in SENTENCES:
        if found := re.search(sentence, asked, re.I):
            name, args = reading(found)
            return types.Part.from_function_call(name=name, args=args)
    return types.Part(text=HELP)


class ScriptedModel(BaseLlm):
    async def generate_content_async(
        self, llm_request: LlmRequest, stream: bool = False
    ) -> AsyncGenerator[LlmResponse, None]:
        yield LlmResponse(content=types.Content(role="model", parts=[reply(llm_request.contents)]))


def model() -> ScriptedModel | None:
    return ScriptedModel(model="scripted") if offline() else None


# ---- pictures ---------------------------------------------------------------------------
def picture() -> bytes:
    """A small PNG that looks like a receipt: a heading, a few lines and a total."""
    width, height = 160, 200
    white, teal, gray = b"\xff\xff\xff", b"\x0d\x94\x88", b"\xcb\xd5\xe1"
    rows = b""
    for y in range(height):
        color, end = white, 0
        if y < 36:
            color, end = teal, width
        elif 60 <= y < 150 and y % 18 < 6:
            color, end = gray, 130 - y % 5 * 6
        elif 168 <= y < 180:
            color, end = teal, 90
        start = 0 if end == width else 16
        rows += b"\0" + white * start + color * (end - start) + white * (width - end)

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    size = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", size) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


class _Pictures:
    """The two calls of the Gemini client that the tools make."""

    def generate_content(self, **_: Any) -> types.GenerateContentResponse:
        part = types.Part.from_bytes(data=picture(), mime_type="image/png")
        content = types.Content(role="model", parts=[part])
        return types.GenerateContentResponse(candidates=[types.Candidate(content=content)])

    def create(self, **_: Any) -> SimpleNamespace:
        return SimpleNamespace(output_video=None)


def client() -> SimpleNamespace | None:
    return SimpleNamespace(models=_Pictures(), interactions=_Pictures()) if offline() else None
