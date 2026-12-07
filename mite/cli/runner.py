"""\
Run journeys for a controller on another machine. Start as many runners as
you need; each asks the controller for work.

Usage:
    mite runner [options]

Options:
    --controller-socket=SOCKET    The controller's socket [default: tcp://127.0.0.1:14301]
    --message-socket=SOCKET       Duplicator socket to send messages to [default: tcp://127.0.0.1:14302]
    --runner-max-journeys=NUMBER  Most journeys to run at once; no limit by default
    --min-loop-delay=SECONDS      Unused [default: 0]
    --max-loop-delay=SECONDS      Longest wait before asking the controller for more work; it asks sooner when a journey ends [default: 1]
    --debugging                   Drop into the debugger (pdb) when a journey fails

Examples:
    mite runner --controller-socket=tcp://10.11.12.13:14301 --message-socket=tcp://10.11.12.13:14302

See also: mite controller --help
"""

import asyncio

from ..utils import _msg_backend_module
from .command import command
from .common import _create_runner, _create_sender


def _create_runner_transport(opts):
    socket = opts["--controller-socket"]
    return _msg_backend_module(opts).RunnerTransport(socket)


@command(__doc__)
def main(opts):
    transport = _create_runner_transport(opts)
    sender = _create_sender(opts)
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    loop.run_until_complete(_create_runner(opts, transport, sender.send).run())
    loop.close()
