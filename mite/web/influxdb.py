import logging
import os
from abc import abstractmethod, ABC
import threading
from collections import defaultdict
from dataclasses import dataclass
import time
from time import time_ns
from typing import cast
from concurrent.futures import ThreadPoolExecutor
from threading import BoundedSemaphore
from packaging.version import Version, InvalidVersion

from mite.exceptions import InfluxConfigError


logger = logging.getLogger(__name__)


@dataclass
class InfluxPoint:
    measurement: str
    tags: dict
    fields: dict
    time_ns: int


class _InfluxBackend(ABC):
    @abstractmethod
    def write_points(self, points: list[InfluxPoint]) -> None: ...

    @abstractmethod
    def close(self) -> None: ...


class _InfluxV2ClientBackend(_InfluxBackend):
    def __init__(self, *, url, token, org, bucket):
        from influxdb_client.client.influxdb_client import InfluxDBClient
        from influxdb_client.client.write.point import Point
        from influxdb_client.client.write_api import SYNCHRONOUS

        self._bucket = bucket
        self._org = org
        self._point_type = Point
        self._client = InfluxDBClient(url=url, token=token, org=org)
        self._write_api = self._client.write_api(write_options=SYNCHRONOUS)

    def write_points(self, points: list[InfluxPoint]) -> None:
        from influxdb_client.domain.write_precision import WritePrecision

        influx_points = []
        for point in points:
            influx_point = self._point_type(point.measurement)
            for tag_key, tag_value in point.tags.items():
                influx_point.tag(tag_key, tag_value)
            for field_key, field_value in point.fields.items():
                influx_point.field(field_key, field_value)
            influx_point.time(point.time_ns, write_precision=WritePrecision.NS)
            influx_points.append(influx_point)

        self._write_api.write(
            bucket=self._bucket,
            org=self._org,
            record=influx_points,
            write_precision=cast(WritePrecision, WritePrecision.NS),
        )

    def close(self) -> None:
        self._client.close()


class _InfluxV1Backend(_InfluxV2ClientBackend):
    def __init__(self, suffix=""):
        host = os.getenv(f"INFLUXDB_HOST{suffix}")
        username = os.getenv(f"INFLUXDB_USERNAME{suffix}")
        password = os.getenv(f"INFLUXDB_PASSWORD{suffix}")
        database = os.getenv(f"INFLUXDB_DATABASE{suffix}")

        if not host or not username or not password or not database:
            raise InfluxConfigError("Missing Influxdb1 config")

        retention_policy = os.getenv(f"INFLUXDB_RETENTION_POLICY{suffix}", "autogen")
        super().__init__(
            url=host,
            token=f"{username}:{password}",
            org="-",
            bucket=f"{database}/{retention_policy}",
        )


class _InfluxV2Backend(_InfluxV2ClientBackend):
    def __init__(self, suffix=""):
        host = os.getenv(f"INFLUXDB_HOST{suffix}")
        token = os.getenv(f"INFLUXDB_TOKEN{suffix}")
        bucket = os.getenv(f"INFLUXDB_BUCKET{suffix}")
        org = os.getenv(f"INFLUXDB_ORG{suffix}")

        if not host or not token or not bucket or not org:
            raise InfluxConfigError("Missing Influxdb config")

        super().__init__(url=host, token=token, org=org, bucket=bucket)


class _InfluxV3Backend(_InfluxBackend):
    def __init__(self, suffix=""):
        from influxdb_client_3 import InfluxDBClient3, Point

        host = os.getenv(f"INFLUXDB_HOST{suffix}")
        token = os.getenv(f"INFLUXDB_TOKEN{suffix}")
        database = os.getenv(f"INFLUXDB_DATABASE{suffix}")

        if not host or not token or not database:
            raise InfluxConfigError("Missing Influxdb config")

        self._point_type = Point
        self._client = InfluxDBClient3(
            host=host,
            token=token,
            database=database,
        )

    def write_points(self, points: list[InfluxPoint]) -> None:
        from influxdb_client.domain.write_precision import WritePrecision

        influx_points = []
        for point in points:
            influx_point = self._point_type(point.measurement)
            for tag_key, tag_value in point.tags.items():
                influx_point.tag(tag_key, tag_value)
            for field_key, field_value in point.fields.items():
                influx_point.field(field_key, field_value)
            influx_point.time(point.time_ns, write_precision=WritePrecision.NS)
            influx_points.append(influx_point)

        self._client.write(influx_points)

    def close(self) -> None:
        self._client.close()


