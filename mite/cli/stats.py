"""\
Aggregate the runners' messages into stats, and send them to an exporter.

Usage:
    mite stats [options]

Options:
    --stats-in-socket=SOCKET               A duplicator output to read messages from [default: tcp://127.0.0.1:14304]
    --stats-out-socket=SOCKET              The exporter's socket, to send stats to [default: tcp://127.0.0.1:14305]
    --stats-include-processors=PROCESSORS  Stats processor names to include, comma separated
    --stats-exclude-processors=PROCESSORS  Stats processor names to exclude, comma separated

Examples:
    mite stats --stats-in-socket=tcp://127.0.0.1:14304 --stats-out-socket=tcp://127.0.0.1:14305
"""

from ..stats import Aggregator
from ..utils import _msg_backend_module
from .command import command
from .common import run_receiver_until_stopped, stats_processor_filters


def _create_sender(opts):
    socket = opts["--stats-out-socket"]
    sender = _msg_backend_module(opts).Sender()
    sender.connect(socket)
    return sender


def _create_receiver(opts):
    socket = opts["--stats-in-socket"]
    receiver = _msg_backend_module(opts).Receiver()
    receiver.connect(socket)
    return receiver


def stats(opts):
    receiver = _create_receiver(opts)
    agg_sender = _create_sender(opts)
    include, exclude = stats_processor_filters(opts)
    aggregator = Aggregator([agg_sender], include=include, exclude=exclude)
    receiver.add_listener(aggregator.process)
    try:
        run_receiver_until_stopped(receiver)
    finally:
        aggregator.close()


main = command(__doc__)(stats)
