"""The benchmark at the end of ``mite scenario test`` and ``mite journey
test``: the limits that fail the test, and the report.

The settings are one dict, given to ``--benchmark`` as inline JSON, a path to
a ``.json`` file, or a ``module:attribute`` spec. Each key is something to
report, and its value is the most allowed, or null (None) to only report it:

    {"p90": 400, "p99": null, "errors": 25}

applies to the run as a whole. To set limits for transactions too, key the
settings by transaction name, with "*" for the run as a whole:

    {"*": {"p90": 400, "errors": 25}, "Login": {"p90": 300, "mean": 150}}

See docs/benchmark.rst.
"""

import json
import logging
import math
from dataclasses import dataclass

from prettytable import PrettyTable

from .utils import spec_import

logger = logging.getLogger(__name__)

RUN = "*"
DEFAULT_PERCENTILES = ("p50", "p90", "p98", "p99")
# The settings other than percentiles (pNN), with their units
UNITS = {
    "mean": "ms",
    "max": "ms",
    "stdev": "ms",
    "rps_stdev": "req/s",
    "errors": "",
}
DESCRIPTIONS = {
    "mean": "Mean response time",
    "max": "Slowest response",
    "stdev": "Response time standard deviation",
    "rps_stdev": "Requests per second standard deviation",
    "errors": "Error count",
}


class BenchmarkError(ValueError):
    pass


def _is_percentile(key):
    return key.startswith("p") and key[1:].isdigit() and 1 <= int(key[1:]) <= 99


def _unit(key):
    return "ms" if _is_percentile(key) else UNITS[key]


def _description(key):
    return f"Response time at the {key[1:]}th percentile" if _is_percentile(key) else DESCRIPTIONS[key]


@dataclass
class Checks:
    """What to report for the run or one transaction: {key: limit}, a limit
    of None meaning report only."""

    limits: dict

    @property
    def percentiles(self):
        return sorted((key for key in self.limits if _is_percentile(key)), key=lambda k: int(k[1:]))


def _read(value):
    """The settings dict, and a description of where it came from."""
    if value.lstrip().startswith("{"):
        source = "--benchmark"
        try:
            return json.loads(value), source
        except json.JSONDecodeError as e:
            raise BenchmarkError(f"{source} is not valid JSON: {e}") from None
    if value.endswith(".json"):
        try:
            with open(value) as f:
                return json.load(f), value
        except (OSError, json.JSONDecodeError) as e:
            raise BenchmarkError(f"--benchmark file {value}: {e}") from None
    return spec_import(value), value


def _checks(settings, source, run):
    if not isinstance(settings, dict):
        raise BenchmarkError(f"{source}: expected a dict of settings, got {settings!r}")
    limits = {}
    for key, limit in settings.items():
        if not (isinstance(key, str) and (_is_percentile(key) or key in UNITS)):
            raise BenchmarkError(
                f"{source}: unknown setting {key!r}; expected a percentile from p1 to p99, "
                f"or one of {', '.join(UNITS)}"
            )
        if limit is not None and (isinstance(limit, bool) or not isinstance(limit, (int, float)) or limit < 0):
            raise BenchmarkError(f"{source}: {key} must be a number of at least 0, or null, got {limit!r}")
        if key == "errors" and limit is not None and limit != int(limit):
            raise BenchmarkError(f"{source}: errors must be a whole number, got {limit!r}")
        limits[key] = limit
    if run:
        # The run always reports some percentiles, and allows no errors
        # unless told otherwise
        if not any(_is_percentile(key) for key in limits):
            limits = {**dict.fromkeys(DEFAULT_PERCENTILES), **limits}
        limits.setdefault("errors", 0)
    return Checks(limits)


def load_benchmark(value=None):
    """{"*" or transaction name: Checks} from the --benchmark value; with no
    value, the run's default percentiles, and no errors allowed."""
    settings, source = _read(value) if value else ({}, None)
    if not isinstance(settings, dict):
        raise BenchmarkError(f"{source} must be a dict, got {type(settings).__name__}")
    if not any(isinstance(v, dict) for v in settings.values()):
        settings = {RUN: settings}
    benchmark = {RUN: _checks({}, source, run=True)}
    for name, row in settings.items():
        benchmark[name] = _checks(row, f"{source}[{name!r}]", run=name == RUN)
    return benchmark


def percentile(sorted_values, percentile):
    """The percentile of already-sorted values, interpolating linearly between
    the two nearest samples, so the result is always within the observed
    range. None without samples."""
    if not sorted_values:
        return None
    assert 0 <= percentile <= 100
    index = (percentile / 100) * (len(sorted_values) - 1)
    fraction, index = math.modf(index)
    index = int(index)
    if fraction == 0:
        return sorted_values[index]
    a = sorted_values[index]
    b = sorted_values[index + 1]
    return a + (b - a) * fraction


def _ms(seconds):
    return None if seconds is None else seconds * 1000


def measure(bucket, keys):
    """{key: value} for a run's or transaction's stats, in each key's unit;
    None where there aren't enough samples. Percentiles need two."""
    times = sorted(bucket.resp_times) if len(bucket.resp_times) >= 2 else None
    values = {
        "mean": lambda: _ms(bucket.resp_time_mean),
        "max": lambda: _ms(bucket.resp_time_max),
        "stdev": lambda: _ms(bucket.resp_time_stdev),
        "rps_stdev": lambda: bucket.req_sec_stdev,
        "errors": lambda: bucket.error_total,
    }
    return {
        key: (_ms(percentile(times, int(key[1:]))) if times else None) if _is_percentile(key) else values[key]()
        for key in keys
    }


