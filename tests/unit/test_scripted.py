"""The stand-in for Gemini: the sentences it knows and the cards it answers with.

Author: Animesh Kumar Dubey
"""

import json

import pytest
from google.genai import types

from app import scripted
from app.a2ui_utils import _extract_a2ui_messages, _surface_is_renderable


def said(text, role="user"):
    return types.Content(role=role, parts=[types.Part(text=text)])


@pytest.mark.parametrize(
    ("sentence", "tool", "args"),
    [
        ("Show my pending invoices", "list_invoices", {"status": "pending"}),
        ("list all invoices", "list_invoices", {}),
        ("Show invoice inv_101", "get_invoice", {"invoice_id": "inv_101"}),
        ("Mark invoice inv_101 as paid", "pay_invoice", {"invoice_id": "inv_101"}),
        (
            "Add invoice inv_200 from Paper Co for $12.50",
            "create_or_update_invoice",
            {"invoice_id": "inv_200", "vendor": "Paper Co", "amount": 12.5},
        ),
        ("Show active subscriptions over $20", "analyze_subscriptions", {"threshold": 20.0}),
        ("my subscriptions", "analyze_subscriptions", {}),
    ],
)
def test_the_sentences_it_knows(sentence, tool, args):
    call = scripted.reply([said(sentence)]).function_call
    assert (call.name, call.args) == (tool, args)


@pytest.mark.parametrize(
    ("sentence", "tool"),
    [
        ("Generate a payment receipt for Acme", "generate_payment_receipt_image"),
        ("Make a video of it", "generate_payment_summary_video"),
    ],
)
def test_pictures_and_videos_are_described_by_the_whole_sentence(sentence, tool):
    call = scripted.reply([said(sentence)]).function_call
    assert (call.name, call.args) == (tool, {"description": sentence})


def test_other_sentences_get_the_list_of_what_it_knows():
    assert scripted.reply([said("How are you?")]).text == scripted.HELP


def after(tool, answer):
    part = types.Part.from_function_response(name=tool, response={"result": answer})
    return scripted.reply([said("..."), types.Content(role="user", parts=[part])]).text


INVOICE = {"id": "inv_1", "vendor": "Acme", "amount": 5, "status": "paid"}


@pytest.mark.parametrize(
    ("tool", "answer", "shown"),
    [
        ("list_invoices", json.dumps([INVOICE]), "inv_1: Acme, $5.00, paid"),
        ("list_invoices", "[]", "There are none."),
        ("get_invoice", json.dumps(INVOICE), "inv_1: Acme, $5.00, paid"),
        (
            "analyze_subscriptions",
            json.dumps(
                {
                    "total_monthly_spend": 5,
                    "threshold_usd": 2,
                    "flagged_subscriptions_over_threshold": [INVOICE],
                }
            ),
            "$5.00 a month in all",
        ),
        (
            "generate_payment_receipt_image",
            "Successfully generated receipt image! Address: /api/receipts/receipt_1.png",
            "/api/receipts/receipt_1.png",
        ),
    ],
)
def test_answers_of_tools_become_cards_that_can_be_drawn(tool, answer, shown):
    card = after(tool, answer)
    assert shown in card
    assert _surface_is_renderable(_extract_a2ui_messages(card))


def test_other_answers_of_tools_stay_text():
    assert after("get_invoice", "Invoice x not found.") == "Invoice x not found."


def test_it_repeats_what_adk_remembers_of_earlier_chats():
    memory = said(
        "From your previous conversations:\n<PAST_CONVERSATIONS>\n"
        "user: remember that my limit is 500\nroot_agent: I'll keep that in mind.\n"
        "</PAST_CONVERSATIONS>"
    )
    asked = said("What do you remember?")

    assert scripted.reply([memory, asked]).text == "my limit is 500"
    assert scripted.reply([asked, memory]).text == "my limit is 500"
    assert scripted.reply([asked]).text == "Nothing yet."
    assert scripted.reply([said("Remember that I like tea")]).text == "I'll keep that in mind."


@pytest.mark.asyncio
async def test_it_takes_the_place_of_gemini_only_when_asked(monkeypatch):
    assert scripted.model() is None and scripted.client() is None

    monkeypatch.setenv("PAYWISE_OFFLINE", "true")
    model = scripted.model()
    request = scripted.LlmRequest(contents=[said("hello")])
    (answer,) = [a async for a in model.generate_content_async(request)]
    assert answer.content.parts[0].text == scripted.HELP

    client = scripted.client()
    (part,) = client.models.generate_content(model="any").candidates[0].content.parts
    assert part.inline_data.mime_type == "image/png"
    assert part.inline_data.data.startswith(b"\x89PNG\r\n\x1a\n")
    assert client.interactions.create(model="any").output_video is None
