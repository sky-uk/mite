"""\
Mite Load Test Framework.

Usage:
    mite [options] scenario test [--add-to-config=NEW_VALUE]... [--message-processors=PROCESSORS] [--memory-tracing] [--stats-output=URL]... SCENARIO_SPEC
    mite [options] journey test [--add-to-config=NEW_VALUE]... [--message-processors=PROCESSORS] [--memory-tracing] [--stats-output=URL]... JOURNEY_SPEC [DATAPOOL_SPEC]
    mite [options] journey run [--add-to-config=NEW_VALUE]... [--message-processors=PROCESSORS] JOURNEY_SPEC [DATAPOOL_SPEC]
    mite [options] controller SCENARIO_SPEC [--message-socket=SOCKET] [--controller-socket=SOCKET] [--logging-webhook=URL] [--add-to-config=NEW_VALUE]...
    mite [options] runner [--message-socket=SOCKET] [--controller-socket=SOCKET]
    mite [options] duplicator [--message-socket=SOCKET] OUT_SOCKET...
    mite [options] collector [--collector-socket=SOCKET] [--collector-filter=SPEC] [--collector-roll=NUM_LINES] [--collector-dir=DIRECTORY] [--collector-use-json]
    mite [options] recorder [--recorder-socket=SOCKET]
    mite [options] stats [--stats-in-socket=SOCKET] [--stats-out-socket=SOCKET] [--stats-include-processors=PROCESSORS] [--stats-exclude-processors=PROCESSORS]
    mite [options] receiver RECEIVE_SOCKET [--processor=PROCESSOR]...
    mite [options] exporter [--stats-out-socket=SOCKET] (--stats-output=URL)...
    mite [options] cat [--prettify-timestamps] MSGPACK_FILE_PATH
    mite [options] uncat
    mite [options] influxdb init [--stats-include-processors=PROCESSORS] [--stats-exclude-processors=PROCESSORS] URL...

    mite --help
    mite --version

Arguments:
    SCENARIO_SPEC           Identifier for a scenario in the form package_path:callable_name
    CONFIG_SPEC             Identifier for config callable returning dict of config
    JOURNEY_SPEC            Identifier for journey async callable
    VOLUME_MODEL_SPEC       Identifier for volume model callable
    PROCESSOR               Class for message handling, must have either process_message or process_raw_message methods
    URL                     InfluxDB stats output URL to initialise, as given to --stats-output

Examples:
    # run the example scenario called "scenario"
    mite scenario test mite.example:scenario

    # run the example journey called "journey" and set the "test_msg" config variable to "Hello from mite"
    MITE_CONF_test_msg="Hello from mite" mite journey test mite.example:journey mite.example:datapool

    # run the example journey called "journey" and set the "test_msg" config variable to "Hello from mite" using
    # the --add-to-config switch
    mite journey test mite.example:journey mite.example:datapool --add-to-config=test_msg:"Hello from mite"

    # Individual mite components can be started in the following example manner
    # start a mite runner that is controlled by a mite controller on 10.11.12.13:14301 that outputs to
    # the controller on 14302
    mite runner --controller-socket=tcp://10.11.12.13:14301 --message-socket=tcp://10.11.12.13:14302

    # start a mite controller for the above runners
    mite controller mite.example:scenario --controller-socket=tcp://0.0.0.0:14301

    # start a mite duplicator that listens on 14302 and outputs on 14303 and 14304
    mite duplicator --message-socket=tcp://0.0.0.0:14302 tcp://127.0.0.1:14303 tcp://127.0.0.1:14304

    # start mite stats
    mite stats --stats-in-socket=tcp://0.0.0.0:14303 --stats-out-socket=tcp://0.0.0.0:14305

    # export the stats to Prometheus and to two InfluxDB servers, reading the second one's token from INFLUX_B_TOKEN
    mite exporter --stats-out-socket=tcp://0.0.0.0:14305 --stats-output=prometheus://0.0.0.0:9301 \
        --stats-output=influxdb3://influx-a:8181/mite --stats-output=influxdb2://influx-b:8086/my_org/mite?token_env=INFLUX_B_TOKEN


Options:
    -h --help                                               Show this screen
    --version                                               Show version
    --debugging                                             Drop into debugger (pdb) on journey error and exit.  Select debugger with PYTHONBREAKPOINT and PYTHONPOSTMORTEM
    --memory-tracing                                        Print heap alloc diffs every 60 seconds
    --log-level=LEVEL                                       Set logger level, one of DEBUG, INFO, WARNING, ERROR, CRITICAL [default: INFO]
    --config=CONFIG_SPEC                                    Set a config loader to a callable loaded via a spec [default: mite.config:default_config_loader]
    --add-to-config=NEW_VALUE                               Add a key:value to the config map, in addition to what's loaded from a file
    --spawn-rate=NUM_PER_SECOND                             Maximum spawn rate [default: 1000]
    --max-loop-delay=SECONDS                                Runner internal loop delay maximum [default: 1]
    --min-loop-delay=SECONDS                                Runner internal loop delay minimum [default: 0]
    --runner-max-journeys=NUMBER                            Max number of concurrent journeys a runner can run
    --controller-socket=SOCKET                              Controller socket [default: tcp://127.0.0.1:14301]
    --message-socket=SOCKET                                 Message socket [default: tcp://127.0.0.1:14302]
    --collector-socket=SOCKET                               Socket [default: tcp://127.0.0.1:14303]
    --stats-in-socket=SOCKET                                Socket [default: tcp://127.0.0.1:14304]
    --stats-out-socket=SOCKET                               Socket [default: tcp://127.0.0.1:14305]
    --stats-include-processors=PROCESSORS                   Stats processor names to include, as a comma separated list (no spaces)
    --stats-exclude-processors=PROCESSORS                   Stats processor names to exclude, as a comma separated list (no spaces)
    --recorder-socket=SOCKET                                Socket [default: tcp://127.0.0.1:14306]
    --delay-start-seconds=DELAY                             Delay start allowing others to connect [default: 0]
    --volume=VOLUME                                         Volume to run journey at [default: 1]
    --message-backend=BACKEND                               Backend to transport messages over [default: ZMQ]
    --exclude-working-directory                             By default mite puts the current directory on the python path
    --collector-dir=DIRECTORY                               Set the collectors output directory [default: collector_data]
    --collector-filter=SPEC                                 Function spec to filter messages collected by the collector
    --collector-roll=NUM_LINES                              How many lines per collector output file [default: 100000]
    --collector-use-json                                    Output in json format rather than msgpack
    --recorder-dir=DIRECTORY                                Set the recorders output directory [default: recorder_data]
    --logging-webhook=URL                                   URL of an HTTP server to log test runs to
    --message-processors=PROCESSORS                         Classes to connect to the message bus for local testing [default: mite.logoutput:RequestStatsOutput,mite.logoutput:MsgOutput]
    --prettify-timestamps                                   Reformat unix timestamps to human readable dates
    --journey-logging                                       Log errors on a per journey basis
    --report                                                Report stats at the end of the test
    --hide-constant-logs                                    Hide logs that are printed every 2 seconds
    --max-errors-threshold=THRESHOLD                        Set the maximum number of errors accepted before setting exit status to 1 [default: 0]
    --max-response-time-threshold=THRESHOLD                 Set the maximum response time accepted before setting exit status to 1 [default: 0]
    --mean-response-time-threshold=THRESHOLD                Set the mean response time accepted before setting exit status to 1 [default: 0]
    --standard-deviation-response-time-threshold=THRESHOLD  Set the response time standard deviation accepted before setting exit status to 1 [default: 0]
    --standard-deviation-req-sec-threshold=THRESHOLD        Set the request per second standard deviation accepted before setting exit status to 1 [default: 0]
    --benchmark-percentiles=NEW_VALUE                       Percentiles(int):threshold(int in milliseconds) pairs separated by commas, or a spec (module:attribute) naming a dict of per-transaction percentiles and error thresholds [default: 50:0,90:0,98:0,99:0]
    --stats-output=URL                                      Send aggregated stats to the output at URL (repeatable): prometheus://HOST:PORT, influxdb1://, influxdb2:// or influxdb3:// (see docs/influxdb.md)
"""

