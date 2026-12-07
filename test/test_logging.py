"""How RequestStatsOutput collects the benchmark's stats, for the run and
for the transactions in --benchmark."""

import json
import statistics

import pytest

from mite.benchmark import RUN, measure
from mite.logoutput import RequestStatsOutput, _StatsBucket

TXN_A = "Login"
TXN_B = "Fetch profile"
NESTED = "Login :: Fetch token"


def test_journey_logging():
    assert RequestStatsOutput({"--journey-logging": ""})._journey_logging is True
    assert RequestStatsOutput({})._journey_logging is False


def _http(transaction, total_time, size=0, journey="pkg.mod:journey"):
    return {
        "type": "http_metrics",
        "journey": journey,
        "transaction": f"__root__ :: {transaction}" if transaction else None,
        "total_time": total_time,
        "download_size": size,
    }


# TXN_A, TXN_B and NESTED, so they're tracked per transaction
TXN_BENCHMARK = json.dumps(
    {
        "*": {"p50": None, "p90": 100},
        TXN_A: {"p50": None, "p90": 100},
        TXN_B: {"p99": 650},
        NESTED: {"p50": None},
    }
)


def _stats(benchmark=None, messages=()):
    h = RequestStatsOutput({"--benchmark": benchmark} if benchmark else {})
    for msg in messages:
        h.process_message(msg)
    h.finalise()
    return h


A_TIMES = [0.01 * i for i in range(1, 21)]
B_TIMES = [0.5, 0.6, 0.7]
MESSAGES = [_http(TXN_A, t, 10) for t in A_TIMES] + [_http(TXN_B, t, 5) for t in B_TIMES]


def test_finalise_includes_last_period():
    h = _stats(messages=MESSAGES)
    assert len(h._global.resp_times) == len(A_TIMES) + len(B_TIMES)
    assert h._global.recent_resp_times == []


def test_run_stats():
    h = _stats(messages=MESSAGES)
    all_times = A_TIMES + B_TIMES
    assert h._global.resp_time_mean == pytest.approx(statistics.fmean(all_times))
    assert h._global.resp_time_min == min(all_times)
    assert h._global.resp_time_max == max(all_times)
    assert h._req_total == len(all_times)
    assert h._data_transferred == 10 * len(A_TIMES) + 5 * len(B_TIMES)


def test_stats_split_by_transaction():
    h = _stats(TXN_BENCHMARK, MESSAGES)
    stats = h.transaction_stats
    assert set(stats) == {TXN_A, TXN_B, NESTED}
    assert stats[TXN_A].resp_times == A_TIMES
    assert stats[TXN_B].resp_time_max == 0.7
    assert stats[TXN_B].resp_time_mean == pytest.approx(0.6)


def test_benchmark_rows_are_the_run_then_transactions_by_name():
    rows = _stats(TXN_BENCHMARK, MESSAGES).benchmark_rows
    assert [name for name, _, _ in rows] == [RUN, TXN_B, TXN_A, NESTED]
    assert rows[0][2].limits == {"p50": None, "p90": 100, "errors": 0}


def test_requests_outside_a_transaction_only_count_for_the_run():
    h = _stats(TXN_BENCHMARK, MESSAGES + [_http(None, 0.9)])
    assert None not in h.transaction_stats
    assert h._req_total == len(MESSAGES) + 1
    assert h._global.resp_time_max == 0.9


def test_nested_transaction_is_its_own_group():
    h = _stats(TXN_BENCHMARK, [_http(TXN_A, 0.1), _http(NESTED, 0.2)])
    stats = h.transaction_stats
    assert stats[TXN_A].resp_times == [0.1]
    assert stats[NESTED].resp_times == [0.2]


def test_same_transaction_combined_across_journeys():
    h = _stats(TXN_BENCHMARK, [_http(TXN_A, 0.1, journey="pkg.mod:one"), _http(TXN_A, 0.2, journey="pkg.mod:two")])
    assert h.transaction_stats[TXN_A].resp_times == [0.1, 0.2]


def test_only_transactions_in_the_benchmark_are_tracked():
    h = _stats(json.dumps({"*": {"p90": 100}, TXN_B: {"p99": 650}}), MESSAGES)
    assert set(h.transaction_stats) == {TXN_B}
    assert h._req_total == len(MESSAGES)


def test_run_only_benchmark_tracks_no_transactions():
    assert _stats('{"p90": 1}', MESSAGES).transaction_stats == {}


def test_errors_counted_per_transaction():
    h = _stats(TXN_BENCHMARK, [{"type": "error", "journey": "pkg.mod:j", "transaction": f"__root__ :: {TXN_A}"}])
    assert h.error_total == 1
    assert h.transaction_stats[TXN_A].error_total == 1


def test_journey_logging_still_counts_errors_per_journey():
    h = RequestStatsOutput({"--journey-logging": ""})
    h.process_message({"type": "error", "journey": "pkg.mod:j", "transaction": TXN_A})
    assert h._error_journeys == {"pkg.mod:j": 1}


def test_missing_transaction_has_empty_stats():
    h = _stats(json.dumps({"Never run": {"p90": 100}}), MESSAGES)
    assert h.transaction_stats["Never run"].req_total == 0
    assert measure(h.transaction_stats["Never run"], ["p90"]) == {"p90": None}


@pytest.mark.parametrize("samples", [[], [0.1]])
def test_small_samples(samples):
    bucket = _StatsBucket()
    for s in samples:
        bucket.add_response(s)
    bucket.flush(elapsed=1)
    assert bucket.resp_time_stdev is None
    assert bucket.resp_time_within_stdev is None
    assert bucket.req_sec_stdev is None


def test_pct_formats_exact_index():
    h = RequestStatsOutput({})
    h._global.recent_resp_times.extend([0.1, 0.2, 0.3])
    assert h._pct(50) == "0.200000"
