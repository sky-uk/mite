"""Pin the stats pipeline's output for a fixed message stream, so refactoring
can't silently change what reaches the exporters.

After an intended change, regenerate the expected output with:

    MITE_UPDATE_STATS_EXPECTED=1 pytest test/test_stats_baseline.py
"""

import ast
import dataclasses
import os
import pprint
import unittest.mock as mock
from concurrent.futures import Future
from pathlib import Path

import pytest

from mite.stats import Aggregator, load_stats_entry_points
from mite.stats_outputs.prometheus import PrometheusMetrics
from mite_influxdb import cli as cli_influxdb
from mite_influxdb import output as influxdb

EXPECTED_FILE = Path(__file__).parent / "data" / "stats_expected_output.txt"

# Fixed so the output doesn't depend on which optional plugins are installed.
# mite_http_extended's stats are the same kinds as these; their extraction is
# tested in test_mite_http.py and their output names below.
PROCESSORS = ["mite", "mite_http"]
EXTENDED_PROCESSORS = ["mite_http_extended"]
FIXED_TIME_NS = 1_700_000_000_000_000_000


def _msg(type, transaction, **fields):
    return {
        "type": type,
        "test": "proj.file:scenario",
        "journey": "proj.file:journey",
        "transaction": transaction,
        **fields,
    }


def _controller_report(actual, required, num_runners):
    return {
        "type": "controller_report",
        "test": "proj.file:scenario",
        "actual": actual,
        "required": required,
        "num_runners": num_runners,
    }


ERROR = {"location": "proj/file.py:10", "ex_type": "HTTPError", "message": "500"}
HTTP = {"method": "GET", "response_code": 200}

ROUNDS = [
    [
        _msg("txn", "login", had_error=False),
        _msg("txn", "login", had_error=True),
        _msg("error", "login", **ERROR),
        _msg("exception", "search", **ERROR),
        _controller_report({1: 5, 2: 3}, {1: 5, 2: 4}, 2),
        _msg("http_metrics", "login", **HTTP, total_time=0.003, dns_time=0.0005,
             connect_time=0.001, tls_time=0.002, download_size=512, upload_size=0),
        # connect/tls of 0 (reused connection) are skipped by the extended stats
        _msg("http_metrics", "login", **HTTP, total_time=0.15, connect_time=0,
             tls_time=0, download_size=2048, upload_size=300),
        # older senders omit the extended fields entirely
        _msg("http_metrics", "search", **HTTP, total_time=1.5),
    ],
    [
        _msg("txn", "search", had_error=False),
        _controller_report({1: 6, 2: 3}, {1: 6, 2: 4}, 3),
        _msg("http_metrics", "search", method="GET", response_code=504, total_time=20.0),
    ],
]


def _dumps(processors=PROCESSORS):
    stats = Aggregator([], include=processors)
    dumps = []
    for messages in ROUNDS:
        for msg in messages:
            stats.process(msg)
        dumps.append(sorted(stats.dump(), key=lambda s: s["name"]))
    return dumps


def _prometheus(dumps):
    metrics = PrometheusMetrics()
    for dump in dumps:
        metrics.send(dump)
    return metrics.format().splitlines()


def _sorted_points(write_calls):
    points = (dataclasses.asdict(p) for call in write_calls for p in call.args[0])
    return sorted(points, key=repr)


def _influx(dumps, include_buckets):
    backend = mock.Mock()
    with mock.patch.object(influxdb, "time_ns", return_value=FIXED_TIME_NS), \
            mock.patch.object(influxdb.InfluxMetrics, "MIN_FLUSH_INTERVAL", 1e9):
        metrics = influxdb.InfluxMetrics(backend, include_buckets=include_buckets)
        for dump in dumps:
            metrics.send(dump)
        metrics.close()  # everything is buffered until close
    return _sorted_points(backend.write_points.call_args_list)


def _influx_init(processors=PROCESSORS):
    done = Future()
    done.set_result(None)
    writer = mock.Mock()
    writer.return_value.write_points.return_value = done
    stats = load_stats_entry_points(include=processors)
    with mock.patch.object(cli_influxdb, "InfluxdbWriter", writer), \
            mock.patch.object(cli_influxdb, "influxdb_backend"), \
            mock.patch.object(cli_influxdb, "load_stats_entry_points", return_value=stats), \
            mock.patch.object(cli_influxdb, "time_ns", return_value=FIXED_TIME_NS):
        assert cli_influxdb.influxdb_init({"URL": ["influxdb3://h/db"]}) == 0
    return _sorted_points(writer.return_value.write_points.call_args_list)


def _is_bucket(point):
    return point["measurement"].endswith("_bucket")


@pytest.fixture(scope="module")
def actual():
    dumps = _dumps()
    output = {
        "dumps": dumps,
        "prometheus": _prometheus(dumps),
        "influx": _influx(dumps, include_buckets=False),
        # Its other points are checked against "influx" below
        "influx_buckets": [p for p in _influx(dumps, include_buckets=True) if _is_bucket(p)],
        "influx_init": _influx_init(),
    }
    if os.environ.get("MITE_UPDATE_STATS_EXPECTED") == "1":
        EXPECTED_FILE.parent.mkdir(exist_ok=True)
        EXPECTED_FILE.write_text(pprint.pformat(output, width=100) + "\n")
    return output


@pytest.fixture(scope="module")
def expected():
    return ast.literal_eval(EXPECTED_FILE.read_text())


@pytest.mark.parametrize(
    "section", ["dumps", "prometheus", "influx", "influx_buckets", "influx_init"]
)
def test_stats_output_unchanged(actual, expected, section):
    assert actual[section] == expected[section]


def test_influx_with_buckets_adds_only_bucket_points():
    with_buckets = _influx(_dumps(), include_buckets=True)
    assert [p for p in with_buckets if not _is_bucket(p)] == _influx(_dumps(), include_buckets=False)


EXTENDED_HISTOGRAMS = [
    "mite_http_client_lag_seconds",
    "mite_http_connect_time_seconds",
    "mite_http_dns_time_seconds",
    "mite_http_download_size_bytes",
    "mite_http_first_byte_time_seconds",
    "mite_http_posttransfer_time_seconds",
    "mite_http_pretransfer_time_seconds",
    "mite_http_queue_time_seconds",
    "mite_http_tls_time_seconds",
    "mite_http_upload_size_bytes",
]


def test_extended_http_stats_output_names():
    dumps = _dumps(EXTENDED_PROCESSORS)
    prometheus_types = [
        line.split()[2:] for line in _prometheus(dumps) if line.startswith("# TYPE")
    ]
    assert prometheus_types == [[name, "histogram"] for name in EXTENDED_HISTOGRAMS]

    # Only the stats the messages have fields for produce points
    influx = {(p["measurement"], tuple(sorted(p["tags"]))) for p in _influx(dumps, include_buckets=True)}
    sent = ["connect_time", "dns_time", "download_size", "tls_time", "upload_size"]
    assert influx == {
        (f"{name}{suffix}", tags)
        for name in EXTENDED_HISTOGRAMS
        if any(field in name for field in sent)
        for suffix, tags in (("_summary", ("transaction",)), ("_bucket", ("le", "transaction")))
    }

    init = [(p["measurement"], p["tags"]) for p in _influx_init(EXTENDED_PROCESSORS)]
    assert init == [(f"{name}_summary", {"transaction": "__init__"}) for name in EXTENDED_HISTOGRAMS]
