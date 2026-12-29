"""Unit tests for the PayWise agent tools, with Google Cloud and HTTP faked."""

import base64
import json
import threading
import urllib.request
from types import SimpleNamespace
from typing import ClassVar

import pytest
from google.adk.tools import FunctionTool
from google.genai import types

from app import agent, receipts
from app.invoices import FirestoreInvoices
from frontend.receipts import NAME
from tests.unit.fakes import (
    FakeFirestore,
    FakeHTTPResponse,
    FakeStorageClient,
    FakeToolContext,
)

INVOICES = [
    {
        "id": "inv_101",
        "vendor": "Acme Corp",
        "amount": 250.0,
        "status": "pending",
        "category": "Software",
        "recurring": True,
    },
    {
        "id": "inv_102",
        "vendor": "CloudHost Inc",
        "amount": 15.0,
        "status": "pending",
        "category": "Infrastructure",
        "recurring": True,
    },
    {
        "id": "inv_103",
        "vendor": "Office Supplies Co",
        "amount": 85.5,
        "status": "paid",
        "category": "Supplies",
        "recurring": False,
    },
]


ADA, BOB = FakeToolContext("ada"), FakeToolContext("bob")


class Database(FakeFirestore):
    def of(self, person: str) -> dict[str, dict]:
        """One person's invoices, by their IDs."""
        start = f"users/{person}/invoices/"
        return {
            path.removeprefix(start): invoice
            for path, invoice in self.docs.items()
            if path.startswith(start)
        }


@pytest.fixture
def db(monkeypatch):
    fake = Database({f"users/ada/invoices/{i['id']}": dict(i) for i in INVOICES})
    monkeypatch.setattr(agent, "invoices", lambda project: FirestoreInvoices(fake))
    return fake


# --- Invoice tools ---------------------------------------------------------


def test_list_invoices_returns_all_invoices(db):
    result = json.loads(agent.list_invoices(ADA))

    assert [i["id"] for i in result] == ["inv_101", "inv_102", "inv_103"]


def test_list_invoices_filters_by_status_case_insensitively(db):
    result = json.loads(agent.list_invoices(ADA, status="PAID"))

    assert [i["id"] for i in result] == ["inv_103"]


def test_list_invoices_filters_by_category_and_status(db):
    result = json.loads(agent.list_invoices(ADA, status="pending", category="Software"))

    assert [i["vendor"] for i in result] == ["Acme Corp"]


def test_get_invoice_found_and_missing(db):
    assert json.loads(agent.get_invoice("inv_102", ADA))["vendor"] == "CloudHost Inc"
    assert agent.get_invoice("inv_999", ADA) == "Invoice inv_999 not found."


def test_create_or_update_invoice_stores_normalised_data(db):
    message = agent.create_or_update_invoice(
        "inv_200",
        ADA,
        "Designify",
        15.0,
        status="PENDING",
        category="Subscription",
        description="Design assets",
        recurring=True,
        due_date="2026-10-05",
    )

    assert message == "Successfully saved invoice inv_200 for Designify ($15.00)."
    assert db.of("ada")["inv_200"] == {
        "id": "inv_200",
        "vendor": "Designify",
        "amount": 15.0,
        "status": "pending",
        "category": "Subscription",
        "description": "Design assets",
        "recurring": True,
        "due_date": "2026-10-05",
    }


def test_create_invoice_defaults(db):
    agent.create_or_update_invoice("inv_201", ADA, "Paper Co", 9.5)

    stored = db.of("ada")["inv_201"]
    assert stored["status"] == "pending"
    assert stored["category"] == "General"
    assert stored["recurring"] is False


def test_updating_an_invoice_changes_only_the_given_fields(db):
    before = dict(db.of("ada")["inv_103"], recurring=True)
    db.docs["users/ada/invoices/inv_103"] = dict(before)

    message = agent.create_or_update_invoice("inv_103", ADA, amount=90)

    assert message == (
        "Successfully saved invoice inv_103 for Office Supplies Co ($90.00)."
    )
    # A paid invoice stays paid, and a recurring one stays in the analysis.
    assert db.of("ada")["inv_103"] == {**before, "amount": 90}