import asyncio
import importlib.metadata
import logging
import os
import re
import sys
from urllib.request import Request as UrlLibRequest
from urllib.request import urlopen

import docopt
import ujson
import uvloop

from .cli import receiver, stats
from .cli.cat import cat, uncat
from .cli.collector import collector
from .cli.common import (
    _create_config_manager,
    _create_runner,
    _create_scenario_manager,
    _create_sender,
    _get_scenario_with_kwargs,
    run_receiver_until_stopped,
)
from .cli.duplicator import duplicator
from .cli.influxdb import influxdb_init
from .cli.test import journey_cmd, scenario_cmd
from .controller import Controller
from .recorder import Recorder
from .utils import _msg_backend_module


def _recorder_receiver(opts):
    socket = opts["--recorder-socket"]
    receiver = _msg_backend_module(opts).Receiver()
    receiver.connect(socket)
    return receiver


def _create_exporter_receiver(opts):
    socket = opts["--stats-out-socket"]
    receiver = _msg_backend_module(opts).Receiver()
    receiver.bind(socket)
    return receiver


def _create_runner_transport(opts):
    socket = opts["--controller-socket"]
    return _msg_backend_module(opts).RunnerTransport(socket)


def _create_controller_server(opts):
    socket = opts["--controller-socket"]
    return _msg_backend_module(opts).ControllerServer(socket)


