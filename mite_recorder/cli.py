"""\
Keep the test data that data creation journeys create, for datapools to read
in later tests: the data of each data_created message is appended to
<name>.msgpack in --dir, and a purge_data message deletes that file.

Usage:
    mite recorder [options]

Options:
    --in-socket=SOCKET  A duplicator out socket, to read messages from; connects [default: tcp://127.0.0.1:14306]
    --dir=DIRECTORY     Directory to write to [default: recorder_data]

Examples:
    mite recorder --in-socket=tcp://duplicator:14306 --dir=/data/recorder_data

    # in a test on this machine, use it as a processor instead
    mite scenario test my_tests.scenarios:data_creation --processor=mite_recorder:Recorder

See docs/plugins/recorder.md.
"""

from mite.cli.command import command
from mite.cli.common import run_receiver_until_stopped
from mite.processors import add_processor, close_processors
from mite.utils import _msg_backend_module

from .recorder import Recorder


@command(__doc__)
def main(opts):
    recorder = Recorder(opts["--dir"])
    receiver = _msg_backend_module(opts).Receiver()
    receiver.connect(opts["--in-socket"])
    add_processor(receiver, recorder)
    try:
        run_receiver_until_stopped(receiver)
    finally:
        close_processors([recorder])
