import contextlib
import logging
import os

from ..utils import pack_msg

logger = logging.getLogger(__name__)


class Recorder:
    """A processor that keeps the test data journeys create, for datapools
    to read in later tests: the ``data`` of each ``data_created`` message is
    appended to ``<target_dir>/<name>.msgpack``, and a ``purge_data``
    message deletes that file.

    Args:
        target_dir: Directory to write to (default ``recorder_data``).

    Example::

        mite receiver --in-socket=tcp://duplicator:14306 \\
            --processor='mite.processors.recorder:Recorder("recorder_data")'
    """

    def __init__(self, target_dir=None):
        logger.info("Starting recorder")
        if target_dir is None:
            target_dir = "recorder_data"
        self._target_dir = os.path.abspath(target_dir)
        with contextlib.suppress(FileExistsError):
            os.makedirs(self._target_dir)

    def process_message(self, msg):
        if "type" in msg and "name" in msg and msg["name"] is not None:
            msg_file = os.path.join(self._target_dir, msg["name"] + ".msgpack")
            if msg["type"] == "data_created":
                open(msg_file, "ab").write(pack_msg(msg["data"]))
            elif msg["type"] == "purge_data":
                try:
                    os.remove(msg_file)
                except FileNotFoundError:
                    logger.info("Tried to delete a file that didn't exist, continuing")
