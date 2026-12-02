"""The exact statistics behind mite ... test's console output, benchmark
report and thresholds (mite.logoutput.RequestStatsOutput)."""

import unittest.mock as mock

import pytest

from mite.logoutput import RequestStatsOutput, load_benchmark_request_types

OPTS = {"--benchmark-percentiles": "50:0,99:0", "--hide-constant-logs": True}


def _http(total_time):
    return {"type": "http_metrics", "total_time": total_time}


class _EntryPoint:
    def __init__(self, name, value=None, raises=None):
        self.name = name
        self._value = value
        self._raises = raises

    def load(self):
        if self._raises:
            raise self._raises
        return self._value


class TestBenchmarkRequestTypes:
    def test_request_types_come_from_plugins(self):
        plugins = [_EntryPoint("my_plugin", ("grpc_metrics",))]
        with mock.patch("importlib.metadata.entry_points", return_value=plugins):
            output = RequestStatsOutput(OPTS)
        assert output.message_types == {"grpc_metrics"}
        with mock.patch("mite.logoutput.time.time", return_value=0):
            output.process_message({"type": "grpc_metrics", "total_time": 0.1})
        assert output._req_total == 1

    def test_plugin_that_cannot_be_imported_is_skipped(self):
        plugins = [
            _EntryPoint("broken", raises=ModuleNotFoundError("no module named selenium")),
            _EntryPoint("ok", ("grpc_metrics",)),
        ]
        with mock.patch("importlib.metadata.entry_points", return_value=plugins), mock.patch(
            "mite.logoutput.logger.warning"
        ) as warning:
            assert load_benchmark_request_types() == {"grpc_metrics"}
        assert "broken" in warning.call_args[0][0]

    def test_http_and_selenium_register_their_request_types(self):
        assert {
            "http_metrics",
            "selenium_page_load_metrics",
            "selenium_network_resource_metrics",
        } <= load_benchmark_request_types()

    def test_core_counts_no_requests_without_plugins(self):
        with mock.patch("importlib.metadata.entry_points", return_value=[]):
            assert RequestStatsOutput(OPTS).message_types == frozenset()


def test_finagle_stats_output_lives_in_its_plugin():
    from mite_finagle.logoutput import FinagleStatsOutput

    output = FinagleStatsOutput(OPTS)
    with mock.patch("mite.logoutput.time.time", return_value=0):
        output.process_message({"type": "finagle_metrics", "total_time": 0.1})
        output.process_message({"type": "http_metrics", "total_time": 0.1})
    assert output._req_total == 1


def test_benchmark_and_stats_agree_on_requests_and_errors():
    from mite.message_types import ERRORS
    from mite.stats import _MITE_STATS
    from mite_http.stats import STATS as HTTP_STATS
    from mite_selenium.stats import STATS as SELENIUM_STATS

    response_counters = [
        s for s in (*HTTP_STATS, *SELENIUM_STATS) if s.name.endswith("_response_total")
    ]
    for message_type in RequestStatsOutput(OPTS).message_types:
        if message_type == "selenium_network_resource_metrics":
            continue  # sent by journeys themselves; no response counter
        assert any(s.matcher({"type": message_type}) for s in response_counters), message_type

    (error_total,) = [s for s in _MITE_STATS if s.name == "mite_journey_error_total"]
    assert all(error_total.matcher({"type": t}) for t in ERRORS)
    output = RequestStatsOutput(OPTS)
    for t in ERRORS:
        output.process_message({"type": t})
    assert output.error_total == len(ERRORS)
