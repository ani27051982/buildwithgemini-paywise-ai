# ruff: noqa
# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import asyncio
import base64
import datetime
import json
import logging
import os
import urllib.parse
import urllib.request
import uuid
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

from a2ui.basic_catalog.provider import BasicCatalog
from a2ui.schema.manager import A2uiSchemaManager
from google import genai
from google.adk.agents import Agent
from google.adk.agents.callback_context import CallbackContext
from google.adk.apps import App
from google.adk.code_executors import AgentEngineSandboxCodeExecutor
from google.adk.models import Gemini
from google.adk.tools import ToolContext
from google.adk.tools.preload_memory_tool import PreloadMemoryTool
from google.cloud import firestore, storage
from google.genai import types

from .a2ui_utils import a2ui_callback

# Hardcoded project ID as required by Agent Platform (do NOT read from google.auth.default() or GOOGLE_CLOUD_PROJECT)
PROJECT_ID = "qwiklabs-gcp-02-b75a471b60ce"
BUCKET_NAME = "paywise-ai-public-qwiklabs-gcp-02-b75a471b60ce"
AGENT_ENGINE_RESOURCE_NAME = (
    "projects/323576501943/locations/us-central1/reasoningEngines/3834168020113031168"
)

os.environ["GOOGLE_GENAI_USE_VERTEXAI"] = "true"

logger = logging.getLogger(__name__)

# ISO 4217 currencies whose smallest unit is not 1/100. All others use 2 decimals.
_NO_CENTS = frozenset(
    "BIF CLP DJF GNF ISK JPY KMF KRW PYG RWF UGX UYI VND VUV XAF XOF XPF".split()
)
_THREE_DECIMALS = frozenset("BHD IQD JOD KWD LYD OMR TND".split())


def _get_firestore_client() -> firestore.Client:
    return firestore.Client(project=PROJECT_ID)


def _invoice_id_error(invoice_id: str) -> str:
    """Returns why an invoice ID can't be a Firestore document ID, or "" if it can.

    A "/" would address a nested collection: the invoice would be saved where
    list_invoices never finds it, or the call would raise.
    """
    if not invoice_id.strip() or "/" in invoice_id:
        return f"Invalid invoice ID '{invoice_id}': it must not be empty or contain '/' (use '-' instead)."
    return ""


def _currency_decimals(currency: str) -> int:
    if currency in _NO_CENTS:
        return 0
    return 3 if currency in _THREE_DECIMALS else 2


def _round_money(amount: Decimal, currency: str) -> Decimal:
    """Rounds to the currency's smallest unit, halves up."""
    return amount.quantize(Decimal(1).scaleb(-_currency_decimals(currency)), ROUND_HALF_UP)


def _new_media_filename(prefix: str, ext: str) -> str:
    """Unique, unguessable name: the bucket is public and shared by all users."""
    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    return f"{prefix}_{timestamp}_{uuid.uuid4().hex}.{ext}"


def list_invoices(status: str = "", category: str = "") -> str:
    """Lists invoices from the Firestore database, optionally filtering by status or category.

    Args:
        status: Optional filter for status (e.g. 'pending' or 'paid').
        category: Optional filter for category (e.g. 'Subscription', 'Software', 'Infrastructure', 'Supplies').

    Returns:
        A JSON string containing the list of matching invoices.
    """
    db = _get_firestore_client()
    query = db.collection("invoices")
    if status:
        query = query.where("status", "==", status.lower())
    if category:
        query = query.where("category", "==", category)

    docs = query.stream()
    results = [doc.to_dict() for doc in docs]
    return json.dumps(results, indent=2)


def get_invoice(invoice_id: str) -> str:
    """Gets details for a specific invoice by its ID.

    Args:
        invoice_id: The ID of the invoice (e.g. 'inv_101').

    Returns:
        A JSON string with the invoice details or an error message if not found.
    """
    if error := _invoice_id_error(invoice_id):
        return error
    db = _get_firestore_client()
    doc_ref = db.collection("invoices").document(invoice_id)
    doc = doc_ref.get()
    if doc.exists:
        return json.dumps(doc.to_dict(), indent=2)
    return f"Invoice {invoice_id} not found."


