import importlib.metadata
import logging
import math
import statistics
import time
from collections import defaultdict
from dataclasses import dataclass, field

from .message_types import ERRORS
from .utils import log_missing_dependencies, missing_dependency, spec_import

logger = logging.getLogger(__name__)

BENCHMARK_REQUESTS_ENTRY_POINT_GROUP = "mite_benchmark_requests"


class MsgOutput:
    def __init__(self, opts):
        self._logger = logging.getLogger("MSG")

    def process_message(self, msg):
        stacktrace = msg.pop("stacktrace", None)
        if stacktrace and self._logger.isEnabledFor(logging.WARNING):
            message = msg.pop("message", None)
            ex_type = msg.pop("ex_type", None)
            start = f'[{msg.pop("type", None)}] {msg.pop("time", None):.6f}'
            end = ", ".join(f"{k}={v}" for k, v in sorted(msg.items()))
            self._logger.warning(
                "%s %s\n%s: %s\n%s", start, end, ex_type, message, stacktrace
            )
        elif self._logger.isEnabledFor(logging.DEBUG):
            start = f'[{msg.pop("type", None)}] {msg.pop("time", None):.6f}'
            end = ", ".join(f"{k}={v}" for k, v in sorted(msg.items()))
            self._logger.debug("%s %s", start, end)


class DebugMessageOutput:
    def __init__(self, opts):
        self._logger = logging.getLogger("Debug Logger")

    def process_message(self, message):
        text = message.get("text")
        if message.get("type") == "debug_console_message" and text:
            self._logger.info(text)


# Keep in sync with the --benchmark-percentiles default in mite/__main__.py
DEFAULT_BENCHMARK_PERCENTILES = "50:0,90:0,98:0,99:0"
# Config key for the settings that apply to the run as a whole
ALL_TRANSACTIONS_KEY = "*"
# Setting name for an error threshold, matching --max-errors-threshold
MAX_ERRORS_THRESHOLD_KEY = "max_errors_threshold"


@dataclass
class BenchmarkSpec:
    """Percentile thresholds and an optional error threshold.

    `percentiles` is [(percentile, threshold_ms), ...], a threshold of 0
    meaning report only. `max_errors_threshold` of None means errors aren't
    checked; 0 means no errors are allowed.
    """

    percentiles: list = field(default_factory=list)
    max_errors_threshold: int = None


def _validated(pct_thresholds, source):
    for percentile, threshold in pct_thresholds:
        if not 1 <= percentile <= 99:
            raise ValueError(f"{source}: percentile {percentile} must be between 1 and 99")
        if threshold < 0:
            raise ValueError(f"{source}: threshold {threshold} must not be negative")
    return pct_thresholds


def _parse_pct_spec(spec):
    """Parse a "percentile:threshold_ms,..." string into [(int, int), ...]."""
    if not spec:
        return []
    return _validated(
        [
            (int(percentile), int(threshold))
            for percentile, threshold in (p.split(":") for p in spec.split(","))
        ],
        spec,
    )


def _benchmark_spec_from_dict(settings, source):
    """Integer keys are percentiles; string keys are named settings."""
    if not isinstance(settings, dict):
        raise ValueError(
            f"{source}: expected a {{percentile: threshold_ms}} dict, got {settings!r}"
        )
    spec = BenchmarkSpec()
    for key, value in settings.items():
        if key == MAX_ERRORS_THRESHOLD_KEY:
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(
                    f"{source}: {MAX_ERRORS_THRESHOLD_KEY} must be a non-negative "
                    f"integer, got {value!r}"
                )
            spec.max_errors_threshold = value
        elif isinstance(key, str):
            raise ValueError(
                f"{source}: unknown setting {key!r}; expected an integer percentile "
                f"or {MAX_ERRORS_THRESHOLD_KEY!r}"
            )
        else:
            spec.percentiles.append((int(key), int(value)))
    _validated(spec.percentiles, source)
    return spec


