"""The scenario and journey commands, which run tests on this machine."""

import asyncio
import gc
import logging
import sys
import time
import tracemalloc

from prettytable import PrettyTable

from mite.datapools import SingleRunDataPoolWrapper
from mite.logoutput import ALL_TRANSACTIONS_KEY, DebugMessageOutput, RequestStatsOutput

from ..collector import Collector
from ..controller import Controller
from ..recorder import Recorder
from ..stats import Aggregator
from ..stats_outputs import load_stats_outputs
from ..utils import pack_msg, spec_import
from ..volume_model import oneshot_vm
from .command import command
from .common import (
    _create_config_manager,
    _create_runner,
    _create_scenario_manager,
    _create_sender,
    _get_scenario_with_kwargs,
)


# Options shared by every command that runs a test on this machine
TEST_OPTIONS = """\
Test options:
    --config=CONFIG_SPEC           Config loader (module:attribute) [default: mite.config:default_config_loader]
    --add-to-config=KEY:VALUE      Set a config value, in addition to the loaded config; repeatable
    --report                       Print the benchmark report at the end
    --hide-constant-logs           Don't log the stats every 2 seconds
    --journey-logging              Log the number of errors in each journey
    --stats-output=URL             Also send stats to the output at URL; repeatable (see mite exporter --help)
    --max-errors-threshold=N       Most errors allowed before the test fails [default: 0]
    --max-response-time-threshold=MS                  Fail if the slowest response is slower; 0 to not check [default: 0]
    --mean-response-time-threshold=MS                 Fail if the mean response time is higher; 0 to not check [default: 0]
    --standard-deviation-response-time-threshold=MS   Fail if the response time standard deviation is higher; 0 to not check [default: 0]
    --standard-deviation-req-sec-threshold=N          Fail if the requests per second standard deviation is higher; 0 to not check [default: 0]
    --benchmark-percentiles=VALUE  Percentile:threshold_ms pairs, comma separated, or a spec (module:attribute) of per-transaction settings; see docs/benchmark.rst [default: 50:0,90:0,98:0,99:0]
    --spawn-rate=NUM_PER_SECOND    Maximum number of journeys started per second [default: 1000]
    --max-loop-delay=SECONDS       How often, in seconds, the volume models are evaluated [default: 1]
    --min-loop-delay=SECONDS       Unused [default: 0]
    --delay-start-seconds=DELAY    Wait before starting [default: 0]
    --runner-max-journeys=NUMBER   Most journeys to run at once; no limit by default
    --message-processors=CLASSES   Classes (module:attribute, comma separated) given every message [default: mite.logoutput:RequestStatsOutput,mite.logoutput:MsgOutput]
    --collector-dir=DIRECTORY      Directory to write all messages to [default: collector_data]
    --collector-roll=LINES         Messages per collector file [default: 100000]
    --recorder-dir=DIRECTORY       Directory to write created test data to [default: recorder_data]
    --message-socket=SOCKET        Socket for the sender given to scenario functions that take one [default: tcp://127.0.0.1:14302]
    --debugging                    Drop into the debugger (pdb) when a journey fails, then exit
    --memory-tracing               Print memory allocation differences every 60 seconds
"""

SCENARIO_USAGE = f"""\
Run a scenario on this machine, with its volume models, until they finish.
To spread a scenario over several machines, use mite controller and mite runner.

Usage:
    mite scenario test [options] [--add-to-config=KEY:VALUE]... [--stats-output=URL]... SCENARIO_SPEC

Arguments:
    SCENARIO_SPEC  The scenario (module:attribute)

{TEST_OPTIONS}
Examples:
    mite scenario test mite.example:scenario

    # fail the test if there are more than 25 errors, or the 90th percentile is 400ms or more
    mite scenario test my_tests.scenarios:checkout --report --max-errors-threshold=25 --benchmark-percentiles=50:0,90:400

    # set the config value test_msg
    mite scenario test mite.example:scenario --add-to-config=test_msg:Hello
"""