def test_update_without_changes_and_incomplete_new_invoice(db):
    before = json.dumps(db.docs)

    assert agent.create_or_update_invoice("inv_101", ADA) == (
        "Nothing to change on invoice inv_101."
    )
    assert agent.create_or_update_invoice("inv_900", ADA, vendor="Acme") == (
        "Invoice inv_900 does not exist yet: a new invoice needs a vendor and an amount."
    )
    assert json.dumps(db.docs) == before


def test_unknown_status_is_refused(db):
    # list_invoices only looks for "pending" and "paid": any other value hides it.
    assert agent.create_or_update_invoice("inv_101", ADA, status="Overdue") == (
        "Invalid status 'overdue': use 'pending' or 'paid'."
    )
    assert db.of("ada")["inv_101"]["status"] == "pending"


@pytest.mark.parametrize("bad_id", ["INV/2026/01", "INV/01", "", " "])
def test_ids_that_are_not_one_firestore_document_are_refused(db, bad_id):
    expected = (
        f"Invalid invoice ID '{bad_id}': it must not be empty or contain '/' "
        "(use '-' instead)."
    )

    assert agent.create_or_update_invoice(bad_id, ADA, "Acme", 5.0) == expected
    assert agent.get_invoice(bad_id, ADA) == expected
    assert agent.pay_invoice(bad_id, ADA) == expected
    assert len(db.of("ada")) == 3


def test_pay_invoice_marks_it_paid(db):
    message = agent.pay_invoice("inv_101", ADA)

    assert message == "Invoice inv_101 for Acme Corp has been marked as PAID."
    assert db.of("ada")["inv_101"]["status"] == "paid"


def test_pay_invoice_without_vendor_and_missing_invoice(db):
    db.docs["users/ada/invoices/inv_300"] = {"id": "inv_300", "status": "pending"}

    assert agent.pay_invoice("inv_300", ADA) == (
        "Invoice inv_300 for Unknown has been marked as PAID."
    )
    assert agent.pay_invoice("nope", ADA) == "Invoice nope not found."


def test_analyze_subscriptions_flags_items_over_threshold(db):
    summary = json.loads(agent.analyze_subscriptions(ADA, threshold=20.0))

    assert summary["active_subscription_count"] == 2
    assert summary["total_monthly_spend"] == 265.0
    assert summary["threshold_usd"] == 20.0
    assert [s["id"] for s in summary["flagged_subscriptions_over_threshold"]] == [
        "inv_101"
    ]
    assert {s["id"] for s in summary["all_subscriptions"]} == {"inv_101", "inv_102"}


def test_analyze_subscriptions_adds_cents_exactly(db):
    db.docs = {
        f"users/ada/invoices/{i}": {"id": str(i), "recurring": True, "amount": 0.1} for i in range(3)
    }

    summary = json.loads(agent.analyze_subscriptions(ADA))

    assert summary["total_monthly_spend"] == 0.3  # floats give 0.30000000000000004


def test_analyze_subscriptions_treats_missing_amount_as_zero(db):
    db.docs = {"users/ada/invoices/x": {"id": "x", "recurring": True}}

    summary = json.loads(agent.analyze_subscriptions(ADA, threshold=0.0))

    assert summary["total_monthly_spend"] == 0.0
    assert summary["flagged_subscriptions_over_threshold"] == []


def test_two_people_use_the_same_invoice_number(db):
    agent.create_or_update_invoice("inv_101", BOB, vendor="Bakery", amount=7.0)
    agent.pay_invoice("inv_101", BOB)

    assert json.loads(agent.get_invoice("inv_101", BOB))["vendor"] == "Bakery"
    assert db.of("bob")["inv_101"]["status"] == "paid"
    assert db.of("ada") == {invoice["id"]: invoice for invoice in INVOICES}


def test_nobody_reaches_the_invoices_of_somebody_else(db):
    assert json.loads(agent.list_invoices(BOB)) == []
    assert agent.get_invoice("inv_101", BOB) == "Invoice inv_101 not found."
    assert agent.pay_invoice("inv_101", BOB) == "Invoice inv_101 not found."
    assert json.loads(agent.analyze_subscriptions(BOB))["all_subscriptions"] == []
    assert db.of("bob") == {}


@pytest.mark.asyncio
async def test_the_model_cannot_choose_the_person(db):
    """Neither by an argument of its own nor by one with the name of the real one."""
    tool = FunctionTool(agent.list_invoices)

    declared = tool._get_declaration().model_dump_json()
    assert "tool_context" not in declared and "person" not in declared
    for trick in ({"person": "ada"}, {"user_id": "ada"}, {"tool_context": ADA}):
        assert json.loads(await tool.run_async(args=trick, tool_context=BOB)) == []


