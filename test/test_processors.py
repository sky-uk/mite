"""Processors, and mite receiver, which passes messages to them."""

import os
import sys
import types
import unittest.mock as mock

import pytest

from mite.cli import receiver as cli_receiver
from mite.processors.collector import Collector
from mite.processors import ProcessorError, add_processor, close_processors, load_processor, parse_processor
from mite_recorder import Recorder


@pytest.mark.parametrize(
    "text, parsed",
    [
        ("mite.processors.collector:Collector", ("mite.processors.collector:Collector", (), {})),
        ("mite.processors.collector:Collector()", ("mite.processors.collector:Collector", (), {})),
        (
            'mite.processors.collector:Collector("data", roll_after=10, use_json=True, filter_fn=None)',
            ("mite.processors.collector:Collector", ("data",), {"roll_after": 10, "use_json": True, "filter_fn": None}),
        ),
        ("pkg.mod:make(sizes=[1, 2.5], labels={'a': 'b'})", ("pkg.mod:make", (), {"sizes": [1, 2.5], "labels": {"a": "b"}})),
    ],
)
def test_parse_processor(text, parsed):
    assert parse_processor(text) == parsed


@pytest.mark.parametrize(
    "text",
    [
        "collector",
        "mite.processors.collector:Collector(",
        "mite.processors.collector:Collector(dir=os.getcwd())",  # not a literal: never evaluated
        "mite.processors.collector:Collector(*args)",
        "mite.processors.collector:Collector(**kwargs)",
        "mite.processors.collector:Collector(x=1) + 1",
    ],
)
def test_parse_processor_rejects(text):
    with pytest.raises(ProcessorError):
        parse_processor(text)


@pytest.fixture
def plugin(monkeypatch):
    module = types.ModuleType("fake_processors")

    class Raw:
        def __init__(self, prefix=b""):
            self.prefix = prefix
            self.seen = []

        def process_raw_message(self, raw):
            self.seen.append(self.prefix + raw)

    class NotAProcessor:
        pass

    module.Raw = Raw
    module.NotAProcessor = NotAProcessor
    monkeypatch.setitem(sys.modules, "fake_processors", module)
    return module


def test_load_processor_calls_it_with_the_arguments(plugin):
    processor = load_processor('fake_processors:Raw(prefix=b"x")')
    assert isinstance(processor, plugin.Raw)
    assert processor.prefix == b"x"


@pytest.mark.parametrize(
    "text, message",
    [
        ("fake_processors:Nope", "can't import fake_processors:Nope"),
        ("fake_processors:Raw(unknown=1)", "unexpected keyword argument 'unknown'"),
        ("fake_processors:NotAProcessor", "neither a process_message nor a process_raw_message method"),
    ],
)
def test_load_processor_errors(plugin, text, message):
    with pytest.raises(ProcessorError, match=message):
        load_processor(text)


def test_add_processor_uses_whichever_methods_it_has():
    receiver = mock.Mock()
    both = mock.Mock(spec=["process_message", "process_raw_message"])
    add_processor(receiver, both)
    receiver.add_listener.assert_called_once_with(both.process_message)
    receiver.add_raw_listener.assert_called_once_with(both.process_raw_message)

    receiver = mock.Mock()
    raw_only = mock.Mock(spec=["process_raw_message"])
    add_processor(receiver, raw_only)
    receiver.add_listener.assert_not_called()
    receiver.add_raw_listener.assert_called_once_with(raw_only.process_raw_message)


def test_close_processors_closes_those_that_can_and_carries_on_after_an_error():
    failing = mock.Mock(spec=["close"])
    failing.close.side_effect = RuntimeError("boom")
    ok = mock.Mock(spec=["close"])
    close_processors([failing, object(), ok])
    ok.close.assert_called_once_with()


def test_collector_filter_given_as_a_spec(tmp_path):
    collector = load_processor(f'mite.processors.collector:Collector("{tmp_path}", filter_fn="os.path:isabs")')
    assert collector._filter_fn is os.path.isabs
    collector.close()


def _run_receiver(argv):
    receiver = mock.Mock()
    backend = mock.Mock()
    backend.Receiver.return_value = receiver
    with mock.patch.object(cli_receiver, "_msg_backend_module", return_value=backend), mock.patch.object(
        cli_receiver, "run_receiver_until_stopped"
    ) as run, mock.patch.object(cli_receiver, "close_processors") as close, mock.patch(
        "mite.cli.command.configure_python_path"
    ):
        cli_receiver.main(["receiver", *argv])
    run.assert_called_once_with(receiver)
    return receiver, close.call_args.args[0]