def create_or_update_invoice(
    invoice_id: str,
    vendor: str | None = None,
    amount: float | None = None,
    status: str | None = None,
    category: str | None = None,
    description: str | None = None,
    recurring: bool | None = None,
    due_date: str | None = None,
) -> str:
    """Creates an invoice in the Firestore database, or updates an existing one.

    When the invoice already exists, only the fields you pass are changed; all
    others keep their stored value. A new invoice needs at least vendor and amount.

    Args:
        invoice_id: Unique invoice ID (e.g. 'inv_105').
        vendor: Vendor name (e.g. 'Acme Corp'). Required for a new invoice.
        amount: Invoice amount as a float (e.g. 150.00). Required for a new invoice.
        status: Payment status ('pending' or 'paid'). New invoices default to 'pending'.
        category: Category (e.g. 'Subscription', 'Software', 'Infrastructure', 'Supplies'). New invoices default to 'General'.
        description: Short description of the invoice.
        recurring: True if this is a recurring subscription charge.
        due_date: Due date string (YYYY-MM-DD).

    Returns:
        A success message confirming creation or update, or an error message.
    """
    if error := _invoice_id_error(invoice_id):
        return error
    if status is not None:
        status = status.lower()
        if status not in ("pending", "paid"):
            return f"Invalid status '{status}': use 'pending' or 'paid'."

    given = {
        "vendor": vendor,
        "amount": amount,
        "status": status,
        "category": category,
        "description": description,
        "recurring": recurring,
        "due_date": due_date,
    }
    changes = {field: value for field, value in given.items() if value is not None}

    db = _get_firestore_client()
    doc_ref = db.collection("invoices").document(invoice_id)
    doc = doc_ref.get()
    if doc.exists:
        if not changes:
            return f"Nothing to change on invoice {invoice_id}."
        doc_ref.update(changes)
        invoice_data = {**doc.to_dict(), **changes}
    else:
        if vendor is None or amount is None:
            return f"Invoice {invoice_id} does not exist yet: a new invoice needs a vendor and an amount."
        invoice_data = {
            "id": invoice_id,
            "status": "pending",
            "category": "General",
            "description": "",
            "recurring": False,
            "due_date": "",
            **changes,
        }
        doc_ref.set(invoice_data)

    saved_amount = float(invoice_data.get("amount") or 0)
    return f"Successfully saved invoice {invoice_id} for {invoice_data.get('vendor', 'Unknown')} (${saved_amount:.2f})."


def pay_invoice(invoice_id: str) -> str:
    """Marks an invoice as paid in the Firestore database.

    Args:
        invoice_id: The ID of the invoice to pay (e.g. 'inv_101').

    Returns:
        A confirmation message if paid, or an error if not found.
    """
    if error := _invoice_id_error(invoice_id):
        return error
    db = _get_firestore_client()
    doc_ref = db.collection("invoices").document(invoice_id)
    doc = doc_ref.get()
    if not doc.exists:
        return f"Invoice {invoice_id} not found."

    doc_ref.update({"status": "paid"})
    return f"Invoice {invoice_id} for {doc.to_dict().get('vendor', 'Unknown')} has been marked as PAID."


def analyze_subscriptions(threshold: float = 20.0) -> str:
    """Analyzes active recurring subscriptions from Firestore and flags items exceeding a price threshold.

    Args:
        threshold: The cost threshold in USD to flag high-cost recurring subscriptions (default is 20.0).

    Returns:
        A JSON string summarizing recurring subscriptions, flagged items over the threshold, and total monthly spend.
    """
    db = _get_firestore_client()
    docs = db.collection("invoices").where("recurring", "==", True).stream()

    subscriptions = []
    flagged = []
    total_spend = Decimal(0)  # exact cents, no float drift

    for doc in docs:
        data = doc.to_dict()
        subscriptions.append(data)
        amount = float(data.get("amount", 0.0))
        total_spend += Decimal(str(amount))
        if amount > threshold:
            flagged.append(data)

    summary = {
        "active_subscription_count": len(subscriptions),
        "total_monthly_spend": float(total_spend),
        "threshold_usd": threshold,
        "flagged_subscriptions_over_threshold": flagged,
        "all_subscriptions": subscriptions,
    }
    return json.dumps(summary, indent=2)


