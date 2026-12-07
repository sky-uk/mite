"""\
Read messages from a duplicator and pass them to processors: to keep them
(mite.processors.collector:Collector), keep the test data journeys create
(mite.processors.recorder:Recorder), or do anything else with your own.

Usage:
    mite receiver [options] --in-socket=SOCKET (--processor=PROCESSOR)...

Options:
    --in-socket=SOCKET     A duplicator out socket, to read messages from; connects
    --processor=PROCESSOR  A processor, as a class or factory (module:attribute), optionally called with
                           literal arguments: module:attribute(arg, key=value). Repeatable

Processors:
    A processor has a process_message(message) method, given each message as a
    dict, and/or a process_raw_message(raw) method, given it as msgpack bytes;
    close() is called, if it has one, when the receiver stops. mite has:

    mite.processors.collector:Collector(target_dir="collector_data", roll_after=100000, filter_fn=None, use_json=False)
        Writes every message to rolling files, for mite cat. filter_fn is a
        function (module:attribute) given each message's bytes; only those it
        returns true for are written.

    mite.processors.recorder:Recorder(target_dir="recorder_data")
        Appends the data of each data_created message to <name>.msgpack, and
        deletes that file on purge_data, for datapools to read.

    Arguments can only be literals. For anything more, name a function of
    your own that returns the processor: --processor=my_tests.receivers:error_logs
    (see "Configuring processors in code" in docs/components.rst).

Examples:
    # keep every message, and the test data journeys create
    mite receiver --in-socket=tcp://duplicator:14303 --processor=mite.processors.collector:Collector --processor='mite.processors.recorder:Recorder("/data/recorder_data")'

    # keep only some messages, as JSON
    mite receiver --in-socket=tcp://duplicator:14303 --processor='mite.processors.collector:Collector(filter_fn="my_tests.filters:errors_only", use_json=True)'

    # your own processor
    mite receiver --in-socket=tcp://duplicator:14303 --processor='my_tests.processors:SlowRequestLogger(threshold_ms=500)'
"""

from ..processors import add_processor, close_processors, load_processor
from ..utils import _msg_backend_module
from .command import command
from .common import run_receiver_until_stopped


@command(__doc__)
def main(opts):
    processors = [load_processor(text) for text in opts["--processor"]]
    receiver = _msg_backend_module(opts).Receiver()
    receiver.connect(opts["--in-socket"])
    for processor in processors:
        add_processor(receiver, processor)
    try:
        run_receiver_until_stopped(receiver)
    finally:
        close_processors(processors)
