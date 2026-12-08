"""Plugins add mite commands through the mite_commands entry point group."""

import unittest.mock as mock

import pytest

from mite import __main__ as cli


@pytest.fixture(autouse=True)
def _keep_sys_path():
    # main() puts the working directory on sys.path, which would leak into
    # later tests
    with mock.patch.object(cli, "configure_python_path"):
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
    with _commands(_EntryPoint("stats", plugin_stats)), mock.patch.object(cli, "_run_command") as run, mock.patch.object(
        cli, "setup_logging"
    ):
        cli.main(["stats"])
    plugin_stats.assert_not_called()
    assert run.call_args.args[0]["stats"] is True


def test_unknown_command_shows_usage():
    with _commands():
        code = _run(["nope"])
    assert code.startswith("Usage:")


def test_help_lists_plugin_commands(capsys):
    with _commands(_EntryPoint("greet", value="my_plugin.cli:main")):
        _run(["--help"])
    assert "mite [options] greet ...  (my_plugin.cli)" in capsys.readouterr().out


def test_plugin_that_cannot_be_imported():
    entry_point = _EntryPoint("greet", raises=ModuleNotFoundError("No module named 'bs4'"))
    with _commands(entry_point), mock.patch.object(cli, "setup_logging"):
        code = _run(["greet"])
    assert code == "mite: the greet command is not available on this host: No module named 'bs4'"


def test_mite_browser_registers_convert_and_no_har():
    import importlib.metadata

    commands = {ep.name: ep.value for ep in importlib.metadata.entry_points(group="mite_commands")}
    assert commands["convert"] == "mite_browser.har_to_mite:main"
    assert "har" not in commands
