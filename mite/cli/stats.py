"""\
Aggregate the runners' messages into stats, and send them to an exporter.

Usage:
    mite stats [options]

Options:
    --in-socket=SOCKET            A duplicator out socket, to read messages from; connects [default: tcp://127.0.0.1:14304]
    --out-socket=SOCKET           The exporter's in socket, to send stats to; connects [default: tcp://127.0.0.1:14305]
    --stats-processors=NAMES      The plugins whose stats to aggregate, comma separated. By default, every
                                  installed plugin's, apart from opt-in ones

Examples:
    mite stats --in-socket=tcp://duplicator:14304 --out-socket=tcp://exporter:14305

    # only mite's and mite_http's stats, including the opt-in extended HTTP stats
    mite stats --stats-processors=mite,mite_http,mite_http_extended
"""

from ..stats import Aggregator
from ..utils import _msg_backend_module
from .command import command
from .common import run_receiver_until_stopped, stats_processors


def _create_sender(opts):
    socket = opts["--out-socket"]
    sender = _msg_backend_module(opts).Sender()
    sender.connect(socket)
    return sender


def _create_receiver(opts):
    socket = opts["--in-socket"]
    receiver = _msg_backend_module(opts).Receiver()
    receiver.connect(socket)
    return receiver


def stats(opts):
    receiver = _create_receiver(opts)
    agg_sender = _create_sender(opts)
    aggregator = Aggregator([agg_sender], include=stats_processors(opts))
    receiver.add_listener(aggregator.process)
    try:
        run_receiver_until_stopped(receiver)
    finally:
        aggregator.close()


main = command(__doc__)(stats)
