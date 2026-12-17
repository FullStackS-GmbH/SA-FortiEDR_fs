import importlib
import json
import logging
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "SA-FortiEDR_fs/package/bin")
)

SNAPSHOT_HELPERS = [
    "Aggregators_helper",
    "Cores_helper",
    "Inventory_helper",
    "Repositories_helper",
    "SystemSummary_helper",
]
HELPERS = [*SNAPSHOT_HELPERS, "Events_helper", "Exceptions_helper"]


@pytest.fixture(params=HELPERS)
def helper(request, monkeypatch):
    module = importlib.import_module(request.param)
    logger = logging.getLogger(f"test.{request.param}")
    monkeypatch.setattr(module, "logger_for_input", Mock(return_value=logger))
    monkeypatch.setattr(
        module.conf_manager, "get_log_level", Mock(return_value=logging.INFO)
    )
    monkeypatch.setattr(module, "get_fortiedr_account", Mock())
    monkeypatch.setattr(module, "FortiEDRAPI", Mock())
    monkeypatch.setattr(module, "get_data_from_api", Mock(return_value=['[{"id":1}]']))
    if hasattr(module, "checkpointer"):
        checkpoint = Mock()
        checkpoint.get.return_value = None
        monkeypatch.setattr(
            module.checkpointer,
            "KVStoreCheckpointer",
            Mock(return_value=checkpoint),
        )
    return module


@pytest.fixture
def inputs():
    return SimpleNamespace(
        metadata={"session_key": "test-session"},
        inputs={"fortiedr://first": {"account": "test-account", "index": "test"}},
    )


def test_stream_events_writes_data(helper, inputs):
    writer = Mock()

    helper.stream_events(inputs, writer)

    writer.write_event.assert_called_once()
    event = writer.write_event.call_args.args[0]
    assert json.loads(event.data) == {"id": 1}
    assert event.index == "test"


def test_stream_events_logs_traceback_and_continues(helper, inputs, caplog):
    error = RuntimeError("fetch failed")
    helper.get_data_from_api.side_effect = [error, ['[{"id":1}]']]
    inputs.inputs["fortiedr://second"] = inputs.inputs["fortiedr://first"].copy()
    writer = Mock()

    with caplog.at_level(logging.ERROR):
        helper.stream_events(inputs, writer)

    record = next(record for record in caplog.records if record.exc_info)
    assert record.exc_info[1] is error
    assert 'exc_l="FortiEDR ' in record.message
    assert "Exception raised while ingesting data for first:" in record.message
    writer.write_event.assert_called_once()
    if hasattr(helper, "checkpointer"):
        helper.checkpointer.KVStoreCheckpointer.return_value.update.assert_called_once()


@pytest.mark.parametrize("helper", SNAPSHOT_HELPERS, indirect=True)
def test_stream_events_skips_invalid_json(helper, inputs, caplog):
    helper.get_data_from_api.return_value = ["invalid json", '[{"id":1}]']
    writer = Mock()

    with caplog.at_level(logging.ERROR):
        helper.stream_events(inputs, writer)

    assert "Failed to parse result: invalid json" in caplog.text
    writer.write_event.assert_called_once()


@pytest.mark.parametrize("helper", SNAPSHOT_HELPERS, indirect=True)
def test_stream_events_reports_unexpected_parse_errors(helper, inputs, caplog):
    helper.get_data_from_api.return_value = [None, '[{"id":1}]']
    writer = Mock()

    with caplog.at_level(logging.ERROR):
        helper.stream_events(inputs, writer)

    record = next(record for record in caplog.records if record.exc_info)
    assert isinstance(record.exc_info[1], TypeError)
    assert "Exception raised while ingesting data for first:" in record.message
    writer.write_event.assert_not_called()
