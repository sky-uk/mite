"""\
Mite load test framework.

Usage:
    mite [options] COMMAND [ARGS...]
    mite --version

Run "mite COMMAND --help" for a command's options and examples.

{commands}
Examples:
    # run the example scenario on this machine
    mite scenario test mite.example:scenario

    # run the example journey, once
    mite journey run mite.example:journey mite.example:datapool

Options:
    --version                    Show the version
"""

import asyncio
import importlib.metadata
import os
import sys

import docopt
import uvloop

from .cli.command import GLOBAL_OPTIONS, configure_python_path, setup_logging
from .utils import missing_dependency, spec_import

# Each command is a function taking the command line from the command name
# onwards, like those plugins register in the mite_commands entry point group
COMMANDS = {
    "scenario": ("mite.cli.test:scenario_cmd", "Run a scenario on this machine"),
    "journey": ("mite.cli.test:journey_cmd", "Run a journey on this machine"),
    "controller": ("mite.cli.controller:main", "Hand out a scenario's work to runners on other machines"),
    "runner": ("mite.cli.runner:main", "Run journeys for a controller"),
    "duplicator": ("mite.cli.duplicator:main", "Copy runners' messages to stats and receivers"),
    "stats": ("mite.cli.stats:main", "Aggregate messages into stats"),
    "exporter": ("mite.cli.exporter:main", "Send stats to their outputs: Prometheus, or plugins' such as InfluxDB"),
    "receiver": ("mite.cli.receiver:main", "Pass messages to a processor: the collector (to files) by default, or your own"),
    "cat": ("mite.cli.cat:main", "Print a msgpack message file as JSON, or --repack JSON as msgpack"),
}
COMMANDS_ENTRY_POINT_GROUP = "mite_commands"


def _plugin_commands():
    return {
        ep.name: ep
        for ep in importlib.metadata.entry_points(group=COMMANDS_ENTRY_POINT_GROUP)
        if ep.name not in COMMANDS
    }


def _summary(command, entry_point):
    """The first line of a plugin command's help text, for mite --help."""
    text = getattr(command, "usage", None)
    if not isinstance(text, str):
        module = sys.modules.get(entry_point.value.split(":")[0])
        text = (module.__doc__ if module is not None else None) or ""
    first = next((line.strip() for line in text.splitlines() if line.strip()), "")
    return first.rstrip(".") or f"({entry_point.value.split(':')[0]})"


def _available_plugin_commands():
    """{name: summary} of the plugin commands that can run on this host.
    Those whose dependencies aren't installed (their extra wasn't) are left
    out; one that can't be loaded for another reason is listed with the
    error, so it's noticed."""
    available = {}
    for name, entry_point in sorted(_plugin_commands().items()):
        try:
            command = entry_point.load()
        except ImportError as e:
            if missing_dependency(e, entry_point) is None:
                available[name] = f"(can't be loaded: {e})"
            continue
        available[name] = _summary(command, entry_point)
    return available


def _usage():
    """The top-level help: the commands, including those installed plugins
    add, and the global options."""
    width = max(len(name) for name in COMMANDS)
    lines = ["Commands:"]
    lines += [f"    {name:{width}}  {summary}" for name, (_, summary) in COMMANDS.items()]
    plugins = _available_plugin_commands()
    if plugins:
        width = max(width, *(len(name) for name in plugins))
        lines += ["", "Commands added by plugins:"]
        lines += [f"    {name:{width}}  {summary}" for name, summary in plugins.items()]
    return __doc__.format(commands="\n".join(lines) + "\n") + "\n" + GLOBAL_OPTIONS


def _command_word(argv):
    """Index and value of the first argument that isn't a global option (or
    an option's value), i.e. the command name."""
    takes_value = {
        name
        for option in docopt.parse_defaults(GLOBAL_OPTIONS)
        if option.argcount
        for name in (option.short, option.long)
        if name
    }
    i = 0
    while i < len(argv):
        arg = argv[i]
        if not arg.startswith("-"):
            return i, arg
        i += 2 if arg in takes_value else 1
    return None, None


def _run_plugin_command(entry_point, argv, index):
    """Run a command a plugin registers in the mite_commands entry point
    group. Its value is a function called with the command line from the
    command name onwards. One made with mite.cli.command.command, as mite's
    own are, also gets the global options before the name, after it;
    otherwise mite applies them."""
    try:
        command = entry_point.load()
    except ImportError as e:
        sys.exit(f"mite: the {entry_point.name} command is not available on this host: {e}")
    if isinstance(getattr(command, "usage", None), str):
        sys.exit(command(argv[index:] + argv[:index]))
    global_opts = docopt.docopt(f"Usage:\n    mite [options]\n\n{GLOBAL_OPTIONS}", argv=argv[:index])
    setup_logging(global_opts)
    configure_python_path(global_opts)
    sys.exit(command(argv[index:]))


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    if os.environ.get("MITE_PROFILE", "0") != "1":
        asyncio.set_event_loop_policy(uvloop.EventLoopPolicy())
    index, word = _command_word(argv)
    if word in COMMANDS:
        command = spec_import(COMMANDS[word][0])
        # Global options before the command name are parsed with the command's own
        sys.exit(command(argv[index:] + argv[:index]))
    if word is not None and (entry_point := _plugin_commands().get(word)):
        return _run_plugin_command(entry_point, argv, index)
    usage = _usage()
    opts = docopt.docopt(usage, argv=argv, version=_version())
    sys.exit(f"mite: unknown command {opts['COMMAND']}\n\n{docopt.printable_usage(usage)}\n\nRun \"mite --help\" for the commands.")


def _version():
    try:
        return importlib.metadata.version("mite")
    except importlib.metadata.PackageNotFoundError:
        return "unknown"


if __name__ == "__main__":
    main()