def load_benchmark_percentiles(value):
    """Resolve --benchmark-percentiles into (run_spec, {transaction: spec}).

    Both are BenchmarkSpecs.

    `value` is either the inline "percentile:threshold_ms,..." format, or a mite
    spec ("module:attribute") naming a flat dict keyed by transaction name,
    matched exactly (nested transactions use their full "outer :: inner" name):

        {
            "*": {50: 0, 90: 200, "max_errors_threshold": 5},
            "Login": {90: 300, 99: 800, "max_errors_threshold": 0},
            "Login :: Fetch token": {99: 500},
        }

    "*" sets the percentiles for the whole run only, exactly as the inline
    format does; it is a literal key, not a wildcard pattern. Its
    max_errors_threshold overrides --max-errors-threshold. Only transactions
    with their own entry are tracked, reported and checked against thresholds;
    a transaction's errors are only checked if it sets max_errors_threshold.

    Module names can't start with a digit, which distinguishes the two forms.
    """
    # TODO: discuss whether we're happy with this flat "*" + transaction name
    # keyed dict as the DSL for benchmark thresholds, and whether the option
    # needs renaming now that it also holds error thresholds.
    value = value or DEFAULT_BENCHMARK_PERCENTILES
    if value[0].isdigit():
        return BenchmarkSpec(_parse_pct_spec(value)), {}

    config = spec_import(value)
    if not isinstance(config, dict):
        raise ValueError(
            f"--benchmark-percentiles spec {value} must refer to a dict, "
            f"got {type(config).__name__}"
        )
    run_spec = (
        _benchmark_spec_from_dict(
            config[ALL_TRANSACTIONS_KEY], f"{value}[{ALL_TRANSACTIONS_KEY!r}]"
        )
        if ALL_TRANSACTIONS_KEY in config
        else BenchmarkSpec(_parse_pct_spec(DEFAULT_BENCHMARK_PERCENTILES))
    )
    transaction_specs = {
        transaction: _benchmark_spec_from_dict(settings, f"{value}[{transaction!r}]")
        for transaction, settings in config.items()
        if transaction != ALL_TRANSACTIONS_KEY
    }
    return run_spec, transaction_specs


def _percentile(sorted_values, percentile):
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


class _StatsBucket:
    """Response time and throughput samples for a run, or one transaction of a run."""

    def __init__(self):
        self.resp_times = []
        self.recent_resp_times = []
        self.req_sec_store = []
        self.req_total = 0
        self.req_recent = 0
        self.error_total = 0
        self.error_recent = 0
        self.data_transferred = 0

    def add_response(self, total_time, download_size=0):
        self.recent_resp_times.append(total_time)
        self.data_transferred += download_size
        self.req_total += 1
        self.req_recent += 1

    def add_error(self):
        self.error_total += 1
        self.error_recent += 1

    def flush(self, elapsed=None):
        """Move the current period into the run totals.

        Pass `elapsed` to record a req/s sample for the period; omit it for a
        partial period, whose rate would not be comparable to full periods.
        """
        self.resp_times.extend(self.recent_resp_times)
        if elapsed and self.req_recent:
            self.req_sec_store.append(self.req_recent / elapsed)
        self.recent_resp_times.clear()
        self.req_recent = 0
        self.error_recent = 0

    def percentiles(self, pct_thresholds):
        """Return [(percentile, threshold, value_or_None), ...]."""
        if len(self.resp_times) < 2:
            return [(p, t, None) for p, t in pct_thresholds]
        resp_times = sorted(self.resp_times)
        return [(p, t, _percentile(resp_times, p)) for p, t in pct_thresholds]

    @property
    def resp_time_mean(self):
        return _mean(self.resp_times)

    @property
    def resp_time_min(self):
        return min(self.resp_times, default=None)

    @property
    def resp_time_max(self):
        return max(self.resp_times, default=None)

    @property
    def resp_time_stdev(self):
        return _stdev(self.resp_times)

    @property
    def resp_time_within_stdev(self):
        return _within_stdev(self.resp_times)

    @property
    def req_sec_mean(self):
        return _mean(self.req_sec_store)

    @property
    def req_sec_min(self):
        return min(self.req_sec_store, default=None)

    @property
    def req_sec_max(self):
        return max(self.req_sec_store, default=None)

    @property
    def req_sec_stdev(self):
        return _stdev(self.req_sec_store)

    @property
    def req_sec_within_stdev(self):
        return _within_stdev(self.req_sec_store)


def _mean(samples):
    return statistics.fmean(samples) if samples else None


def _stdev(samples):
    return statistics.stdev(samples) if len(samples) >= 2 else None


