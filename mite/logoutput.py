import importlib.metadata
import logging
import statistics
import time
from collections import defaultdict

from .benchmark import RUN, load_benchmark
from .benchmark import percentile as percentile_of
from .message_types import ERRORS
from .utils import log_missing_dependencies, missing_dependency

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
        self._logger = logging.getLogger(f"{self.log_name} Stats")
        self._init_time = time.time()
        self._start_t = None
        self._scenarios_completed_time = 0
        self._global = _StatsBucket()
        self._error_journeys = defaultdict(int)
        self._without_response_time = set()
        self.benchmark = load_benchmark(opts.get("--benchmark"))
        # Only transactions in the benchmark are tracked, keyed by their full
        # (nested) name; they're reported even with no samples. Everything
        # else only counts towards the run's stats.
        self._transactions = {
            transaction: _StatsBucket() for transaction in self.benchmark if transaction != RUN
        }

    def _pct(self, percentile):
        """Formatted percentile of the current period's response times.

        Requires that the recent response times are sorted.
        """
        value = percentile_of(self._global.recent_resp_times, percentile)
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
    def benchmark_rows(self):
        """(name, stats, Checks) for the run, as "*", then each transaction
        in the benchmark."""
        return [
            (RUN, self._global, self.benchmark[RUN]),
            *((name, self._transactions[name], self.benchmark[name]) for name in sorted(self._transactions)),
        ]

    @property
    def _req_total(self):
        return self._global.req_total

    @property
    def _data_transferred(self):
        return self._global.data_transferred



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