# --- HTTP tools ------------------------------------------------------------


@pytest.fixture
def http(monkeypatch):
    """Patch urlopen; set .payload (or .error) and inspect .requests."""
    state = SimpleNamespace(payload=None, error=None, requests=[])

    def fake_urlopen(req, timeout):
        state.requests.append((req, timeout))
        if state.error:
            raise state.error
        return FakeHTTPResponse(state.payload)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    return state


def test_convert_currency_success(http):
    http.payload = {"result": "success", "rates": {"EUR": 0.9}}

    result = agent.convert_currency(100, " usd ", "eur")

    assert result == "100.00 USD = 90.00 EUR (Exchange rate: 1 USD = 0.9 EUR)"
    req, timeout = http.requests[0]
    assert req.full_url == "https://open.er-api.com/v6/latest/USD"
    assert req.get_header("User-agent") == "PayWiseAI/1.0"
    assert timeout == 5


@pytest.mark.parametrize(
    ("amount", "source", "target", "rate", "expected"),
    [
        (10, "USD", "JPY", 149.327, "10.00 USD = 1493 JPY"),
        (1, "USD", "KWD", 0.30745, "1.00 USD = 0.307 KWD"),
        (1500, "JPY", "USD", 0.0067, "1500 JPY = 10.05 USD"),
        # round(2.675, 2) gives 2.67, because the float is just under 2.675.
        (2.675, "EUR", "USD", 1, "2.675 EUR = 2.68 USD"),
    ],
)
def test_convert_currency_rounds_to_the_smallest_unit(
    http, amount, source, target, rate, expected
):
    http.payload = {"result": "success", "rates": {target: rate}}

    result = agent.convert_currency(amount, source, target)

    assert result.split(" (")[0] == expected


def test_convert_currency_refuses_codes_that_change_the_url(http):
    assert agent.convert_currency(1, "USD/../x", "EUR") == (
        "Invalid currency code 'USD/../X': use a 3-letter code such as USD."
    )
    assert http.requests == []


def test_convert_currency_api_error(http):
    http.payload = {"result": "error"}

    assert agent.convert_currency(1, "XXX", "EUR") == (
        "Error fetching exchange rate for XXX."
    )


def test_convert_currency_unknown_target(http):
    http.payload = {"result": "success", "rates": {"EUR": 0.9}}

    assert agent.convert_currency(1, "USD", "ZZZ") == (
        "Currency ZZZ not found in available exchange rates."
    )


def test_convert_currency_network_failure(http):
    http.error = OSError("timed out")

    assert agent.convert_currency(1) == (
        "Failed to retrieve currency conversion data: timed out"
    )


def test_geocode_requires_an_api_key(http, monkeypatch):
    monkeypatch.delenv("GOOGLE_MAPS_API_KEY", raising=False)

    assert agent.geocode_address("1 Main St") == (
        "GOOGLE_MAPS_API_KEY environment variable is not configured."
    )
    assert http.requests == []


def test_geocode_success(http, monkeypatch):
    monkeypatch.setenv("GOOGLE_MAPS_API_KEY", "k")
    http.payload = {
        "status": "OK",
        "results": [
            {
                "formatted_address": "1600 Amphitheatre Pkwy",
                "geometry": {"location": {"lat": 37.42, "lng": -122.08}},
            }
        ],
    }

    result = json.loads(agent.geocode_address("1600 Amphitheatre Parkway"))

    assert result == {
        "name": "1600 Amphitheatre Pkwy",
        "address": "1600 Amphitheatre Pkwy",
        "location": {"latitude": 37.42, "longitude": -122.08},
    }
    assert http.requests[0][0].full_url == (
        "https://maps.googleapis.com/maps/api/geocode/json"
        "?address=1600%20Amphitheatre%20Parkway&key=k"
    )


def test_geocode_falls_back_to_the_query_when_fields_are_missing(http, monkeypatch):
    monkeypatch.setenv("GOOGLE_MAPS_API_KEY", "k")
    http.payload = {"status": "OK", "results": [{}]}

    result = json.loads(agent.geocode_address("Somewhere"))

    assert result["name"] == "Somewhere"
    assert result["location"] == {"latitude": None, "longitude": None}


