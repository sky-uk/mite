"""The scenario and journey commands, which run tests on this machine."""

import asyncio
import gc
import logging
import os
import sys
import time
import tracemalloc

from mite.datapools import LimitedDataPool
from mite.logoutput import DebugMessageOutput, MsgOutput, RequestStatsOutput

from .. import benchmark
from ..controller import Controller
from ..processors import ProcessorError, add_processor, close_processors, make_processor, processor_factory
from ..stats import Aggregator
from ..stats_outputs import load_stats_outputs
from ..utils import pack_msg, spec_import
from .command import CommandError, command
from .common import (
    TUNING,
    _create_config_manager,
    _create_runner,
    _create_scenario_manager,
    _get_scenario_with_kwargs,
    parse_tuning,
)


# Options shared by every command that runs a test on this machine
TEST_OPTIONS = """\
Test options:
    --config=CONFIG_SPEC           Config loader (module:attribute) [default: mite.config:default_config_loader]
    --add-to-config=KEY:VALUE      Set a config value, in addition to the loaded config; repeatable
    --benchmark=BENCHMARK          Print the benchmark report at the end, and fail the test if a limit is exceeded.
                                   JSON, a .json file, or a spec (module:attribute) of a dict; see below
    --hide-constant-logs           Don't log the stats every 2 seconds
    --stats-output=URL             Also send stats to the output at URL; repeatable (see mite exporter --help)
    --tuning=SETTINGS              Comma separated key:value settings: spawn_rate, max_loop_delay,
                                   delay_start and max_journeys (see mite controller --help and
                                   mite runner --help)
    --processor=PROCESSOR          Also pass every message to this processor; repeatable, as a test is one
                                   process (distributed, each processor runs in its own mite receiver).
                                   A subclass of mite.logoutput:RequestStatsOutput replaces the benchmark's
                                   stats, e.g. to adjust response times (see docs/benchmark.rst).
                                   A class or factory (module:attribute), optionally called with literal
                                   arguments, e.g. 'mite.processors.collector:Collector("logs")'.
                                   See mite receiver --help
    --debugging                    Drop into the debugger (pdb) when a journey fails, then exit
"""

BENCHMARK_HELP = """\
Benchmark:
    Each key is something to report, and its value the most allowed, in ms for
    times, or null to only report it. p1 to p99 are percentiles of response
    times; mean, max and stdev are response times; rps_stdev is the standard
    deviation of requests per second; errors is the number of errors.

        {"p50": null, "p90": 400, "p99": 1000, "errors": 25, "mean": 200}

    applies to the whole run. Key settings by transaction name, with "*" for
    the whole run, to report and check transactions too:

        {"*": {"p90": 400, "errors": 25}, "Login": {"p90": 300}}

    The whole run reports p50, p90, p98 and p99 unless you name percentiles,
    and allows no errors unless you set errors, with or without --benchmark.
    See docs/benchmark.rst.
"""

ENVIRONMENT_HELP = """\
Environment variables:
    MITE_CONF_name=value   Set the config value name (with the default --config)
    MITE_MEMORY_TRACING=S  Every S seconds, print the lines of code whose memory use grew most
    MITE_PROFILE=1         Use asyncio's own event loop rather than uvloop, for profilers
    See docs/environment.md for all of them.
"""

SCENARIO_USAGE = f"""\
Run a scenario on this machine, with its volume models, until they finish.
To spread a scenario over several machines, use mite controller and mite runner.

Usage:
    mite scenario [options] [--add-to-config=KEY:VALUE]... [--stats-output=URL]... [--processor=PROCESSOR]... SCENARIO_SPEC

Arguments:
    SCENARIO_SPEC  The scenario (module:attribute)

{TEST_OPTIONS}
{BENCHMARK_HELP}
{ENVIRONMENT_HELP}
Examples:
    mite scenario mite.example:scenario

    # report, and fail the test if there are more than 25 errors or the 90th percentile is over 400ms
    mite scenario my_tests.scenarios:checkout --benchmark='{{"p90": 400, "errors": 25}}'

    # limits kept with the tests, for the run and for its transactions
    mite scenario my_tests.scenarios:checkout --benchmark=my_tests.benchmarks:checkout

    # set the config value test_msg
    mite scenario mite.example:scenario --add-to-config=test_msg:Hello

    # also keep every message, for mite cat
    mite scenario my_tests.scenarios:checkout --processor=mite.processors.collector:Collector
"""

