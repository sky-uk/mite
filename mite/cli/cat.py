"""\
Print a file of mite messages (msgpack, as the recorder and collector write)
as JSON, one message per line.

Usage:
    mite cat [options] MSGPACK_FILE_PATH

Options:
    --prettify-timestamps  Show unix timestamps as dates

Examples:
    mite cat --prettify-timestamps collector_data/current | head
"""

import json
import os
import sys
from datetime import datetime

import msgpack

from mite.utils import pack_msg

from .command import command

UNCAT_USAGE = """\
Turn JSON messages, one per line on standard input, back into msgpack on
standard output: the reverse of mite cat.

Usage:
    mite uncat [options]

Examples:
    mite cat messages.msgpack | grep http_metrics | mite uncat > http.msgpack
"""


class BytesEncoder(json.JSONEncoder):
    def default(self, obj):
        if isinstance(obj, bytes):
            return obj.decode("utf-8")
        return json.JSONEncoder.default(self, obj)


def prettify_timestamps(d):
    for key in ("time", "start_time", "end_time"):
        if key in d:
            d[key] = datetime.fromtimestamp(float(d[key])).isoformat()


def cat(opts):
    with open(opts["MSGPACK_FILE_PATH"], "rb") as file_in:
        unpacker = msgpack.Unpacker(
            file_in, use_list=False, raw=False, strict_map_key=False
        )
        try:
            for row in unpacker:
                if opts["--prettify-timestamps"]:
                    prettify_timestamps(row)
                json.dump(row, sys.stdout, cls=BytesEncoder)
                sys.stdout.write("\n")
            sys.stdout.flush()
        except BrokenPipeError:
            # The reader stopped early, e.g. head; stop quietly
            os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())


def uncat(opts):
    for line in sys.stdin.readlines():
        value = json.loads(line)
        sys.stdout.buffer.write(pack_msg(value))


main = command(__doc__)(cat)
uncat_main = command(UNCAT_USAGE)(uncat)