JOURNEY_USAGE = f"""\
Run a single journey on this machine: "test" runs it repeatedly at --volume
concurrent journeys until stopped or its datapool runs out; "run" runs it once.

Usage:
    mite journey test [options] [--add-to-config=KEY:VALUE]... [--stats-output=URL]... JOURNEY_SPEC [DATAPOOL_SPEC]
    mite journey run [options] [--add-to-config=KEY:VALUE]... JOURNEY_SPEC [DATAPOOL_SPEC]

Arguments:
    JOURNEY_SPEC   The journey (module:attribute)
    DATAPOOL_SPEC  The datapool (module:attribute) to give it data

Options:
    --volume=NUMBER  Number of journeys to run at once, for journey test [default: 1]

{TEST_OPTIONS}
Examples:
    mite journey test mite.example:journey mite.example:datapool

    # set the config value test_msg, with an environment variable or --add-to-config
    MITE_CONF_test_msg="Hello from mite" mite journey test mite.example:journey mite.example:datapool
    mite journey test mite.example:journey mite.example:datapool --add-to-config=test_msg:Hello

    # run it once, and debug it if it fails
    mite journey run my_tests.journeys:checkout --debugging
"""


class DirectRunnerTransport:
    def __init__(self, controller):
        self._controller = controller

    async def hello(self):
        return self._controller.hello()

    async def request_work(self, runner_id, current_work, completed_data_ids, max_work):
        return await self._controller.request_work(
            runner_id, current_work, completed_data_ids, max_work
        )

    async def bye(self, runner_id):
        return self._controller.bye(runner_id)


class DirectReciever:
    def __init__(self):
        self._listeners = []
        self._raw_listeners = []

    def add_listener(self, listener):
        self._listeners.append(listener)

    def filter_listeners(self, clazz):
        return list(
            filter(
                lambda listener: isinstance(listener.__self__, clazz),
                self._listeners,
            )
        )

    def add_raw_listener(self, raw_listener):
        self._raw_listeners.append(raw_listener)

    def recieve(self, msg):
        for listener in self._listeners:
            listener(msg)
        packed_msg = pack_msg(msg)
        for raw_listener in self._raw_listeners:
            raw_listener(packed_msg)


def _setup_msg_processors(receiver, opts):
    collector = Collector(opts["--collector-dir"], int(opts["--collector-roll"]))
    recorder = Recorder(opts["--recorder-dir"])
    receiver.add_listener(recorder.process_message)
    receiver.add_raw_listener(collector.process_raw_message)

    extra_processors = [
        spec_import(x)(opts) for x in opts["--message-processors"].split(",") if x
    ]

    for processor in extra_processors:
        if hasattr(processor, "process_message"):
            receiver.add_listener(processor.process_message)
        elif hasattr(processor, "process_raw_message"):
            receiver.add_raw_listener(processor.process_raw_message)
        else:
            logging.error(
                f"Class {processor.__name__} does not have a process(_raw)_message method!"
            )

    # One aggregator for all stats outputs, closed (sending its final dump)
    # with the other processors at the end of the test
    stats_outputs = load_stats_outputs(opts.get("--stats-output") or [], opts)
    if stats_outputs:
        aggregator = Aggregator(stats_outputs)
        receiver.add_listener(aggregator.process)
        extra_processors.append(aggregator)
    return extra_processors


def _get_request_stats_output(receiver):
    """The one RequestStatsOutput (or subclass) among the message
    processors, which the benchmark uses. Exits if there isn't exactly one:
    the error threshold always applies, so without it the test would run to
    the end and then fail."""
    outputs = [listener.__self__ for listener in receiver.filter_listeners(RequestStatsOutput)]
    if not outputs:
        sys.exit(
            "mite: --message-processors must include mite.logoutput:RequestStatsOutput, "
            "or a subclass of it, which the error and response time thresholds and "
            "--report use"
        )
    if len(outputs) > 1:
        names = ", ".join(f"{type(o).__module__}:{type(o).__name__}" for o in outputs)
        sys.exit(
            "mite: --message-processors must include only one of "
            f"mite.logoutput:RequestStatsOutput and its subclasses, for the benchmark; got {names}"
        )
    return outputs[0]