logger = logging.getLogger(__name__)


def _controller_log_start(scenario_spec, logging_url):
    if not logging_url.endswith("/"):
        logging_url += "/"

    # The design decision has been made to do this logging synchronously
    # rather than using the usual mite data pipeline, because we want to make
    # sure the log is nailed down before we start doing any test activity.
    url = f"{logging_url}start"
    logger.info(f"Logging test start to {url}")
    resp = urlopen(
        UrlLibRequest(
            url,
            data=ujson.dumps(
                {
                    "testname": scenario_spec,
                    # TODO: log other properties as well,
                    # like the endpoint URLs we are
                    # hitting.
                }
            ).encode(),
            method="POST",
        )
    )
    logger.debug("Logging test start complete")
    if resp.status == 200:
        return ujson.loads(resp.read())["newid"]
    else:
        logger.warning(
            f"Could not complete test start logging; status was {resp.status_code}"
        )


def _controller_log_end(logging_id, logging_url):
    if logging_id is None:
        return

    if not logging_url.endswith("/"):
        logging_url += "/"

    url = f"{logging_url}end"
    logger.info(f"Logging test end to {url}")
    resp = urlopen(
        UrlLibRequest(url, data=ujson.dumps({"id": logging_id}).encode())
    )
    if resp.status != 204:
        logger.warning(
            f"Could not complete test end logging; status was {resp.status_code}"
        )
    logger.debug("Logging test end complete")


def controller(opts):
    config_manager = _create_config_manager(opts)
    scenario_spec = opts["SCENARIO_SPEC"]
    scenario_manager = _create_scenario_manager(opts)
    sender = _create_sender(opts)
    scenarios = _get_scenario_with_kwargs(
        scenario_spec, config_manager, sender
    )
    for journey_spec, datapool, volumemodel in scenarios:
        scenario_manager.add_scenario(journey_spec, datapool, volumemodel)
    # Done setting up scenarios
    controller = Controller(scenario_spec, scenario_manager, config_manager)
    server = _create_controller_server(opts)
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    logging_id = None
    logging_url = opts["--logging-webhook"]
    if logging_url is None:
        try:
            logging_url = os.environ["MITE_LOGGING_URL"]
        except KeyError:
            pass
    if logging_url is not None:
        logging_id = _controller_log_start(scenario_spec, logging_url)

    async def controller_report():
        while True:
            if controller.should_stop():
                return
            await asyncio.sleep(1)
            controller.report(sender.send)

    try:
        loop.run_until_complete(
            asyncio.gather(
                controller_report(),
                server.run(controller, controller.should_stop),
            )
        )
    except KeyboardInterrupt:
        # TODO: kill runners, do other shutdown tasks
        logging.info("Received interrupt signal, shutting down")
    finally:
        _controller_log_end(logging_id, logging_url)
        # TODO: cancel all loop tasks?  Something must be done to stop this
        # from hanging
        loop.close()


def runner(opts):
    transport = _create_runner_transport(opts)
    sender = _create_sender(opts)
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    loop.run_until_complete(_create_runner(opts, transport, sender.send).run())
    loop.close()


def recorder(opts):
    receiver = _recorder_receiver(opts)
    recorder = Recorder(opts["--recorder-dir"])
    receiver.add_listener(recorder.process_message)
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    loop.run_until_complete(receiver.run())


