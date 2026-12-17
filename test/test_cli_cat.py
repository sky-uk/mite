"""mite cat: msgpack messages to JSON lines, and back with --repack."""

import json
import subprocess
import sys

import msgpack

from mite.utils import pack_msg

MESSAGES = [
    {"type": "http_metrics", "time": 1700000000.5, "total_time": 0.1},
    {"type": "error", "time": 1700000001.0, "message": "boom"},
]


def _mite(args, tmp_path, stdin=b""):
    return subprocess.run(
        [sys.executable, "-m", "mite", *args], input=stdin, capture_output=True, cwd=tmp_path, timeout=60
    )


def _msgpack_file(tmp_path):
    path = tmp_path / "messages.msgpack"
    path.write_bytes(b"".join(pack_msg(m) for m in MESSAGES))
    return path


def test_prints_a_file_as_json_lines(tmp_path):
    result = _mite(["cat", str(_msgpack_file(tmp_path))], tmp_path)
    assert result.returncode == 0, result.stderr
    assert [json.loads(line) for line in result.stdout.decode().splitlines()] == MESSAGES


def test_reads_standard_input_without_a_file(tmp_path):
    result = _mite(["cat"], tmp_path, stdin=_msgpack_file(tmp_path).read_bytes())
    assert [json.loads(line) for line in result.stdout.decode().splitlines()] == MESSAGES


def test_repack_turns_json_lines_back_into_msgpack(tmp_path):
    printed = _mite(["cat", str(_msgpack_file(tmp_path))], tmp_path).stdout
    # e.g. after filtering with grep
    errors_only = b"".join(line + b"\n" for line in printed.splitlines() if b'"error"' in line)
    result = _mite(["cat", "--repack"], tmp_path, stdin=errors_only)
    assert result.returncode == 0, result.stderr
    unpacker = msgpack.Unpacker(raw=False, strict_map_key=False)
    unpacker.feed(result.stdout)
    assert list(unpacker) == [MESSAGES[1]]


def test_repack_reads_a_file_too(tmp_path):
    path = tmp_path / "messages.json"
    path.write_text("\n".join(json.dumps(m) for m in MESSAGES) + "\n\n")
    result = _mite(["cat", "--repack", str(path)], tmp_path)
    unpacker = msgpack.Unpacker(raw=False, strict_map_key=False)
    unpacker.feed(result.stdout)
    assert list(unpacker) == MESSAGES


def test_repack_names_a_line_that_isnt_json(tmp_path):
    result = _mite(["cat", "--repack"], tmp_path, stdin=b'{"type": "txn"}\nnot json\n')
    assert result.returncode == 1
    assert result.stderr.decode().strip().splitlines()[-1].startswith("mite: --repack: line 2 isn't JSON")


def test_prettify_timestamps_only_when_printing(tmp_path):
    result = _mite(["cat", "--repack", "--prettify-timestamps"], tmp_path)
    assert result.returncode == 1
    assert "--prettify-timestamps only applies when printing JSON" in result.stderr.decode()


def test_uncat_is_gone(tmp_path):
    result = _mite(["uncat"], tmp_path)
    assert result.returncode == 1
    assert b"unknown command uncat" in result.stderr