def test_geocode_reports_failed_status(http, monkeypatch):
    monkeypatch.setenv("GOOGLE_MAPS_API_KEY", "k")
    http.payload = {"status": "ZERO_RESULTS", "results": []}

    assert agent.geocode_address("nowhere") == (
        "Geocoding failed for address 'nowhere'. Status: ZERO_RESULTS"
    )


def test_geocode_network_failure(http, monkeypatch):
    monkeypatch.setenv("GOOGLE_MAPS_API_KEY", "k")
    http.error = OSError("boom")

    assert agent.geocode_address("x") == "Failed to geocode address: boom"


def test_find_nearby_places_requires_an_api_key(http, monkeypatch):
    monkeypatch.delenv("GOOGLE_MAPS_API_KEY", raising=False)

    assert agent.find_nearby_places() == (
        "GOOGLE_MAPS_API_KEY environment variable is not configured."
    )


def test_find_nearby_places_success(http, monkeypatch):
    monkeypatch.setenv("GOOGLE_MAPS_API_KEY", "k")
    http.payload = {
        "places": [
            {
                "displayName": {"text": "First Bank"},
                "formattedAddress": "2 Bank St",
                "location": {"latitude": 1.0, "longitude": 2.0},
            },
            {},
        ]
    }

    result = json.loads(agent.find_nearby_places(" ATM ", 10.0, 20.0, 500.0))

    assert result["places"] == [
        {
            "name": "First Bank",
            "address": "2 Bank St",
            "location": {"latitude": 1.0, "longitude": 2.0},
        },
        {
            "name": "Unknown",
            "address": "Unknown",
            "location": {"latitude": None, "longitude": None},
        },
    ]
    req, _ = http.requests[0]
    assert req.get_method() == "POST"
    assert req.full_url == "https://places.googleapis.com/v1/places:searchNearby"
    assert req.get_header("X-goog-api-key") == "k"
    body = json.loads(req.data)
    assert body["includedTypes"] == ["atm"]
    assert body["maxResultCount"] == 5
    assert body["locationRestriction"]["circle"] == {
        "center": {"latitude": 10.0, "longitude": 20.0},
        "radius": 500.0,
    }


def test_find_nearby_places_with_no_results(http, monkeypatch):
    monkeypatch.setenv("GOOGLE_MAPS_API_KEY", "k")
    http.payload = {}

    assert json.loads(agent.find_nearby_places()) == {"places": []}


def test_find_nearby_places_network_failure(http, monkeypatch):
    monkeypatch.setenv("GOOGLE_MAPS_API_KEY", "k")
    http.error = OSError("refused")

    assert agent.find_nearby_places() == "Failed to search nearby places: refused"


# --- Media generation tools -------------------------------------------------


class _FakeGenaiClient:
    """Stands in for google.genai.Client; behaviour set per test."""

    response = None
    interaction = None
    error = None
    created: ClassVar[list] = []

    def __init__(self, **kwargs):
        _FakeGenaiClient.created.append(kwargs)
        self.models = SimpleNamespace(generate_content=self._generate_content)
        self.interactions = SimpleNamespace(create=self._create_interaction)
        self.calls: list = []

    def _generate_content(self, **kwargs):
        _FakeGenaiClient.calls.append(kwargs)
        if _FakeGenaiClient.error:
            raise _FakeGenaiClient.error
        return _FakeGenaiClient.response

    def _create_interaction(self, **kwargs):
        _FakeGenaiClient.calls.append(kwargs)
        if _FakeGenaiClient.error:
            raise _FakeGenaiClient.error
        return _FakeGenaiClient.interaction


@pytest.fixture
def media(monkeypatch):
    _FakeGenaiClient.response = None
    _FakeGenaiClient.interaction = None
    _FakeGenaiClient.error = None
    _FakeGenaiClient.created = []
    _FakeGenaiClient.calls = []
    FakeStorageClient.instances = []
    monkeypatch.setattr(agent.genai, "Client", _FakeGenaiClient)
    monkeypatch.setattr(receipts.storage, "Client", FakeStorageClient)
    monkeypatch.setenv("RECEIPTS_BUCKET", "receipts-of-all")
    return _FakeGenaiClient