def _create_influx_backend(suffix: str) -> _InfluxBackend:
    return _create_single_backend(suffix)


def _create_single_backend(suffix: str) -> _InfluxBackend:
    raw_version = os.getenv(f"INFLUXDB_VERSION{suffix}", "v3")
    try:
        major_version = Version(raw_version).major
    except (TypeError, InvalidVersion) as error:
        raise ValueError(f"Invalid INFLUXDB_VERSION: {raw_version}") from error

    backends = {
        1: _InfluxV1Backend,
        2: _InfluxV2Backend,
        3: _InfluxV3Backend,
    }

    try:
        return backends[major_version](suffix)
    except KeyError as error:
        raise InfluxConfigError(
            f"Unsupported InfluxDB major version: {major_version}"
        ) from error


class InfluxdbWriter:
    # After this many consecutive skipped writes (previous write still in
    # flight), escalate to an ERROR log -- a handful of skips under a load
    # spike is normal backpressure, but a sustained run means the backend
    # can't keep up at all and this needs to be visible, not just noise at
    # WARNING level.
    CONSECUTIVE_SKIP_ALERT_THRESHOLD = 50

    def __init__(self, suffix=""):
        try:
            self._backend = _create_influx_backend(suffix)
        except Exception as error:
            logger.exception("Failed to create InfluxDB client: %s", error)
            raise

        self._executor = ThreadPoolExecutor(max_workers=1)
        self._write_slots = BoundedSemaphore(value=1)
        self._skipped_writes = 0
        self._consecutive_skips = 0

    def _do_write(self, points):
        self._backend.write_points(points)

    def write_points(self, points):
        if not self._write_slots.acquire(blocking=False):
            self._skipped_writes += 1
            self._consecutive_skips += 1
            if self._consecutive_skips == self.CONSECUTIVE_SKIP_ALERT_THRESHOLD:
                logger.error(
                    "InfluxDB writer has skipped %d consecutive writes -- the backend is "
                    "not keeping up with the current write cadence",
                    self._consecutive_skips,
                )
            elif self._consecutive_skips % self.CONSECUTIVE_SKIP_ALERT_THRESHOLD == 0:
                logger.error(
                    "InfluxDB writer is still falling behind: %d consecutive writes skipped "
                    "(%d total)",
                    self._consecutive_skips, self._skipped_writes,
                )
            else:
                logger.warning(
                    "Skipping InfluxDB write because a previous write is still pending "
                    "(%d skipped so far, this batch had %d points)",
                    self._skipped_writes, len(points),
                )
            return None

        self._consecutive_skips = 0
        try:
            future = self._executor.submit(self._do_write, points)
        except Exception:
            self._write_slots.release()
            raise

        future.add_done_callback(self._complete_write)
        return future

    def _complete_write(self, future):
        self._write_slots.release()
        try:
            future.result()
        except Exception:
            logger.exception("Failed to write to InfluxDB")

    def close(self):
        self._executor.shutdown(wait=True)
        self._backend.close()

class InfluxStat:
    def __init__(self, name, message):
        self._lock = threading.Lock()
        self.name = name
        self.labels = message["labels"]
        self.metrics = defaultdict(float, message["metrics"])

    def to_points(self, time_ns, touched_keys=None):
        points = []
        with self._lock:
            for k, v in self.metrics.items() if touched_keys is None else (
                (k, self.metrics[k]) for k in touched_keys):
                tags = dict(zip(self.labels, k))
                points.append(InfluxPoint(
                    measurement=self.name,
                    tags=tags,
                    fields={"value": v},
                    time_ns=time_ns,
                ))
        return points


class InfluxCounter(InfluxStat):
    def __init__(self, name, message):
        super().__init__(name, message)
        self.metrics = defaultdict(int, {k: int(v) for k, v in message["metrics"].items()})
        self._prev_metrics = defaultdict(int)

    def update(self, message):
        touched_keys = set()
        with self._lock:
            for k, v in message["metrics"].items():
                self.metrics[k] += int(v)
                touched_keys.add(k)
        return touched_keys

    def to_points(self, time_ns, touched_keys=None):
        points = []
        with self._lock:
            for k, v in self.metrics.items() if touched_keys is None else (
                (k, self.metrics[k]) for k in touched_keys):
                tags = dict(zip(self.labels, k))
                delta = max(0, v - self._prev_metrics[k])
                points.append(InfluxPoint(
                    measurement=self.name,
                    tags=tags,
                    fields={"value": delta, "value_cumulative": v},
                    time_ns=time_ns,
                ))
                self._prev_metrics[k] = v
        return points

