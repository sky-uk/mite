"""\
Run a scenario across runners on other machines: the controller hands out
the scenario's work to the runners that connect to it, and stops when the
scenario's volume models finish.

Usage:
    mite controller [options] [--add-to-config=KEY:VALUE]... SCENARIO_SPEC

Arguments:
    SCENARIO_SPEC  The scenario (module:attribute)

Options:
    --controller-socket=SOCKET   Socket runners connect to; binds [default: tcp://127.0.0.1:14301]
    --out-socket=SOCKET          The duplicator's in socket, to send messages to; connects [default: tcp://127.0.0.1:14302]
    --config=CONFIG_SPEC         Config loader (module:attribute) [default: mite.config:default_config_loader]
    --add-to-config=KEY:VALUE    Set a config value, in addition to the loaded config; repeatable
    --tuning=SETTINGS            Comma separated key=value settings; see below
    --logging-webhook=URL        HTTP server to log the test's start and end to; defaults to MITE_LOGGING_URL

Tuning:
    spawn_rate      Most journeys started per second (default 1000)
    max_loop_delay  How often, in seconds, the volume models are evaluated (default 1)
    delay_start     Seconds to wait before starting, so runners can connect (default 0)

Examples:
    # control the runners that connect on port 14301
    mite controller my_tests.scenarios:checkout --controller-socket=tcp://0.0.0.0:14301 --add-to-config=scale_value:0.5

    # start up to 200000 journeys a second
    mite controller my_tests.scenarios:checkout --tuning=spawn_rate=200000

See also: mite runner --help
"""

import asyncio
import logging
import os
from urllib.request import Request as UrlLibRequest
from urllib.request import urlopen

import ujson

from ..controller import Controller
from ..utils import _msg_backend_module
from .command import command
from .common import (
    _create_config_manager,
    CONTROLLER_TUNING,
    _create_scenario_manager,
    _create_sender,
    _get_scenario_with_kwargs,
    parse_tuning,
)

logger = logging.getLogger(__name__)


def _create_controller_server(opts):
    socket = opts["--controller-socket"]
    return _msg_backend_module(opts).ControllerServer(socket)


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


@command(__doc__)
def main(opts):
    config_manager = _create_config_manager(opts)
    scenario_spec = opts["SCENARIO_SPEC"]
    scenario_manager = _create_scenario_manager(parse_tuning(opts["--tuning"], CONTROLLER_TUNING))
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
