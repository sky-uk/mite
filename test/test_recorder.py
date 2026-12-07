import os
import tempfile

import msgpack

from mite_recorder import Recorder

data_value = "Data value for the recorder unit test"
msg_create = {"type": "data_created", "name": "recorder_create_test", "data": data_value}
msg_purge = {"type": "purge_data", "name": "recorder_purge_test", "data": data_value}


def test_process_message_file_opening():
    with tempfile.TemporaryDirectory() as tempdir:
        recorder = Recorder(target_dir=tempdir)
        recorder.process_message(msg_create)
        assert os.path.isfile(os.path.join(tempdir, msg_create["name"] + ".msgpack"))


def test_process_message_right_content():
    with tempfile.TemporaryDirectory() as tempdir:
        recorder = Recorder(target_dir=tempdir)
        recorder.process_message(msg_create)
        with open(os.path.join(tempdir, msg_create["name"] + ".msgpack"), "rb") as f:
            unpacked = msgpack.Unpacker(f, raw=False, use_list=False)
            assert next(unpacked) == data_value


def test_process_message_remove_file():
    with tempfile.TemporaryDirectory() as tempdir:
        with open(os.path.join(tempdir, msg_purge["name"] + ".msgpack"), "wb") as f:
            f.write(data_value.encode("utf-8"))
        recorder = Recorder(target_dir=tempdir)
        recorder.process_message(msg_purge)
        try:
            open(os.path.join(tempdir, msg_purge["name"] + ".msgpack"), "rb")
            assert False, "The file has not been removed"
        except FileNotFoundError:
            assert True
        except Exception as e:
            assert False, e


def test_recorder_defaults_to_recorder_data(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert Recorder()._target_dir == str(tmp_path / "recorder_data")


def test_recorder_closes_each_file_it_appends_to(tmp_path):
    recorder = Recorder(str(tmp_path))
    recorder.process_message({"type": "data_created", "name": "users", "data": {"u": 1}})
    recorder.process_message({"type": "data_created", "name": "users", "data": {"u": 2}})
    import msgpack

    with open(tmp_path / "users.msgpack", "rb") as f:
        assert list(msgpack.Unpacker(f, raw=False)) == [{"u": 1}, {"u": 2}]


def test_mite_recorder_registers_the_recorder_command():
    import importlib.metadata

    commands = {ep.name: ep.value for ep in importlib.metadata.entry_points(group="mite_commands")}
    assert commands["recorder"] == "mite_recorder.cli:main"


def test_recorder_command(tmp_path):
    import unittest.mock as mock

    from mite import __main__ as cli
    from mite_recorder import cli as recorder_cli

    receiver = mock.Mock()
    backend = mock.Mock()
    backend.Receiver.return_value = receiver
    with mock.patch.object(recorder_cli, "_msg_backend_module", return_value=backend) as backend_for, mock.patch.object(
        recorder_cli, "run_receiver_until_stopped"
    ), mock.patch("mite.cli.command.configure_python_path"), mock.patch.object(cli, "configure_python_path"):
        # global options before the plugin command's name reach it too
        try:
            cli.main(["--message-backend=ZMQ", "recorder", "--in-socket=tcp://dup:14306", f"--dir={tmp_path}"])
        except SystemExit as e:
            assert e.code is None
    assert backend_for.call_args.args[0]["--message-backend"] == "ZMQ"
    receiver.connect.assert_called_once_with("tcp://dup:14306")
    recorder = receiver.add_listener.call_args.args[0].__self__
    assert isinstance(recorder, Recorder)
    assert recorder._target_dir == str(tmp_path)

