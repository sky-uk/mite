"""mite scenario and mite journey: their command lines."""

import unittest.mock as mock

import pytest

from mite.cli import test as cli_test


@pytest.fixture(autouse=True)
def _keep_sys_path():
    with mock.patch("mite.cli.command.configure_python_path"):
        yield


@pytest.fixture
def runs():
    """The test the command would run: (which, opts)."""
    calls = []
    with mock.patch.object(cli_test, "scenario_test_cmd", lambda opts: calls.append(("scenario", opts))), mock.patch.object(
        cli_test, "test_scenarios", lambda name, opts, make, config: calls.append(("journey", make(None)))
    ), mock.patch.object(cli_test, "_create_config_manager"):
        yield calls


def test_scenario_takes_the_spec_directly(runs):
    cli_test.scenario_cmd(["scenario", "mite.example:scenario"])
    assert runs[0][0] == "scenario"
    assert runs[0][1]["SCENARIO_SPEC"] == "mite.example:scenario"


def _scenario(runs):
    [(which, [(journey, datapool, volume_model)])] = runs
    assert which == "journey"
    return journey, datapool, volume_model


def test_journey_runs_until_stopped_or_its_datapool_runs_out(runs):
    cli_test.journey_cmd(["journey", "mite.example:journey", "mite.example:datapool", "--volume=3"])
    journey, datapool, volume_model = _scenario(runs)
    assert journey == "mite.example:journey"
    from mite.example import datapool as example_datapool

    assert datapool is example_datapool
    assert volume_model(0, 1) == 3


def test_volume_defaults_to_one(runs):
    cli_test.journey_cmd(["journey", "mite.example:journey"])
    _, datapool, volume_model = _scenario(runs)
    assert datapool is None
    assert volume_model(0, 1) == 1


def test_runs_limits_the_datapool(runs):
    from mite.datapools import LimitedDataPool

    cli_test.journey_cmd(["journey", "mite.example:journey", "mite.example:datapool", "--runs=7", "--volume=2"])
    _, datapool, volume_model = _scenario(runs)
    assert isinstance(datapool, LimitedDataPool)
    assert datapool._remaining == 7
    assert volume_model(0, 1) == 2


@pytest.mark.parametrize("option", ["--runs", "--volume"])
@pytest.mark.parametrize("value", ["0", "-1", "two"])
def test_counts_must_be_at_least_one(runs, option, value):
    with pytest.raises(SystemExit) as exit_:
        cli_test.journey_cmd(["journey", "mite.example:journey", f"{option}={value}"])
    assert exit_.value.code == f"mite: {option} must be a whole number of at least 1, got {value!r}"
    assert runs == []


@pytest.mark.parametrize("word", ["test", "run"])
def test_the_old_journey_subcommands_say_what_changed(runs, word):
    with pytest.raises(SystemExit) as exit_:
        cli_test.journey_cmd(["journey", word, "mite.example:journey"])
    assert "mite journey takes the journey directly" in exit_.value.code
    assert runs == []


def test_the_old_scenario_subcommand_is_a_usage_error(runs):
    with pytest.raises(SystemExit) as exit_:
        cli_test.scenario_cmd(["scenario", "test", "mite.example:scenario"])
    assert str(exit_.value.code).startswith("Usage:\n    mite scenario [options]")
    assert runs == []
