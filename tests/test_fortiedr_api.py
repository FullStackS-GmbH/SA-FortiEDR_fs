import logging
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest
import requests

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "SA-FortiEDR_fs/package/bin")
)
from FortiEDR_API import FortiEDRAPI, FortiEDRCredentials


@pytest.fixture
def api():
    credentials = FortiEDRCredentials("user", "secret", "example.com", ["org"])
    return FortiEDRAPI(credentials, logging.getLogger("test.fortiedr"))


def make_response(status, text, reason=None):
    response = requests.Response()
    response.status_code = status
    response.reason = reason
    response._content = text.encode()
    response.request = requests.Request(
        "GET",
        "https://example.com/management-rest/events",
        headers={"authorization": "Bearer sensitive-token"},
    ).prepare()
    return response


@pytest.mark.parametrize(
    ("status", "text", "reason", "expected_reason", "expected_error"),
    [
        (
            401,
            '{"errorMessage":"Invalid credentials"}',
            None,
            "Unauthorized",
            "Invalid credentials",
        ),
        (503, "not json", None, "Service Unavailable", "unknown"),
        (400, '["unexpected"]', None, "Bad Request", "unknown"),
        (599, "gateway error", "Gateway error", "Gateway error", "unknown"),
        (599, "", None, "Unknown status", "unknown"),
    ],
)
def test_http_errors_log_redacted_request(
    api, monkeypatch, caplog, status, text, reason, expected_reason, expected_error
):
    response = make_response(status, text, reason)
    monkeypatch.setattr(requests, "get", Mock(return_value=response))

    with caplog.at_level(logging.ERROR):
        success, error = api.do_request("https://example.com/events", {})

    assert not success
    assert f"HTTP status {status} - {expected_reason}" in error
    assert f"response error {expected_error}" in error
    assert "sensitive-token" not in caplog.text
    assert "[REDACTED]" in caplog.text
    assert f"status={status}" in caplog.text
    assert text in caplog.text
    assert response.request.headers["Authorization"] == "Bearer sensitive-token"


def test_success_returns_response(api, monkeypatch):
    response = make_response(200, "[]")
    monkeypatch.setattr(requests, "get", Mock(return_value=response))

    assert api.do_request("https://example.com/events", {}) == (True, response)


def test_network_failure_is_logged(api, monkeypatch, caplog):
    monkeypatch.setattr(
        requests, "get", Mock(side_effect=requests.ConnectionError("offline"))
    )

    with caplog.at_level(logging.ERROR):
        success, error = api.do_request("https://example.com/events", {})

    assert not success
    assert error == "offline"
    assert "Request to https://example.com/events failed: offline" in caplog.text


@pytest.mark.parametrize("fail_after_first_page", [False, True])
def test_paged_request_propagates_request_failure(api, fail_after_first_page):
    responses = [(False, "request failed")]
    if fail_after_first_page:
        responses.insert(0, (True, make_response(200, '[{"id":1}]')))
    api.do_request = Mock(side_effect=responses)

    assert api.doPagedRequest("/events", {}, itemsPerPage=1) == (
        False,
        "request failed",
    )


def test_paged_request_aggregates_successful_pages(api):
    api.do_request = Mock(
        side_effect=[
            (True, make_response(200, '[{"id":1}]')),
            (True, make_response(200, "[]")),
        ]
    )

    assert api.doPagedRequest("/events", {}, itemsPerPage=1) == (True, '[{"id":1}]')


def test_paged_request_logs_invalid_response(api, caplog):
    api.do_request = Mock(return_value=(True, make_response(200, "invalid json")))

    with caplog.at_level(logging.ERROR):
        success, error = api.doPagedRequest("/events", {})

    assert not success
    assert "Expecting value" in error
    assert "Failed to process paginated response" in caplog.text
