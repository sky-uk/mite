"""\
Send the stats from mite stats to Prometheus or InfluxDB.

Usage:
    mite exporter [options] (--stats-output=URL)...

Options:
    --in-socket=SOCKET         Socket mite stats sends stats to; binds [default: tcp://127.0.0.1:14305]
    --stats-output=URL         Where to send the stats; repeatable. prometheus://HOST:PORT serves them for
                               Prometheus to scrape; influxdb1://, influxdb2:// and influxdb3:// write to InfluxDB
                               (with mite[influxdb]; see docs/plugins/influxdb.md)

Examples:
    # serve the stats for Prometheus on port 9301
    mite exporter --stats-output=prometheus://0.0.0.0:9301

    # and write them to InfluxDB, reading its token from INFLUX_TOKEN
    mite exporter --stats-output=prometheus://0.0.0.0:9301 --stats-output=influxdb3://influx:8181/mite?token_env=INFLUX_TOKEN
"""

from ..utils import _msg_backend_module
from .command import command
from .common import run_receiver_until_stopped


def _create_exporter_receiver(opts):
    socket = opts["--in-socket"]
    receiver = _msg_backend_module(opts).Receiver()
    receiver.bind(socket)
    return receiver


@command(__doc__)
def main(opts):
    # Deferred, this import is only needed by this one command.
    # mite runner/controller/duplicator/collector never call it.
    from ..stats import close_senders
    from ..stats_outputs import load_stats_outputs

    outputs = load_stats_outputs(opts["--stats-output"], opts)
    receiver = _create_exporter_receiver(opts)
    for output in outputs:
        receiver.add_listener(output.send)
    try:
        run_receiver_until_stopped(receiver)
    finally:
        close_senders(outputs)