def print_diff(snapshot1, snapshot2):
    top_stats = snapshot2.compare_to(snapshot1, "lineno")
    printed = 0
    for stat in top_stats:
        if any(
            x in stat.traceback._frames[0][0]
            for x in ("linecache.py", "traceback.py", "tracemalloc.py")
        ):
            continue
        print(stat)
        printed += 1
        if printed > 10:
            break


async def mem_snapshot(initial_snapshot, interval=60):
    last_snapshot = None
    snapshot = None
    while True:
        await asyncio.sleep(interval)
        last_snapshot = snapshot
        gc.collect()
        snapshot = tracemalloc.take_snapshot()
        print("Differences from initial:")
        print_diff(initial_snapshot, snapshot)
        if last_snapshot is not None:
            print("Differences from last:")
            print_diff(last_snapshot, snapshot)


async def controller_report(controller, receiver):
    while True:
        await asyncio.sleep(1)
        controller.report(receiver.recieve)


def time_unit_format(number):
    return f"{number * 1000:.2f}ms" if number < 1 else f"{number:.3f}s"


def test_scenarios(test_name, opts, scenarios, config_manager):
    scenario_manager = _create_scenario_manager(opts)
    for journey_spec, datapool, volumemodel in scenarios:
        scenario_manager.add_scenario(journey_spec, datapool, volumemodel)
    controller = Controller(test_name, scenario_manager, config_manager)
    transport = DirectRunnerTransport(controller)
    receiver = DirectReciever()
    debug_message_output = DebugMessageOutput(opts)
    receiver.add_listener(debug_message_output.process_message)
    extra_processors = _setup_msg_processors(receiver, opts)
    request_stats_output = _get_request_stats_output(receiver)
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    if opts["--debugging"]:
        loop.set_debug(True)

    tasks = [
        loop.create_task(controller_report(controller, receiver)),
        loop.create_task(_create_runner(opts, transport, receiver.recieve).run()),
    ]

    if opts["--memory-tracing"]:
        tracemalloc.start()
        initial_snapshot = tracemalloc.take_snapshot()
        tasks.append(loop.create_task(mem_snapshot(initial_snapshot)))

    loop.run_until_complete(asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED))

    # Run one last report before exiting
    controller.report(receiver.recieve)
    # Close any open file handles and release resources after exiting the event loop
    del receiver._raw_listeners
    del receiver._listeners

    # Check for exceptions inside the tasks
    for task in tasks:
        if task.done() and task.exception():
            ex = task.exception()
            tb = ex.__traceback__
            raise ex.with_traceback(tb)

    for processor in extra_processors:
        if hasattr(processor, "close"):
            processor.close()

    request_stats_output.finalise()
    request_stats_output._scenarios_completed_time = time.time()
    has_error = False

    if _check_error_thresholds(request_stats_output):
        has_error = True

    if opts.get("--max-response-time-threshold") != "0":
        max_response_time = request_stats_output._resp_time_max * 1000
        if max_response_time > int(opts["--max-response-time-threshold"]):
            has_error = True
            logging.error("Max response time exceeded: %sms", max_response_time)

    if opts.get("--mean-response-time-threshold") != "0":
        mean_response_time = request_stats_output.mean_resp_time * 1000
        if mean_response_time > int(opts["--mean-response-time-threshold"]):
            has_error = True
            logging.error("Mean response time exceeded: %sms", mean_response_time)

    if opts.get("--standard-deviation-response-time-threshold") != "0":
        resp_time_stddev = request_stats_output.resp_time_standard_deviation * 1000
        if resp_time_stddev > int(opts["--standard-deviation-response-time-threshold"]):
            has_error = True
            logging.error(
                "Response time standard deviation exceeded: %sms", resp_time_stddev
            )

    if opts.get("--standard-deviation-req-sec-threshold") != "0":
        req_sec_stddev = request_stats_output.req_sec_standard_deviation
        if req_sec_stddev > int(opts["--standard-deviation-req-sec-threshold"]):
            has_error = True
            logging.error("Request per second exceeded: %s", req_sec_stddev)


    if opts.get("--report"):
        percentile_results = (
                request_stats_output.percentiles_list_resp_time_store,
                request_stats_output.percentiles_by_transaction,
            )
        benchmark_report(request_stats_output, percentile_results)
        global_results, transaction_results = percentile_results
        if _check_percentile_thresholds(global_results):
            has_error = True
        for transaction, results in transaction_results.items():
            if request_stats_output.transaction_stats[transaction].req_total == 0:
                logging.warning(
                    f"[{transaction}] No responses recorded for this transaction; "
                    "check the name matches the transaction exactly"
                )
                continue
            if _check_percentile_thresholds(results, transaction):
                has_error = True

    if has_error:
        raise Exception("Mite test failed")