class InfluxGauge(InfluxStat):
    def __init__(self, name, message):
        super().__init__(name, message)
        self.metrics = defaultdict(float, {k: float(v) for k, v in message["metrics"].items()})
    def update(self, message):
        touched_keys = set()
        with self._lock:
            for k, v in message["metrics"].items():
                self.metrics[k] = float(v)
                touched_keys.add(k)
        return touched_keys


class InfluxHistogram(InfluxStat):

    PERCENTILES = [0.50, 0.75, 0.90, 0.95, 0.99]

    def __init__(self, name, message, include_buckets=False):
        self._lock = threading.Lock()
        self.name = name
        self.labels = message["labels"]
        self.bins = tuple(message["bins"])
        self.include_buckets = include_buckets

        # Local n, not self.bins, matching mite.stats.Histogram. Not a live
        # bug: the lock in InfluxStat makes this class uncopyable anyway.
        n = len(self.bins)
        self.bin_counts = defaultdict(lambda: [0] * n)
        self.sums = defaultdict(float)
        self.total_counts = defaultdict(int)

        self._prev_bin_counts = defaultdict(lambda: [0] * n)
        self._prev_sums = defaultdict(float)
        self._prev_total_counts = defaultdict(int)

        for k, v in message.get("bin_counts", {}).items():
            self.bin_counts[k] = list(v)
        for k, v in message.get("total_counts", {}).items():
            self.total_counts[k] = int(v)
        for k, v in message.get("sums", {}).items():
            self.sums[k] = float(v)

    def update(self, message):
        touched_keys = set()
        with self._lock:
            for k, v in message["total_counts"].items():
                self.total_counts[k] += int(v)
                touched_keys.add(k)
            for k, v in message["sums"].items():
                self.sums[k] += float(v)
                touched_keys.add(k)
            for k, v in message["bin_counts"].items():
                bin_counts = self.bin_counts[k]
                for i, count in enumerate(v):
                    bin_counts[i] += int(count)
                touched_keys.add(k)
        return touched_keys

    def _percentile_from_buckets(self, bin_counts, total):
        if total == 0:
            return {f"p{int(p*100)}": 0.0 for p in self.PERCENTILES}

        result = {}
        for p in self.PERCENTILES:
            target = p * total
            prev_count = 0
            prev_bound = 0.0

            for bound, count in zip(self.bins, bin_counts):
                if count >= target:
                    if count == prev_count:
                        result[f"p{int(p*100)}"] = float(bound)
                    else:
                        fraction = (target - prev_count) / (count - prev_count)
                        result[f"p{int(p*100)}"] = float(prev_bound + fraction * (bound - prev_bound))
                    break
                prev_count = count
                prev_bound = bound
            else:
                result[f"p{int(p*100)}"] = float(self.bins[-1])
        return result

    def _calculate_delta(self, k):
        current_bin_counts = self.bin_counts[k]
        prev_bin_counts = self._prev_bin_counts[k]
        delta_bin_counts = [max(0, c - p) for c, p in zip(current_bin_counts, prev_bin_counts)]
        delta_total = max(0, self.total_counts[k] - self._prev_total_counts[k])
        delta_sum = max(0.0, self.sums[k] - self._prev_sums[k])
        return delta_bin_counts, delta_total, delta_sum

    def to_points(self, time_ns, touched_keys=None):
        points = []
        with self._lock:
            keys_to_iterate = self.total_counts if touched_keys is None else touched_keys

            for k in sorted(keys_to_iterate):
                tags = dict(zip(self.labels, k))
                bin_counts = self.bin_counts[k]
                total = self.total_counts[k]
                message_sum = self.sums[k]

                delta_bin_counts, delta_total, delta_sum = self._calculate_delta(k)

                cumulative_percentile = self._percentile_from_buckets(bin_counts, total)
                delta_percentile = self._percentile_from_buckets(delta_bin_counts, delta_total)

                fields = {
                    "p50": delta_percentile["p50"],
                    "p75": delta_percentile["p75"],
                    "p90": delta_percentile["p90"],
                    "p95": delta_percentile["p95"],
                    "p99": delta_percentile["p99"],
                    "sum": delta_sum,
                    "count": delta_total,
                    "avg": delta_sum / delta_total if delta_total > 0 else 0.0,
                    "p50_cumulative": cumulative_percentile["p50"],
                    "p75_cumulative": cumulative_percentile["p75"],
                    "p90_cumulative": cumulative_percentile["p90"],
                    "p95_cumulative": cumulative_percentile["p95"],
                    "p99_cumulative": cumulative_percentile["p99"],
                    "sum_cumulative": message_sum,
                    "count_cumulative": total,
                    "avg_cumulative": message_sum / total if total > 0 else 0.0,
                }

                points.append(InfluxPoint(
                    measurement=f"{self.name}_summary",
                    tags=tags,
                    fields=fields,
                    time_ns=time_ns,
                ))

                if self.include_buckets:
                    for bin_label, bin_count in zip(self.bins, bin_counts):
                        points.append(InfluxPoint(
                            measurement=f"{self.name}_bucket",
                            tags={**tags, "le": str(bin_label)},
                            fields={"count": int(bin_count)},
                            time_ns=time_ns,
                        ))

                    points.append(InfluxPoint(
                        measurement=f"{self.name}_bucket",
                        tags={**tags, "le": "+Inf"},
                        fields={"count": int(total)},
                        time_ns=time_ns,
                    ))

                self._prev_bin_counts[k] = list(bin_counts)
                self._prev_total_counts[k] = total
                self._prev_sums[k] = message_sum

        return points