def convert_currency(amount: float, from_currency: str = "USD", to_currency: str = "EUR") -> str:
    """Converts an amount from one fiat currency to another using ExchangeRate-API's open rates, which are updated once a day.

    Args:
        amount: The monetary amount to convert (e.g. 100.0).
        from_currency: 3-letter currency code to convert from (default 'USD').
        to_currency: 3-letter currency code to convert to (default 'EUR').

    Returns:
        A formatted summary string with the converted amount and current exchange rate.
    """
    from_curr = from_currency.upper().strip()
    to_curr = to_currency.upper().strip()
    for code in (from_curr, to_curr):
        if not (len(code) == 3 and code.isascii() and code.isalpha()):
            return f"Invalid currency code '{code}': use a 3-letter code such as USD."
    url = f"https://open.er-api.com/v6/latest/{from_curr}"

    try:
        req = urllib.request.Request(url, headers={"User-Agent": "PayWiseAI/1.0"})
        with urllib.request.urlopen(req, timeout=5) as response:
            data = json.loads(response.read().decode())

        if data.get("result") != "success":
            return f"Error fetching exchange rate for {from_curr}."

        rates = data.get("rates", {})
        if to_curr not in rates:
            return f"Currency {to_curr} not found in available exchange rates."

        rate = rates[to_curr]
        exact_amount = Decimal(str(amount))
        converted = _round_money(exact_amount * Decimal(str(rate)), to_curr)
        # Show the amount as given: rounded only when that doesn't change it.
        shown_amount = _round_money(exact_amount, from_curr)
        if shown_amount != exact_amount:
            shown_amount = exact_amount
        return (
            f"{shown_amount:f} {from_curr} = {converted:f} {to_curr} "
            f"(Exchange rate: 1 {from_curr} = {rate} {to_curr})"
        )
    except Exception as e:
        return f"Failed to retrieve currency conversion data: {str(e)}"


def geocode_address(address: str) -> str:
    """Converts a street address into geographic coordinates (latitude and longitude) using Google Geocoding API.

    Args:
        address: The physical street address or place name to geocode.

    Returns:
        A JSON string containing the formatted address, latitude, and longitude.
    """
    api_key = os.environ.get("GOOGLE_MAPS_API_KEY", "")
    if not api_key:
        return "GOOGLE_MAPS_API_KEY environment variable is not configured."

    encoded_address = urllib.parse.quote(address)
    url = f"https://maps.googleapis.com/maps/api/geocode/json?address={encoded_address}&key={api_key}"

    try:
        req = urllib.request.Request(url)
        with urllib.request.urlopen(req, timeout=5) as response:
            data = json.loads(response.read().decode())

        if data.get("status") != "OK" or not data.get("results"):
            return f"Geocoding failed for address '{address}'. Status: {data.get('status')}"

        result = data["results"][0]
        formatted_address = result.get("formatted_address", address)
        location = result.get("geometry", {}).get("location", {})

        return json.dumps({
            "name": formatted_address,
            "address": formatted_address,
            "location": {
                "latitude": location.get("lat"),
                "longitude": location.get("lng"),
            },
        }, indent=2)
    except Exception as e:
        return f"Failed to geocode address: {str(e)}"


def find_nearby_places(
    place_type: str = "bank",
    latitude: float = 37.422,
    longitude: float = -122.084,
    radius_meters: float = 5000.0,
) -> str:
    """Finds nearby places of a given type around a location using Google Places API (New).

    Args:
        place_type: Type of place to search for (e.g. 'bank', 'atm', 'restaurant', 'store').
        latitude: Latitude of the center location (default is 37.422).
        longitude: Longitude of the center location (default is -122.084).
        radius_meters: Search radius in meters (default is 5000.0).

    Returns:
        A JSON string containing matching nearby places with name, formatted address, and location.
    """
    api_key = os.environ.get("GOOGLE_MAPS_API_KEY", "")
    if not api_key:
        return "GOOGLE_MAPS_API_KEY environment variable is not configured."

    url = "https://places.googleapis.com/v1/places:searchNearby"
    headers = {
        "Content-Type": "application/json",
        "X-Goog-Api-Key": api_key,
        "X-Goog-FieldMask": "places.displayName,places.formattedAddress,places.location",
    }
    payload = json.dumps({
        "includedTypes": [place_type.lower().strip()],
        "maxResultCount": 5,
        "locationRestriction": {
            "circle": {
                "center": {
                    "latitude": latitude,
                    "longitude": longitude,
                },
                "radius": radius_meters,
            }
        },
    }).encode("utf-8")

    try:
        req = urllib.request.Request(url, data=payload, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=5) as response:
            data = json.loads(response.read().decode())

        places = []
        for p in data.get("places", []):
            display_name = p.get("displayName", {}).get("text", "Unknown")
            address = p.get("formattedAddress", "Unknown")
            loc = p.get("location", {})
            places.append({
                "name": display_name,
                "address": address,
                "location": {
                    "latitude": loc.get("latitude"),
                    "longitude": loc.get("longitude"),
                },
            })

        return json.dumps({"places": places}, indent=2)
    except Exception as e:
        return f"Failed to search nearby places: {str(e)}"