def _check_error_thresholds(request_stats_output):
    """Log error threshold breaches; return True if any were breached.

    An error threshold of 0 allows no errors.
    """
    breached = False
    if request_stats_output.max_errors_threshold < request_stats_output.error_total:
        breached = True
        logging.error("Error count exceeded: %s", request_stats_output.error_total)

    error_thresholds = request_stats_output.transaction_max_errors_thresholds
    for transaction, threshold in error_thresholds.items():
        errors = request_stats_output.transaction_stats[transaction].error_total
        if errors > threshold:
            breached = True
            logging.error(f"[{transaction}] Error count exceeded {threshold}: {errors}")
    return breached


def _check_percentile_thresholds(results, transaction=None):
    """Log percentile threshold breaches; return True if any were breached."""
    prefix = f"[{transaction}] " if transaction else ""
    breached = False
    for percentile, threshold, result in results:
        if threshold == 0:
            continue
        if result is None:
            logging.warning(
                f"{prefix}Not enough samples to check the {percentile}th percentile "
                f"against {threshold}ms"
            )
        elif result * 1000 >= threshold:
            breached = True
            logging.error(
                f"{prefix}Response time at {percentile}th percentile exceeded {threshold}ms: {time_unit_format(result)}"
            )
    return breached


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


def _with_limit(text, passed, limit):
    """A cell showing a result, marked pass/fail, with its limit underneath."""
    if passed is None:
        return f"{text}\n{limit}"
    return f"{_mark(text, passed)}\n{limit}"


def colorise_result(result, threshold):
    """A percentile cell; a threshold of 0 means report only."""
    text = "N/A" if result is None else time_unit_format(result)
    if threshold == 0:
        return text
    passed = None if result is None else result * 1000 < threshold
    return _with_limit(text, passed, f"<{threshold}ms")


def _errors_cell(errors, threshold):
    """An error count cell. Unlike latency thresholds, 0 allows no errors."""
    if threshold is None:
        return str(errors)
    return _with_limit(str(errors), errors <= threshold, f"\u2264{threshold}")


LEGEND = (
    "\u2713 pass  \u2717 fail  "
    "Limits: <ms for percentiles, \u2264count for errors (\u22640 = no errors allowed)"
)
STAT_HEADERS = ["Avg", "Min", "Max", "Std Dev", "+/- Std Dev"]


def _or_na(formatter, value):
    return "N/A" if value is None else formatter(value)


def _number_format(number):
    return f"{number / 1000:.2f}K" if number >= 1000 else f"{number:.2f}"


def _percent_format(number):
    return f"{number:.2f}%"


def _latency_row(label, bucket, results, percentiles, error_threshold):
    """A latency row with a cell for each of `percentiles`; "-" where the
    row doesn't report that percentile."""
    by_pct = {p: (t, r) for p, t, r in results}
    return [
        label,
        _or_na(time_unit_format, bucket.resp_time_mean),
        _or_na(time_unit_format, bucket.resp_time_min),
        _or_na(time_unit_format, bucket.resp_time_max),
        _or_na(time_unit_format, bucket.resp_time_stdev),
        _or_na(_percent_format, bucket.resp_time_within_stdev),
        *[
            colorise_result(by_pct[p][1], by_pct[p][0]) if p in by_pct else "-"
            for p in percentiles
        ],
        _errors_cell(bucket.error_total, error_threshold),
    ]


def _req_sec_row(label, bucket):
    return [
        label,
        _or_na(_number_format, bucket.req_sec_mean),
        _or_na(_number_format, bucket.req_sec_min),
        _or_na(_number_format, bucket.req_sec_max),
        _or_na(_number_format, bucket.req_sec_stdev),
        _or_na(_percent_format, bucket.req_sec_within_stdev),
        bucket.req_total,
        bucket.error_total,
    ]