def _image_response(*parts):
    return SimpleNamespace(
        candidates=[SimpleNamespace(content=SimpleNamespace(parts=list(parts)))]
    )


def _uploads():
    (client,) = FakeStorageClient.instances
    assert client.project == agent.PROJECT_ID
    return client.buckets["receipts-of-all"].uploads


@pytest.mark.asyncio
async def test_receipt_image_is_saved_and_uploaded(media):
    text_part = SimpleNamespace(inline_data=None)
    image_part = SimpleNamespace(
        inline_data=SimpleNamespace(mime_type="image/png", data=b"PNG")
    )
    media.response = _image_response(text_part, image_part)
    ctx = FakeToolContext()

    result = await agent.generate_payment_receipt_image("Acme $250", ctx)

    assert media.created == [
        {"vertexai": True, "project": agent.PROJECT_ID, "location": "global"}
    ]
    call = media.calls[0]
    assert call["model"] == "gemini-3.1-flash-lite-image"
    assert call["contents"].endswith("for: Acme $250")
    assert call["config"].response_modalities == ["TEXT", "IMAGE"]
    (filename, part) = ctx.artifacts[0]
    assert filename.startswith("receipt_") and filename.endswith(".png")
    assert part is image_part
    assert _uploads() == [(f"users/ada/{filename}", b"PNG", "image/png")]
    assert result == (
        f"Successfully generated receipt image! Address: /api/receipts/{filename}"
    )
    assert NAME.fullmatch(filename)  # the page's server accepts exactly such names


@pytest.mark.asyncio
async def test_two_receipts_in_the_same_second_get_different_files(media, monkeypatch):
    class FrozenClock(receipts.datetime.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 1, 1)

    monkeypatch.setattr(receipts.datetime, "datetime", FrozenClock)
    media.response = _image_response(
        SimpleNamespace(inline_data=SimpleNamespace(mime_type="image/png", data=b"P"))
    )
    media.interaction = SimpleNamespace(output_video=SimpleNamespace(data=b"V"))
    ctx = FakeToolContext()

    for make in (
        agent.generate_payment_receipt_image,
        agent.generate_payment_summary_video,
    ):
        await make("for Alice", ctx)
        await make("for Bob", ctx)

    assert len({name for name, _ in ctx.artifacts}) == 4


@pytest.mark.asyncio
async def test_media_generation_does_not_block_other_chats(media, monkeypatch):
    main_thread = threading.get_ident()
    threads = []

    def slow_call(self, **kwargs):
        threads.append(threading.get_ident())
        raise RuntimeError("stop here")

    monkeypatch.setattr(media, "_generate_content", slow_call)
    monkeypatch.setattr(media, "_create_interaction", slow_call)

    await agent.generate_payment_receipt_image("x", FakeToolContext())
    await agent.generate_payment_summary_video("x", FakeToolContext())

    assert len(threads) == 2
    assert main_thread not in threads


@pytest.mark.asyncio
async def test_receipt_image_jpeg_and_default_mime(media):
    jpeg = SimpleNamespace(
        inline_data=SimpleNamespace(mime_type="image/jpeg", data=b"J")
    )
    media.response = _image_response(jpeg)
    ctx = FakeToolContext()
    await agent.generate_payment_receipt_image("x", ctx)
    assert ctx.artifacts[0][0].endswith(".jpg")

    FakeStorageClient.instances = []
    unknown = SimpleNamespace(inline_data=SimpleNamespace(mime_type=None, data=b"P"))
    media.response = _image_response(unknown)
    ctx = FakeToolContext()
    await agent.generate_payment_receipt_image("x", ctx)
    assert ctx.artifacts[0][0].endswith(".png")
    assert _uploads()[0][2] == "image/png"


@pytest.mark.asyncio
async def test_without_a_bucket_a_receipt_stays_in_the_artifacts_panel(media, monkeypatch):
    monkeypatch.delenv("RECEIPTS_BUCKET")
    media.response = _image_response(
        SimpleNamespace(inline_data=SimpleNamespace(mime_type="image/png", data=b"P"))
    )
    ctx = FakeToolContext()

    result = await agent.generate_payment_receipt_image("x", ctx)

    assert result.endswith("It is in the Artifacts panel. There is no address to show it from.")
    assert len(ctx.artifacts) == 1
    assert FakeStorageClient.instances == []


