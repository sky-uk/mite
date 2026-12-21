"""The exact statistics behind mite scenario's and mite journey's console output, benchmark
report and thresholds (mite.logoutput.RequestStatsOutput)."""

import unittest.mock as mock

import pytest

from mite.benchmark import measure
from mite.benchmark import percentile as _percentile
from mite.logoutput import RequestStatsOutput, load_benchmark_request_types

OPTS = {"benchmark": '{"p50": null, "p99": null}', "hide_constant_logs": True}


def _http(total_time):
    return {"type": "http_metrics", "total_time": total_time}


class TestPercentiles:
    def test_report_and_console_use_the_same_method_within_the_observed_range(self):
        # statistics.quantiles' default "exclusive" method put p99 of these at
        # 0.495, above the slowest response
        values = [0.1, 0.2, 0.3, 0.4]
        output = RequestStatsOutput(**OPTS)
        with mock.patch("mite.logoutput.time.time", return_value=0):
            for v in values:
                output.process_message(_http(v))
        output.finalise()
        report = measure(output._global, ["p99"])
        assert report["p99"] == pytest.approx(397)
        assert report["p99"] <= max(values) * 1000
        output._global.recent_resp_times = sorted(values)
        assert output._pct(99) == "0.397000"

    def test_exact_sample_is_formatted(self):
        output = RequestStatsOutput(**OPTS)
        output._global.recent_resp_times = [0.1, 0.2, 0.3]
        assert output._pct(50) == "0.200000"

    @pytest.mark.parametrize("p, expected", [(0, 1), (50, 2.5), (100, 4)])
    def test_percentile(self, p, expected):
        assert _percentile([1, 2, 3, 4], p) == expected

    def test_no_samples(self):
        assert _percentile([], 50) is None
        assert measure(RequestStatsOutput(**OPTS)._global, ["p99"]) == {"p99": None}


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
            output = RequestStatsOutput(**OPTS)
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
            assert RequestStatsOutput(**OPTS).message_types == frozenset()


def test_finagle_stats_output_lives_in_its_plugin():
    from mite_finagle.logoutput import FinagleStatsOutput

    output = FinagleStatsOutput(**OPTS)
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
    for message_type in RequestStatsOutput(**OPTS).message_types:
        if message_type == "selenium_network_resource_metrics":
            continue  # sent by journeys themselves; no response counter
        assert any(s.matcher({"type": message_type}) for s in response_counters), message_type

    (error_total,) = [s for s in _MITE_STATS if s.name == "mite_journey_error_total"]
    assert all(error_total.matcher({"type": t}) for t in ERRORS)
    output = RequestStatsOutput(**OPTS)
    for t in ERRORS:
        output.process_message({"type": t})
    assert output.error_total == len(ERRORS)


def test_plugin_whose_dependencies_are_not_installed_is_skipped_quietly():
    plugins = [
        _EntryPoint("mite_selenium", raises=ModuleNotFoundError("No module named 'selenium'", name="selenium")),
        _EntryPoint("ok", ("grpc_metrics",)),
    ]
    plugins[0].value = "mite_selenium.message_types:BENCHMARK_REQUESTS"
    with mock.patch("importlib.metadata.entry_points", return_value=plugins), mock.patch(
        "mite.logoutput.logger"
    ) as logger:
        assert load_benchmark_request_types() == {"grpc_metrics"}
    logger.warning.assert_not_called()
    assert "mite_selenium (needs selenium)" in logger.info.call_args[0][0]


def test_request_without_total_time_is_ignored_not_raised_into_the_journey():
    # e.g. selenium sends page load metrics with only paint timings when the
    # browser has no navigation timing; the benchmark has no response time
    from mite.cli.test import DirectReciever

    output = RequestStatsOutput(**OPTS)
    receiver = DirectReciever()
    receiver.add_listener(output.process_message)
    with mock.patch.object(output, "_logger") as logger:
        receiver.recieve({"type": "http_metrics", "transaction": "t", "first_paint": 0.2})
        receiver.recieve({"type": "http_metrics", "transaction": "t", "first_paint": 0.3})
        receiver.recieve(_http(0.5))
    assert output._req_total == 1
    logger.debug.assert_called_once()


