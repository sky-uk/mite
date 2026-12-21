import asyncio
import inspect
import logging
import signal
import threading

from ..config import ConfigManager
from ..runner import Runner
from ..scenario import ScenarioManager
from ..utils import _msg_backend_module, spec_import
from .command import CommandError

logger = logging.getLogger(__name__)


def _create_config_manager(opts):
    config_manager = ConfigManager()
    config = spec_import(opts["--config"])()
    for k, v in config.items():
        config_manager.set(k, v)
    for value in opts["--add-to-config"]:
        k, v = value.split(":", 1)
        config_manager.set(k, v)
    return config_manager


# --tuning keys: (type, default)
TUNING = {
    "spawn_rate": (int, 1000),
    "max_loop_delay": (float, 1),
    "delay_start": (float, 0),
    "max_journeys": (int, None),
}
CONTROLLER_TUNING = ("spawn_rate", "max_loop_delay", "delay_start")
RUNNER_TUNING = ("max_loop_delay", "max_journeys")


def parse_tuning(value, keys):
    """{key: value} from --tuning's "key:value,..." (as --add-to-config's
    KEY:VALUE) for `keys`, with the defaults for those not given."""
    tuning = {key: TUNING[key][1] for key in keys}
    for item in (value or "").split(","):
        if not item:
            continue
        key, sep, text = item.partition(":")
        if not sep and "=" in item:
            key, _, text = item.partition("=")
            raise CommandError(f"--tuning: write settings as key:value, e.g. {key}:{text}")
        if key not in keys:
            raise CommandError(f"--tuning: unknown setting {key!r}; expected one of {', '.join(keys)}")
        if not sep:
            raise CommandError(f"--tuning: {key} needs a value, as {key}:VALUE")
        type_ = TUNING[key][0]
        try:
            tuning[key] = type_(text)
        except ValueError:
            raise CommandError(f"--tuning: {key} must be {'a whole number' if type_ is int else 'a number'}, got {text!r}") from None
        if tuning[key] < 0:
            raise CommandError(f"--tuning: {key} must not be negative")
    return tuning


def _create_scenario_manager(tuning):
    return ScenarioManager(
        start_delay=tuning["delay_start"],
        period=tuning["max_loop_delay"],
        spawn_rate=tuning["spawn_rate"],
    )


def _create_sender(opts):
    socket = opts["--out-socket"]
    sender = _msg_backend_module(opts).Sender()
    sender.connect(socket)
    return sender


def _create_runner(tuning, debug, transport, msg_sender):
    return Runner(
        transport,
        msg_sender,
        loop_wait_max=tuning["max_loop_delay"],
        max_work=tuning["max_journeys"],
        debug=debug,
    )


def _get_scenario_with_kwargs(scenario_spec, config_manager, sender):
    scenarios_fn = spec_import(scenario_spec)
    # Inject arguments into the scenario
    scenarios_kwargs = {}
    scenarios_signature = inspect.signature(scenarios_fn)
    for param_name in scenarios_signature.parameters:
        if param_name == "config":
            scenarios_kwargs["config"] = config_manager
        elif param_name == "sender":
            scenarios_kwargs["sender"] = sender
        else:
            raise ValueError(
                f"Don't know how to inject {param_name} into a scenario function!"
            )
    return scenarios_fn(**scenarios_kwargs)


def run_receiver_until_stopped(receiver):
    """Run ``receiver`` until the process gets SIGINT or SIGTERM.

    Returns once the receiver has handled its last message, so the caller
    can then flush and close what the receiver was feeding without racing
    the receiver's thread.
    """
    stop = threading.Event()
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    def on_signal(sig):
        logger.info("Received %s, shutting down", sig.name)
        stop.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, on_signal, sig)
    try:
        loop.run_until_complete(receiver.run(stop.is_set))
    finally:
        loop.close()


def stats_processors(opts):
    """The stats processor names in --stats-processors; None, meaning the
    default set, without it."""
    names = [name for name in (opts.get("--stats-processors") or "").split(",") if name]
    return names or None

