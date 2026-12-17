"""\
Print a file of msgpack messages, such as the collector writes, as JSON,
one message per line; or, with --repack, turn JSON lines back into msgpack.
Without FILE, reads standard input.

Usage:
    mite cat [options] [FILE]

Options:
    --prettify-timestamps  Show unix timestamps as dates
    --repack               Read JSON lines and write msgpack to standard output: the reverse, e.g. after
                           filtering messages with grep

Examples:
    mite cat --prettify-timestamps collector_data/current | head

    # keep only the HTTP messages, as msgpack again
    mite cat collector_data/current | grep http_metrics | mite cat --repack > http.msgpack
"""

import contextlib
import json
import os
import sys
from datetime import datetime

import msgpack

from mite.utils import pack_msg

from .command import CommandError, command


class BytesEncoder(json.JSONEncoder):
    def default(self, obj):
        if isinstance(obj, bytes):
            return obj.decode("utf-8")
        return json.JSONEncoder.default(self, obj)


def prettify_timestamps(d):
    for key in ("time", "start_time", "end_time"):
        if key in d:
            d[key] = datetime.fromtimestamp(float(d[key])).isoformat()


@contextlib.contextmanager
def _input(path, binary):
    if path is None:
        yield sys.stdin.buffer if binary else sys.stdin
    else:
        with open(path, "rb" if binary else "r") as f:
            yield f


@contextlib.contextmanager
def _quiet_when_reader_stops():
    try:
        yield
        sys.stdout.flush()
    except BrokenPipeError:
        # The reader stopped early, e.g. head; stop quietly
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())


def _print_json(file_in, prettify):
    unpacker = msgpack.Unpacker(file_in, use_list=False, raw=False, strict_map_key=False)
    for row in unpacker:
        if prettify:
            prettify_timestamps(row)
        json.dump(row, sys.stdout, cls=BytesEncoder)
        sys.stdout.write("\n")


def _repack(file_in):
    for number, line in enumerate(file_in, start=1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as e:
            raise CommandError(f"--repack: line {number} isn't JSON: {e}") from None
        sys.stdout.buffer.write(pack_msg(value))


@command(__doc__)
def main(opts):
    if opts["--repack"] and opts["--prettify-timestamps"]:
        raise CommandError("--prettify-timestamps only applies when printing JSON, not with --repack")
    with _input(opts["FILE"], binary=not opts["--repack"]) as file_in, _quiet_when_reader_stops():
        if opts["--repack"]:
            _repack(file_in)
        else:
            _print_json(file_in, opts["--prettify-timestamps"])
