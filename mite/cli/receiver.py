"""\
Read messages from a duplicator and pass them to one processor: by default
the collector, which keeps them in files; or your own or a plugin's. For
more than one processor, run more than one receiver.

Usage:
    mite receiver [options]

Options:
    --in-socket=SOCKET     A duplicator out socket, to read messages from; connects [default: tcp://127.0.0.1:14303]
    --processor=PROCESSOR  The processor, as a class or factory (module:attribute), optionally called with
                           literal arguments: module:attribute(arg, key=value)
                           [default: mite.processors.collector:Collector]

Processors:
    A processor has a process_message(message) method, given each message as a
    dict, and/or a process_raw_message(raw) method, given it as msgpack bytes;
    close() is called, if it has one, when the receiver stops. mite has:

    mite.processors.collector:Collector(target_dir="collector_data", roll_after=100000, filter_fn=None, use_json=False)
        Writes every message to rolling files, for mite cat. filter_fn is a
        function (module:attribute) given each message's bytes; only those it
        returns true for are written.

    Arguments can only be literals. For anything more, name a function of
    your own that returns the processor: --processor=my_tests.receivers:error_logs
    (see "Configuring processors in code" in docs/components.rst).

Examples:
    # keep every message, in collector_data
    mite receiver --in-socket=tcp://duplicator:14303

    # keep only some messages, as JSON
    mite receiver --in-socket=tcp://duplicator:14303 --processor='mite.processors.collector:Collector(filter_fn="my_tests.filters:errors_only", use_json=True)'

    # your own processor, in a second receiver
    mite receiver --in-socket=tcp://duplicator:14307 --processor='my_tests.processors:SlowRequestLogger(threshold_ms=500)'
"""

from ..processors import add_processor, close_processors, load_processor
from ..utils import _msg_backend_module
from .command import command
from .common import run_receiver_until_stopped


@command(__doc__)
def main(opts):
    processor = load_processor(opts["--processor"])
    receiver = _msg_backend_module(opts).Receiver()
    receiver.connect(opts["--in-socket"])
    add_processor(receiver, processor)
    try:
        run_receiver_until_stopped(receiver)
    finally:
        close_processors([processor])
