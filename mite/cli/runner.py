"""\
Run journeys for a controller on another machine. Start as many runners as
you need; each asks the controller for work.

Usage:
    mite runner [options]

Options:
    --controller-socket=SOCKET    The controller's socket; connects [default: tcp://127.0.0.1:14301]
    --out-socket=SOCKET           The duplicator's in socket, to send messages to; connects [default: tcp://127.0.0.1:14302]
    --tuning=SETTINGS             Comma separated key=value settings; see below
    --debugging                   Drop into the debugger (pdb) when a journey fails

Tuning:
    max_journeys    Most journeys to run at once (no limit by default)
    max_loop_delay  Longest wait, in seconds, before asking the controller for more work; it asks
                    sooner when a journey ends (default 1)

Examples:
    mite runner --controller-socket=tcp://10.11.12.13:14301 --out-socket=tcp://10.11.12.14:14302

    # run at most 500 journeys at once
    mite runner --controller-socket=tcp://10.11.12.13:14301 --tuning=max_journeys=500

See also: mite controller --help
"""

import asyncio

from ..utils import _msg_backend_module
from .command import command
from .common import RUNNER_TUNING, _create_runner, _create_sender, parse_tuning


def _create_runner_transport(opts):
    socket = opts["--controller-socket"]
    return _msg_backend_module(opts).RunnerTransport(socket)


@command(__doc__)
def main(opts):
    tuning = parse_tuning(opts["--tuning"], RUNNER_TUNING)
    transport = _create_runner_transport(opts)
    sender = _create_sender(opts)
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    loop.run_until_complete(_create_runner(tuning, opts["--debugging"], transport, sender.send).run())
    loop.close()