def test_receiver_runs_the_collector_by_default(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    receiver, closed = _run_receiver([])
    # as mite collector did, on its socket and directory
    receiver.connect.assert_called_once_with("tcp://127.0.0.1:14303")
    collector = receiver.add_raw_listener.call_args.args[0].__self__
    assert isinstance(collector, Collector)
    assert collector._target_dir == str(tmp_path / "collector_data")
    assert closed == [collector]
    collector.close()


def test_receiver_runs_the_processor_it_is_given_instead(tmp_path):
    # a plugin's processor, like any other
    receiver, closed = _run_receiver(
        ["--in-socket=tcp://duplicator:14306", f'--processor=mite_recorder:Recorder("{tmp_path}")']
    )
    receiver.connect.assert_called_once_with("tcp://duplicator:14306")
    recorder = receiver.add_listener.call_args.args[0].__self__
    assert isinstance(recorder, Recorder)
    receiver.add_raw_listener.assert_not_called()
    assert closed == [recorder]


def test_receiver_runs_one_processor():
    with mock.patch("mite.cli.command.configure_python_path"), pytest.raises(SystemExit) as exit_:
        cli_receiver.main(["receiver", "--processor=a:B", "--processor=c:D"])
    assert str(exit_.value.code).startswith("Usage:")


def test_receiver_command_bad_processor_is_a_one_line_error():
    with mock.patch("mite.cli.command.configure_python_path"), pytest.raises(SystemExit) as exit_:
        cli_receiver.main(["receiver", "--in-socket=tcp://h:1", "--processor=mite.processors.collector:Collector(dir=x)"])
    assert exit_.value.code.startswith("mite: --processor 'mite.processors.collector:Collector(dir=x)': arguments must be literals")


def _test_opts(**opts):
    return {"--benchmark": None, "--hide-constant-logs": True, "--processor": [], "--stats-output": [], **opts}


def test_test_mode_adds_processors_to_the_built_ins(plugin):
    from mite.cli import test as cli_test
    from mite.logoutput import DebugMessageOutput, MsgOutput, RequestStatsOutput

    receiver = cli_test.DirectReciever()
    request_stats, processors = cli_test._setup_processors(
        receiver, _test_opts(**{"--processor": ['fake_processors:Raw(prefix=b">")']})
    )
    assert [type(p) for p in processors] == [DebugMessageOutput, RequestStatsOutput, MsgOutput, plugin.Raw]
    assert processors[1] is request_stats
    receiver.recieve({"type": "x"})
    assert processors[3].seen and processors[3].seen[0].startswith(b">")


def test_scenario_sender_is_the_in_process_receiver(monkeypatch):
    from mite.cli import test as cli_test

    # scenario test gives the scenario the receiver its processors listen to
    run = mock.Mock()
    monkeypatch.setattr(cli_test, "test_scenarios", run)
    monkeypatch.setattr(cli_test, "_create_config_manager", mock.Mock())
    get_scenario = mock.Mock(return_value=[])
    monkeypatch.setattr(cli_test, "_get_scenario_with_kwargs", get_scenario)
    cli_test.scenario_test_cmd({"SCENARIO_SPEC": "pkg.mod:scenario"})
    make_scenarios = run.call_args.args[2]
    receiver = cli_test.DirectReciever()
    make_scenarios(receiver)
    assert get_scenario.call_args.args[2] is receiver

    # and what it sends reaches them, like the journeys' messages
    seen = []
    receiver.add_listener(seen.append)
    receiver.send({"type": "tc_latency", "value": 50})
    assert seen == [{"type": "tc_latency", "value": 50}]


def test_msg_output_leaves_the_message_for_other_processors(caplog):
    import logging

    from mite.logoutput import MsgOutput

    message = {"type": "error", "time": 1.0, "stacktrace": "tb", "message": "m", "ex_type": "E"}
    with caplog.at_level(logging.DEBUG):
        MsgOutput().process_message(message)
    assert message == {"type": "error", "time": 1.0, "stacktrace": "tb", "message": "m", "ex_type": "E"}


@pytest.mark.parametrize("value, interval", [(None, None), ("", None), ("60", 60), ("0.5", 0.5)])
def test_memory_tracing_interval(monkeypatch, value, interval):
    from mite.cli import test as cli_test

    if value is None:
        monkeypatch.delenv("MITE_MEMORY_TRACING", raising=False)
    else:
        monkeypatch.setenv("MITE_MEMORY_TRACING", value)
    assert cli_test._memory_tracing_interval() == interval


@pytest.mark.parametrize("value", ["soon", "0", "-5"])
def test_memory_tracing_needs_a_positive_number_of_seconds(monkeypatch, value):
    from mite.cli import test as cli_test
    from mite.cli.command import CommandError

    monkeypatch.setenv("MITE_MEMORY_TRACING", value)
    with pytest.raises(CommandError, match="MITE_MEMORY_TRACING must be a number of seconds"):
        cli_test._memory_tracing_interval()
