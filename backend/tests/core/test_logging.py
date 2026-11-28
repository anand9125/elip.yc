from __future__ import annotations

import json
import logging

from app.core.logging import JsonFormatter, set_request_id


def _record(message: str, **extra: object) -> logging.LogRecord:
    record = logging.LogRecord("app.test", logging.INFO, __file__, 1, message, (), None)
    for key, value in extra.items():
        setattr(record, key, value)
    return record


def test_json_log_line_has_request_id_and_extras() -> None:
    set_request_id("req-123")
    try:
        line = JsonFormatter().format(_record("matched job", job_id="j1", count=3))
    finally:
        set_request_id(None)
    payload = json.loads(line)
    assert payload["message"] == "matched job"
    assert payload["level"] == "info"
    assert payload["logger"] == "app.test"
    assert payload["request_id"] == "req-123"
    assert payload["job_id"] == "j1"
    assert payload["count"] == 3
    assert payload["ts"].endswith("+00:00")


def test_json_log_line_without_a_request() -> None:
    payload = json.loads(JsonFormatter().format(_record("worker tick")))
    assert "request_id" not in payload
