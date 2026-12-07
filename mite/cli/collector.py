"""\
Write the messages from a duplicator to rolling files, for later analysis
with mite cat.

Usage:
    mite collector [options]

Options:
    --in-socket=SOCKET         A duplicator out socket, to read messages from; connects [default: tcp://127.0.0.1:14303]
    --collector-dir=DIRECTORY  Directory to write to [default: collector_data]
    --collector-roll=LINES     Messages per file [default: 100000]
    --collector-filter=SPEC    Function (module:attribute) given each message as raw msgpack bytes; only those it returns true for are kept
    --collector-use-json       Write JSON lines rather than msgpack

Examples:
    mite collector --in-socket=tcp://duplicator:14303 --collector-dir=/data/run1
"""

import asyncio

from ..collector import Collector
from ..utils import _msg_backend_module, spec_import
from .command import command


def _collector_receiver(opts):
    socket = opts["--in-socket"]
    receiver = _msg_backend_module(opts).Receiver()
    receiver.connect(socket)
    return receiver


def collector(opts):
    receiver = _collector_receiver(opts)
    filter_fn = None
    if filter_fn_spec := opts["--collector-filter"]:
        filter_fn = spec_import(filter_fn_spec)
    collector = Collector(
        target_dir=opts["--collector-dir"],
        roll_after=int(opts["--collector-roll"]),
        filter_fn=filter_fn,
        use_json=opts["--collector-use-json"],
    )
    receiver.add_raw_listener(collector.process_raw_message)
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    loop.run_until_complete(receiver.run())


main = command(__doc__)(collector)