JOURNEY_USAGE = f"""\
Run a single journey on this machine, --volume at a time: until stopped or
its datapool runs out, or --runs times in all.

Usage:
    mite journey [options] [--add-to-config=KEY:VALUE]... [--stats-output=URL]... [--processor=PROCESSOR]... JOURNEY_SPEC [DATAPOOL_SPEC]

Arguments:
    JOURNEY_SPEC   The journey (module:attribute)
    DATAPOOL_SPEC  The datapool (module:attribute) to give it data

Options:
    --volume=NUMBER  How many journeys run at once [default: 1]
    --runs=NUMBER    How many journeys run in all, then the test stops; by default, until it's
                     stopped or the datapool runs out. --runs=1 runs the journey once

{TEST_OPTIONS}
{BENCHMARK_HELP}
{ENVIRONMENT_HELP}
Examples:
    mite journey mite.example:journey mite.example:datapool --benchmark='{{"p90": 400}}'

    # set the config value test_msg, with an environment variable or --add-to-config
    MITE_CONF_test_msg="Hello from mite" mite journey mite.example:journey mite.example:datapool
    mite journey mite.example:journey mite.example:datapool --add-to-config=test_msg:Hello

    # run it once, and debug it if it fails
    mite journey my_tests.journeys:checkout --runs=1 --debugging

    # 100 journeys in all, 5 at a time
    mite journey my_tests.journeys:checkout my_tests.datapools:users --volume=5 --runs=100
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

    def add_raw_listener(self, raw_listener):
        self._raw_listeners.append(raw_listener)

    def send(self, msg):
        # The sender given to scenario functions that take one
        self.recieve(msg)

    def recieve(self, msg):
        for listener in self._listeners:
            listener(msg)
        packed_msg = pack_msg(msg)
        for raw_listener in self._raw_listeners:
            raw_listener(packed_msg)


def _from_processor_options(opts):
    """The processors --processor names, and the RequestStatsOutput
    subclass among them, if there is one, which the benchmark uses in place
    of the built-in. It's given the same settings as the built-in."""
    settings = {"benchmark": opts["--benchmark"], "hide_constant_logs": opts["--hide-constant-logs"]}
    processors, request_stats = [], []
    for text in opts["--processor"]:
        factory, args, kwargs = processor_factory(text)
        if isinstance(factory, type) and issubclass(factory, RequestStatsOutput):
            processor = make_processor(text, factory, args, {**settings, **kwargs})
            request_stats.append((text, processor))
        else:
            processor = make_processor(text, factory, args, kwargs)
            if isinstance(processor, RequestStatsOutput):
                raise ProcessorError(
                    f"--processor {text!r}: name the RequestStatsOutput subclass itself, not a factory "
                    "returning one, so mite can give it --benchmark and --hide-constant-logs"
                )
        processors.append(processor)
    if len(request_stats) > 1:
        names = ", ".join(text for text, _ in request_stats)
        raise ProcessorError(
            f"--processor: only one RequestStatsOutput subclass can replace the benchmark's stats; got {names}"
        )
    return processors, (request_stats[0][1] if request_stats else None)


def _setup_processors(receiver, opts):
    """Connect the built-in processors, then those from --processor, and the
    stats outputs; return the benchmark's stats and everything to close.

    A --processor that's a RequestStatsOutput subclass replaces the built-in
    RequestStatsOutput, e.g. to adjust the response times it counts."""
    extra, replacement = _from_processor_options(opts)
    request_stats = replacement or RequestStatsOutput(
        benchmark=opts["--benchmark"], hide_constant_logs=opts["--hide-constant-logs"]
    )
    processors = [
        DebugMessageOutput(),
        *([] if replacement else [request_stats]),
        MsgOutput(),
        *extra,
    ]
    for processor in processors:
        add_processor(receiver, processor)
    # One aggregator for all stats outputs, closed (sending its final dump)
    # with the processors at the end of the test
    stats_outputs = load_stats_outputs(opts.get("--stats-output") or [], opts)
    if stats_outputs:
        aggregator = Aggregator(stats_outputs)
        receiver.add_listener(aggregator.process)
        processors.append(aggregator)
    return request_stats, processors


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
        if printed == 10:
            break