def _format(value, unit):
    if unit == "ms":
        return f"{value:.2f}ms"
    return f"{value:g}{' ' + unit if unit else ''}"


def check(rows):
    """Log each limit exceeded in rows of (name, stats bucket, Checks);
    return True if any was."""
    failed = False
    for name, bucket, checks in rows:
        prefix = "" if name == RUN else f"[{name}] "
        if name != RUN and bucket.req_total == 0:
            logger.warning(f"{prefix}No responses recorded for this transaction; check the name matches it exactly")
        values = measure(bucket, checks.limits)
        for key, limit in checks.limits.items():
            if limit is None:
                continue
            value, unit = values[key], _unit(key)
            if value is None:
                logger.warning(f"{prefix}Not enough samples to check {key} against {_format(limit, unit)}")
            elif value > limit:
                failed = True
                logger.error(f"{prefix}{_description(key)} {_format(value, unit)} is over the limit of {_format(limit, unit)}")
    return failed


# The report


def time_unit_format(number):
    return f"{number * 1000:.2f}ms" if number < 1 else f"{number:.3f}s"


def _ms_format(ms):
    return time_unit_format(ms / 1000)


def human_readable_bytes(size):
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if size < 1024.0:
            return size, unit
        size /= 1024.0
    return size, "PB"


def _mark(text, passed):
    if passed:
        return f"\033[92m{text} \u2713\033[0m"  # green, tick
    return f"\033[91m{text} \u2717\033[0m"  # red, cross


def _cell(text, value, key, checks):
    """A cell showing a result; where it has a limit, marked pass or fail,
    with the limit underneath."""
    limit = checks.limits.get(key)
    if limit is None:
        return text
    limit_text = f"\u2264{_format(limit, _unit(key))}"
    if value is None:
        return f"{text}\n{limit_text}"
    return f"{_mark(text, value <= limit)}\n{limit_text}"


LEGEND = "\u2713 pass  \u2717 fail  Limits are the most allowed"
STAT_HEADERS = ["Avg", "Min", "Max", "Std Dev", "+/- Std Dev"]


def _or_na(formatter, value):
    return "N/A" if value is None else formatter(value)


def _number_format(number):
    return f"{number / 1000:.2f}K" if number >= 1000 else f"{number:.2f}"


def _percent_format(number):
    return f"{number:.2f}%"


def _latency_row(name, bucket, checks, percentiles):
    """A latency row with a cell for each of `percentiles`; "-" where the
    row doesn't report that percentile."""
    values = measure(bucket, ["mean", "max", "stdev", "errors", *checks.percentiles])
    return [
        name,
        _cell(_or_na(time_unit_format, bucket.resp_time_mean), values["mean"], "mean", checks),
        _or_na(time_unit_format, bucket.resp_time_min),
        _cell(_or_na(time_unit_format, bucket.resp_time_max), values["max"], "max", checks),
        _cell(_or_na(time_unit_format, bucket.resp_time_stdev), values["stdev"], "stdev", checks),
        _or_na(_percent_format, bucket.resp_time_within_stdev),
        *[
            _cell(_or_na(_ms_format, values[p]), values[p], p, checks) if p in values else "-"
            for p in percentiles
        ],
        _cell(str(bucket.error_total), bucket.error_total, "errors", checks),
    ]


def _req_sec_row(name, bucket, checks):
    return [
        name,
        _or_na(_number_format, bucket.req_sec_mean),
        _or_na(_number_format, bucket.req_sec_min),
        _or_na(_number_format, bucket.req_sec_max),
        _cell(_or_na(_number_format, bucket.req_sec_stdev), bucket.req_sec_stdev, "rps_stdev", checks),
        _or_na(_percent_format, bucket.req_sec_within_stdev),
        bucket.req_total,
        bucket.error_total,
    ]


def report_tables(rows):
    # Rows can report different percentiles, so use all of them
    percentiles = sorted({p for _, _, checks in rows for p in checks.percentiles}, key=lambda k: int(k[1:]))

    latency_table = PrettyTable()
    latency_table.field_names = ["Transaction", *STAT_HEADERS, *[f"{p[1:]} %tile" for p in percentiles], "Errors"]
    requests_table = PrettyTable()
    requests_table.field_names = ["Transaction", *STAT_HEADERS, "#Reqs", "#Errs"]
    for table in (latency_table, requests_table):
        table.align["Transaction"] = "l"

    for name, bucket, checks in rows:
        latency_table.add_row(_latency_row(name, bucket, checks, percentiles), divider=True)
        requests_table.add_row(_req_sec_row(name, bucket, checks))
    return latency_table, requests_table


def report(rows, requests, duration, data_transferred):
    latency_table, requests_table = report_tables(rows)
    data_transfer, data_unit = human_readable_bytes(data_transferred)
    print("\n" + "=" * 20 + " MITE Benchmark Report " + "=" * 20, end="\n\n")
    print("Latency")
    print(latency_table)
    print(LEGEND, end="\n\n")
    print("Req/Sec")
    print(requests_table, end="\n\n")
    print("=" * 27 + " Summary " + "=" * 27)
    print(f"{requests} requests in {duration:.2f}s, {data_transfer:.2f} {data_unit} data transferred", end="\n\n")
