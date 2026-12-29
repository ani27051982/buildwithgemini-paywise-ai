"""Unit tests for the A2UI helpers that make agent output render in adk web."""

import json

from google.adk.models.llm_response import LlmResponse
from google.genai import types

from app.a2ui_utils import (
    _FALLBACK_TEXT,
    _IMAGE_NOTE,
    _extract_a2ui_messages,
    _iter_json_values,
    _sanitize_image_components,
    _surface_is_renderable,
    a2ui_callback,
)

BEGIN = {"beginRendering": {"surfaceId": "s1", "root": "card"}}
UPDATE = {
    "surfaceUpdate": {
        "surfaceId": "s1",
        "components": [
            {"id": "card", "component": {"Card": {"child": "col"}}},
            {
                "id": "col",
                "component": {"Column": {"children": {"explicitList": ["title"]}}},
            },
            {
                "id": "title",
                "component": {"Text": {"text": {"literalString": "Bills"}}},
            },
        ],
    }
}


def _response(text: str) -> LlmResponse:
    return LlmResponse(
        content=types.Content(role="model", parts=[types.Part(text=text)])
    )


def test_iter_json_values_splits_concatenated_objects() -> None:
    values = list(_iter_json_values('{"a": 1} junk {"b": 2}[3]'))
    assert values == [{"a": 1}, {"b": 2}, [3]]


def test_iter_json_values_keeps_valid_prefix_of_broken_input() -> None:
    values = list(_iter_json_values('{"a": 1}{"b": ]'))
    assert values == [{"a": 1}]


def test_extract_handles_fences_tags_and_envelopes() -> None:
    wrapped = json.dumps({"kind": "data", "data": UPDATE})
    text = (
        "```json\n"
        f"[{json.dumps(BEGIN)}]<a2a_datapart_json>{wrapped}</a2a_datapart_json>"
        "\n```"
    )

    messages = _extract_a2ui_messages(text)

    assert messages == [BEGIN, UPDATE]


def test_extract_ignores_non_a2ui_json() -> None:
    assert _extract_a2ui_messages('{"hello": "world"}') == []


def test_sanitize_keeps_only_pictures_of_paywise() -> None:
    messages = [
        {
            "surfaceUpdate": {
                "components": [
                    {
                        "id": "bad",
                        "component": {
                            "Image": {"url": {"literalString": "receipt_1.png"}}
                        },
                    },
                    {
                        "id": "elsewhere",
                        "component": {
                            "Image": {
                                "url": {
                                    "literalString": "https://example.com/a.png?d=/api/receipts/a.png"
                                }
                            }
                        },
                    },
                    {
                        "id": "good",
                        "component": {
                            "Image": {"url": {"literalString": "/api/receipts/a.png"}}
                        },
                    },
                ]
            }
        }
    ]

    _sanitize_image_components(messages)

    bad, elsewhere, good = messages[0]["surfaceUpdate"]["components"]
    assert bad["id"] == "bad"
    assert bad["component"]["Text"]["text"]["literalString"] == _IMAGE_NOTE
    assert elsewhere["component"] == bad["component"]
    assert "Image" in good["component"]


def test_complete_surface_is_renderable() -> None:
    assert _surface_is_renderable([BEGIN, UPDATE]) is True


def test_lone_begin_rendering_is_not_renderable() -> None:
    assert _surface_is_renderable([BEGIN]) is False


def test_dangling_child_reference_is_not_renderable() -> None:
    broken = json.loads(json.dumps(UPDATE))
    broken["surfaceUpdate"]["components"].pop()  # drop "title", still referenced
    assert _surface_is_renderable([BEGIN, broken]) is False


def test_data_model_update_is_always_renderable() -> None:
    assert _surface_is_renderable([{"dataModelUpdate": {"contents": []}}]) is True


def test_callback_leaves_plain_prose_alone() -> None:
    assert a2ui_callback(None, _response("Your bill is due Friday.")) is None


def test_callback_wraps_valid_a2ui_for_adk_web() -> None:
    result = a2ui_callback(None, _response(json.dumps([BEGIN, UPDATE])))

    assert result is not None
    assert result.custom_metadata == {"a2a:response": "true"}
    assert len(result.content.parts) == 2
    blob = result.content.parts[0].inline_data
    assert blob.mime_type == "text/plain"
    assert blob.data.startswith(b"<a2a_datapart_json>")