async def generate_payment_receipt_image(description: str, tool_context: ToolContext) -> str:
    """Generates a visual payment receipt image for an expense or invoice using gemini-3.1-flash-lite-image in global region, saves it as a Playground artifact, and uploads it to public Cloud Storage.

    Args:
        description: Description of the payment or receipt to generate (e.g., 'Acme Corp SaaS invoice payment receipt of $250').

    Returns:
        The public HTTPS URL of the uploaded image in Cloud Storage.
    """
    client = genai.Client(vertexai=True, project=PROJECT_ID, location="global")
    prompt = f"Generate a clean, high-quality professional digital payment receipt graphic for: {description}"

    try:
        # In a thread: the call takes seconds and would block all other chats.
        response = await asyncio.to_thread(
            client.models.generate_content,
            model="gemini-3.1-flash-lite-image",
            contents=prompt,
            config=types.GenerateContentConfig(
                response_modalities=["TEXT", "IMAGE"],
            ),
        )

        image_part = None
        for part in response.candidates[0].content.parts:
            if part.inline_data:
                image_part = part
                break

        if not image_part:
            return "Failed to generate image: No image data returned from model."

        mime_type = image_part.inline_data.mime_type or "image/png"
        ext = "png" if "png" in mime_type else "jpg"
        filename = _new_media_filename("receipt", ext)

        # 1. Save artifact to Playground's Artifacts panel via ToolContext
        await tool_context.save_artifact(filename, image_part)

        # 2. Upload image bytes directly to public GCS bucket (no local file writing)
        image_bytes = image_part.inline_data.data
        storage_client = storage.Client(project=PROJECT_ID)
        bucket = storage_client.bucket(BUCKET_NAME)
        blob = bucket.blob(filename)
        await asyncio.to_thread(
            blob.upload_from_string, image_bytes, content_type=mime_type
        )

        public_url = f"https://storage.googleapis.com/{BUCKET_NAME}/{filename}"
        return f"Successfully generated receipt image! Public URL: {public_url}"
    except Exception as e:
        return f"Error generating receipt image: {str(e)}"


async def generate_payment_summary_video(description: str, tool_context: ToolContext) -> str:
    """Generates a short video for a payment summary or financial item using gemini-omni-flash-preview in global region, saves it as a Playground artifact, and uploads it to public Cloud Storage.

    Args:
        description: Description of the video to generate for PayWise AI (e.g., 'A 3-second motion graphic showing an invoice payment checkmark confirmation').

    Returns:
        The public HTTPS URL of the uploaded video in Cloud Storage.
    """
    client = genai.Client(vertexai=True, project=PROJECT_ID, location="global")
    prompt = f"A short video motion graphic for PayWise AI: {description}"

    try:
        # In a thread: the call can take minutes and would block all other chats.
        interaction = await asyncio.to_thread(
            client.interactions.create,
            model="gemini-omni-flash-preview",
            input=prompt,
        )

        if not hasattr(interaction, "output_video") or not interaction.output_video:
            return "Failed to generate video: No video output returned from model."

        data = interaction.output_video.data
        if isinstance(data, str):
            video_bytes = base64.b64decode(data)
        else:
            video_bytes = data

        mime_type = getattr(interaction.output_video, "mime_type", None) or "video/mp4"
        filename = _new_media_filename("payment_summary", "mp4")

        # 1. Save artifact to Playground's Artifacts panel via ToolContext
        video_part = types.Part.from_bytes(data=video_bytes, mime_type=mime_type)
        await tool_context.save_artifact(filename, video_part)

        # 2. Upload video bytes directly to public GCS bucket (no local file writing)
        storage_client = storage.Client(project=PROJECT_ID)
        bucket = storage_client.bucket(BUCKET_NAME)
        blob = bucket.blob(filename)
        await asyncio.to_thread(
            blob.upload_from_string, video_bytes, content_type=mime_type
        )

        public_url = f"https://storage.googleapis.com/{BUCKET_NAME}/{filename}"
        return f"Successfully generated payment summary video! Public URL: {public_url}"
    except Exception as e:
        return f"Error generating payment summary video: {str(e)}"


def get_weather(query: str) -> str:
    """Simulates a web search. Use it get information on weather.

    Args:
        query: A string containing the location to get weather information for.

    Returns:
        A string with the simulated weather information for the queried location.
    """
    if "sf" in query.lower() or "san francisco" in query.lower():
        return "It's 60 degrees and foggy."
    return "It's 90 degrees and sunny."


