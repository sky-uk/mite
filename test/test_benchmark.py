"""--benchmark: its settings, the limits it checks and its report
(mite.benchmark)."""

import json
import logging
import re
import statistics
import sys
import types

import pytest

from mite.benchmark import (
    RUN,
    BenchmarkError,
    Checks,
    check,
    load_benchmark,
    measure,
    percentile,
    report,
    report_tables,
)
from mite.logoutput import RequestStatsOutput, _StatsBucket

TXN_A = "Login"
TXN_B = "Fetch profile"
DEFAULT_RUN = {"p50": None, "p90": None, "p98": None, "p99": None, "errors": 0}


@pytest.fixture
def spec(monkeypatch):
    """Register `settings` as an importable module attribute; return its spec."""

    def register(settings):
        module = types.ModuleType("fake_benchmarks")
        module.SETTINGS = settings
        monkeypatch.setitem(sys.modules, "fake_benchmarks", module)
        return "fake_benchmarks:SETTINGS"

    return register


def _limits(benchmark):
    return {name: checks.limits for name, checks in benchmark.items()}


# Settings


def test_without_benchmark_the_run_reports_default_percentiles_and_allows_no_errors():
    assert _limits(load_benchmark(None)) == {RUN: DEFAULT_RUN}


def test_flat_settings_apply_to_the_run():
    assert _limits(load_benchmark('{"p90": 400, "errors": 25, "mean": 200}')) == {
        RUN: {"p90": 400, "errors": 25, "mean": 200}
    }


def test_run_keeps_default_percentiles_unless_it_names_some():
    assert _limits(load_benchmark('{"errors": 25}')) == {RUN: {**DEFAULT_RUN, "errors": 25}}


def test_null_reports_without_checking():
    assert _limits(load_benchmark('{"p90": null, "errors": null}')) == {RUN: {"p90": None, "errors": None}}


def test_settings_by_transaction():
    benchmark = load_benchmark(json.dumps({"*": {"p90": 400}, TXN_A: {"p99": 500, "errors": 0}, TXN_B: {"mean": 100}}))
    assert _limits(benchmark) == {
        RUN: {"p90": 400, "errors": 0},
        TXN_A: {"p99": 500, "errors": 0},
        # transactions' errors are only checked if they set a limit
        TXN_B: {"mean": 100},
    }


def test_transactions_without_run_settings_keep_the_run_defaults():
    assert _limits(load_benchmark(json.dumps({TXN_A: {"p99": 500}}))) == {RUN: DEFAULT_RUN, TXN_A: {"p99": 500}}


def test_settings_from_a_json_file(tmp_path):
    path = tmp_path / "benchmark.json"
    path.write_text(json.dumps({TXN_A: {"p90": 300}}))
    assert _limits(load_benchmark(str(path)))[TXN_A] == {"p90": 300}


def test_settings_from_a_spec(spec):
    assert _limits(load_benchmark(spec({"p90": 400.5})))[RUN] == {"p90": 400.5, "errors": 0}


def test_percentiles_in_order():
    assert Checks({"p99": 1, "errors": 0, "p5": None, "p50": 2}).percentiles == ["p5", "p50", "p99"]


@pytest.mark.parametrize(
    "settings",
    [
        ["not", "a", "dict"],
        {TXN_A: "p90<500"},
        {"p0": 1},
        {"p100": 1},
        {"p90": -1},
        {"p90": "400"},
        {"p90": True},
        {"max_errors_threshold": 0},
        {"errors": 1.5},
        {RUN: {"p90": 1}, TXN_A: {"errors": -1}},
        {RUN: {"p90": 1}, "p99": 2},
    ],
)
def test_bad_settings(spec, settings):
    with pytest.raises(BenchmarkError):
        load_benchmark(spec(settings))


@pytest.mark.parametrize("value", ["{bad json", "missing.json"])
def test_unreadable_settings(value):
    with pytest.raises(BenchmarkError):
        load_benchmark(value)


# Checks


def _bucket(times=(), errors=0, req_sec=()):
    bucket = _StatsBucket()
    bucket.resp_times = list(times)
    bucket.req_total = len(times)
    bucket.error_total = errors
    bucket.req_sec_store = list(req_sec)
    return bucket


TIMES = [0.1, 0.2, 0.3, 0.4, 0.5]


def test_measure_in_each_settings_unit():
    values = measure(_bucket(TIMES, errors=2, req_sec=[10, 20]), ["p50", "mean", "max", "stdev", "rps_stdev", "errors"])
    assert values == pytest.approx(
        {
            "p50": 300,
            "mean": 300,
            "max": 500,
            "stdev": statistics.stdev(TIMES) * 1000,
            "rps_stdev": statistics.stdev([10, 20]),
            "errors": 2,
        }
    )


def test_percentiles_need_two_samples():
    assert measure(_bucket([0.1]), ["p50", "max"]) == {"p50": None, "max": 100}