def _within_stdev(samples):
    """Percentage of samples within mean +/- one standard deviation."""
    stdev = _stdev(samples)
    if stdev is None:
        return None
    mean = statistics.fmean(samples)
    return sum(abs(x - mean) < stdev for x in samples) / len(samples) * 100


class GenericStatsOutput:
    def __init__(self, opts, period=2):
        self._period = period
        # get the state of the journey_logging attribute from the
        # opts dictionary
        self._journey_logging = opts.get("--journey-logging", False)
        if self._journey_logging is not False:
            self._journey_logging = True
        self._hide_constant_logs = opts.get("--hide-constant-logs")
        self._report = opts.get("--report")
        self._logger = logging.getLogger(f"{self.log_name} Stats")
        self._init_time = time.time()
        self._start_t = None
        self._scenarios_completed_time = 0
        self._global = _StatsBucket()
        self._error_journeys = defaultdict(int)
        self._without_response_time = set()
        # TODO: decide whether a transaction's percentiles should stand alone
        # (current behaviour) or be merged over the "*" percentiles.
        self._run_spec, self._transaction_specs = load_benchmark_percentiles(
            opts.get("--benchmark-percentiles")
        )
        self._cli_max_errors_threshold = int(opts.get("--max-errors-threshold") or 0)
        # Only configured transactions are tracked, keyed by their full (nested)
        # name; they're reported even with no samples. Everything else only
        # counts towards the global stats.
        # TODO: consider also rolling nested transactions up into their parents.
        self._transactions = {
            transaction: _StatsBucket() for transaction in self._transaction_specs
        }

    def _pct(self, percentile):
        """Formatted percentile of the current period's response times.

        Requires that the recent response times are sorted.
        """
        value = _percentile(self._global.recent_resp_times, percentile)
        return "None" if value is None else f"{value:.6f}"

    @property
    def error_total(self):
        return self._global.error_total

    def print_output(self, t):
        dt = t - self._start_t
        recent = self._global
        recent.recent_resp_times.sort()
        if not self._hide_constant_logs:
            self._logger.info(
                f"Total> #Reqs:{recent.req_total} #Errs:{recent.error_total}"
            )
        # only output journey logs if the --journey_logging switch is set
        if self._journey_logging:
            for journey, errors in self._error_journeys.items():
                self._logger.info(f"Total errors for {journey} :{errors}")
        if not self._hide_constant_logs:
            self._logger.info(
                f"Last {self._period} Secs> #Reqs:{recent.req_recent} #Errs:{recent.error_recent} "
                + f"Req/S:{recent.req_recent / dt:.1f} min:{self._pct(0)} "
                + f"25%:{self._pct(25)} 50%:{self._pct(50)} 75%:{self._pct(75)} "
                + f"90%:{self._pct(90)} 99%:{self._pct(99)} 99.9%:{self._pct(99.9)} "
                + f"max:{self._pct(100)}",
            )

    def _buckets(self):
        yield self._global
        yield from self._transactions.values()

    def _end_period(self, t):
        self.print_output(t)
        elapsed = t - self._start_t
        for bucket in self._buckets():
            bucket.flush(elapsed)
        self._start_t = t

    def finalise(self):
        """Fold the final, partial period into the run totals.

        Its response times are kept, but no req/s sample is recorded as the
        rate over a truncated period isn't comparable to full periods.
        """
        for bucket in self._buckets():
            bucket.flush()

    def _transaction_name(self, message):
        name = message.get("transaction")
        if name and name.startswith("__root__ :: "):
            return name.removeprefix("__root__ :: ")
        return name

    def _buckets_for(self, message):
        yield self._global
        bucket = self._transactions.get(self._transaction_name(message))
        if bucket is not None:
            yield bucket

    def process_message(self, message):
        if "type" not in message:
            return
        msg_type = message["type"]
        t = time.time()
        if self._start_t is None:
            self._start_t = t
        if self._start_t + self._period < t:
            self._end_period(t)
        if msg_type in self.message_types:
            response_time = self.response_time(message)
            if response_time is None:
                self._ignore_without_response_time(msg_type)
                return
            for bucket in self._buckets_for(message):
                bucket.add_response(response_time, message.get("download_size", 0))
        elif msg_type in ERRORS:
            for bucket in self._buckets_for(message):
                bucket.add_error()
            if self._journey_logging:
                self._error_journeys[message.get("journey")] += 1

    def response_time(self, message):
        """The response time, in seconds, to count for a request message, or
        None not to count it.

        This is the request's ``total_time``. Override it in a subclass to
        count something else, for example to leave out a delay a test adds
        on purpose; see "Adjusting response times" in docs/benchmark.rst.
        Don't change `message`: every processor is given the same one.
        """
        return message.get("total_time")

    def _ignore_without_response_time(self, msg_type):
        # A plugin may send a request message without a total_time when the
        # timings it needs aren't available. It isn't counted, rather than
        # raising into the journey that sent it.
        if msg_type not in self._without_response_time:
            self._without_response_time.add(msg_type)
            self._logger.debug(
                f"Not counting {msg_type} messages without a response time as requests"
            )

    @property
    def transaction_stats(self):
        return dict(self._transactions)

    @property
    def percentiles_by_transaction(self):
        return {
            transaction: bucket.percentiles(
                self._transaction_specs[transaction].percentiles
            )
            for transaction, bucket in self._transactions.items()
        }

    @property
    def percentiles_list_resp_time_store(self):
        if not self._global.resp_times:
            return []
        return self._global.percentiles(self._run_spec.percentiles)

    @property
    def max_errors_threshold(self):
        """The run's error threshold: the "*" config's max_errors_threshold if
        set, otherwise --max-errors-threshold. 0 allows no errors."""
        if self._run_spec.max_errors_threshold is not None:
            return self._run_spec.max_errors_threshold
        return self._cli_max_errors_threshold

    @property
    def transaction_max_errors_thresholds(self):
        """{transaction: max_errors_threshold} for transactions that set one."""
        return {
            transaction: spec.max_errors_threshold
            for transaction, spec in self._transaction_specs.items()
            if spec.max_errors_threshold is not None
        }

    # Run-level accessors, returning 0 rather than None for threshold checks
    @property
    def _req_total(self):
        return self._global.req_total

    @property
    def _data_transferred(self):
        return self._global.data_transferred

    @property
    def _resp_time_min(self):
        return self._global.resp_time_min or 0

    @property
    def _resp_time_max(self):
        return self._global.resp_time_max or 0

    @property
    def _req_sec_min(self):
        return self._global.req_sec_min or 0

    @property
    def _req_sec_max(self):
        return self._global.req_sec_max or 0

    @property
    def mean_resp_time(self):
        return self._global.resp_time_mean or 0

    @property
    def req_sec_mean(self):
        return self._global.req_sec_mean or 0

    @property
    def resp_time_standard_deviation(self):
        return self._global.resp_time_stdev or 0

    @property
    def req_sec_standard_deviation(self):
        return self._global.req_sec_stdev or 0

    @property
    def resp_time_within_standard_deviation(self):
        return self._global.resp_time_within_stdev or 0

    @property
    def req_sec_within_standard_deviation(self):
        return self._global.req_sec_within_stdev or 0


def load_benchmark_request_types():
    """Message types the benchmark counts as requests: those plugins register
    through the ``mite_benchmark_requests`` entry point group (each a
    collection of message type names, whose messages have a ``total_time``).
    A plugin whose dependencies aren't installed is skipped, logged at INFO;
    one that fails to import for another reason is skipped with a warning."""
    types = set()
    missing = {}
    for entry_point in importlib.metadata.entry_points(group=BENCHMARK_REQUESTS_ENTRY_POINT_GROUP):
        try:
            types.update(entry_point.load())
        except ImportError as e:
            module = missing_dependency(e, entry_point)
            if module is not None:
                missing[entry_point.name] = module
                continue
            logger.warning(
                f"Not counting {entry_point.name} messages as benchmark requests: "
                f"it could not be loaded on this host: {e}"
            )
    log_missing_dependencies(logger, "benchmark request types", missing)
    return frozenset(types)


class RequestStatsOutput(GenericStatsOutput):
    """Benchmark statistics for the message types plugins register as
    requests (see :func:`load_benchmark_request_types`)."""

    log_name = "Request"

    def __init__(self, opts, period=2):
        super().__init__(opts, period)
        self.message_types = load_benchmark_request_types()