def _report_rows(request_stats_output, percentile_results):
    """(label, bucket, percentile results, error threshold) for the run as a
    whole, labelled "*", followed by each configured transaction."""
    global_results, transaction_results = percentile_results
    error_thresholds = request_stats_output.transaction_max_errors_thresholds
    yield (
        ALL_TRANSACTIONS_KEY,
        request_stats_output._global,
        global_results,
        request_stats_output.max_errors_threshold,
    )
    for transaction, bucket in sorted(request_stats_output.transaction_stats.items()):
        yield (
            transaction,
            bucket,
            transaction_results[transaction],
            error_thresholds.get(transaction),
        )


def _report_tables(request_stats_output, percentile_results):
    rows = list(_report_rows(request_stats_output, percentile_results))
    # Rows can have different percentile specs, so use the union of them
    percentiles = sorted({p for _, _, results, _ in rows for p, _, _ in results})

    latency_table = PrettyTable()
    latency_table.field_names = [
        "Transaction",
        *STAT_HEADERS,
        *[f"{p} %tile" for p in percentiles],
        "Errors",
    ]
    requests_table = PrettyTable()
    requests_table.field_names = ["Transaction", *STAT_HEADERS, "#Reqs", "#Errs"]
    for table in (latency_table, requests_table):
        table.align["Transaction"] = "l"

    for label, bucket, results, error_threshold in rows:
        latency_table.add_row(
            _latency_row(label, bucket, results, percentiles, error_threshold),
            divider=True,
        )
        requests_table.add_row(_req_sec_row(label, bucket))
    return latency_table, requests_table


def benchmark_report(request_stats_output, percentile_results):
    latency_table, requests_table = _report_tables(request_stats_output, percentile_results)
    data_transfer, data_unit = human_readable_bytes(request_stats_output._data_transferred)
    print("\n" + "=" * 20 + " MITE Benchmark Report " + "=" * 20, end="\n\n")
    print("Latency")
    print(latency_table)
    print(LEGEND, end="\n\n")
    print("Req/Sec")
    print(requests_table, end="\n\n")
    print("=" * 27 + " Summary " + "=" * 27)
    print(
        f"{request_stats_output._req_total} requests in {request_stats_output._scenarios_completed_time - request_stats_output._init_time:.2f}s, {data_transfer:.2f} {data_unit} data transferred",
        end="\n\n",
    )


def scenario_test_cmd(opts):
    scenario_spec = opts["SCENARIO_SPEC"]
    config_manager = _create_config_manager(opts)
    sender = _create_sender(opts)
    scenarios = _get_scenario_with_kwargs(scenario_spec, config_manager, sender)
    test_scenarios(scenario_spec, opts, scenarios, config_manager)


def journey_test_cmd(opts):
    journey_spec = opts["JOURNEY_SPEC"]
    if datapool_spec := opts["DATAPOOL_SPEC"]:
        datapool = spec_import(datapool_spec)
    else:
        datapool = None
    volumemodel = lambda start, end: int(opts["--volume"])
    test_scenarios(
        journey_spec,
        opts,
        [(journey_spec, datapool, volumemodel)],
        _create_config_manager(opts),
    )


def journey_run_cmd(opts):
    journey_spec = opts["JOURNEY_SPEC"]
    if datapool_spec := opts["DATAPOOL_SPEC"]:
        datapool = SingleRunDataPoolWrapper(spec_import(datapool_spec))
    else:
        datapool = None
    volume_model = oneshot_vm(stop_scenario=True)
    test_scenarios(
        journey_spec,
        opts,
        [(journey_spec, datapool, volume_model)],
        _create_config_manager(opts),
    )


@command(SCENARIO_USAGE)
def scenario_cmd(opts):
    if opts["test"]:
        scenario_test_cmd(opts)


@command(JOURNEY_USAGE)
def journey_cmd(opts):
    if opts["test"]:
        journey_test_cmd(opts)
    elif opts["run"]:
        journey_run_cmd(opts)
