"""\
Copy every message from one socket to several, so that several consumers
(stats, collector, recorder) each get all the runners' messages.

Usage:
    mite duplicator [options] (--out-socket=SOCKET)...

Options:
    --in-socket=SOCKET   Socket the controller and runners send messages to; binds [default: tcp://127.0.0.1:14302]
    --out-socket=SOCKET  Socket to copy the messages to, for stats, a collector, a recorder or a receiver to
                         connect to; binds. Repeatable

Examples:
    # take the runners' and controller's messages on 14302; copy them for stats and a collector
    mite duplicator --in-socket=tcp://0.0.0.0:14302 --out-socket=tcp://0.0.0.0:14304 --out-socket=tcp://0.0.0.0:14303

Sending the process SIGUSR1 prints the next 100 messages it copies (or the
number in MITE_DEBUG_MESSAGES_TO_DUMP, or else in the file
/tmp/mite_messages_to_dump).
"""

import asyncio
import contextlib
import os
import signal

from ..utils import _msg_backend_module
from .command import command


def _create_duplicator(opts):
    return _msg_backend_module(opts).Duplicator(
        opts["--in-socket"], opts["--out-socket"]
    )


def duplicator(opts):
    duplicator = _create_duplicator(opts)

    def handler(_signum, _stack_frame):
        messages_to_dump = 100
        if "MITE_DEBUG_MESSAGES_TO_DUMP" in os.environ:
            with contextlib.suppress(ValueError):
                messages_to_dump = int(os.environ["MITE_DEBUG_MESSAGES_TO_DUMP"])
        else:
            with contextlib.suppress(FileNotFoundError, ValueError):
                with open(
                    os.environ.get(
                        "MITE_DEBUG_MESSAGES_TO_DUMP_FILE", "/tmp/mite_messages_to_dump"
                    )
                ) as fin:
                    messages_to_dump = int(fin.read().strip())
        duplicator._debug_messages_to_dump = messages_to_dump

    signal.signal(signal.SIGUSR1, handler)
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    loop.run_until_complete(duplicator.run())


main = command(__doc__)(duplicator)
