"""The scenario and journey commands, which run tests on this machine."""

import asyncio
import gc
import logging
import sys
import time
import tracemalloc

from mite.datapools import SingleRunDataPoolWrapper
from mite.logoutput import DebugMessageOutput, RequestStatsOutput

from .. import benchmark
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
    --benchmark=BENCHMARK          Print the benchmark report at the end, and fail the test if a limit is exceeded.
                                   JSON, a .json file, or a spec (module:attribute) of a dict; see below
    --hide-constant-logs           Don't log the stats every 2 seconds
    --journey-logging              Log the number of errors in each journey
    --stats-output=URL             Also send stats to the output at URL; repeatable (see mite exporter --help)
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

SCENARIO_USAGE = f"""\
Run a scenario on this machine, with its volume models, until they finish.
To spread a scenario over several machines, use mite controller and mite runner.

Usage:
    mite scenario test [options] [--add-to-config=KEY:VALUE]... [--stats-output=URL]... SCENARIO_SPEC

Arguments:
    SCENARIO_SPEC  The scenario (module:attribute)

{TEST_OPTIONS}
{BENCHMARK_HELP}
Examples:
    mite scenario test mite.example:scenario

    # report, and fail the test if there are more than 25 errors or the 90th percentile is over 400ms
    mite scenario test my_tests.scenarios:checkout --benchmark='{{"p90": 400, "errors": 25}}'

    # limits kept with the tests, for the run and for its transactions
    mite scenario test my_tests.scenarios:checkout --benchmark=my_tests.benchmarks:checkout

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
{BENCHMARK_HELP}
Examples:
    mite journey test mite.example:journey mite.example:datapool --benchmark='{{"p90": 400}}'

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
            "or a subclass of it, which the benchmark uses"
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