def test_callback_falls_back_to_text_for_blank_surface() -> None:
    result = a2ui_callback(None, _response(json.dumps([BEGIN])))

    assert result is not None
    assert result.content.parts[0].text == _FALLBACK_TEXT


def test_iter_json_values_ignores_trailing_junk() -> None:
    assert list(_iter_json_values('{"a": 1} trailing words')) == [{"a": 1}]


def test_extract_handles_unterminated_fence_and_skips_scalars() -> None:
    text = "```\n" + json.dumps([1, "x", BEGIN])

    assert _extract_a2ui_messages(text) == [BEGIN]


def test_sanitize_skips_non_component_entries() -> None:
    messages = [
        {"beginRendering": {}},
        {"surfaceUpdate": "not-a-dict"},
        {
            "surfaceUpdate": {
                "components": [
                    "junk",
                    {"id": "t", "component": "not-a-dict"},
                    {"id": "txt", "component": {"Text": {}}},
                    {"id": "img", "component": {"Image": "bad"}},
                ]
            }
        },
    ]

    _sanitize_image_components(messages)

    comps = messages[2]["surfaceUpdate"]["components"]
    assert comps[0] == "junk"
    assert comps[1] == {"id": "t", "component": "not-a-dict"}
    assert comps[2] == {"id": "txt", "component": {"Text": {}}}
    assert comps[3]["component"]["Text"]["text"]["literalString"] == _IMAGE_NOTE


def test_renderability_ignores_malformed_components() -> None:
    update = {
        "surfaceUpdate": {
            "components": [
                "junk",
                {"id": "card", "component": "not-a-dict"},
                {"component": {"Card": "not-a-dict", "Column": {"children": "x"}}},
            ]
        }
    }

    assert _surface_is_renderable([BEGIN, update]) is True


def test_root_pointing_at_missing_component_is_not_renderable() -> None:
    begin = {"beginRendering": {"surfaceId": "s1", "root": "missing"}}

    assert _surface_is_renderable([begin, UPDATE]) is False


def test_callback_keeps_function_calls_and_prose_next_to_a_card() -> None:
    call = types.Part(
        function_call=types.FunctionCall(
            name="pay_invoice", args={"invoice_id": "inv_101"}
        )
    )
    response = LlmResponse(
        content=types.Content(
            role="model",
            parts=[
                types.Part(text="Paying it now."),
                types.Part(text=json.dumps([BEGIN])),
                types.Part(text=json.dumps([UPDATE])),
                call,
            ],
        ),
        custom_metadata={"trace": "t1"},
    )

    result = a2ui_callback(None, response)

    # Without the call, the card would show but the invoice would never be paid.
    prose, begin, update, kept_call = result.content.parts
    assert prose.text == "Paying it now."
    assert b"beginRendering" in begin.inline_data.data
    assert b"surfaceUpdate" in update.inline_data.data
    assert kept_call is call
    assert result.custom_metadata == {"trace": "t1", "a2a:response": "true"}


def test_callback_keeps_function_calls_next_to_the_fallback() -> None:
    call = types.Part(function_call=types.FunctionCall(name="pay_invoice", args={}))
    response = _response(json.dumps([BEGIN]))
    response.content.parts.append(call)

    result = a2ui_callback(None, response)

    assert result.content.parts[0].text == _FALLBACK_TEXT
    assert result.content.parts[1] is call


def test_callback_waits_for_the_full_text_while_streaming() -> None:
    chunk = _response(json.dumps(BEGIN))
    chunk.partial = True

    # A lone first chunk is not a broken card: no "couldn't render" message yet.
    assert a2ui_callback(None, chunk) is None


def test_callback_ignores_empty_responses_and_blank_parts() -> None:
    assert a2ui_callback(None, LlmResponse()) is None

    response = LlmResponse(
        content=types.Content(
            role="model",
            parts=[types.Part(text="   "), types.Part(text='{"beginRendering": ]')],
        )
    )
    assert a2ui_callback(None, response) is None