def test_playwright_registers_its_request_types():
    import importlib.metadata
    import importlib.util
    from pathlib import Path

    import mite

    registered = {ep.name: ep.value for ep in importlib.metadata.entry_points(group="mite_benchmark_requests")}
    assert registered["mite_playwright"] == "mite_playwright.message_types:BENCHMARK_REQUESTS"
    # mite_playwright itself needs playwright installed, so load just its message types
    path = Path(mite.__file__).parent.parent / "mite_playwright" / "message_types.py"
    spec = importlib.util.spec_from_file_location("_playwright_message_types", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.BENCHMARK_REQUESTS == ("playwright_page_load_metrics", "playwright_network_resource_metrics")


class _LessInjectedDelay(RequestStatsOutput):
    """As a test suite might: leave out a delay its stubs add on purpose."""

    def response_time(self, message):
        total_time = super().response_time(message)
        if total_time is None:
            return None
        return max(total_time - message.get("injected_delay", 0), 0)


class TestAdjustingResponseTimes:
    def test_subclass_counts_its_own_response_time(self):
        output = _LessInjectedDelay(**OPTS)
        for total_time in (0.26, 0.30):
            output.process_message({**_http(total_time), "injected_delay": 0.25})
        output.process_message(_http(0.1))
        output.finalise()
        assert output._global.resp_times == pytest.approx([0.01, 0.05, 0.1])

    def test_message_is_left_for_other_processors(self):
        message = {**_http(0.26), "injected_delay": 0.25}
        _LessInjectedDelay(**OPTS).process_message(message)
        assert message == {**_http(0.26), "injected_delay": 0.25}

    def test_none_means_not_counted(self):
        class SkipSlow(RequestStatsOutput):
            def response_time(self, message):
                total_time = super().response_time(message)
                return None if total_time > 1 else total_time

        output = SkipSlow(**OPTS)
        output.process_message(_http(5))
        output.process_message(_http(0.2))
        assert output._req_total == 1


def _less_injected_delay_factory():
    return _LessInjectedDelay()


class TestReplacingTheBenchmarkStats:
    """A --processor that's a RequestStatsOutput subclass replaces the
    built-in one in the test commands."""

    def _setup(self, *processors, benchmark='{"p90": 100}'):
        from mite.cli.test import DirectReciever, _setup_processors

        opts = {"--benchmark": benchmark, "--hide-constant-logs": True, "--processor": list(processors), "--stats-output": []}
        return _setup_processors(DirectReciever(), opts)

    def test_built_in_without_one(self):
        request_stats, processors = self._setup()
        assert type(request_stats) is RequestStatsOutput
        assert [p for p in processors if isinstance(p, RequestStatsOutput)] == [request_stats]

    def test_subclass_replaces_the_built_in_with_the_same_settings(self):
        request_stats, processors = self._setup("test_benchmark_stats:_LessInjectedDelay")
        assert type(request_stats) is _LessInjectedDelay
        assert [p for p in processors if isinstance(p, RequestStatsOutput)] == [request_stats]
        # given --benchmark and --hide-constant-logs, as the built-in would be
        assert request_stats.benchmark["*"].limits["p90"] == 100
        assert request_stats._hide_constant_logs is True

    def test_its_own_arguments_win(self):
        request_stats, _ = self._setup("test_benchmark_stats:_LessInjectedDelay(period=5, hide_constant_logs=False)")
        assert request_stats._period == 5
        assert request_stats._hide_constant_logs is False

    def test_only_one(self):
        from mite.processors import ProcessorError

        with pytest.raises(ProcessorError, match="only one RequestStatsOutput subclass"):
            self._setup("test_benchmark_stats:_LessInjectedDelay", "mite.logoutput:RequestStatsOutput")

    def test_a_factory_returning_one_is_an_error(self):
        from mite.processors import ProcessorError

        with pytest.raises(ProcessorError, match="name the RequestStatsOutput subclass itself"):
            self._setup("test_benchmark_stats:_less_injected_delay_factory")
