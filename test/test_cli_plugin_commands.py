"""mite's commands: the core commands, and those plugins add through the
mite_commands entry point group."""

import collections
import unittest.mock as mock

import docopt
import pytest

from mite import __main__ as cli
from mite.cli import command as cli_command
from mite.utils import spec_import


@pytest.fixture(autouse=True)
def _keep_sys_path():
    # main() puts the working directory on sys.path, which would leak into
    # later tests
    with mock.patch.object(cli, "configure_python_path"), mock.patch.object(
        cli_command, "configure_python_path"
    ):
        yield


class _EntryPoint:
    def __init__(self, name, command=None, raises=None, value="my_plugin.cli:main"):
        self.name = name
        self.value = value
        self._command = command
        self._raises = raises

    def load(self):
        if self._raises:
            raise self._raises
        return self._command


def _commands(*entry_points):
    groups = {"mite_commands": list(entry_points)}
    return mock.patch("importlib.metadata.entry_points", side_effect=lambda group: groups.get(group, []))


def _run(argv):
    with pytest.raises(SystemExit) as exit_:
        cli.main(argv)
    return exit_.value.code


def test_plugin_command_gets_the_command_line_from_its_name():
    command = mock.Mock(return_value=None)
    with _commands(_EntryPoint("greet", command)), mock.patch.object(cli, "setup_logging") as logging:
        assert _run(["--log-level", "DEBUG", "greet", "world", "--loud"]) is None
    command.assert_called_once_with(["greet", "world", "--loud"])
    assert logging.call_args.args[0]["--log-level"] == "DEBUG"


def test_plugin_command_exit_status():
    with _commands(_EntryPoint("greet", mock.Mock(return_value=3))), mock.patch.object(cli, "setup_logging"):
        assert _run(["greet"]) == 3


def test_core_commands_win_over_plugins():
    plugin_stats = mock.Mock()
    core_stats = mock.Mock(return_value=None)
    with _commands(_EntryPoint("stats", plugin_stats)), mock.patch.object(cli, "spec_import", return_value=core_stats):
        _run(["stats"])
    plugin_stats.assert_not_called()
    core_stats.assert_called_once_with(["stats"])


def test_global_options_before_a_core_command_are_passed_after_it():
    core = mock.Mock(return_value=None)
    with mock.patch.object(cli, "spec_import", return_value=core):
        _run(["--log-level", "DEBUG", "runner", "--out-socket=tcp://h:1"])
    core.assert_called_once_with(["runner", "--out-socket=tcp://h:1", "--log-level", "DEBUG"])


def test_core_command_exit_status():
    with mock.patch.object(cli, "spec_import", return_value=mock.Mock(return_value=1)):
        assert _run(["stats"]) == 1


def test_core_command_parses_global_options_anywhere():
    from mite.cli import runner

    with mock.patch.object(runner, "_create_runner_transport"), mock.patch.object(
        runner, "_create_sender"
    ), mock.patch.object(runner, "_create_runner"), mock.patch.object(
        runner, "asyncio"
    ), mock.patch.object(cli_command, "setup_logging") as setup_logging:
        runner.main(["runner", "--log-level=WARNING", "--controller-socket=tcp://h:1"])
    opts = setup_logging.call_args.args[0]
    assert opts["--log-level"] == "WARNING"
    assert opts["--controller-socket"] == "tcp://h:1"


def test_unknown_command_shows_usage():
    with _commands():
        code = _run(["nope"])
    assert code.startswith("mite: unknown command nope\n\nUsage:")


def test_help_lists_commands_and_plugin_commands(capsys):
    with _commands(_EntryPoint("greet", value="my_plugin.cli:main")):
        assert _run(["--help"]) is None
    out = capsys.readouterr().out
    assert "    scenario    Run a scenario on this machine" in out
    assert "    greet       (my_plugin.cli)" in out
    # the overview doesn't list each command's options
    assert "--spawn-rate" not in out


@pytest.mark.parametrize("name", list(cli.COMMANDS))
def test_each_command_has_its_own_help(name, capsys):
    assert _run([name, "--help"]) is None
    out = capsys.readouterr().out
    assert f"mite {name}" in out
    assert "Global options:" in out


@pytest.mark.parametrize("name", list(cli.COMMANDS))
def test_command_help_defines_each_option_once(name):
    # docopt reads any help line starting with "-" as an option, so an
    # example wrapped onto a line starting with an option would redefine it
    usage = cli_command.full_usage(spec_import(cli.COMMANDS[name][0]).usage)
    names = collections.Counter(o.long or o.short for o in docopt.parse_defaults(usage))
    assert [n for n, count in names.items() if count > 1] == []


def test_plugin_that_cannot_be_imported():
    entry_point = _EntryPoint("greet", raises=ModuleNotFoundError("No module named 'bs4'"))
    with _commands(entry_point), mock.patch.object(cli, "setup_logging"):
        code = _run(["greet"])
    assert code == "mite: the greet command is not available on this host: No module named 'bs4'"


def test_mite_convert_registers_convert_and_har_is_gone():
    import importlib.metadata

    commands = {ep.name: ep.value for ep in importlib.metadata.entry_points(group="mite_commands")}
    assert commands["convert"] == "mite_convert.cli:main"
    assert "har" not in commands
    assert "convert" not in cli.COMMANDS


