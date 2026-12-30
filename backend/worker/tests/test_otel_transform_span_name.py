"""Regression tests for null/empty/non-string OTLP span names (#3792).

`name` is a non-nullable String on both the spans and traces ClickHouse
tables. `otel_span.get("name", "unknown")` returns None for an explicit
`"name": null` (the default only applies when the key is absent), so None —
or an empty string, or a non-string like 123 — was emitted into both
records. Missing/null/empty must fall back to "unknown" and non-strings
must be coerced via str_attr.
"""

import base64

import pytest

from worker.otel_transform import transform_otel_to_clickhouse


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


@pytest.mark.parametrize(
    ("raw_name", "expected"),
    [
        (None, "unknown"),  # explicit JSON null
        ("", "unknown"),  # empty string
        (123, "123"),  # non-string coerced via str_attr
        (True, "True"),
        ("real-name", "real-name"),  # valid name unchanged
    ],
)
def test_span_and_trace_name_always_non_empty_string(raw_name, expected):
    traces, spans = transform_otel_to_clickhouse(
        _payload(_span(name=raw_name)), project_id="proj-1"
    )
    assert spans[0]["name"] == expected
    assert traces[0]["name"] == expected
    assert isinstance(spans[0]["name"], str) and spans[0]["name"]
    assert isinstance(traces[0]["name"], str) and traces[0]["name"]


def test_omitted_name_falls_back_to_unknown():
    span = _span()
    del span["name"]
    traces, spans = transform_otel_to_clickhouse(_payload(span), project_id="proj-1")
    assert spans[0]["name"] == "unknown"
    assert traces[0]["name"] == "unknown"


def test_tool_span_name_override_still_wins():
    """Non-goal guard: TOOL spans still prefer gen_ai.tool.name."""
    span = _span(
        name=None,
        attributes=[
            {"key": "gen_ai.tool.name", "value": {"stringValue": "search_web"}},
            {"key": "gen_ai.operation.name", "value": {"stringValue": "execute_tool"}},
        ],
    )
    _, spans = transform_otel_to_clickhouse(_payload(span), project_id="proj-1")
    assert spans[0]["name"] == "search_web"