MEMORY_TRACING_ENV = "MITE_MEMORY_TRACING"


def _memory_tracing_interval():
    """Seconds between memory snapshots from MITE_MEMORY_TRACING; None if
    it isn't set. See docs/environment.md."""
    value = os.environ.get(MEMORY_TRACING_ENV)
    if not value:
        return None
    try:
        interval = float(value)
    except ValueError:
        interval = 0
    if interval <= 0:
        raise CommandError(f"{MEMORY_TRACING_ENV} must be a number of seconds, e.g. 60, got {value!r}")
    return interval


async def mem_snapshot(initial_snapshot, interval):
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


def test_scenarios(test_name, opts, make_scenarios, config_manager):
    """Run the scenarios `make_scenarios(sender)` returns on this machine;
    the sender passes the messages it's given to the processors, like the
    journeys' messages."""
    tuning = parse_tuning(opts["--tuning"], TUNING)
    memory_tracing_interval = _memory_tracing_interval()
    receiver = DirectReciever()
    request_stats_output, processors = _setup_processors(receiver, opts)
    scenario_manager = _create_scenario_manager(tuning)
    for journey_spec, datapool, volumemodel in make_scenarios(receiver):
        scenario_manager.add_scenario(journey_spec, datapool, volumemodel)
    controller = Controller(test_name, scenario_manager, config_manager)
    transport = DirectRunnerTransport(controller)
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    if opts["--debugging"]:
        loop.set_debug(True)

    tasks = [
        loop.create_task(controller_report(controller, receiver)),
        loop.create_task(_create_runner(tuning, opts["--debugging"], transport, receiver.recieve).run()),
    ]

    if memory_tracing_interval:
        tracemalloc.start()
        initial_snapshot = tracemalloc.take_snapshot()
        tasks.append(loop.create_task(mem_snapshot(initial_snapshot, memory_tracing_interval)))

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

    close_processors(processors)

    request_stats_output.finalise()
    request_stats_output._scenarios_completed_time = time.time()
    rows = request_stats_output.benchmark_rows
    if opts.get("--benchmark"):
        benchmark.report(
            rows,
            request_stats_output._req_total,
            request_stats_output._scenarios_completed_time - request_stats_output._init_time,
            request_stats_output._data_transferred,
        )
    if benchmark.check(rows):
        sys.exit("mite: the test exceeded its benchmark limits")


def scenario_test_cmd(opts):
    scenario_spec = opts["SCENARIO_SPEC"]
    config_manager = _create_config_manager(opts)
    test_scenarios(
        scenario_spec,
        opts,
        lambda sender: _get_scenario_with_kwargs(scenario_spec, config_manager, sender),
        config_manager,
    )


def _positive(opts, option):
    value = opts[option]
    try:
        number = int(value)
    except ValueError:
        number = 0
    if number < 1:
        raise CommandError(f"{option} must be a whole number of at least 1, got {value!r}")
    return number


def journey_test_cmd(opts):
    journey_spec = opts["JOURNEY_SPEC"]
    datapool = spec_import(opts["DATAPOOL_SPEC"]) if opts["DATAPOOL_SPEC"] else None
    volume = _positive(opts, "--volume")
    if opts["--runs"] is not None:
        datapool = LimitedDataPool(_positive(opts, "--runs"), datapool)
    volumemodel = lambda start, end: volume
    test_scenarios(
        journey_spec,
        opts,
        lambda sender: [(journey_spec, datapool, volumemodel)],
        _create_config_manager(opts),
    )


@command(SCENARIO_USAGE)
def scenario_cmd(opts):
    scenario_test_cmd(opts)


@command(JOURNEY_USAGE)
def journey_cmd(opts):
    if opts["JOURNEY_SPEC"] in ("test", "run"):
        # Before 4.0: mite journey test|run JOURNEY_SPEC [DATAPOOL_SPEC]
        raise CommandError(
            "mite journey takes the journey directly: mite journey JOURNEY_SPEC [DATAPOOL_SPEC], "
            "with --runs=1 to run it once"
        )
    journey_test_cmd(opts)