def test_tuning():
    from mite.cli.common import RUNNER_TUNING, TUNING, parse_tuning

    assert parse_tuning(None, TUNING) == {"spawn_rate": 1000, "max_loop_delay": 1, "delay_start": 0, "max_journeys": None}
    assert parse_tuning("max_journeys:500,max_loop_delay:0.5", RUNNER_TUNING) == {"max_journeys": 500, "max_loop_delay": 0.5}


@pytest.mark.parametrize(
    "value, message",
    [
        ("spawn_rate:10", "unknown setting 'spawn_rate'; expected one of max_loop_delay, max_journeys"),
        ("max_journeys", "max_journeys needs a value, as max_journeys:VALUE"),
        ("max_journeys=500", "write settings as key:value, e.g. max_journeys:500"),
        ("max_journeys:1.5", "max_journeys must be a whole number, got '1.5'"),
        ("max_loop_delay:-1", "max_loop_delay must not be negative"),
    ],
)
def test_bad_tuning_is_a_one_line_error(value, message):
    from mite.cli import runner

    with mock.patch.object(runner, "_create_runner_transport") as transport:
        with pytest.raises(SystemExit) as exit_:
            runner.main(["runner", f"--tuning={value}"])
    assert exit_.value.code == f"mite: --tuning: {message}"
    transport.assert_not_called()


def test_mite_influxdb_registers_its_command_and_outputs():
    import importlib.metadata

    commands = {ep.name: ep.value for ep in importlib.metadata.entry_points(group="mite_commands")}
    outputs = {ep.name: ep.value for ep in importlib.metadata.entry_points(group="mite_stats_outputs")}
    assert commands["influxdb"] == "mite_influxdb.cli:main"
    assert "influxdb" not in cli.COMMANDS
    for scheme in ("influxdb1", "influxdb2", "influxdb3"):
        assert outputs[scheme] == "mite_influxdb.output:influxdb_output"


def test_influxdb_without_its_extra_is_a_one_line_error():
    entry_point = _EntryPoint("influxdb", raises=ModuleNotFoundError("No module named 'influxdb_client'"))
    with _commands(entry_point), mock.patch.object(cli, "setup_logging"):
        code = _run(["influxdb", "init", "influxdb3://h/db"])
    assert code == "mite: the influxdb command is not available on this host: No module named 'influxdb_client'"


def _help(*entry_points, capsys):
    with _commands(*entry_points):
        assert _run(["--help"]) is None
    return capsys.readouterr().out


def test_help_leaves_out_commands_whose_dependencies_arent_installed(capsys):
    missing = ModuleNotFoundError("No module named 'influxdb_client'", name="influxdb_client")
    out = _help(
        _EntryPoint("influxdb", raises=missing, value="mite_influxdb.cli:main"),
        _EntryPoint("greet", mock.Mock(usage="Say hello\n\nUsage:\n    mite greet\n"), value="my_plugin.cli:main"),
        capsys=capsys,
    )
    assert "    greet       Say hello" in out
    assert "influxdb" not in out


def test_help_has_no_plugin_section_when_none_can_run(capsys):
    missing = ModuleNotFoundError("No module named 'bs4'", name="bs4")
    out = _help(_EntryPoint("greet", raises=missing, value="my_plugin.cli:main"), capsys=capsys)
    assert "Commands added by plugins" not in out


def test_help_lists_a_broken_plugin_with_its_error(capsys):
    broken = ModuleNotFoundError("No module named 'my_plugin.cli'", name="my_plugin.cli")
    out = _help(_EntryPoint("greet", raises=broken, value="my_plugin.cli:main"), capsys=capsys)
    assert "    greet       (can't be loaded: No module named 'my_plugin.cli')" in out


def test_mite_influxdb_and_mite_recorder_summaries(capsys):
    import importlib.metadata

    real = [ep for ep in importlib.metadata.entry_points(group="mite_commands") if ep.name in ("influxdb", "recorder")]
    out = _help(*real, capsys=capsys)
    assert "Create mite's measurements in InfluxDB (influxdb init)" in out
    assert "Keep the test data that data creation journeys create" in out


def test_mite_help_lists_convert_with_its_one_line_summary(capsys):
    import importlib.metadata

    real = [ep for ep in importlib.metadata.entry_points(group="mite_commands") if ep.name == "convert"]
    out = _help(*real, capsys=capsys)
    assert "    convert     Convert browser HAR recordings into a runnable mite journey file" in out
    assert "--allow-host" not in out


def test_convert_help_defines_each_option_once_and_only_those_implemented(capsys):
    from mite_convert.cli import main

    with pytest.raises(SystemExit) as exit_:
        main(["convert", "--help"])
    assert exit_.value.code is None
    out = capsys.readouterr().out
    assert "mite convert [options] SOURCE_AND_DEST..." in out
    assert "Global options:" in out
    usage = cli_command.full_usage(main.usage)
    names = collections.Counter(o.long or o.short for o in docopt.parse_defaults(usage))
    assert {n for n in names if n.startswith("--")} == {"--help", "--log-level", "--exclude-working-directory", "--message-backend", "--allow-host", "--include-static", "--to"}
    assert [n for n, count in names.items() if count > 1] == []
    for not_yet in ("--strict", "--yes", "--har-out"):
        assert not_yet not in out


def test_convert_with_no_arguments_exits_non_zero(capsys):
    from mite_convert.cli import main

    with pytest.raises(SystemExit) as exit_:
        main(["convert"])
    assert exit_.value.code not in (0, None)
