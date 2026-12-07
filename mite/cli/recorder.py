"""\
Keep the test data journeys create, read from a duplicator: the data of each
data_created message is appended to <name>.msgpack, and a purge_data message
deletes that file. Datapools can then reuse the data in later tests.

Usage:
    mite recorder [options]

Options:
    --in-socket=SOCKET         A duplicator out socket, to read messages from; connects [default: tcp://127.0.0.1:14306]
    --recorder-dir=DIRECTORY   Directory to write to [default: recorder_data]

Examples:
    mite recorder --in-socket=tcp://duplicator:14306 --recorder-dir=/data/recorded
"""

import asyncio

from ..recorder import Recorder
from ..utils import _msg_backend_module
from .command import command


def _recorder_receiver(opts):
    socket = opts["--in-socket"]
    receiver = _msg_backend_module(opts).Receiver()
    receiver.connect(socket)
    return receiver


@command(__doc__)
def main(opts):
    receiver = _recorder_receiver(opts)
    recorder = Recorder(opts["--recorder-dir"])
    receiver.add_listener(recorder.process_message)
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    loop.run_until_complete(receiver.run())
