"""Regression tests for explicit JSON nulls in OTLP list fields (#3794).

Some senders serialize an empty repeated field as `"attributes": null` rather
than omitting it. `dict.get(key, [])` returns None for a present-but-null key,
so iterating it raised TypeError and aborted the whole batch transform,
valid spans included. Null must read as empty at every level, exactly like
the omitted field.
"""

import base64

from worker.otel_transform import (
    attributes_to_dict,
    extract_attribute_value,
    transform_otel_to_clickhouse,
)


def _tid(byte: int = 0x01) -> str:
    return base64.b64encode(bytes([byte] * 16)).decode()


def _sid(byte: int = 0x02) -> str:
    return base64.b64encode(bytes([byte] * 8)).decode()


def _span(**overrides) -> dict:
    span = {
        "traceId": _tid(),
        "spanId": _sid(),
        "name": "my-span",
        "kind": "SPAN_KIND_INTERNAL",
        "startTimeUnixNano": "1700000000000000000",
        "endTimeUnixNano": "1700000001000000000",
        "attributes": [],
        "status": {},
    }
    span.update(overrides)
    return span


def _payload(span: dict) -> dict:
    return {
        "resourceSpans": [
            {
                "resource": {"attributes": []},
                "scopeSpans": [{"scope": {"name": "test"}, "spans": [span]}],
            }
        ]
    }


# ── Null list fields at each nesting level ─────────────────────────────────────


def test_null_resource_spans_is_empty_batch():
    traces, spans = transform_otel_to_clickhouse({"resourceSpans": None}, project_id="proj-1")
    assert traces == []
    assert spans == []


def test_null_scope_spans_is_empty():
    payload = {"resourceSpans": [{"resource": {"attributes": []}, "scopeSpans": None}]}
    traces, spans = transform_otel_to_clickhouse(payload, project_id="proj-1")
    assert traces == []
    assert spans == []


def test_null_spans_is_empty():
    payload = {
        "resourceSpans": [
            {
                "resource": {"attributes": []},
                "scopeSpans": [{"scope": {"name": "t"}, "spans": None}],
            }
        ]
    }
    traces, spans = transform_otel_to_clickhouse(payload, project_id="proj-1")
    assert traces == []
    assert spans == []


def test_null_span_attributes_keeps_the_span():
    traces, spans = transform_otel_to_clickhouse(
        _payload(_span(attributes=None)), project_id="proj-1"
    )
    assert len(traces) == 1
    assert len(spans) == 1
    assert spans[0]["name"] == "my-span"


def test_null_attributes_does_not_drop_valid_sibling_span():
    """One null-attributes span must not abort the rest of the batch."""
    payload = _payload(_span(attributes=None))
    payload["resourceSpans"][0]["scopeSpans"][0]["spans"].append(
        _span(spanId=_sid(0x03), name="sibling")
    )
    _, spans = transform_otel_to_clickhouse(payload, project_id="proj-1")
    assert {s["name"] for s in spans} == {"my-span", "sibling"}


# ── Nulls inside attribute values ──────────────────────────────────────────────


def test_null_array_value_values_is_empty_list():
    assert extract_attribute_value({"arrayValue": {"values": None}}) == []


def test_null_array_value_is_empty_list():
    assert extract_attribute_value({"arrayValue": None}) == []


def test_null_kvlist_value_values_is_empty_dict():
    assert extract_attribute_value({"kvlistValue": {"values": None}}) == {}


def test_null_kvlist_value_is_empty_dict():
    assert extract_attribute_value({"kvlistValue": None}) == {}


def test_null_attribute_value_is_none():
    assert attributes_to_dict([{"key": "k", "value": None}]) == {"k": None}
    assert extract_attribute_value(None) is None


def test_attributes_to_dict_accepts_none():
    assert attributes_to_dict(None) == {}


def test_null_nested_values_in_span_attribute():
    """A null `values` inside a span attribute degrades to empty, span kept."""
    span = _span(
        attributes=[
            {"key": "tags", "value": {"arrayValue": {"values": None}}},
            {"key": "meta", "value": {"kvlistValue": {"values": None}}},
            {"key": "note", "value": None},
        ]
    )
    _, spans = transform_otel_to_clickhouse(_payload(span), project_id="proj-1")
    assert len(spans) == 1


def test_valid_lists_are_unchanged():
    """Non-goal guard: valid lists/dicts extract exactly as before."""
    attrs = [
        {"key": "s", "value": {"stringValue": "hello"}},
        {
            "key": "arr",
            "value": {"arrayValue": {"values": [{"stringValue": "a"}, {"intValue": "3"}]}},
        },
        {
            "key": "kv",
            "value": {"kvlistValue": {"values": [{"key": "x", "value": {"boolValue": True}}]}},
        },
    ]
    assert attributes_to_dict(attrs) == {"s": "hello", "arr": ["a", 3], "kv": {"x": True}}