def get_current_time(query: str) -> str:
    """Simulates getting the current time for a city.

    Args:
        query: The name of the city to get the current time for.

    Returns:
        A string with the current time information.
    """
    if "sf" in query.lower() or "san francisco" in query.lower():
        tz_identifier = "America/Los_Angeles"
    else:
        return f"Sorry, I don't have timezone information for query: {query}."

    tz = ZoneInfo(tz_identifier)
    now = datetime.datetime.now(tz)
    return f"The current time for query {query} is {now.strftime('%Y-%m-%d %H:%M:%S %Z%z')}"


async def generate_memories_callback(callback_context: CallbackContext):
    """Write turn context to Memory Bank after each turn.

    The turn's work (such as a paid invoice) is already done here, so a Memory
    Bank failure is logged and never replaces the user's answer with an error.
    """
    try:
        await callback_context.add_session_to_memory()
    except Exception:
        logger.warning("Could not save the session to memory", exc_info=True)
    return None


code_executor = AgentEngineSandboxCodeExecutor(
    agent_engine_resource_name=AGENT_ENGINE_RESOURCE_NAME
)

schema_manager = A2uiSchemaManager(
    version="0.8",
    catalogs=[BasicCatalog.get_config("0.8")],
)

instruction = schema_manager.generate_system_prompt(
    role_description="You are PayWise AI, an intelligent expense tracking, subscription management, and invoice processing assistant.",
    workflow_description="Analyze the request and return structured UI when appropriate.",
    ui_description=(
        "Keep every surface tiny and flat: ONE Card > ONE Column > a few Text rows. "
        "Never nest a Card inside a Card. "
        "Use ONLY these components: Card, Column, Row, Text, and Image. Do not use "
        "Table or Heading (unsupported), or Buttons, actions, or forms (they do "
        "nothing in adk web). "
        "You may include one Image component, but only when you have a public https "
        "URL for the image (for example the URL an image tool returns after uploading "
        "to a public bucket). Set the Image url to that exact https link, for example "
        '{"Image": {"url": {"literalString": "https://..."}}}. Never point an '
        "Image at a bare filename, an artifact name, or a non-http(s) path. If you do "
        "not have a public URL, add a short Text line noting the image instead. "
        "No markdown in text; use the usageHint property ('h1', 'h2', 'body') for "
        "headings and emphasis. "
        "Output ONLY the raw A2UI JSON array — no prose, and never wrap it in "
        "<a2a_datapart_json> tags or 'kind'/'data'/'metadata' objects. "
        "You have access to a Firestore database of invoices and subscriptions via tools: list_invoices, get_invoice, create_or_update_invoice, pay_invoice, analyze_subscriptions. "
        "You also have access to daily foreign exchange rates via convert_currency, geocoding via geocode_address, nearby place search via find_nearby_places, and receipt image generation via generate_payment_receipt_image. "
        "You have Agent Platform Python code execution enabled via AgentEngineSandboxCodeExecutor to safely run Python scripts and perform complex calculations or data analysis. "
        "You remember user allergies, health/dietary restrictions, payment preferences, and personal facts across sessions. "
        "Whenever a user states an allergy, restriction, or preference, confirm that you have remembered it and respect it in future interactions. "
        "When asked to convert prices or currencies, use convert_currency. "
        "When asked to geocode an address into coordinates, use geocode_address. "
        "When asked to find nearby banks, ATMs, or stores around a location, use find_nearby_places. "
        "When asked to generate a payment receipt or visual graphic for an expense/invoice, use generate_payment_receipt_image. "
        "When asked to generate a payment summary video or animation for an expense or item, use generate_payment_summary_video."
    ),
    include_schema=True,
    include_examples=True,
)

root_agent = Agent(
    name="root_agent",
    model=Gemini(
        model="gemini-flash-latest",
        retry_options=types.HttpRetryOptions(attempts=3),
    ),
    code_executor=code_executor,
    instruction=instruction,
    tools=[
        PreloadMemoryTool(),
        list_invoices,
        get_invoice,
        create_or_update_invoice,
        pay_invoice,
        analyze_subscriptions,
        convert_currency,
        geocode_address,
        find_nearby_places,
        generate_payment_receipt_image,
        generate_payment_summary_video,
        get_weather,
        get_current_time,
    ],
    after_model_callback=a2ui_callback,
    after_agent_callback=generate_memories_callback,
)

app = App(
    root_agent=root_agent,
    name="app",
)