INFLUX_STAT_TYPES = {"Counter": InfluxCounter, "Gauge": InfluxGauge, "Histogram": InfluxHistogram}

class InfluxMetrics(InfluxdbWriter):
    # Aggregator dumps every ~0.25s (shared with the other stats outputs, so that
    # cadence can't be changed here), but a single InfluxDB write consistently
    # takes longer than that under load, so points are buffered across
    # several send() calls and only actually written at this slower
    # cadence instead of dropping batches via the writer's semaphore.
    MIN_FLUSH_INTERVAL = 1.0
    # Hard cap on buffered points so a stalled/unreachable backend can't grow
    # memory unbounded over a long test run, so oldest points are dropped.
    MAX_PENDING_POINTS = 5000

    def __init__(self, include_buckets=False, suffix=""):
        super().__init__(suffix=suffix)
        self.include_buckets = include_buckets
        self.stats = {}
        self._pending_points = []
        self._last_flush_time = time.monotonic()

    def send(self, message):
        logger.debug("message to iterate in influxdb metrics: %s", message)
        dirty_keys = {}
        for stat in message:
            name = stat["name"]
            if name not in self.stats:
                if stat["type"] == "Histogram":
                    self.stats[name] = InfluxHistogram(name, stat, include_buckets=self.include_buckets)
                else:
                    self.stats[name] = INFLUX_STAT_TYPES[stat["type"]](name, stat)
                dirty_keys[name] = None
            else:
                dirty_keys[name] = self.stats[name].update(stat)

        tns = time_ns()
        for name, stat in self.stats.items():
            if name in dirty_keys:
                self._pending_points.extend(stat.to_points(tns, touched_keys=dirty_keys[name]))

        if len(self._pending_points) > self.MAX_PENDING_POINTS:
            dropped = len(self._pending_points) - self.MAX_PENDING_POINTS
            self._pending_points = self._pending_points[-self.MAX_PENDING_POINTS:]
            logger.error(
                "InfluxDB pending point backlog exceeded %d, dropped %d oldest points",
                self.MAX_PENDING_POINTS, dropped,
            )

        now = time.monotonic()
        if self._pending_points and now - self._last_flush_time >= self.MIN_FLUSH_INTERVAL:
            future = self.write_points(self._pending_points)
            if future is not None:
                # only clear once the batch was actually accepted for writing
                # otherwise we'd silently drop points on a busy writer
                self._pending_points = []
                self._last_flush_time = now

    def close(self):
        if self._pending_points:
            self.write_points(self._pending_points)
            self._pending_points = []
        super().close()


def _env_flag(name):
    return os.getenv(name, "").strip().lower() in ("1", "true", "yes", "on")


def influxdb_output(spec, opts):
    """``mite_stats_outputs`` factory: write stats to the InfluxDB configured
    by the ``INFLUXDB_*`` environment variables with this instance's suffix.
    ``INFLUXDB_INCLUDE_BUCKETS{suffix}=true`` also writes raw histogram
    buckets."""
    return InfluxMetrics(
        include_buckets=_env_flag(f"INFLUXDB_INCLUDE_BUCKETS{spec.suffix}"),
        suffix=spec.suffix,
    )