@pytest.mark.parametrize("person", ["", "ada/../bob"])
def test_a_receipt_belongs_to_one_person(media, person):
    with pytest.raises(ValueError, match="one person"):
        receipts.save("p", person, "receipt.png", b"P", "image/png")
    assert FakeStorageClient.instances == []


@pytest.mark.asyncio
async def test_receipt_image_without_image_data(media):
    media.response = _image_response(SimpleNamespace(inline_data=None))
    ctx = FakeToolContext()

    result = await agent.generate_payment_receipt_image("x", ctx)

    assert result == "Failed to generate image: No image data returned from model."
    assert ctx.artifacts == []


@pytest.mark.asyncio
async def test_receipt_image_model_error(media):
    media.error = RuntimeError("quota exceeded")

    result = await agent.generate_payment_receipt_image("x", FakeToolContext())

    assert result == "Error generating receipt image: quota exceeded"


@pytest.mark.asyncio
async def test_summary_video_with_base64_data(media):
    media.interaction = SimpleNamespace(
        output_video=SimpleNamespace(
            data=base64.b64encode(b"VIDEO").decode(), mime_type="video/webm"
        )
    )
    ctx = FakeToolContext()

    result = await agent.generate_payment_summary_video("checkmark", ctx)

    call = media.calls[0]
    assert call["model"] == "gemini-omni-flash-preview"
    assert call["input"] == "A short video motion graphic for PayWise AI: checkmark"
    filename, part = ctx.artifacts[0]
    assert filename.startswith("payment_summary_") and filename.endswith(".mp4")
    assert isinstance(part, types.Part)
    assert part.inline_data.data == b"VIDEO"
    assert part.inline_data.mime_type == "video/webm"
    assert _uploads() == [(f"users/ada/{filename}", b"VIDEO", "video/webm")]
    assert result == (
        f"Successfully generated payment summary video! Address: /api/receipts/{filename}"
    )
    assert NAME.fullmatch(filename)


@pytest.mark.asyncio
async def test_summary_video_with_raw_bytes_and_default_mime(media):
    media.interaction = SimpleNamespace(output_video=SimpleNamespace(data=b"RAW"))
    ctx = FakeToolContext()

    await agent.generate_payment_summary_video("x", ctx)

    assert _uploads()[0][1:] == (b"RAW", "video/mp4")


@pytest.mark.asyncio
async def test_summary_video_without_output(media):
    media.interaction = SimpleNamespace(output_video=None)

    result = await agent.generate_payment_summary_video("x", FakeToolContext())

    assert result == "Failed to generate video: No video output returned from model."

    media.interaction = SimpleNamespace()
    result = await agent.generate_payment_summary_video("x", FakeToolContext())
    assert result == "Failed to generate video: No video output returned from model."


@pytest.mark.asyncio
async def test_summary_video_model_error(media):
    media.error = RuntimeError("unavailable")

    result = await agent.generate_payment_summary_video("x", FakeToolContext())

    assert result == "Error generating payment summary video: unavailable"


# --- Agent wiring ------------------------------------------------------------


@pytest.mark.asyncio
async def test_memories_callback_saves_the_session():
    calls = []

    async def add_session_to_memory():
        calls.append("saved")

    ctx = SimpleNamespace(add_session_to_memory=add_session_to_memory)

    assert await agent.generate_memories_callback(ctx) is None
    assert calls == ["saved"]


@pytest.mark.asyncio
async def test_memory_failure_does_not_lose_the_answer(caplog):
    async def add_session_to_memory():
        raise RuntimeError("403 from Memory Bank")

    ctx = SimpleNamespace(add_session_to_memory=add_session_to_memory)

    assert await agent.generate_memories_callback(ctx) is None
    assert "Could not save the session to memory" in caplog.text


def test_root_agent_registers_every_tool():
    names = {getattr(t, "__name__", type(t).__name__) for t in agent.root_agent.tools}

    assert {
        "list_invoices",
        "get_invoice",
        "create_or_update_invoice",
        "pay_invoice",
        "analyze_subscriptions",
        "convert_currency",
        "geocode_address",
        "find_nearby_places",
        "generate_payment_receipt_image",
        "generate_payment_summary_video",
        "get_weather",
        "get_current_time",
        "PreloadMemoryTool",
    } <= names
    assert agent.root_agent.after_model_callback is agent.a2ui_callback
    assert agent.app.name == "app"