def exporter(opts):
    # Deferred, this import is only needed by this one command.
    # mite runner/controller/duplicator/collector never call it.
    from .stats import close_senders
    from .stats_outputs import load_stats_outputs

    outputs = load_stats_outputs(opts["--stats-output"], opts)
    receiver = _create_exporter_receiver(opts)
    for output in outputs:
        receiver.add_listener(output.send)
    try:
        run_receiver_until_stopped(receiver)
    finally:
        close_senders(outputs)


def setup_logging(opts):
    logging.basicConfig(
        level=opts["--log-level"],
        format="[%(asctime)s] <%(levelname)s> [%(name)s] [%(pathname)s:%(lineno)d %(funcName)s] %(message)s",
    )


def configure_python_path(opts):
    if not opts["--exclude-working-directory"]:
        sys.path.insert(0, os.getcwd())


COMMANDS_ENTRY_POINT_GROUP = "mite_commands"
CORE_COMMANDS = frozenset(re.findall(r"^ +mite \[options\] (\w+)", __doc__, re.MULTILINE))


def _command_word(argv):
    """Index and value of the first argument that isn't one of the global
    [options] (or an option's value), i.e. the command name."""
    takes_value = {
        name
        for option in docopt.parse_defaults(__doc__)
        if option.argcount
        for name in (option.short, option.long)
        if name
    }
    i = 0
    while i < len(argv):
        arg = argv[i]
        if not arg.startswith("-"):
            return i, arg
        i += 2 if arg in takes_value else 1
    return None, None


def _plugin_commands():
    return {
        ep.name: ep
        for ep in importlib.metadata.entry_points(group=COMMANDS_ENTRY_POINT_GROUP)
        if ep.name not in CORE_COMMANDS
    }


def _usage():
    """The usage text, with the commands installed plugins add."""
    commands = _plugin_commands()
    if not commands:
        return __doc__
    lines = "\n".join(f"    mite [options] {name} ...  ({ep.value.split(':')[0]})" for name, ep in sorted(commands.items()))
    return f"{__doc__}\nCommands added by plugins (see their own --help):\n{lines}\n"


def _run_plugin_command(entry_point, argv, index):
    """Run a command a plugin registers in the mite_commands entry point
    group. Its value is a function called with the command line from the
    command name onwards; the global [options] before it apply as usual."""
    global_opts = docopt.docopt(
        "Usage:\n    mite [options]\n\n" + __doc__[__doc__.index("Options:"):],
        argv=argv[:index],
    )
    setup_logging(global_opts)
    configure_python_path(global_opts)
    try:
        command = entry_point.load()
    except ImportError as e:
        sys.exit(f"mite: the {entry_point.name} command is not available on this host: {e}")
    sys.exit(command(argv[index:]))


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    if os.environ.get("MITE_PROFILE", "0") != "1":
        asyncio.set_event_loop_policy(uvloop.EventLoopPolicy())
    index, word = _command_word(argv)
    if word is not None and word not in CORE_COMMANDS:
        entry_point = _plugin_commands().get(word)
        if entry_point is not None:
            return _run_plugin_command(entry_point, argv, index)
    opts = docopt.docopt(_usage(), argv=argv)
    setup_logging(opts)
    configure_python_path(opts)
    # Deferred like the other stats imports; only needed to recognise the error
    from .stats_outputs import StatsOutputError

    try:
        _run_command(opts)
    except StatsOutputError as e:
        sys.exit(f"mite: {e}")


def _run_command(opts):
    if opts["scenario"]:
        scenario_cmd(opts)
    elif opts["journey"]:
        journey_cmd(opts)
    elif opts["controller"]:
        controller(opts)
    elif opts["runner"]:
        runner(opts)
    elif opts["collector"]:
        collector(opts)
    elif opts["duplicator"]:
        duplicator(opts)
    elif opts["stats"]:
        stats.stats(opts)
    elif opts["receiver"]:
        receiver.generic_receiver(opts)
    elif opts["exporter"]:
        exporter(opts)
    elif opts["influxdb"] and opts["init"]:
        influxdb_init(opts)
    elif opts["recorder"]:
        recorder(opts)
    elif opts["cat"]:
        cat(opts)
    elif opts["uncat"]:
        uncat(opts)


if __name__ == "__main__":
    main()
