"""What every core mite command shares: the global options, and turning a
command's usage text and function into a function that takes the command
line, as plugin commands do."""

import functools
import logging
import os
import sys

import docopt

GLOBAL_OPTIONS = """\
Global options:
    -h --help                    Show this help
    --log-level=LEVEL            Logger level: DEBUG, INFO, WARNING, ERROR or CRITICAL [default: INFO]
    --exclude-working-directory  Don't put the current directory on the Python path
    --message-backend=BACKEND    Backend to transport messages over [default: ZMQ]
"""


class CommandError(Exception):
    """A mistake on the command line, reported without a traceback."""


def full_usage(usage):
    """A command's help text: its own usage, options and examples, then the
    global options."""
    return f"{usage.rstrip()}\n\n{GLOBAL_OPTIONS}"


def setup_logging(opts):
    logging.basicConfig(
        level=opts["--log-level"],
        format="[%(asctime)s] <%(levelname)s> [%(name)s] [%(pathname)s:%(lineno)d %(funcName)s] %(message)s",
    )


def configure_python_path(opts):
    if not opts["--exclude-working-directory"]:
        sys.path.insert(0, os.getcwd())


def command(usage):
    """Make `run(opts)` a mite command: a function taking the command line
    from the command name onwards, parsed with `usage` plus the global
    options, which may come anywhere on it."""

    def decorator(run):
        @functools.wraps(run)
        def main(argv):
            opts = docopt.docopt(full_usage(usage), argv=argv)
            setup_logging(opts)
            configure_python_path(opts)
            # Deferred like the other stats imports; only needed to recognise the errors
            from ..benchmark import BenchmarkError
            from ..processors import ProcessorError
            from ..stats_outputs import StatsOutputError

            try:
                return run(opts)
            except (BenchmarkError, CommandError, ProcessorError, StatsOutputError) as e:
                sys.exit(f"mite: {e}")

        main.usage = usage
        return main

    return decorator