@pytest.mark.parametrize(
    "limits, failed",
    [
        ({"p50": 300}, False),  # at the limit passes
        ({"p50": 299}, True),
        ({"max": 500}, False),
        ({"max": 499}, True),
        ({"mean": 299}, True),
        ({"stdev": 1}, True),
        ({"rps_stdev": 7}, True),
        ({"rps_stdev": 8}, False),
        ({"errors": 2}, False),
        ({"errors": 1}, True),
        ({"p50": None, "errors": None}, False),
    ],
)
def test_check(limits, failed):
    rows = [(RUN, _bucket(TIMES, errors=2, req_sec=[10, 20]), Checks(limits))]
    assert check(rows) is failed


def test_failure_names_the_transaction_and_limit(caplog):
    assert check([(TXN_A, _bucket(TIMES), Checks({"p90": 100}))])
    assert f"[{TXN_A}] Response time at the 90th percentile 460.00ms is over the limit of 100.00ms" in caplog.text


def test_error_limit_zero_allows_no_errors(caplog):
    assert check([(RUN, _bucket(TIMES, errors=1), Checks({"errors": 0}))])
    assert "Error count 1 is over the limit of 0" in caplog.text


def test_too_few_samples_warns_not_fails(caplog):
    with caplog.at_level(logging.WARNING):
        assert not check([(TXN_A, _bucket([0.1]), Checks({"p90": 100}))])
    assert f"[{TXN_A}] Not enough samples to check p90 against 100.00ms" in caplog.text


def test_transaction_without_responses_is_named(caplog):
    with caplog.at_level(logging.WARNING):
        assert not check([("Never run", _bucket(), Checks({"p90": 100}))])
    assert "[Never run] No responses recorded" in caplog.text


# Report


def _http(transaction, total_time):
    return {
        "type": "http_metrics",
        "journey": "pkg.mod:journey",
        "transaction": f"__root__ :: {transaction}" if transaction else None,
        "total_time": total_time,
    }


def _error(transaction):
    return {"type": "error", "journey": "pkg.mod:j", "transaction": f"__root__ :: {transaction}"}


A_TIMES = [0.01 * i for i in range(1, 21)]
B_TIMES = [0.5, 0.6, 0.7]
MESSAGES = [_http(TXN_A, t) for t in A_TIMES] + [_http(TXN_B, t) for t in B_TIMES]


def _rows(settings, messages=MESSAGES):
    output = RequestStatsOutput({"--benchmark": json.dumps(settings)})
    for message in messages:
        output.process_message(message)
    output.finalise()
    return output.benchmark_rows


def _plain(cell):
    return re.sub(r"\x1b\[\d+m", "", str(cell))


def _latency_rows(rows):
    latency_table, _ = report_tables(rows)
    headers = latency_table.field_names
    return headers, {row[0]: dict(zip(headers, map(_plain, row))) for row in latency_table.rows}


def test_report_combines_run_and_transactions():
    headers, rows = _latency_rows(_rows({"*": {"p50": None, "p90": 400}, TXN_B: {"p99": 650}}))
    assert headers[0] == "Transaction"
    assert headers[-1] == "Errors"
    assert [h for h in headers if "%tile" in h] == ["50 %tile", "90 %tile", "99 %tile"]
    assert list(rows) == ["*", TXN_B]
    assert rows["*"]["99 %tile"] == "-"
    assert rows[TXN_B]["50 %tile"] == "-"


def test_report_without_transactions_has_only_the_run_row():
    _, rows = _latency_rows(_rows({}))
    assert list(rows) == ["*"]


def test_report_limits_in_the_same_cell():
    _, rows = _latency_rows(_rows({"*": {"p50": None, "p90": 400, "max": 1000}, TXN_A: {"p90": 100, "mean": 50}}))
    assert rows["*"]["50 %tile"] == "120.00ms"
    assert rows["*"]["90 %tile"] == "440.00ms \u2717\n\u2264400.00ms"
    assert rows["*"]["Max"] == "700.00ms \u2713\n\u22641000.00ms"
    assert rows[TXN_A]["90 %tile"] == "181.00ms \u2717\n\u2264100.00ms"
    assert rows[TXN_A]["Avg"] == "105.00ms \u2717\n\u226450.00ms"


def test_report_error_cells():
    _, rows = _latency_rows(
        _rows({"*": {"errors": 2}, TXN_A: {"errors": 0}, TXN_B: {"p50": None}}, MESSAGES + [_error(TXN_A)])
    )
    assert rows["*"]["Errors"] == "1 \u2713\n\u22642"
    assert rows[TXN_A]["Errors"] == "1 \u2717\n\u22640"
    assert rows[TXN_B]["Errors"] == "0"


def test_report_unrun_transaction_shows_its_limit():
    _, rows = _latency_rows(_rows({"Never run": {"p90": 100}}))
    assert rows["Never run"]["90 %tile"] == "N/A\n\u2264100.00ms"


def test_report_prints(capsys):
    report(_rows({"*": {"p90": 400}, TXN_B: {"p99": 650}}), 23, 1.5, 2048)
    out = capsys.readouterr().out
    assert "Latency" in out and "Req/Sec" in out
    assert "\u2713 pass" in out
    assert "23 requests in 1.50s, 2.00 KB data transferred" in out


# Percentiles


def test_percentile_interpolates_and_stays_in_range():
    values = sorted(TIMES)
    assert percentile(values, 50) == 0.3
    assert percentile(values, 90) == pytest.approx(0.46)
    assert percentile(values, 100) == 0.5
    assert percentile([], 50) is None
